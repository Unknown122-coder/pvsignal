"""One command from a new FDA quarter to the live site (docs/07-roadmap.md, M7).

    pvsignal release              build, check, upload, deploy and commit, if a new quarter is out
    pvsignal release --dry-run    print the plan only
    pvsignal release --from flags resume at a stage after fixing a failure

Every stage runs in its own process, as the stages are run by hand: DuckDB's memory
is returned to the system between them. Output goes to the terminal and to
data/releases/<started>.log. Before anything leaves the machine, the gates compare
the new build with the one that is live; a failed gate stops the release with the
reason, and `--from upload` carries on once a person has looked.
"""

import io
import json
import shutil
import subprocess
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, TextIO

from pvsignal.aggregate import VARIANTS
from pvsignal.jsonio import read_json

# Tolerances for the gates: wide enough for one more quarter, narrow enough to catch a
# broken stage (a lost join, a parser change, an empty mapping).
MAX_PAIRS_DROP = 0.02
MAX_SIGNALS_CHANGE = 0.10
MAX_AUC_DROP = 0.03
MIN_RECONCILED = 0.95


@dataclass(frozen=True)
class Stage:
    name: str
    argv: tuple[str, ...]
    cwd: str = "pipeline"
    leaves_machine: bool = False
    env: dict[str, str] = field(default_factory=dict[str, str])


def stages(python: str = sys.executable) -> list[Stage]:
    cli = (python, "-m", "pvsignal.cli")
    npm = "npm.cmd" if sys.platform == "win32" else "npm"
    return [
        Stage("fetch", (*cli, "fetch")),
        Stage("parse", (*cli, "parse")),
        Stage("clean", (*cli, "clean")),
        Stage("map-drugs", (*cli, "map-drugs")),
        Stage("link", (*cli, "link")),
        Stage("reconcile", (*cli, "reconcile")),
        *(Stage(f"signals:{v}", (*cli, "signals", "--variant", v)) for v in VARIANTS),
        Stage("history", (*cli, "history")),
        Stage("flags", (*cli, "flags")),
        Stage("classes", (*cli, "classes")),
        Stage("unmask", (*cli, "unmask")),
        Stage("ddi", (*cli, "ddi")),
        Stage("canada", (*cli, "canada")),
        Stage("cube", (*cli, "cube")),
        Stage("benchmark", (*cli, "benchmark", "--variant", "all")),
        Stage("publish", (*cli, "publish")),
        Stage("web-test", (npm, "test"), cwd="web"),
        Stage("web-build", (npm, "run", "build"), cwd="web"),
        Stage("gates", ()),
        Stage("upload", (python, "scripts/hf_upload.py"), leaves_machine=True),
        Stage("deploy", (npm, "run", "deploy"), cwd="web", leaves_machine=True),
        Stage("commit", ()),
    ]


def plan(all_stages: list[Stage], start: str | None, local_only: bool) -> list[Stage]:
    names = [s.name for s in all_stages]
    if start is not None and start not in names:
        raise ValueError(f"unknown stage {start!r}; stages are: {', '.join(names)}")
    picked = all_stages[names.index(start) :] if start else all_stages
    if local_only:
        picked = [s for s in picked if not s.leaves_machine and s.name != "commit"]
    return picked


def newer_quarter(remote: Sequence[str], live_through: str | None) -> str | None:
    """The latest quarter the FDA has posted, if it is newer than what the site shows."""
    from pvsignal.quarters import Quarter

    if not remote:
        return None
    latest = max(remote, key=Quarter.parse)
    if live_through is None or Quarter.parse(latest) > Quarter.parse(live_through):
        return latest
    return None


def gates(old: dict[str, Any] | None, new: dict[str, Any],
          reconciliation: dict[str, Any] | None, force: bool) -> list[str]:  # fmt: skip
    """Reasons to stop before anything is uploaded; an empty list means go."""
    from pvsignal.quarters import Quarter

    problems: list[str] = []
    c_new = new["counts"]
    if reconciliation is not None and reconciliation.get("total"):
        share = reconciliation["in_band"] / reconciliation["total"]
        if share < MIN_RECONCILED:
            problems.append(f"only {reconciliation['in_band']} of {reconciliation['total']} "
                            f"openFDA comparisons in band (need {MIN_RECONCILED:.0%})")  # fmt: skip
    if old is None:
        return problems
    c_old = old["counts"]
    if not force:
        if Quarter.parse(new["data_through"]) <= Quarter.parse(old["data_through"]):
            problems.append(f"data still ends {new['data_through']} (live: {old['data_through']})")
        if c_new["cases"] <= c_old["cases"]:
            problems.append(f"cases did not grow: {c_old['cases']:,} -> {c_new['cases']:,}")
    if c_new["pairs"] < c_old["pairs"] * (1 - MAX_PAIRS_DROP):
        problems.append(f"pairs fell more than {MAX_PAIRS_DROP:.0%}: "
                        f"{c_old['pairs']:,} -> {c_new['pairs']:,}")  # fmt: skip
    if abs(c_new["signals"] - c_old["signals"]) > c_old["signals"] * MAX_SIGNALS_CHANGE:
        problems.append(f"signals moved more than {MAX_SIGNALS_CHANGE:.0%}: "
                        f"{c_old['signals']:,} -> {c_new['signals']:,}")  # fmt: skip
    for key in ("omop/narrow", "harpaz2014/narrow"):
        a, b = old.get("headline", {}).get(key), new.get("headline", {}).get(key)
        if a is not None and (b is None or b < a - MAX_AUC_DROP):
            problems.append(f"{key} IC025 AUC fell: {a} -> {b}")
    return problems


