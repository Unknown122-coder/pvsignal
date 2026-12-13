"""Calendar quarters, the unit the FDA publishes in."""

import re
from dataclasses import dataclass
from typing import Literal

_PATTERN = re.compile(r"^\s*(\d{4})\s*[qQ]\s*([1-4])\s*$")

# The FAERS schema replaced legacy AERS starting with 2012 Q4.
FAERS_START = (2012, 4)


@dataclass(frozen=True, order=True)
class Quarter:
    year: int
    q: int

    def __post_init__(self) -> None:
        if not 1 <= self.q <= 4:
            raise ValueError(f"quarter must be 1-4, got {self.q}")

    @classmethod
    def parse(cls, text: str) -> "Quarter":
        m = _PATTERN.match(text)
        if not m:
            raise ValueError(f"not a quarter: {text!r} (expected like 2026q3)")
        return cls(int(m.group(1)), int(m.group(2)))

    @property
    def era(self) -> Literal["faers", "aers"]:
        return "faers" if (self.year, self.q) >= FAERS_START else "aers"

    def __str__(self) -> str:
        return f"{self.year}q{self.q}"
