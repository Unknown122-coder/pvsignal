from pvsignal import publish


def test_fnv1a_matches_the_reference_vectors() -> None:
    # Published FNV-1a 32-bit test vectors; web/src/lib/data.ts must agree.
    assert publish.fnv1a("") == 0x811C9DC5
    assert publish.fnv1a("a") == 0xE40C292C
    assert publish.fnv1a("foobar") == 0xBF9CF968
    assert publish.event_bucket("nausea") == f"{publish.fnv1a('nausea') % 512:03d}"


def test_slugify() -> None:
    assert publish.slugify("adalimumab") == "adalimumab"
    assert publish.slugify("Insulin, Human (rDNA)") == "insulin-human-rdna"
    assert publish.slugify("***") == "drug"


def test_series_helpers() -> None:
    assert publish.per_quarter([0, 2, 2, 5]) == [0, 2, 0, 3]
    assert publish.change_points([0, 2, 2, 5]) == [[1, 2], [3, 5]]
    assert publish.r(float("nan"), 2) is None and publish.r(1.23456, 2) == 1.23
