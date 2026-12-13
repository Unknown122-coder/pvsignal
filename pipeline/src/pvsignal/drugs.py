"""Drug normalisation: free-text drug strings to RxNorm base ingredients.

Every distinct string is resolved once, through a local cache of RxNav
responses, so a rebuild never depends on the API being up (docs/02-data.md).

Order of attempts for one string (or one part of a combination):

1. ``exact``   RxNorm normalised-string match (``rxcui.json?search=2``).
2. ``cleaned`` the same after removing strengths, dosage forms and packaging.
3. ``retired`` the exact or cleaned name searched across all sources
               (``allsrc=1``), which reaches withdrawn brands such as Avandia
               and Incivek; an obsolete concept's ingredients come from its
               RxNav history record.
4. ``approx``  RxNav ``approximateTerm``, accepted only when it passes
               ``approx_accepts``: the top-ranked candidates agree on one
               concept and one of their names resembles the input. A
               hand-checked sample showed the score alone does not separate
               right from wrong (docs/09-source-schema.md).

The concept found is then resolved to base ingredients (term type IN): a
precise ingredient such as metformin hydrochloride collapses to metformin, a
brand such as Humira to adalimumab, a multi-ingredient concept to its parts.
Combination strings are split on the FDA's backslash, and for drug names also
on ``/``, ``+`` and `` AND ``, but only after the whole string failed: a
product named with a slash is tried as written first.
"""

import json
import re
import sqlite3
import threading
import time
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any, cast

import httpx

RXNAV = "https://rxnav.nlm.nih.gov/REST"
APPROX_MIN_SCORE = 8.0  # RxNav's own floor for a usable candidate
APPROX_MIN_SIMILARITY = 0.85
MAPPER_VERSION = "3"

Getter = Callable[[str, dict[str, str]], dict[str, Any]]

_WS = re.compile(r"\s+")
# Strengths like "40 MG", "0.8 ML", "5MG/ML", "100 MCG/ACTUATION", "2.5%", "1:1000".
_STRENGTH = re.compile(
    r"\b\d+(?:[.,]\d+)?\s*(?:MG|MCG|UG|µG|G|GM|KG|ML|L|IU|UNITS?|U|MEQ|MMOL|%|MOL|"
    r"MIU|MU|DOSES?|PUFFS?|ACTUATIONS?)\b(?:\s*/\s*\d*(?:[.,]\d+)?\s*"
    r"(?:MG|MCG|ML|L|G|H|HR|HOURS?|DAY|DOSE|ACTUATION|SPRAY|PUFF)\b)?"
    r"|\b\d+(?:[.,]\d+)?\s*%|\b1:\d+\b"
)
_FORMS = re.compile(
    r"\b(?:TABLETS?|TABS?|CAPSULES?|CAPS?|INJECTIONS?|INJECTABLE|INJ|SOLUTION|SOLN|SUSPENSION|"
    r"SUSP|SYRUP|ELIXIR|CREAM|OINTMENT|GEL|LOTION|PATCH|PATCHES|TRANSDERMAL|SPRAY|NASAL|"
    r"INHALER|INHALATION|AEROSOL|POWDER|DROPS?|OPHTHALMIC|ORAL|TOPICAL|VAGINAL|RECTAL|"
    r"SUPPOSITORY|PEN|PENS|SYRINGE|PREFILLED|PRE-FILLED|AUTOINJECTOR|AUTO-INJECTOR|VIAL|"
    r"KIT|EXTENDED|DELAYED|RELEASE|ER|XR|XL|SR|CR|DR|ODT|FILM|COATED|CHEWABLE|"
    r"INTRAVENOUS|IV|SUBCUTANEOUS|SC|SQ|INTRAMUSCULAR|IM|FOR|USP|NOS|GENERIC|"
    r"UNKNOWN|UNK)\b"
)
_BARE_NUMBER = re.compile(r"(?<![\w.])\d+(?:[.,]\d+)?(?:\s*/\s*\d+(?:[.,]\d+)?)*(?![\w.])")
_COMBO_SPLIT = re.compile(r"\s*(?:\\|/|\+|\bAND\b|&)\s*")


def name_similarity(text: str, name: str) -> float:
    """Best character similarity between ``name`` and any run of as many words in ``text``.

    "LISINOPRIL ACTAVIS" vs "lisinopril" -> 1.0; "QUITIAPINE" vs "quetiapine" -> 0.9.
    """
    words, target = normalise(text).split(), normalise(name)
    n = max(1, len(target.split()))
    windows = {" ".join(words[i : i + n]) for i in range(max(1, len(words) - n + 1))}
    windows.add(" ".join(words))
    return max(SequenceMatcher(None, w, target).ratio() for w in windows)


