from pathlib import Path

import duckdb
import pytest

from pvsignal import fdalist

Q = ["2025q1", "2025q2", "2025q3", "2025q4"]
REPO = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize(
    ("histories", "fda_q", "reports", "expected"),
    [
        (["0110"], "2025q4", 5, ("before", 2)),  # on the list in the two quarters before
        (["0100", "0011"], "2025q4", 5, ("before", 1)),  # the longest run ending there wins
        (["1000"], "2025q4", 5, ("not_flagged", None)),  # met the rule once, then dropped off
        (["0001"], "2025q4", 5, ("same", 0)),
        (["0001"], "2025q3", 5, ("after", None)),
        (["0000"], "2025q4", 5, ("not_flagged", None)),
        ([], "2025q4", 0, ("no_reports", None)),
    ],
)
def test_classify(
    histories: list[str], fda_q: str, reports: int, expected: tuple[str, int | None]
) -> None:
    assert fdalist.classify(histories, Q, fda_q, reports) == expected


def test_reference_file_loads() -> None:
    items = fdalist.load(REPO / "reference" / "fda_potential_signals.csv")
    assert items, "the curated list is empty"
    for it in items:
        assert it.scope == fdalist.CLINICAL or it.scope.startswith("excluded: ")
        assert it.source_url.startswith("https://www.fda.gov/")
        assert all(k == k.lower() for k in it.event_keys)


def test_clinical_row_needs_terms(tmp_path: Path) -> None:
    f = tmp_path / "l.csv"
    f.write_text(
        "fda_quarter,products,ingredients,fda_term,event_keys,scope,source_url\n"
        "2025q4,X,xdrug,Rash,,clinical,https://www.fda.gov/x\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="without ingredients"):
        fdalist.load(f)


def test_track(tmp_path: Path) -> None:
    con = duckdb.connect()
    con.execute(f"""
        COPY (SELECT * FROM (VALUES
            ('1', 'Xdrug', 'rash', 'Rash', 12, true, 0.8),
            ('1', 'Xdrug', 'itch', 'Itch', 3, false, -1.0)
        ) t(drug_rxcui, drug, event_key, event, a, signal, ic025))
        TO '{(tmp_path / "signals.parquet").as_posix()}'
    """)
    con.execute(f"""
        COPY (SELECT * FROM (VALUES
            ('1', 'rash', '2025q2', '0111'),
            ('1', 'itch', NULL, '0000')
        ) t(drug_rxcui, event_key, first_signal_quarter, signal_history))
        TO '{(tmp_path / "history.parquet").as_posix()}'
    """)
    items = [
        fdalist.Item("2025q4", "X", ("xdrug",), "Skin", ("rash", "itch"), "clinical", "u"),
        fdalist.Item("2025q4", "Y", ("ydrug",), "Rash", ("rash",), "clinical", "u"),
        fdalist.Item("2025q4", "Z", (), "Mix-up", (), "excluded: medication error", "u"),
    ]
    out = fdalist.track(con, tmp_path, items, Q, {"1": "xdrug"})
    x, y, z = out["items"]
    assert (x["status"], x["lead_quarters"], x["reports"]) == ("before", 2, 15)
    assert x["best"] == {"drug": "Xdrug", "event": "Rash", "a": 12, "ic025": 0.8, "slug": "xdrug"}
    assert (y["status"], y["ingredients_missing"]) == ("no_reports", ["ydrug"])
    assert "status" not in z
    assert out["summary"]["counts"]["before"] == 1
    assert out["summary"]["clinical"] == 2


def test_median_lead_averages_the_middle_two() -> None:
    rows = [{"scope": fdalist.CLINICAL, "fda_quarter": "2025q4", "status": "before",
             "lead_quarters": n} for n in (17, 1, 14, 57)]  # fmt: skip
    assert fdalist.summarise(rows)["median_lead_quarters"] == 15.5
    assert fdalist.summarise(rows[:3])["median_lead_quarters"] == 14
    assert fdalist.summarise([])["median_lead_quarters"] is None