class Log:
    def __init__(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        self._f: TextIO = path.open("a", encoding="utf-8")
        # Child output may hold characters a Windows console code page cannot show.
        out: object = sys.stdout
        if isinstance(out, io.TextIOWrapper):
            out.reconfigure(errors="replace")  # pyright: ignore[reportUnknownMemberType]

    def __call__(self, line: str) -> None:
        print(line, flush=True)
        self._f.write(line + "\n")
        self._f.flush()

    def close(self) -> None:
        self._f.close()


def run_stage(stage: Stage, repo: Path, log: Log) -> int:
    proc = subprocess.Popen(
        stage.argv, cwd=repo / stage.cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        text=True, encoding="utf-8", errors="replace", bufsize=1,
    )  # fmt: skip
    assert proc.stdout is not None
    for line in proc.stdout:
        log("    " + line.rstrip("\n"))
    return proc.wait()


def commit(repo: Path, quarter: str, log: Log) -> None:
    paths = ["web/src/data", "reference/drug_map.parquet", "reference/drug_map_report.json",
             "reference/reconciliation_report.json"]  # fmt: skip
    subprocess.run(["git", "add", "--", *paths], cwd=repo, check=True)
    staged = subprocess.run(["git", "diff", "--cached", "--quiet"], cwd=repo, check=False)
    if staged.returncode == 0:
        log("    nothing to commit")
        return
    msg = f"Release data through {quarter}"
    subprocess.run(["git", "commit", "-m", msg, "--", *paths], cwd=repo, check=True)
    log(f"    committed: {msg} (not pushed)")


def release(repo: Path, data: Path, *, start: str | None = None, force: bool = False,
            dry_run: bool = False, local_only: bool = False,
            remote_quarters: Callable[[], list[str]] | None = None) -> int:  # fmt: skip
    """Run the release; returns a process exit code."""
    live_path = repo / "web" / "src" / "data" / "manifest.json"
    live: dict[str, Any] | None = read_json(live_path) if live_path.exists() else None
    live_through = live["data_through"] if live else None
    # The live manifest is overwritten by publish; keep the one the gates compare with.
    keep = data / "releases" / "live_manifest.json"
    if live is not None and start is None and not dry_run:
        keep.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(live_path, keep)
    baseline: dict[str, Any] | None = read_json(keep) if keep.exists() else live

    todo = plan(stages(), start, local_only)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    log = Log(data / "releases" / f"{stamp}.log")
    try:
        if start is None and remote_quarters is not None:
            latest = newer_quarter(remote_quarters(), live_through)
            if latest is None and not force:
                log(f"nothing new: the FDA's latest quarter is already live ({live_through})")
                return 0
            log(f"new quarter: {latest or '(forced)'}; live site ends {live_through}")
        log("plan: " + " -> ".join(s.name for s in todo))
        if dry_run:
            return 0
        for stage in todo:
            t0 = datetime.now(UTC)
            log(f"== {stage.name}  {t0:%H:%M:%S}")
            if stage.name == "gates":
                new = read_json(data / "publish" / "manifest.json")
                rec_path = repo / "reference" / "reconciliation_report.json"
                rec = read_json(rec_path) if rec_path.exists() else None
                problems = gates(baseline, new, rec, force)
                for p in problems:
                    log(f"    GATE: {p}")
                if problems:
                    log(
                        "stopped before upload. Look at the build, then `pvsignal release "
                        "--from upload` to go on, or fix and rerun from the failing stage."
                    )
                    return 2
                log(f"    ok: {new['counts']['cases']:,} cases through {new['data_through']}, "
                    f"{new['counts']['signals']:,} signals")  # fmt: skip
                continue
            if stage.name == "commit":
                commit(repo, read_json(data / "publish" / "manifest.json")["data_through"], log)
                continue
            code = run_stage(stage, repo, log)
            secs = (datetime.now(UTC) - t0).seconds
            if code != 0:
                log(f"FAILED {stage.name} (exit {code}, {secs}s). "
                    f"Fix it, then `pvsignal release --from {stage.name}`.")  # fmt: skip
                return 1
            log(f"   done in {secs}s")
        log("release complete" + ("" if local_only else ": data uploaded, site deployed"))
        summary = {"finished": datetime.now(UTC).isoformat(timespec="seconds"),
                   "stages": [s.name for s in todo]}  # fmt: skip
        log(json.dumps(summary))
        return 0
    finally:
        log.close()