def approx_accepts(text: str, candidates: list[dict[str, Any]]) -> str | None:
    """The rxcui of an acceptable approximate match, or None.

    Only rank-1 candidates count. They must all name one concept (a tie between
    "Caviar, unspecified" and "Snail, unspecified" is no answer), score at least
    APPROX_MIN_SCORE, and at least one must carry a name resembling the input.
    """
    top = [c for c in candidates if str(c.get("rank", "1")) == "1"]
    if not top or len({str(c.get("rxcui")) for c in top}) != 1:
        return None
    if float(top[0].get("score", 0)) < APPROX_MIN_SCORE:
        return None
    names = [str(c["name"]) for c in top if c.get("name")]
    if not any(name_similarity(text, n) >= APPROX_MIN_SIMILARITY for n in names):
        return None
    return str(top[0]["rxcui"])


def normalise(text: str) -> str:
    return _WS.sub(" ", text.strip().upper())


def clean_name(text: str) -> str:
    """Strip strengths, dosage forms and packaging words: "HUMIRA 40 MG/0.8 ML PEN" -> "HUMIRA"."""
    s = re.sub(r"\(.*?\)", " ", normalise(text))
    s = _STRENGTH.sub(" ", s)
    s = _FORMS.sub(" ", s)
    # Bare strengths with no unit, alone or as ratios: "5/325", "10".
    s = _BARE_NUMBER.sub(" ", s)
    s = re.sub(r"[^\w\s\-/\\+&']", " ", s)
    return _WS.sub(" ", s).strip(" -/.,")


@dataclass(frozen=True)
class Ingredient:
    rxcui: str
    name: str


@dataclass
class Resolution:
    method: str  # exact | cleaned | retired | approx | combo | override | unmapped
    ingredients: list[Ingredient] = field(default_factory=list[Ingredient])
    score: float | None = None
    matched: str | None = None  # the string or part list that matched


