"""Which ingredient-reaction pairs are already on a US label, from OnSIDES.

OnSIDES (Tatonetti lab; data CC BY 4.0, cite doi:10.1016/j.medj.2025.100642)
extracts adverse reactions from drug labels with a fine-tuned PubMedBERT
model. Release v3.1.1 is the latest data release (v3.2.x is code only).

The lookup keeps US labels only and lowercases MedDRA names so they match our
event keys. A product's reactions are credited to each of its ingredients, so
a combination label marks every ingredient labelled: a pair can be called
labelled when only the combination is, never the other way round. MedDRA's
hierarchy is not available here, so a reaction labelled under a different
term (an LLT, or a sibling PT) is missed and the pair shows as unlabelled;
the flag says "not found on the label", not "absent from it".
"""

from pathlib import Path

import duckdb

RELEASE = "v3.1.1"
URL = f"https://github.com/tatonetti-lab/onsides/releases/download/{RELEASE}/onsides-{RELEASE}.zip"
SECTIONS = {"BW": "boxed warning", "WP": "warnings and precautions", "AR": "adverse reactions"}


def build(csv_dir: Path, out: Path) -> dict[str, int]:
    """Write (drug_rxcui, event_key, sections) for US labels from the release CSVs."""
    con = duckdb.connect()
    for name in ("product_label", "product_adverse_effect", "product_to_rxnorm",
                 "vocab_rxnorm_ingredient_to_product", "vocab_meddra_adverse_effect"):  # fmt: skip
        path = (csv_dir / f"{name}.csv").as_posix()
        con.execute(f"CREATE VIEW {name} AS SELECT * FROM read_csv('{path}', all_varchar=true)")
    con.execute("""
        CREATE TABLE lab AS
        SELECT ip.ingredient_id AS drug_rxcui, lower(m.meddra_name) AS event_key,
               list(DISTINCT a.label_section ORDER BY a.label_section) AS sections
        FROM product_adverse_effect a
        JOIN product_label l ON l.label_id = a.product_label_id AND l.source = 'US'
        JOIN product_to_rxnorm p ON p.label_id = l.label_id
        JOIN vocab_rxnorm_ingredient_to_product ip ON ip.product_id = p.rxnorm_product_id
        JOIN vocab_meddra_adverse_effect m ON m.meddra_id = a.effect_meddra_id
        WHERE ip.ingredient_id NOT LIKE 'OMOP%'
        GROUP BY ALL ORDER BY ALL
    """)
    out.parent.mkdir(parents=True, exist_ok=True)
    con.execute(f"COPY lab TO '{out.as_posix()}' (FORMAT parquet, COMPRESSION zstd)")
    row = con.execute("SELECT count(*), count(DISTINCT drug_rxcui) FROM lab").fetchone()
    pairs, drugs = row if row else (0, 0)
    return {"pairs": int(pairs), "drugs": int(drugs)}
