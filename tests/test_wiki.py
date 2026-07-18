from __future__ import annotations

import csv
import json
from pathlib import Path

from literature_knowledge_wiki import KnowledgeWiki, WikiBuilder


def write_manifest(root: Path) -> Path:
    manifest = root / "visible.csv"
    rows = [
        {
            "paper_id": "Example-SC-2025",
            "case": "case1",
            "domain": "superconductivity",
            "year": "2025",
            "title": "Example superconductor",
            "doi": "10.1000/sc",
            "source_directory": "sources/example-sc",
            "split_role": "visible",
        },
        {
            "paper_id": "Example-PK-2025",
            "case": "case3",
            "domain": "pharmacokinetics",
            "year": "2025",
            "title": "Example pharmacokinetic study",
            "doi": "10.1000/pk",
            "source_directory": "sources/example-pk",
            "split_role": "visible",
        },
    ]
    with manifest.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    return manifest


def write_sources(root: Path) -> None:
    sc = root / "sources" / "example-sc"
    sc.mkdir(parents=True)
    (sc / "paper-summary.md").write_text(
        """# Paper Summary

## Key Findings
- Pressure increases the critical temperature of Exampleium to 25 K.

## Entities
| Material_Name | Chemical_Formula |
|---|---|
| Exampleium | Ex2 |
""",
        encoding="utf-8",
    )
    (sc / "paper-extraction.md").write_text(
        """# Extraction

| ROW_ID | Material_Name | Tc_K | Pressure_GPa |
|---|---|---|---|
| SC-1 | Exampleium | 25 | 2 |
""",
        encoding="utf-8",
    )
    pk = root / "sources" / "example-pk"
    pk.mkdir(parents=True)
    (pk / "paper-summary.md").write_text(
        """# Paper Summary

## Key Findings
- Renal impairment increases exposure while maximum concentration changes little.

## Entity Summary
| Drug_Name | Population_Type |
|---|---|
| Examplegliflozin | renal impairment |
""",
        encoding="utf-8",
    )
    (pk / "paper-extraction.md").write_text(
        """# Extraction

| ROW_ID | Drug_Name | Parameter | Value | Unit |
|---|---|---|---|---|
| PK-1 | Examplegliflozin | AUC | 100 | ng*h/mL |
""",
        encoding="utf-8",
    )


def test_build_validate_query_and_incremental_reuse(tmp_path: Path) -> None:
    write_sources(tmp_path)
    manifest = write_manifest(tmp_path)
    output = tmp_path / "wiki"
    builder = WikiBuilder()
    first = builder.build(manifest, output, tmp_path)
    assert first.paper_count == 2
    assert first.node_count >= 8
    assert first.edge_count >= 8
    assert first.reused_paper_pages == 0
    assert builder.validate(output) == []
    wiki = KnowledgeWiki(output)
    auc = wiki.search("area under curve", node_type="concept")
    assert auc and auc[0]["domain"] == "pharmacokinetics"
    paper = wiki.search("Example superconductor", node_type="paper")[0]
    neighbors = wiki.neighbors(paper["node_id"])
    assert {row["relation"] for row in neighbors} >= {"REPORTS", "MENTIONS", "USES_CONCEPT"}
    second = builder.build(manifest, output, tmp_path)
    assert second.reused_paper_pages == 2
    build_manifest = json.loads((output / "manifest.json").read_text())
    assert build_manifest["paper_count"] == 2
    assert build_manifest["reused_paper_pages"] == 2


def test_builder_rejects_non_visible_manifest_row(tmp_path: Path) -> None:
    write_sources(tmp_path)
    manifest = write_manifest(tmp_path)
    text = manifest.read_text(encoding="utf-8").replace("visible", "heldout", 1)
    manifest.write_text(text, encoding="utf-8")
    try:
        WikiBuilder().build(manifest, tmp_path / "wiki", tmp_path)
    except ValueError as exc:
        assert "non-visible" in str(exc)
    else:
        raise AssertionError("held-out row was accepted")
