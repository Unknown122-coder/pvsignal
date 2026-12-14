"""Reaction terms that describe a product, a process or a status rather than a reaction.

Pharmacovigilance separates these (product quality, medication errors, lack of
efficacy, off-label use, exposure status, administrative terms) from adverse
reactions. The usual tool is the MedDRA hierarchy, which this project does not
license, so the split is a documented pattern list over Preferred Terms,
written from the 400 most frequent terms and tested on them. A matched pair is
flagged "non-clinical" and hidden by default on the feed, never deleted.

Kept as clinical on purpose: injection-site reactions, overdose, and terms
that merely contain a pattern word ("productive cough").
"""

import re

NON_CLINICAL = re.compile(
    r"\bproduct\b|\bdevice\b|medication error|dispensing error|off label|unapproved indication"
    r"|\bineffective\b|lack of efficacy|treatment failure|therapy non-responder"
    r"|therapeutic response (?:decreased|shortened|unexpected|changed|delayed|increased)"
    r"|therapeutic product effect|drug effect (?:decreased|incomplete|increased|delayed|prolonged"
    r"|less than expected|faster than expected|variable)"
    r"|dose omission|incorrect dose|extra dose|\bunderdose\b|wrong (?:technique|drug|patient"
    r"|dose|route|schedule|product)|inappropriate schedule|contraindicated product"
    r"|\bexpired\b|storage error|substitution|no adverse event|unevaluable event"
    r"|exposure during|exposure via|exposure to|exposure in utero|maternal exposure|foetal exposure"
    r"|paternal exposure|therapy interrupted|therapy cessation|treatment noncompliance"
    r"|intentional product|needle issue|syringe issue|drug administered|drug prescribing error"
    r"|drug dispensed|recalled product|counterfeit"
)


def is_non_clinical(term: str) -> bool:
    return bool(NON_CLINICAL.search(term.lower()))
