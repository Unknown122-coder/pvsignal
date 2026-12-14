import pytest

from pvsignal.terms import is_non_clinical


@pytest.mark.parametrize(
    "term",
    [
        "Drug ineffective", "Off label use", "Product dose omission issue",
        "Wrong technique in product usage process", "Device malfunction", "No adverse event",
        "Exposure during pregnancy", "Foetal exposure during pregnancy", "Unevaluable event",
        "Therapeutic response decreased", "Medication error", "Expired product administered",
        "Inappropriate schedule of product administration", "Treatment noncompliance",
        "Circumstance or information capable of leading to medication error",
        "Drug effect incomplete", "Recalled product administered", "Exposure via skin contact",
        "Drug effect less than expected",
    ],
)  # fmt: skip
def test_non_clinical(term: str) -> None:
    assert is_non_clinical(term)


@pytest.mark.parametrize(
    "term",
    [
        "Productive cough", "Injection site pain", "Overdose", "Intentional overdose",
        "Pancreatitis", "Optic ischaemic neuropathy", "Suicidal ideation", "Drug interaction",
        "Drug hypersensitivity", "Drug withdrawal syndrome", "Hepatic cancer",
    ],
)  # fmt: skip
def test_clinical(term: str) -> None:
    assert not is_non_clinical(term)
