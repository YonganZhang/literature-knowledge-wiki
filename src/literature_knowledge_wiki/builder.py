"""Deterministic Literature Knowledge Wiki and graph builder."""

from __future__ import annotations

import csv
import hashlib
import itertools
import json
import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .schema import Edge, Node, Provenance, validate_edge, validate_node


CONCEPTS = {
    "superconductivity": {
        "critical temperature": (r"\bcritical temperature\b", r"\btc\b"),
        "pressure": (r"\bpressure\b", r"\bgpa\b"),
        "doping": (r"\bdop(?:ed|ing|ant)\b", r"\bsubstitution\b"),
        "phonon": (r"\bphonon", r"electron[- ]phonon"),
        "energy gap": (r"\benergy gap\b", r"\bgap\b"),
        "upper critical field": (r"\bhc2\b", r"upper critical field"),
        "cuprate": (r"\bcuprate", r"cuo2"),
        "superlattice": (r"\bsuperlattice", r"heterostructure"),
        "antiferromagnetism": (r"\bantiferromagnet", r"\bafm\b"),
        "electron pairing": (r"\bpairing\b", r"eliashberg", r"\bbcs\b"),
    },
    "urban resilience": {
        "vulnerability": (r"\bvulnerab",),
        "resilience indicator": (r"\bindicator", r"\bindex\b"),
        "flood": (r"\bflood",),
        "climate change": (r"climate change", r"global warming"),
        "governance": (r"\bgovernance\b", r"\bpolicy\b"),
        "social resilience": (r"\bsocial\b", r"community resilience"),
        "infrastructure": (r"\binfrastructure",),
        "health": (r"\bhealth\b",),
        "green infrastructure": (r"green infrastructure", r"nature[- ]based"),
        "multi-hazard": (r"multi[- ]hazard", r"multiple hazards"),
    },
    "pharmacokinetics": {
        "maximum concentration": (r"\bcmax\b", r"maximum concentration"),
        "area under curve": (r"\bauc\b", r"area under the curve"),
        "half-life": (r"half[- ]life", r"\bt1/2\b"),
        "clearance": (r"\bclearance\b", r"\bcl/f\b"),
        "bioavailability": (r"\bbioavailability\b",),
        "drug interaction": (r"drug[- ]drug interaction", r"\bddi\b"),
        "renal impairment": (r"\brenal\b", r"\begfr\b", r"kidney"),
        "hepatic impairment": (r"\bhepatic\b", r"\bliver\b"),
        "population PK": (r"population pharmacokinetic", r"population pk"),
        "pharmacodynamics": (r"\bpharmacodynamic", r"\bpd[- ]only\b"),
    },
}

FINDING_SECTIONS = (
    "Key Findings",
    "Key Findings for PK Extraction",
    "Key Findings (Table 2)",
    "Key Passages",
    "Key Numerical Data from Text",
    "Key Assessment",
    "Core Contribution",
    "Abstract Summary",
    "OFF-TOPIC",
)

ENTITY_COLUMNS = (
    "Material_Name",
    "Chemical_Formula",
    "Drug_Name",
    "Victim_Drug",
    "Perpetrator_Drug",
    "Framework_Name",
    "Indicator_Name",
    "Study_Area",
    "Population_Type",
)


@dataclass(frozen=True)
class BuildResult:
    output_dir: Path
    paper_count: int
    node_count: int
    edge_count: int
    reused_paper_pages: int


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def stable_id(prefix: str, *parts: str) -> str:
    digest = hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()[:16]
    return f"{prefix}:{digest}"


def slug(text: str) -> str:
    normalized = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    value = re.sub(r"[^a-zA-Z0-9]+", "-", normalized).strip("-").casefold()
    return value or hashlib.sha256(text.encode()).hexdigest()[:12]


def sections(text: str) -> dict[str, str]:
    return {
        match.group(1).strip(): match.group(2).strip()
        for match in re.finditer(
            r"^##\s+(.+?)\s*$\n(.*?)(?=^##\s+|\Z)",
            text,
            re.MULTILINE | re.DOTALL,
        )
    }


