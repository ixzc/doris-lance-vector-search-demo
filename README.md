# Doris 4.2 + Lance: Distributed Vector Search in Plain SQL

A self-contained demo of Apache Doris 4.2's Lance integration: semantic search
over 20,000 news articles embedded with MiniLM, stored as a Lance dataset with
an IVF_PQ ANN index — queried directly from Doris SQL. No data import, no
separate vector database.

Part 2 adds **hybrid search**: `vector_search()` + `full_text_search()` fused
with RRF in one statement, on the same dataset.

```bash
git clone https://github.com/ixzc/doris-lance-vector-search-demo.git
cd doris-lance-vector-search-demo
```

![terminal demo](assets/terminal-demo.gif)

🎬 Full videos:
[terminal walkthrough](https://github.com/ixzc/doris-lance-vector-search-demo/releases/download/v1.0.0/terminal-demo.mp4) ·
[web UI](https://github.com/ixzc/doris-lance-vector-search-demo/releases/download/v1.0.0/ui-demo.mp4) ·
[hybrid search](https://github.com/ixzc/doris-lance-vector-search-demo/releases/download/v1.0.0/hybrid-demo.mp4)

## Before you start

| Question | Answer |
|---|---|
| What you will verify | (1) Doris 4.2 queries a Lance dataset in place: `vector_search()` ANN Top-K, scalar `prefilter`, `EXPLAIN` index evidence, retrieval + join + aggregation in one statement, BM25 + phrase search. (2) Hybrid search: RRF fusion of both channels, with a 6-query human-labeled quality comparison |
| Time budget | ~10 min of interactive walkthrough once images are pulled — see [measured timings](#measured-timings) |
| Data scale | 20,000 AG News documents, 384-dim MiniLM embeddings. **This is a functional / search-quality demo.** Performance claims live in the [official 1B-row benchmark](https://doris.apache.org/blog/apache-doris-lance-vector-search/), not in this repo |
| Requirements | Docker + Compose v2, ≥ 8 GB Docker memory, ~12 GB free disk, `mysql` client + `python3` on the host |
| Cost | $0 — all images and data are public; no accounts, no API keys |
| Paths | **Docker (this repo): full experience.** VeloDB Cloud: not offered here — this demo pins the Apache Doris 4.2.0 images; the same catalog/query SQL applies on any Doris 4.2+ deployment |

Verified on Apple Silicon (M-series, Docker Desktop 8 GB / 4 CPU). x86_64
hosts are expected to work (all images are multi-arch or architecture-correct
wheels) but are **not verified** — reports welcome via issues.

## Quick start

One command (idempotent — safe to re-run):

```bash
./quickstart.sh
```

It starts FE/BE, waits for health checks, installs the dataset, registers the
catalog and runs a smoke query. Port conflicts? `FE_HTTP_PORT=8130 FE_QUERY_PORT=9130 APP_PORT=8180 ./quickstart.sh`.

<details><summary>Prefer step by step? (same commands quickstart runs)</summary>

```bash
# 1. Doris 4.2 (FE + BE), pinned images
docker compose up -d fe be
docker compose ps   # wait for doris-fe and doris-be "(healthy)"

# 2. Install the prebuilt Lance dataset (downloads ~68 MB on first run)
docker compose up dataset-installer

# 3. Register the Lance catalog — no import, no ETL
mysql -h127.0.0.1 -P9030 -uroot -t < sql/01_create_catalog.sql

# 4. Full SQL walkthrough (query vectors ship in sql/query_vectors.json)
python3 demo-scripts/render_queries.py | mysql -h127.0.0.1 -P9030 -uroot -t

# 5. Hybrid search: vector + BM25 fused with RRF
python3 demo-scripts/render_queries.py sql/03_hybrid_search.sql | mysql -h127.0.0.1 -P9030 -uroot -t

# 6. Web UI at http://localhost:8080 (first build ~5-10 min)
docker compose up -d demo-app
```

</details>

### Measured timings

From a cold start on an M-series MacBook (Docker Desktop 8 GB / 4 CPU, ~50
Mbps network). One-time waits are listed separately from interactive time, per
the demo spec.

| Step | Wait | Type |
|---|---|---|
| Pull `apache/doris:fe-4.2.0` (2.5 GB) + `be-4.2.0` (7.4 GB) | ~4–8 min | one-time |
| Dataset install (alpine pull + 68 MB release tarball + unpack) | ~30 s | one-time |
| FE/BE start + health checks | ~15–30 s | per fresh cluster |
| Demo-app image build (CPU torch + MiniLM model) | ~5–10 min | one-time |
| `docker compose up -d demo-app` after build | ~25 s (model load) | per start |
| Any single demo query (warm) | 40–130 ms | interactive |
| **Total from zero (SQL-only path)** | **~10–15 min, dominated by image pulls** | |
| First meaningful result after "ready" | < 1 min | |

### Troubleshooting

| Symptom | Fix |
|---|---|
| `bind: address already in use` on 8030/9030/8080 | Another Doris/app is running. `FE_HTTP_PORT=8130 FE_QUERY_PORT=9130 APP_PORT=8180 docker compose up -d fe be demo-app` |
| FE/BE container exits or stays unhealthy | Docker memory too low — set Docker Desktop ≥ 8 GB (FE JVM + BE + app compete; FE was OOM-killed at 4 GB in our tests) |
| Installer fails downloading the dataset tarball | Network blocked github.com release assets. Download `news.lance.tar.gz` manually from the release page into `dataset/prebuilt/` and re-run `docker compose up dataset-installer` |
| `Can't connect to MySQL server` on 9030 | FE not healthy yet (`docker compose ps`), or wrong port — match `FE_QUERY_PORT` |
| `Can not build vector_search() ... query_vector` | You ran `02/03_demo_queries.sql` without rendering placeholders: `python3 demo-scripts/render_queries.py [file] \| mysql ...` |
| demo-app `/api/health` shows ok:false | The app started before step 3 (catalog) — create the catalog, then `docker compose restart demo-app` |

Reset everything: `docker compose down -v` (removes containers **and** the
dataset volume; your other Docker data is untouched).

## What's inside

| Component | What it does |
|---|---|
| `docker-compose.yml` | Doris 4.2.0 FE + BE, alpine dataset installer, search web app; heavy dataset-builder behind `--profile rebuild` |
| `quickstart.sh` | One-command, idempotent setup (cluster → dataset → catalog → smoke query) |
| `dataset/` | `build_dataset.py`: AG News → MiniLM embeddings → Lance 2.1 + IVF_PQ + BTree + FTS indexes (deterministic: seed 42, single-thread) |
| `sql/` | `01_create_catalog.sql`; `02_demo_queries.sql` (7 walkthrough queries); `03_hybrid_search.sql` (vector vs BM25 vs RRF fusion) |
| `demo-scripts/` | `render_queries.py` (injects query vectors), `recall_check.py` (6-query P@10 comparison), VHS + Playwright video recorders |
| `app/` | FastAPI + web UI: Semantic / BM25 / Hybrid modes, per-channel rank badges, "View SQL" panel |

## The data

- **Source**: [AG News](https://huggingface.co/datasets/fancyzhx/ag_news) train split (120k rows), sampled 20,000 with seed 42. AG News is redistributable for research purposes; the prebuilt tarball contains text + embeddings of that sample.
- **Package**: `news.lance.tar.gz` (68 MB), Lance storage format 2.1, indexes included. SHA-256: `531317c0e6c2e3229de0a45da593ab99abeb9616661afa2cf495c5c513e29092`
- **Embeddings**: `sentence-transformers/all-MiniLM-L6-v2`, 384 dims, L2-normalized (cosine == dot). Deterministic settings (`torch.manual_seed(42)`, single thread) make rebuilds reproducible on the same machine.
- **Why only 20k rows**: this demo verifies *functionality and search quality*, where a human can still eyeball Top-10 lists. Scale/performance conclusions belong to the [official 1B-row benchmark](https://doris.apache.org/blog/apache-doris-lance-vector-search/) — we deliberately do not report speedups from a 20k-row laptop dataset.
- **Rebuild from scratch** (~15 min): `docker compose --profile rebuild up dataset-builder`

## Search-quality comparison (part 2)

`demo-scripts/recall_check.py` runs a fixed 6-query set through all three
modes and scores Precision@10 against human relevance labels (labels and
labeling rules are in the script, annotated 2026-12-30 on the golden dataset):

| query | semantic P@10 | bm25 P@10 | hybrid P@10 |
|---|---|---|---|
| smartphone sales growth | 1.00 | 0.10 | 0.20 |
| NASA shuttle launch | 0.70 | 1.00 | 1.00 |
| stock market rally and corporate earnings | 0.90 | 1.00 | 1.00 |
| climate change summit | 0.90 | 1.00 | 1.00 |
| football championship final | 1.00 | 0.40 | 0.60 |
| hurricane damage insurance claims | 0.80 | 0.70 | 0.80 |
| **average** | **0.88** | **0.70** | **0.77** |

Read it honestly: BM25 collapses on vocabulary mismatch (0.10) and ambiguous
terms (0.40); hybrid never falls to those lows, but RRF dilutes a strong
channel — fusion is a hedge, not a free win. The `prefilter` composition
(`sql/03_hybrid_search.sql`, bonus query) shows one way to fight the dilution.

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

Outputs land in `assets/`: `terminal-demo.mp4` + `.gif`, `ui-demo.mp4`,
`hybrid-demo.mp4`.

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
- [Lance Hybrid Search Best Practices](https://doris.apache.org/docs/4.x/lakehouse/best-practices/lance-hybrid-search/)
- Design doc (demo spec §7): [docs/demo-design.md](docs/demo-design.md)
