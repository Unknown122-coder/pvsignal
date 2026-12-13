from pathlib import Path
from typing import Any

import httpx
import pytest

from pvsignal.drugs import (
    Cache,
    Ingredient,
    Resolver,
    approx_accepts,
    clean_name,
    name_similarity,
    resolve_all,
    rxnav_getter,
)

# A miniature RxNav. Names map to concepts; concepts map to base ingredients.
NAMES = {
    "METFORMIN": "6809",
    "METFORMIN HYDROCHLORIDE": "235743",  # precise ingredient (PIN)
    "HUMIRA": "352056",  # brand
    "HYDROCODONE": "5489",
    "ACETAMINOPHEN": "161",
    "ESTROGENS, CONJUGATED": "4099",
}
INGREDIENTS = {
    "235743": [("6809", "metformin")],
    "352056": [("327361", "adalimumab")],
    "4099": [("4099", "estrogens, conjugated (usp)")],
}
BASE = {"6809": "metformin", "5489": "hydrocodone", "161": "acetaminophen", "327361": "adalimumab"}
# Withdrawn products, found only with allsrc=1: one obsolete brand with a
# history record, one non-RxNorm concept with none.
ALLSRC = {"AVANDIA": "261455", "GLIVEC": "999"}
HISTORY = {"261455": [("84108", "rosiglitazone")]}
APPROX = {"METFORMN": ("6809", "9.5"), "ZZTOP": ("6809", "3.0")}


class FakeRxNav:
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, str]]] = []

    def __call__(self, path: str, params: dict[str, str]) -> dict[str, Any]:
        self.calls.append((path, params))
        if path == "rxcui.json":
            rx = NAMES.get(params["name"])
            if rx is None and params.get("allsrc") == "1":
                rx = ALLSRC.get(params["name"])
            return {"idGroup": {"rxnormId": [rx]} if rx else {}}
        if path.endswith("/related.json"):
            rxcui = path.split("/")[1]
            props = [{"rxcui": r, "name": n} for r, n in INGREDIENTS.get(rxcui, [])]
            return {"relatedGroup": {"conceptGroup": [{"tty": "IN", "conceptProperties": props}]}}
        if path.endswith("/properties.json"):
            rxcui = path.split("/")[1]
            if rxcui in BASE:
                return {"properties": {"rxcui": rxcui, "name": BASE[rxcui], "tty": "IN"}}
            return {"properties": {"rxcui": rxcui, "name": "x", "tty": "BN"}}
        if path.endswith("/historystatus.json"):
            rxcui = path.split("/")[1]
            ing = [{"ingredientRxcui": r, "ingredientName": n} for r, n in HISTORY.get(rxcui, [])]
            return {"rxcuiStatusHistory": {"derivedConcepts": {"ingredientConcept": ing}}}
        if path == "approximateTerm.json":
            hit = APPROX.get(params["term"])
            cand = (
                [{"rxcui": hit[0], "score": hit[1], "rank": "1", "name": "metformin"}]
                if hit
                else []
            )
            return {"approximateGroup": {"candidate": cand}}
        raise AssertionError(path)


@pytest.fixture
def resolver() -> Resolver:
    return Resolver(FakeRxNav())


def names(ings: list[Ingredient]) -> list[str]:
    return [i.name for i in ings]


@pytest.mark.parametrize(
    ("raw", "cleaned"),
    [
        ("HUMIRA 40 MG/0.8 ML PEN", "HUMIRA"),
        ("Lyrica 75mg capsules", "LYRICA"),
        ("XARELTO (RIVAROXABAN) 20 MG TABLET", "XARELTO"),
        ("INSULIN GLARGINE 100 UNITS/ML SOLUTION", "INSULIN GLARGINE"),
        ("EPINEPHRINE 1:1000 INJECTION", "EPINEPHRINE"),
        ("ESTROGENS, CONJUGATED", "ESTROGENS, CONJUGATED".replace(",", "")),
    ],
)
def test_clean_name(raw: str, cleaned: str) -> None:
    assert clean_name(raw) == cleaned


def test_base_ingredient_exact(resolver: Resolver) -> None:
    r = resolver.resolve("metformin", "prod_ai")
    assert (r.method, names(r.ingredients)) == ("exact", ["metformin"])


def test_salt_collapses_to_base(resolver: Resolver) -> None:
    r = resolver.resolve("METFORMIN HYDROCHLORIDE", "prod_ai")
    assert names(r.ingredients) == ["metformin"]


def test_brand_after_cleaning(resolver: Resolver) -> None:
    r = resolver.resolve("HUMIRA 40 MG/0.8 ML PEN", "drugname")
    assert (r.method, names(r.ingredients)) == ("cleaned", ["adalimumab"])


def test_comma_is_part_of_a_name(resolver: Resolver) -> None:
    r = resolver.resolve("ESTROGENS, CONJUGATED", "prod_ai")
    assert r.method == "exact" and len(r.ingredients) == 1