def findings_from_text(text: str) -> list[tuple[str, str]]:
    parsed = sections(text)
    for label in FINDING_SECTIONS:
        raw = parsed.get(label, "").strip()
        if not raw:
            continue
        bullet_rows = []
        for line in raw.splitlines():
            cleaned = re.sub(r"^\s*(?:[-*]|\d+[.)])\s*", "", line).strip()
            if cleaned and len(cleaned) >= 20:
                bullet_rows.append(cleaned)
        if not bullet_rows:
            bullet_rows = [
                paragraph.strip()
                for paragraph in re.split(r"\n\s*\n", raw)
                if len(paragraph.strip()) >= 20
            ]
        values = []
        for item in bullet_rows[:5]:
            compact = re.sub(r"\s+", " ", item)[:500]
            if compact not in [value for _, value in values]:
                values.append((label, compact))
        if values:
            return values
    return []


def parse_pipe_tables(text: str) -> list[dict[str, str]]:
    lines = text.splitlines()
    rows: list[dict[str, str]] = []
    index = 0
    while index + 2 < len(lines):
        header = lines[index].strip()
        separator = lines[index + 1].strip()
        if not (
            header.startswith("|")
            and separator.startswith("|")
            and re.fullmatch(r"\|?[\s:|-]+\|?", separator)
        ):
            index += 1
            continue
        columns = [cell.strip() for cell in header.strip("|").split("|")]
        cursor = index + 2
        while cursor < len(lines) and lines[cursor].strip().startswith("|"):
            cells = [cell.strip() for cell in lines[cursor].strip().strip("|").split("|")]
            if len(cells) == len(columns):
                rows.append(dict(zip(columns, cells, strict=True)))
            cursor += 1
        index = cursor
    return rows


def clean_entity(value: str) -> str:
    value = re.sub(r"\[[^\]]+\]\([^)]+\)", "", value)
    value = re.sub(r"[*`_]", "", value)
    value = re.sub(r"\s+", " ", value).strip(" -–—;,.")
    if (
        len(value) < 2
        or len(value) > 120
        or value.casefold() in {"nr", "na", "n/a", "none", "other", "not reported"}
        or re.fullmatch(r"[-–—\d.\s%]+", value)
    ):
        return ""
    return value


def entities_from_text(text: str) -> list[str]:
    values = []
    for row in parse_pipe_tables(text):
        for column in ENTITY_COLUMNS:
            if column not in row:
                continue
            entity = clean_entity(row[column])
            if entity and entity not in values:
                values.append(entity)
                if len(values) >= 25:
                    return values
    return values


def concepts_from_text(domain: str, text: str) -> list[str]:
    result = []
    lowered = text.casefold()
    for label, patterns in CONCEPTS.get(domain, {}).items():
        if any(re.search(pattern, lowered, re.IGNORECASE) for pattern in patterns):
            result.append(label)
    return result


