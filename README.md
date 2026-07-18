# Literature Knowledge Wiki

Public benchmark evidence:
https://github.com/YonganZhang/deep-discover-benchmark-data

Literature Knowledge Wiki turns an explicit visible-paper allowlist into two
linked views:

- reader-facing Markdown Wiki pages for papers, domains, and controlled
  concepts; and
- a machine-queryable graph of paper, finding, entity, and concept nodes with
  provenance-bearing edges.

The package never discovers its own corpus. It opens only source directories
listed in the supplied visible manifest, which makes held-out exclusion an
enforceable input boundary rather than a prompt promise.

## Install and build

```bash
python -m pip install -e .
literature-wiki build \
  --root /path/to/project \
  --visible-manifest /path/to/project/visible-200.csv \
  --output /path/to/wiki-graph
literature-wiki validate --wiki /path/to/wiki-graph
```

Search and traverse:

```bash
literature-wiki query --wiki /path/to/wiki-graph --term "renal impairment"
literature-wiki neighbors --wiki /path/to/wiki-graph --node-id "paper:case3:example"
```

The Python API exposes `WikiBuilder` and `KnowledgeWiki`.

## Graph schema

- Nodes: `paper`, `finding`, `entity`, `concept`.
- Edges: `REPORTS`, `MENTIONS`, `USES_CONCEPT`, `SUPPORTED_BY`,
  `CO_OCCURS_WITH`.
- Every paper/finding path is bound to a SHA256 source derivative.
- Stable IDs derive from semantic keys, so reruns and incremental additions do
  not renumber the graph.
- An unchanged paper source reuses its existing Wiki page; graph indexes are
  rebuilt deterministically to keep cross-paper relations consistent.

## Scope and release boundary

This repository contains code and synthetic tests, not the research corpus.
Public data releases should contain only legally redistributable metadata and
derived facts, and should retain the source/provenance boundary stated by the
project.