def test_prod_ai_combination_splits_on_backslash(resolver: Resolver) -> None:
    r = resolver.resolve("HYDROCODONE\\ACETAMINOPHEN", "prod_ai")
    assert (r.method, names(r.ingredients)) == ("combo", ["acetaminophen", "hydrocodone"])


def test_drugname_combination_splits_only_after_whole_fails(resolver: Resolver) -> None:
    r = resolver.resolve("HYDROCODONE/ACETAMINOPHEN 5/325 TAB", "drugname")
    assert (r.method, names(r.ingredients)) == ("combo", ["acetaminophen", "hydrocodone"])


def test_prod_ai_never_splits_on_slash(resolver: Resolver) -> None:
    assert resolver.resolve("HYDROCODONE/ACETAMINOPHEN", "prod_ai").method == "unmapped"


def test_partial_combination_is_unmapped(resolver: Resolver) -> None:
    r = resolver.resolve("METFORMIN\\UNOBTANIUM", "prod_ai")
    assert r.method == "unmapped" and r.ingredients == []


def test_approximate_match_respects_threshold(resolver: Resolver) -> None:
    good = resolver.resolve("METFORMN", "drugname")
    assert (good.method, good.score, names(good.ingredients)) == ("approx", 9.5, ["metformin"])
    assert resolver.resolve("ZZTOP", "drugname").method == "unmapped"


def test_non_drug_is_unmapped(resolver: Resolver) -> None:
    assert resolver.resolve("DEVICE", "prod_ai").method == "unmapped"


def test_resolve_all_keys_by_field_and_string(resolver: Resolver) -> None:
    items = [("prod_ai", "METFORMIN"), ("drugname", "HUMIRA"), ("prod_ai", "DEVICE")]
    out = resolve_all(resolver, items, workers=3)
    assert set(out) == set(items)
    assert out[("drugname", "HUMIRA")].method == "exact"


def test_getter_caches_and_retries(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def instant(_seconds: float) -> None:
        return None

    monkeypatch.setattr("pvsignal.drugs.time.sleep", instant)
    hits: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        hits.append(str(request.url))
        if len(hits) == 1:
            return httpx.Response(503)
        return httpx.Response(200, json={"idGroup": {"rxnormId": ["6809"]}})

    cache = Cache(tmp_path / "rx.sqlite")
    get = rxnav_getter(cache, httpx.Client(transport=httpx.MockTransport(handler)), 1000)
    params = {"name": "METFORMIN", "search": "2"}
    assert get("rxcui.json", params)["idGroup"]["rxnormId"] == ["6809"]
    assert len(hits) == 2  # one 503, one success
    assert get("rxcui.json", params)["idGroup"]["rxnormId"] == ["6809"]
    assert len(hits) == 2  # served from the cache
    # A fresh getter over the same file still hits the cache.
    again = rxnav_getter(Cache(tmp_path / "rx.sqlite"), httpx.Client(), 1000)
    assert again("rxcui.json", params)["idGroup"]["rxnormId"] == ["6809"]


def test_retired_brand_resolves_through_history(resolver: Resolver) -> None:
    r = resolver.resolve("AVANDIA 4 MG TABLET", "drugname")
    assert r.method == "retired" and names(r.ingredients) == ["rosiglitazone"]


def test_non_rxnorm_concept_without_history_stays_unmapped(resolver: Resolver) -> None:
    assert resolver.resolve("GLIVEC", "drugname").method == "unmapped"


def cand(rxcui: str, name: str | None, score: str = "10.0", rank: str = "1") -> dict[str, Any]:
    c = {"rxcui": rxcui, "score": score, "rank": rank}
    return c | ({"name": name} if name else {})


@pytest.mark.parametrize(
    ("text", "candidates", "accepted"),
    [
        # Real cases from the M2 hand check.
        ("QUITIAPINE", [cand("51272", None), cand("51272", "quetiapine")], "51272"),
        ("TUJEO", [cand("1604540", "Toujeo")], "1604540"),
        ("LISINOPRIL ACTAVIS", [cand("29046", "lisinopril")], "29046"),
        ("UNSPECIFIED OTC SUPPLEMENTS",
         [cand("1425214", "Caviar, unspecified"), cand("1368534", "Snail, unspecified")], None),
        ("HEXIN", [cand("5191", "hemin")], None),
        ("CLONOPINE", [cand("2599", "clonidine")], None),
        ("SODIUM CHLORIDE INFUSION BP W/V", [cand("2171122", None)], None),  # unnamed
        ("METFORMN", [cand("6809", "metformin", score="3.0")], None),  # below RxNav floor
    ],
)  # fmt: skip
def test_approx_accepts(text: str, candidates: list[dict[str, Any]], accepted: str | None) -> None:
    assert approx_accepts(text, candidates) == accepted


def test_name_similarity_uses_best_word_window() -> None:
    assert name_similarity("BLINDED ALLOPURINOL", "allopurinol") == 1.0
    assert name_similarity("HUMIRA PEN", "insulin glargine") < 0.5
