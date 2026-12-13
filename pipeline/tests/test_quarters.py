import pytest

from pvsignal.quarters import Quarter


@pytest.mark.parametrize("text", ["2026q3", "2026Q3", " 2026 q 3 "])
def test_parse(text: str) -> None:
    assert Quarter.parse(text) == Quarter(2026, 3)


@pytest.mark.parametrize("text", ["2026q5", "26q3", "2026-3", ""])
def test_parse_rejects(text: str) -> None:
    with pytest.raises(ValueError):
        Quarter.parse(text)


def test_order_str_and_era() -> None:
    assert Quarter(2012, 3) < Quarter(2012, 4) < Quarter(2013, 1)
    assert str(Quarter(2012, 4)) == "2012q4"
    assert Quarter(2012, 3).era == "aers"
    assert Quarter(2012, 4).era == "faers"
