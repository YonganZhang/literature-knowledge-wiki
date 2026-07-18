"""Read-only graph search and neighborhood queries."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any


class KnowledgeWiki:
    """Load a built graph and expose deterministic text/neighborhood queries."""

    def __init__(self, output_dir: Path):
        self.output_dir = output_dir
        self.nodes = self._load(output_dir / "graph" / "nodes.jsonl")
        self.edges = self._load(output_dir / "graph" / "edges.jsonl")
        self.node_by_id = {row["node_id"]: row for row in self.nodes}

    def search(
        self,
        term: str,
        *,
        node_type: str | None = None,
        domain: str | None = None,
        limit: int = 20,
    ) -> list[dict[str, Any]]:
        query = term.casefold().strip()
        if not query:
            raise ValueError("search term cannot be empty")
        matches = []
        for node in self.nodes:
            if node_type and node["node_type"] != node_type:
                continue
            if domain and node["domain"] != domain:
                continue
            haystack = " ".join(
                [
                    str(node.get("label", "")),
                    str(node.get("description", "")),
                    " ".join(node.get("aliases") or []),
                ]
            ).casefold()
            if query not in haystack:
                continue
            label = str(node.get("label", "")).casefold()
            score = 3 if label == query else 2 if label.startswith(query) else 1
            matches.append(
                {
                    "node_id": node["node_id"],
                    "node_type": node["node_type"],
                    "label": node["label"],
                    "domain": node["domain"],
                    "description": node.get("description", ""),
                    "match_score": score,
                }
            )
        return sorted(matches, key=lambda row: (-row["match_score"], row["label"]))[:limit]

    def neighbors(
        self,
        node_id: str,
        *,
        relation: str | None = None,
        direction: str = "both",
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        if node_id not in self.node_by_id:
            raise KeyError(f"unknown node: {node_id}")
        if direction not in {"in", "out", "both"}:
            raise ValueError("direction must be in, out, or both")
        values = []
        for edge in self.edges:
            if relation and edge["relation"] != relation:
                continue
            neighbor_id = None
            edge_direction = None
            if direction in {"out", "both"} and edge["source"] == node_id:
                neighbor_id = edge["target"]
                edge_direction = "out"
            elif direction in {"in", "both"} and edge["target"] == node_id:
                neighbor_id = edge["source"]
                edge_direction = "in"
            if neighbor_id is None:
                continue
            neighbor = self.node_by_id[neighbor_id]
            values.append(
                {
                    "edge_id": edge["edge_id"],
                    "relation": edge["relation"],
                    "direction": edge_direction,
                    "neighbor_id": neighbor_id,
                    "neighbor_type": neighbor["node_type"],
                    "neighbor_label": neighbor["label"],
                    "domain": neighbor["domain"],
                    "evidence": edge.get("evidence", ""),
                }
            )
        return sorted(values, key=lambda row: (row["relation"], row["neighbor_label"]))[:limit]

    @staticmethod
    def _load(path: Path) -> list[dict[str, Any]]:
        if not path.exists():
            raise FileNotFoundError(path)
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]
