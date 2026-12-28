# Doris 4.2 + Lance: Distributed Vector Search in Plain SQL

A self-contained demo of Apache Doris 4.2's Lance integration: semantic search
over 20,000 news articles embedded with MiniLM, stored as a Lance dataset with
an IVF_PQ ANN index — queried directly from Doris SQL. No data import, no
separate vector database.

```bash
git clone https://github.com/ixzc/doris-lance-vector-search-demo.git
cd doris-lance-vector-search-demo
```

![terminal demo](assets/terminal-demo.gif)

🎬 Full videos:
[terminal walkthrough](https://github.com/ixzc/doris-lance-vector-search-demo/releases/download/v1.0.0/terminal-demo.mp4) ·
[web UI](https://github.com/ixzc/doris-lance-vector-search-demo/releases/download/v1.0.0/ui-demo.mp4)

## What's inside

| Component | What it does |
|---|---|
| `docker-compose.yml` | Doris 4.2.0 FE + BE, dataset builder, search web app |
| `dataset/` | Builds the Lance dataset: AG News → MiniLM embeddings → Lance 2.1 + IVF_PQ + scalar + FTS indexes |
| `sql/` | `01_create_catalog.sql` registers the Lance warehouse; `02_demo_queries.sql` is the full demo script; `03_hybrid_search.sql` fuses vector + BM25 with RRF |
| `app/` | FastAPI + web UI: type a sentence, get `vector_search()` results with latency |
| `demo-scripts/` | Automated video recording (VHS for the terminal, Playwright for the UI) |

## Prerequisites

- Docker with Compose v2, ~6 GB free RAM for the stack
- A MySQL client (`mysql`) on your host for the SQL walkthrough

## Quick start

**1. Start Doris 4.2 (FE + BE):**

```bash
docker compose up -d fe be
docker compose ps   # wait until doris-fe and doris-be show "(healthy)"
```

**2. Install the Lance dataset** (pulls a 3 MB alpine image, downloads the
prebuilt + pre-indexed dataset (~68 MB) from the
[release page](https://github.com/ixzc/doris-lance-vector-search-demo/releases/tag/v1.0.0)
on first run, and unpacks it — same bytes, same query results as the videos):

```bash
docker compose up dataset-installer
```

> Rebuild from scratch instead (~15 min: downloads AG News, embeds 20k docs
> with MiniLM, builds ANN / scalar / FTS indexes):
> `docker compose --profile rebuild up dataset-builder`

**3. Register the Lance catalog and explore:**

```bash
mysql -h127.0.0.1 -P9030 -uroot -t < sql/01_create_catalog.sql
```

You should see the `news` table under the `default` namespace, plus its vector,
scalar and FTS indexes in `SHOW INDEX`.

**4. Run the demo queries.** The matching query vectors ship in
`sql/query_vectors.json`; the render helper injects them into the SQL:

```bash
python3 demo-scripts/render_queries.py | mysql -h127.0.0.1 -P9030 -uroot -t
```

Highlights of `sql/02_demo_queries.sql`:

1. `vector_search()` — semantic Top-10 with cosine distance
2. `filter` + `prefilter=true` — restrict to a category *before* candidate selection
3. `EXPLAIN` — see the ANN index segments in the query plan
4. Search results joined with a Doris internal table + `GROUP BY` — retrieval and analytics in one statement
5. `full_text_search()` — BM25 over the same Lance dataset
6. Phrase query — FTS index with token positions
7. Plain OLAP scan against the Lance dataset — column pruning + pushdown

**Part 2 — hybrid search** (vector + BM25 fused with RRF in one statement):

```bash
python3 demo-scripts/render_queries.py sql/03_hybrid_search.sql | mysql -h127.0.0.1 -P9030 -uroot -t
```

🎬 [Hybrid demo video](https://github.com/ixzc/doris-lance-vector-search-demo/releases/download/v1.0.0/hybrid-demo.mp4) —
same query through Semantic → BM25 → Hybrid. The UI toggle shows which channel
ranked each hit.

**5. Open the web UI** (first start builds the app image — one-time ~5–10 min
for the CPU torch + embedding model download):

```bash
docker compose up -d demo-app
# http://localhost:8080
```

🎬 [Watch the UI demo video](assets/ui-demo.mp4)

## How it works

```
┌────────────┐   plans query, reads namespace/dataset metadata
│  Doris FE  │   (lance-core 12.0.0)
└─────┬──────┘
      │ splits work by Lance physical index segment
┌─────▼──────┐   vector_search() via lance-c → Arrow → Doris blocks
│  Doris BE  │   ANN on indexed segments + flat search on the rest
└─────┬──────┘   → global Top-K merge → joins / aggregation / sorting
      │
┌─────▼──────────────┐
│  Lance dataset     │  news.lance — 20k docs, 384-dim MiniLM vectors
│  (shared volume)   │  IVF_PQ + BTree + inverted FTS indexes
└────────────────────┘
```

Doris reads Lance datasets **in place** — the same files stay usable by Lance
ecosystem tooling. Indexes are built once by Lance tooling (here: pylance in
the dataset-builder container) and reused by Doris; vector search runs as
physical index segments distributed across BEs, with fragments not covered by
an index falling back to flat search inside the same query.

## Recording the demo videos

```bash
brew install vhs            # terminal recorder
pip install playwright && playwright install chromium
bash demo-scripts/record_all.sh
```

Outputs land in `assets/`: `terminal-demo.mp4` + `.gif`, `ui-demo.mp4`.

## Compatibility notes

- Doris 4.2's Lance integration is **experimental and read-only**.
- Datasets must use Lance storage format **2.1 (stable)** — the default for
  pylance 12.x; do not write with `data_storage_version="next"`.
- Doris 4.2.0 embeds lance-c `a51ab47a` (BE reader) and lance-core 12.0.0
  (FE metadata). This repo pins `pylance==12.0.0` to match.

## Teardown

```bash
docker compose down -v   # containers + volumes (dataset included)
```

## References

- [Lance Catalog — Apache Doris docs](https://doris.apache.org/docs/4.x/lakehouse/catalogs/lance-catalog/)
- [Apache Doris and Lance: Inside Distributed Vector Search](https://doris.apache.org/blog/apache-doris-lance-vector-search/)
- [Lance Query Best Practices](https://doris.apache.org/docs/4.x/lakehouse/best-practices/doris-lance/)
