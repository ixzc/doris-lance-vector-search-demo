# Apache Doris 4.2 × Lance: Distributed Vector Search in Plain SQL — No Vector Database Required

> Try it yourself in 10 minutes: `docker compose up` and you're running semantic
> search over 20,000 news articles — embedded with MiniLM, indexed as a Lance
> dataset, queried from Doris SQL. Demo repo, scripts and videos below.

## The problem: retrieval lives in one system, analytics in another

If you've built anything with vector search in production, you know the drill.
The vector database returns candidate IDs and distances. Then your application
hauls those candidates into a database or an analytics engine to filter by
scalar columns, join with business tables, and aggregate. Two systems, two
query languages, a data movement layer in between — and a growing bill for
moving results around as datasets scale.

Apache Doris 4.2 takes a different approach: it integrates **Lance**, the
open-source columnar format built for multimodal AI data, and turns vector
search into something you do **in SQL, where your analytics already live**.

## What's new in Doris 4.2

**Lance Catalog.** Register a Lance warehouse — local disk,
`file://`, `s3://`, or OSS — as a catalog in Doris. Datasets are discovered as
databases and tables. Nothing is imported; Doris reads your Lance datasets
**in place**, so the same files stay fully usable by Lance ecosystem tooling.

**`vector_search()`** reuses the vector indexes already built in Lance
(IVF_FLAT / IVF_SQ / IVF_PQ and their HNSW variants; L2, cosine, dot, hamming)
and returns rows you can immediately join, filter, group and sort. Search
parameters (`nprobes`, `ef`, `refine_factor`, `use_index`) are exposed as
function arguments.

**`full_text_search()`** runs BM25 over Lance inverted indexes — Match OR,
Match AND, and phrase queries when the index stores token positions.

**Distributed by index segment.** Doris splits search work by Lance *physical
index segment* and fans it out across backends. Fragments not covered by an
index automatically fall back to flat search **in the same query**, and Doris
merges a global Top-K. Two-phase lazy materialization defers reading payload
columns until after the winners are known.

**Scalar filtering, where you want it.** With `filter` + `prefilter=true`, the
scalar predicate is applied *before* candidate selection, so a filtered search
still returns a full Top-K — a detail that matters a lot in production and is
easy to get wrong when retrieval and filtering live in different systems.

## Where this fits

- **RAG & knowledge retrieval** — semantic recall, metadata-filtered, then
  joined with tenant/permission tables in one query.
- **Multimodal & physical AI** — autonomous-driving scenes, robotics episodes:
  embedding search + time/vehicle/region filters + aggregation. (This is the
  workload the Doris team benchmarked — numbers below.)
- **Log and text search** — BM25 over Lance FTS indexes combined with SQL
  analytics.
- **Lakehouse integration** — read Lance data into Doris internal tables, or
  join it with Iceberg/Paimon/Hive catalogs you already have.

## Architecture

![Doris 4.2 × Lance architecture](../assets/architecture.png)

The query flow: the frontend reads namespace and dataset metadata
(lance-core 12.0.0), matches a vector index by column and metric, and plans
scan tasks by physical index segment. Backends call Lance through lance-c,
receive Arrow data, convert it to Doris blocks — and search results flow
directly into joins, aggregation and sorting.

## Try it yourself

The repo ships a prebuilt Lance dataset — 20,000 AG News articles embedded
with `all-MiniLM-L6-v2` (384 dimensions), with an IVF_PQ vector index, a BTree
scalar index and an inverted FTS index — so what you query is byte-for-byte
what the videos show. (Rebuild from scratch: `docker compose --profile rebuild up dataset-builder`.)

**Prerequisites:** Docker with Compose v2 (≥ 8 GB Docker memory, ~12 GB disk), a `mysql` client and python3. From zero to first result: ~10–15 min (mostly image pulls). The 20,000-row dataset verifies functionality and search quality — performance claims belong to the official 1B-row benchmark. No accounts, no cost.

```bash
# 0. Get the demo
git clone https://github.com/ixzc/doris-lance-vector-search-demo.git
cd doris-lance-vector-search-demo

# 1. Start Doris 4.2.0 (FE + BE)
docker compose up -d fe be

# 2. Install the Lance dataset (~30 s: prebuilt + pre-indexed)
docker compose up dataset-installer
#    (from scratch instead: docker compose --profile rebuild up dataset-builder)

# 3. Register the Lance warehouse as a catalog — no import, no ETL
mysql -h127.0.0.1 -P9030 -uroot -t < sql/01_create_catalog.sql

# 4a. Run the full SQL walkthrough
python3 demo-scripts/render_queries.py | mysql -h127.0.0.1 -P9030 -uroot -t

# 4b. …or open the search UI at http://localhost:8080
docker compose up -d demo-app
```