class WikiBuilder:
    """Build a Wiki and graph from an explicit visible-manifest allowlist."""

    def build(self, visible_manifest: Path, output_dir: Path, root: Path) -> BuildResult:
        output_dir.mkdir(parents=True, exist_ok=True)
        with visible_manifest.open(encoding="utf-8", newline="") as handle:
            papers = list(csv.DictReader(handle))
        if not papers:
            raise ValueError("visible manifest is empty")
        if any(row.get("split_role") != "visible" for row in papers):
            raise ValueError("manifest contains a non-visible paper")
        previous_manifest_path = output_dir / "manifest.json"
        previous = (
            json.loads(previous_manifest_path.read_text(encoding="utf-8"))
            if previous_manifest_path.exists()
            else {}
        )
        previous_hashes = previous.get("paper_source_hashes", {})
        nodes: dict[str, Node] = {}
        edges: dict[str, Edge] = {}
        paper_details: dict[str, dict[str, Any]] = {}
        reused = 0

        def put_node(node: Node) -> None:
            existing = nodes.get(node.node_id)
            if existing is None:
                nodes[node.node_id] = node
                return
            seen = {
                (item.paper_id, item.source_path, item.source_sha256, item.locator)
                for item in existing.provenance
            }
            for item in node.provenance:
                key = (item.paper_id, item.source_path, item.source_sha256, item.locator)
                if key not in seen:
                    existing.provenance.append(item)

        def put_edge(edge: Edge) -> None:
            edges.setdefault(edge.edge_id, edge)

        paper_hashes: dict[str, str] = {}
        for record in sorted(papers, key=lambda row: (row["case"], row["paper_id"])):
            source_dir = root / record["source_directory"]
            summary = source_dir / "paper-summary.md"
            extraction = source_dir / "paper-extraction.md"
            source = summary if summary.exists() else extraction
            if not source.exists():
                raise FileNotFoundError(f"no summary/extraction for {record['paper_id']}")
            source_hash = sha256(source)
            paper_hashes[record["paper_id"]] = source_hash
            text = source.read_text(encoding="utf-8", errors="replace")
            extraction_text = (
                extraction.read_text(encoding="utf-8", errors="replace")
                if extraction.exists() and extraction != source
                else ""
            )
            domain = record["domain"]
            paper_node_id = f"paper:{record['case']}:{slug(record['paper_id'])}"
            provenance = Provenance(
                record["paper_id"],
                str(source.relative_to(root)),
                source_hash,
                "full derivative",
            )
            paper_node = Node(
                paper_node_id,
                "paper",
                record["title"],
                domain,
                description=f"{record['paper_id']} ({record.get('year') or 'year unknown'})",
                aliases=[record["paper_id"]],
                provenance=[provenance],
                attributes={
                    "case": record["case"],
                    "paper_id": record["paper_id"],
                    "year": record.get("year", ""),
                    "doi": record.get("doi", ""),
                    "source_directory": record["source_directory"],
                },
            )
            put_node(paper_node)
            finding_nodes = []
            for ordinal, (locator, statement) in enumerate(findings_from_text(text), start=1):
                finding_id = stable_id("finding", record["case"], record["paper_id"], str(ordinal), statement)
                finding = Node(
                    finding_id,
                    "finding",
                    statement[:120],
                    domain,
                    description=statement,
                    provenance=[
                        Provenance(
                            record["paper_id"],
                            str(source.relative_to(root)),
                            source_hash,
                            f"## {locator}",
                        )
                    ],
                    attributes={"ordinal": ordinal, "paper_node_id": paper_node_id},
                )
                put_node(finding)
                finding_nodes.append(finding)
                edge_id = stable_id("edge", paper_node_id, "REPORTS", finding_id)
                put_edge(
                    Edge(
                        edge_id,
                        paper_node_id,
                        finding_id,
                        "REPORTS",
                        domain,
                        evidence=statement[:240],
                        provenance=finding.provenance[0],
                    )
                )
            entities = entities_from_text(text + "\n" + extraction_text)
            entity_nodes = []
            for entity_label in entities:
                entity_id = stable_id("entity", domain, entity_label.casefold())
                entity = Node(
                    entity_id,
                    "entity",
                    entity_label,
                    domain,
                    provenance=[provenance],
                )
                put_node(entity)
                entity_nodes.append(entity)
                edge_id = stable_id("edge", paper_node_id, "MENTIONS", entity_id)
                put_edge(
                    Edge(
                        edge_id,
                        paper_node_id,
                        entity_id,
                        "MENTIONS",
                        domain,
                        provenance=provenance,
                    )
                )
            concepts = concepts_from_text(domain, text + "\n" + extraction_text)
            concept_nodes = []
            for concept_label in concepts:
                concept_id = stable_id("concept", domain, concept_label)
                concept = Node(
                    concept_id,
                    "concept",
                    concept_label,
                    domain,
                    provenance=[provenance],
                )
                put_node(concept)
                concept_nodes.append(concept)
                edge_id = stable_id("edge", paper_node_id, "USES_CONCEPT", concept_id)
                put_edge(
                    Edge(
                        edge_id,
                        paper_node_id,
                        concept_id,
                        "USES_CONCEPT",
                        domain,
                        provenance=provenance,
                    )
                )
            for left, right in itertools.combinations(sorted(concept_nodes, key=lambda node: node.node_id), 2):
                edge_id = stable_id("edge", left.node_id, "CO_OCCURS_WITH", right.node_id, paper_node_id)
                put_edge(
                    Edge(
                        edge_id,
                        left.node_id,
                        right.node_id,
                        "CO_OCCURS_WITH",
                        domain,
                        evidence=record["paper_id"],
                        provenance=provenance,
                    )
                )
            paper_details[paper_node_id] = {
                "record": record,
                "source_hash": source_hash,
                "findings": finding_nodes,
                "entities": entity_nodes,
                "concepts": concept_nodes,
            }

        node_rows = [nodes[key].to_dict() for key in sorted(nodes)]
        edge_rows = [edges[key].to_dict() for key in sorted(edges)]
        graph_dir = output_dir / "graph"
        graph_dir.mkdir(parents=True, exist_ok=True)
        self._write_jsonl(graph_dir / "nodes.jsonl", node_rows)
        self._write_jsonl(graph_dir / "edges.jsonl", edge_rows)
        self._write_json(
            graph_dir / "index.json",
            {
                "schema_version": "literature-wiki-index/v1",
                "nodes": {
                    row["node_id"]: {
                        "node_type": row["node_type"],
                        "label": row["label"],
                        "domain": row["domain"],
                    }
                    for row in node_rows
                },
            },
        )
        wiki_dir = output_dir / "wiki"
        for paper_node_id, details in paper_details.items():
            record = details["record"]
            page = wiki_dir / "papers" / record["case"] / f"{slug(record['paper_id'])}.md"
            if previous_hashes.get(record["paper_id"]) == details["source_hash"] and page.exists():
                reused += 1
            else:
                page.parent.mkdir(parents=True, exist_ok=True)
                page.write_text(self._paper_page(paper_node_id, details), encoding="utf-8")
        self._write_domain_pages(wiki_dir, paper_details)
        self._write_concept_pages(wiki_dir, nodes, edges)
        (wiki_dir / "index.md").write_text(
            self._index_page(papers, node_rows, edge_rows),
            encoding="utf-8",
        )
        errors = self.validate(output_dir)
        if errors:
            raise ValueError("; ".join(errors[:20]))
        manifest = {
            "schema_version": "literature-wiki-build/v1",
            "package_version": "0.1.0",
            "visible_manifest": str(visible_manifest.relative_to(root)),
            "visible_manifest_sha256": sha256(visible_manifest),
            "paper_count": len(papers),
            "node_count": len(node_rows),
            "edge_count": len(edge_rows),
            "node_type_counts": self._counts(node_rows, "node_type"),
            "relation_counts": self._counts(edge_rows, "relation"),
            "paper_source_hashes": paper_hashes,
            "reused_paper_pages": reused,
            "files": {
                "graph/nodes.jsonl": sha256(graph_dir / "nodes.jsonl"),
                "graph/edges.jsonl": sha256(graph_dir / "edges.jsonl"),
                "graph/index.json": sha256(graph_dir / "index.json"),
                "wiki/index.md": sha256(wiki_dir / "index.md"),
            },
            "build_boundary": (
                "Only papers explicitly allowlisted by the visible manifest are processed; "
                "held-out sources are not opened by the builder."
            ),
        }
        self._write_json(output_dir / "manifest.json", manifest)
        return BuildResult(output_dir, len(papers), len(node_rows), len(edge_rows), reused)

    def validate(self, output_dir: Path) -> list[str]:
        nodes_path = output_dir / "graph" / "nodes.jsonl"
        edges_path = output_dir / "graph" / "edges.jsonl"
        if not nodes_path.exists() or not edges_path.exists():
            return ["graph nodes/edges are missing"]
        nodes = self._read_jsonl(nodes_path)
        edges = self._read_jsonl(edges_path)
        errors = []
        node_ids = {row.get("node_id") for row in nodes}
        if len(node_ids) != len(nodes):
            errors.append("duplicate node_id")
        edge_ids = {row.get("edge_id") for row in edges}
        if len(edge_ids) != len(edges):
            errors.append("duplicate edge_id")
        for row in nodes:
            errors.extend(validate_node(row))
        for row in edges:
            errors.extend(validate_edge(row, node_ids))
        return errors

    @staticmethod
    def _paper_page(paper_node_id: str, details: dict[str, Any]) -> str:
        record = details["record"]
        findings = details["findings"]
        entities = details["entities"]
        concepts = details["concepts"]
        lines = [
            f"# {record['title']}",
            "",
            f"- Paper ID: `{record['paper_id']}`",
            f"- Domain: {record['domain']}",
            f"- Year: {record.get('year') or 'not available'}",
            f"- DOI: {record.get('doi') or 'not available'}",
            f"- Graph node: `{paper_node_id}`",
            f"- Source derivative: `{record['source_directory']}`",
            "",
            "## Source-grounded findings",
            "",
        ]
        lines.extend(
            [f"- {node.description} (`{node.node_id}`)" for node in findings]
            or ["- No concise finding section was available; consult the provenance-bearing extraction."]
        )
        lines.extend(["", "## Entities", ""])
        lines.extend(
            [f"- {node.label} (`{node.node_id}`)" for node in entities]
            or ["- No structured entity was extracted."]
        )
        lines.extend(["", "## Concepts", ""])
        lines.extend(
            [f"- {node.label} (`{node.node_id}`)" for node in concepts]
            or ["- No controlled-vocabulary concept matched."]
        )
        return "\n".join(lines) + "\n"

    @staticmethod
    def _write_domain_pages(wiki_dir: Path, paper_details: dict[str, dict[str, Any]]) -> None:
        by_case: dict[str, list[dict[str, Any]]] = {}
        for details in paper_details.values():
            by_case.setdefault(details["record"]["case"], []).append(details)
        domain_dir = wiki_dir / "domains"
        domain_dir.mkdir(parents=True, exist_ok=True)
        for case, details_list in sorted(by_case.items()):
            details_list.sort(key=lambda item: item["record"]["paper_id"])
            domain = details_list[0]["record"]["domain"]
            lines = [f"# {domain}", "", f"Visible papers: {len(details_list)}", ""]
            for details in details_list:
                record = details["record"]
                lines.append(
                    f"- [{record['title']}](../papers/{case}/{slug(record['paper_id'])}.md)"
                )
            (domain_dir / f"{case}.md").write_text("\n".join(lines) + "\n", encoding="utf-8")

    @staticmethod
    def _write_concept_pages(
        wiki_dir: Path,
        nodes: dict[str, Node],
        edges: dict[str, Edge],
    ) -> None:
        concept_dir = wiki_dir / "concepts"
        concept_dir.mkdir(parents=True, exist_ok=True)
        paper_links: dict[str, list[str]] = {}
        for edge in edges.values():
            if edge.relation == "USES_CONCEPT":
                paper_links.setdefault(edge.target, []).append(edge.source)
        for node in sorted(
            (candidate for candidate in nodes.values() if candidate.node_type == "concept"),
            key=lambda item: (item.domain, item.label),
        ):
            papers = sorted(set(paper_links.get(node.node_id, [])))
            lines = [
                f"# {node.label}",
                "",
                f"- Domain: {node.domain}",
                f"- Graph node: `{node.node_id}`",
                f"- Visible supporting papers: {len(papers)}",
                "",
                "## Paper nodes",
                "",
            ]
            lines.extend([f"- `{paper}`" for paper in papers] or ["- None"])
            (concept_dir / f"{slug(node.domain)}--{slug(node.label)}.md").write_text(
                "\n".join(lines) + "\n",
                encoding="utf-8",
            )

    @staticmethod
    def _index_page(
        papers: list[dict[str, str]],
        nodes: list[dict[str, Any]],
        edges: list[dict[str, Any]],
    ) -> str:
        cases = {}
        for paper in papers:
            cases.setdefault(paper["case"], paper["domain"])
        lines = [
            "# Literature Knowledge Wiki",
            "",
            f"- Visible papers: {len(papers)}",
            f"- Graph nodes: {len(nodes)}",
            f"- Graph edges: {len(edges)}",
            "",
            "## Domains",
            "",
        ]
        lines.extend(
            f"- [{domain}](domains/{case}.md)" for case, domain in sorted(cases.items())
        )
        lines.extend(
            [
                "",
                "## Graph files",
                "",
                "- `../graph/nodes.jsonl`",
                "- `../graph/edges.jsonl`",
                "- `../graph/index.json`",
                "",
            ]
        )
        return "\n".join(lines)

    @staticmethod
    def _counts(rows: list[dict[str, Any]], field: str) -> dict[str, int]:
        result: dict[str, int] = {}
        for row in rows:
            value = str(row[field])
            result[value] = result.get(value, 0) + 1
        return dict(sorted(result.items()))

    @staticmethod
    def _write_json(path: Path, payload: Any) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    @staticmethod
    def _write_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            "".join(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n" for row in rows),
            encoding="utf-8",
        )

    @staticmethod
    def _read_jsonl(path: Path) -> list[dict[str, Any]]:
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]
