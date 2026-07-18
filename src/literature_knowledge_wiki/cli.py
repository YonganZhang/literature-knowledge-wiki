"""Command-line interface."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from .builder import WikiBuilder
from .query import KnowledgeWiki


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(prog="literature-wiki")
    commands = root.add_subparsers(dest="command", required=True)
    build = commands.add_parser("build", help="build Wiki pages and graph")
    build.add_argument("--visible-manifest", type=Path, required=True)
    build.add_argument("--root", type=Path, required=True)
    build.add_argument("--output", type=Path, required=True)
    validate = commands.add_parser("validate", help="validate a built Wiki/graph")
    validate.add_argument("--wiki", type=Path, required=True)
    query = commands.add_parser("query", help="search nodes")
    query.add_argument("--wiki", type=Path, required=True)
    query.add_argument("--term", required=True)
    query.add_argument("--node-type", default=None)
    query.add_argument("--domain", default=None)
    query.add_argument("--limit", type=int, default=20)
    neighbors = commands.add_parser("neighbors", help="show one node's neighbors")
    neighbors.add_argument("--wiki", type=Path, required=True)
    neighbors.add_argument("--node-id", required=True)
    neighbors.add_argument("--relation", default=None)
    neighbors.add_argument("--direction", choices=("in", "out", "both"), default="both")
    neighbors.add_argument("--limit", type=int, default=100)
    return root


def run_cli() -> int:
    args = parser().parse_args()
    if args.command == "build":
        result = WikiBuilder().build(args.visible_manifest, args.output, args.root)
        print(
            json.dumps(
                {
                    "papers": result.paper_count,
                    "nodes": result.node_count,
                    "edges": result.edge_count,
                    "reused_paper_pages": result.reused_paper_pages,
                    "output": str(result.output_dir),
                }
            )
        )
        return 0
    if args.command == "validate":
        errors = WikiBuilder().validate(args.wiki)
        print(json.dumps({"status": "pass" if not errors else "fail", "errors": errors}))
        return 0 if not errors else 1
    wiki = KnowledgeWiki(args.wiki)
    if args.command == "query":
        result = wiki.search(
            args.term,
            node_type=args.node_type,
            domain=args.domain,
            limit=args.limit,
        )
    else:
        result = wiki.neighbors(
            args.node_id,
            relation=args.relation,
            direction=args.direction,
            limit=args.limit,
        )
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(run_cli())