## Watch it run

**Terminal walkthrough** — catalog registration, `vector_search()`, prefilter,
`EXPLAIN`, join + aggregation, BM25:

<video src="../assets/terminal-demo.mp4" controls></video>

**Web UI** — semantic search with category prefilter and latency readout:

<video src="../assets/ui-demo.mp4" controls></video>

## Key queries for reference

**Semantic Top-10, one statement:**

```sql
SELECT id, title, category, _distance
FROM vector_search(
    "table"        = "lance_demo.`default`.news",
    "column"       = "embedding",
    "query_vector" = "[0.012, -0.043, …]",   -- 384-dim MiniLM embedding
    "top_k"        = "10",
    "metric"       = "cosine"
)
ORDER BY _distance ASC;
```

**Prefilter before candidate selection** — search *within* Sci/Tech, still get
a full Top-K:

```sql
… "filter" = "category = 'Sci/Tech'", "prefilter" = "true" …
```

**Proof the ANN index is doing the work** — `EXPLAIN` shows it right in the
scan node:

```
0:VLANCE_SCAN_NODE(136)
   lanceVectorIndexStatus=USED
   lanceVectorColumn=embedding
   lanceMetric=cosine
```

**Retrieval + analytics in one statement.** Search results behave like a
table — join them with a Doris internal dimension table and aggregate:

```sql
WITH candidates AS (
    SELECT id, category, _distance
    FROM vector_search( … "top_k" = "50" … )
)
SELECT d.desk, d.editor, COUNT(*) AS hits, ROUND(AVG(c._distance), 4) AS avg_dist
FROM candidates c
JOIN demo_meta.category_desk d ON d.category = c.category
GROUP BY d.desk, d.editor
ORDER BY hits DESC;
```

The result for "stock market rally and corporate earnings" (Top-50): 42 of 50
hits land on the Finance Desk — retrieval and breakdown in one round trip:

```
| desk               | editor | hits | avg_dist |
| Finance Desk       | Priya  |   42 |   1.0255 |
| International Desk | Amara  |    7 |   1.0287 |
| Technology Desk    | Kenji  |    1 |   1.0544 |
```

No candidate round-trip through the application. No second system.

**BM25 full-text search** over the same dataset:

```sql
SELECT id, title, _score
FROM full_text_search(
    "table" = "lance_demo.`default`.news",
    "column" = "description",
    "query"  = "climate change summit",
    "top_k"  = "10"
)
ORDER BY _score DESC;
```

## Does it handle large-scale workloads?

The Doris team benchmarked Doris + Lance against Ray + pylance on autonomous
driving data at 100M, 500M and 1B records (Top-K 20,000, 95% recall, caches
enabled, single query at a time):

| Query | Doris + Lance | Ray + pylance | Speedup |
|---|---|---|---|
| Vector search only | 0.43 s | 1.075 s | 2.50× |
| + time filter | 0.73 s | 6.044 s | 8.28× |
| + geographic filter | 1.19 s | 12.908 s | 10.85× |
| + four combined filters | 2.32 s | 25.228 s | 10.87× |

The more selective the scalar filters, the bigger the win — exactly the
queries that hurt when retrieval and filtering live in separate systems.
Full methodology and caveats: [Inside Distributed Vector Search](https://doris.apache.org/blog/apache-doris-lance-vector-search/).

## Limitations

- **Read-only.** Doris cannot write, update or delete Lance tables — you build
  and maintain datasets (and indexes) with Lance tooling like pylance.
- **Format compatibility.** Write datasets in Lance storage format **2.1
  (stable)** — the pylance default. Don't use `data_storage_version="next"`;
  Doris 4.2.0 embeds lance-c `a51ab47a` and lance-core 12.0.0, and newer
  writer features may be unreadable.

## Closing

The interesting shift in Doris 4.2 isn't "another vector index" — it's the
collapse of the retrieve-then-analyze pipeline into a single SQL statement,
on open files you already own. If your team runs both a vector database and an
OLAP engine today, this is worth 30 minutes of your time.

**Demo repo:** <https://github.com/ixzc/doris-lance-vector-search-demo> —
everything above: compose stack, prebuilt dataset, SQL scripts, web UI, and
the recording scripts for both videos. Clone, `docker compose up`, and you're
running the exact demo from the videos.

---

*Apache Doris 4.2.0 · Lance storage format 2.1 · pylance 12.0.0 ·
all-MiniLM-L6-v2. Lance integration is experimental in 4.2.*
