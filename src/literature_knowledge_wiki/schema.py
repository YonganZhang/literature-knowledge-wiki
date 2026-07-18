"""Stable node and edge schemas."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any


NODE_TYPES = {"paper", "finding", "entity", "concept"}
RELATION_TYPES = {
    "REPORTS",
    "MENTIONS",
    "USES_CONCEPT",
    "SUPPORTED_BY",
    "CO_OCCURS_WITH",
}


@dataclass(frozen=True)
class Provenance:
    paper_id: str
    source_path: str
    source_sha256: str
    locator: str


@dataclass
class Node:
    node_id: str
    node_type: str
    label: str
    domain: str
    description: str = ""
    aliases: list[str] = field(default_factory=list)
    provenance: list[Provenance] = field(default_factory=list)
    attributes: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        value = asdict(self)
        value["schema_version"] = "literature-wiki-node/v1"
        return value


@dataclass
class Edge:
    edge_id: str
    source: str
    target: str
    relation: str
    domain: str
    evidence: str = ""
    provenance: Provenance | None = None
    attributes: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        value = asdict(self)
        value["schema_version"] = "literature-wiki-edge/v1"
        return value


def validate_node(node: dict[str, Any]) -> list[str]:
    errors = []
    if node.get("node_type") not in NODE_TYPES:
        errors.append(f"invalid node type: {node.get('node_type')}")
    if not str(node.get("node_id", "")).strip():
        errors.append("missing node_id")
    if not str(node.get("label", "")).strip():
        errors.append(f"missing label: {node.get('node_id')}")
    for item in node.get("provenance") or []:
        if len(str(item.get("source_sha256", ""))) != 64:
            errors.append(f"invalid provenance hash: {node.get('node_id')}")
    return errors


def validate_edge(edge: dict[str, Any], node_ids: set[str]) -> list[str]:
    errors = []
    if edge.get("relation") not in RELATION_TYPES:
        errors.append(f"invalid relation: {edge.get('relation')}")
    if edge.get("source") not in node_ids:
        errors.append(f"missing source endpoint: {edge.get('edge_id')}")
    if edge.get("target") not in node_ids:
        errors.append(f"missing target endpoint: {edge.get('edge_id')}")
    provenance = edge.get("provenance")
    if provenance and len(str(provenance.get("source_sha256", ""))) != 64:
        errors.append(f"invalid edge provenance hash: {edge.get('edge_id')}")
    return errors