class Cache:
    """A thread-safe SQLite store of RxNav responses, keyed by URL and parameters."""

    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(path, check_same_thread=False)
        self._db.execute("CREATE TABLE IF NOT EXISTS r (k TEXT PRIMARY KEY, v TEXT NOT NULL)")
        self._lock = threading.Lock()

    def get(self, key: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._db.execute("SELECT v FROM r WHERE k = ?", (key,)).fetchone()
        return json.loads(row[0]) if row else None

    def put(self, key: str, value: dict[str, Any]) -> None:
        with self._lock:
            self._db.execute("INSERT OR REPLACE INTO r VALUES (?, ?)", (key, json.dumps(value)))
            self._db.commit()


class RateLimiter:
    def __init__(self, per_second: float):
        self._gap = 1.0 / per_second
        self._next = 0.0
        self._lock = threading.Lock()

    def wait(self) -> None:
        with self._lock:
            now = time.monotonic()
            delay = self._next - now
            self._next = max(now, self._next) + self._gap
        if delay > 0:
            time.sleep(delay)


def rxnav_getter(cache: Cache, client: httpx.Client, per_second: float = 15.0) -> Getter:
    """A cached RxNav GET. NLM asks for at most 20 requests per second per address."""
    limiter = RateLimiter(per_second)

    def get(path: str, params: dict[str, str]) -> dict[str, Any]:
        key = path + "?" + "&".join(f"{k}={v}" for k, v in sorted(params.items()))
        hit = cache.get(key)
        if hit is not None:
            return hit
        last: Exception | None = None
        for attempt in range(6):
            limiter.wait()
            try:
                r = client.get(f"{RXNAV}/{path}", params=params)
                if r.status_code == 200:
                    data: dict[str, Any] = r.json()
                    cache.put(key, data)
                    return data
                last = RuntimeError(f"HTTP {r.status_code}")
            except httpx.HTTPError as e:
                last = e
            time.sleep(min(30, 2**attempt))
        raise RuntimeError(f"RxNav failed for {key}") from last

    return get


def _dicts(value: Any) -> list[dict[str, Any]]:
    """The list at a JSON path, keeping only objects: RxNav omits empty lists entirely."""
    if not isinstance(value, list):
        return []
    return [cast(dict[str, Any], v) for v in cast(list[object], value) if isinstance(v, dict)]


def _obj(value: Any) -> dict[str, Any]:
    return cast(dict[str, Any], value) if isinstance(value, dict) else {}


class Resolver:
    def __init__(self, get: Getter):
        self.get = get

    def _rxcuis(self, name: str, allsrc: bool = False) -> list[str]:
        if not name:
            return []
        params = {"name": name, "search": "2"}
        if allsrc:
            params["allsrc"] = "1"
        d = self.get("rxcui.json", params)
        ids = _obj(d.get("idGroup")).get("rxnormId")
        if not isinstance(ids, list):
            return []
        return [str(i) for i in cast(list[object], ids)]

    def ingredients(self, rxcui: str) -> list[Ingredient]:
        d = self.get(f"rxcui/{rxcui}/related.json", {"tty": "IN"})
        found: list[Ingredient] = []
        for group in _dicts(_obj(d.get("relatedGroup")).get("conceptGroup")):
            for c in _dicts(group.get("conceptProperties")):
                found.append(Ingredient(str(c["rxcui"]), str(c["name"]).lower()))
        if not found:  # the concept may itself be a base ingredient
            p = _obj(self.get(f"rxcui/{rxcui}/properties.json", {}).get("properties"))
            if p.get("tty") == "IN":
                found.append(Ingredient(str(p["rxcui"]), str(p["name"]).lower()))
        return sorted(set(found), key=lambda i: i.name)

    def historical_ingredients(self, rxcui: str) -> list[Ingredient]:
        """Ingredients of a retired concept, from its history record."""
        h = _obj(self.get(f"rxcui/{rxcui}/historystatus.json", {}).get("rxcuiStatusHistory"))
        derived = _obj(h.get("derivedConcepts"))
        found = [
            Ingredient(str(c["ingredientRxcui"]), str(c["ingredientName"]).lower())
            for c in _dicts(derived.get("ingredientConcept"))
            if c.get("ingredientRxcui") and c.get("ingredientName")
        ]
        if not found:
            for c in _dicts(derived.get("remappedConcept")):
                if c.get("remappedRxCui"):
                    found.extend(self.ingredients(str(c["remappedRxCui"])))
        return sorted(set(found), key=lambda i: i.name)

    def _single(self, text: str) -> Resolution:
        name = normalise(text)
        candidates = [name] + ([clean_name(name)] if clean_name(name) not in ("", name) else [])
        for method, candidate in zip(("exact", "cleaned"), candidates, strict=False):
            for rxcui in self._rxcuis(candidate):
                ing = self.ingredients(rxcui)
                if ing:
                    return Resolution(method, ing, matched=candidate)
        for candidate in candidates:
            for rxcui in self._rxcuis(candidate, allsrc=True):
                ing = self.ingredients(rxcui) or self.historical_ingredients(rxcui)
                if ing:
                    return Resolution("retired", ing, matched=candidate)
        term = clean_name(name) or name
        d = self.get("approximateTerm.json", {"term": term, "maxEntries": "1"})
        cands = _dicts(_obj(d.get("approximateGroup")).get("candidate"))
        top = approx_accepts(term, cands)
        if top is not None:
            ing = self.ingredients(top)
            if ing:
                return Resolution("approx", ing, score=float(cands[0]["score"]), matched=top)
        return Resolution("unmapped")

    def resolve(self, text: str, field_name: str) -> Resolution:
        whole = normalise(text)
        if field_name == "prod_ai" and "\\" in whole:
            parts = [p for p in whole.split("\\") if p.strip()]
        else:
            first = self._single(whole)
            if first.method != "unmapped" or field_name == "prod_ai":
                return first
            parts = [p for p in _COMBO_SPLIT.split(clean_name(whole)) if p.strip()]
            if len(parts) < 2:
                return first
        resolved = [self._single(p) for p in parts]
        if any(r.method == "unmapped" for r in resolved):
            return Resolution("unmapped", matched=" | ".join(parts))
        ing = sorted({i for r in resolved for i in r.ingredients}, key=lambda i: i.name)
        return Resolution("combo", ing, matched=" | ".join(parts))


def resolve_all(
    resolver: Resolver,
    items: Iterable[tuple[str, str]],
    workers: int = 8,
    progress: Callable[[int], None] | None = None,
) -> dict[tuple[str, str], Resolution]:
    """Resolve (field, string) pairs in parallel. Results are keyed by the same pairs."""
    todo = list(items)
    out: dict[tuple[str, str], Resolution] = {}
    lock = threading.Lock()

    def one(item: tuple[str, str]) -> None:
        res = resolver.resolve(item[1], item[0])
        with lock:
            out[item] = res
            if progress and len(out) % 500 == 0:
                progress(len(out))

    with ThreadPoolExecutor(workers) as pool:
        list(pool.map(one, todo))
    return out
