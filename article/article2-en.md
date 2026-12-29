# Hybrid Search in One SQL Statement: Vector + BM25 Fusion on Doris 4.2 × Lance

> This is part 2 of the Doris × Lance series. Part 1 covered the basics:
> registering a Lance dataset as a Doris catalog and running `vector_search()`
> and `full_text_search()` separately. This one fuses them — Reciprocal Rank
> Fusion over both channels, in a single SQL statement, on data that never
> leaves the warehouse. Same demo repo, same dataset, nothing new to install.

Repo: <https://github.com/ixzc/doris-lance-vector-search-demo> (`git pull` if
you cloned it after part 1)

## Two failure modes of single-channel search

Anyone who has shipped retrieval for RAG has run into both of these:

- **Semantic search misses the obvious.** A user types a product name, a
  ticket number, an exact term — and the embedding model returns things that
  are *about the same topic* but never mention the term. Cosine similarity
  does not care about your exact keyword.
- **Keyword search misses the point.** BM25 matches tokens literally. If the
  user's vocabulary and the corpus's vocabulary don't overlap — synonyms,
  paraphrases, newer jargon — the right document scores zero.

The standard fix is hybrid search: run both, fuse the rankings. The
non-standard pain is *where* you fuse them. If the vector index lives in one
system and the inverted index in another, fusion happens in your application
code: two remote calls, two candidate lists over the wire, and a merge that
knows nothing about either engine's scoring.

Doris 4.2 puts both indexes on the **same Lance dataset** and both search
functions in the **same SQL engine**. Fusion becomes a join.

## The setup: nothing new to build

Part 1's demo dataset (20,000 AG News articles) already carries both index
types on the same table:

```
| news | category_idx    | category    | BTree    |
| news | description_idx | description | Inverted |   <- BM25 channel
| news | embedding_idx   | embedding   | IVF_PQ   |   <- vector channel
```

So the entire demo below is plain SQL — no new components involved.

## The demo query: "smartphone sales growth"

Chosen on purpose: the corpus is 2004-era news. The word "smartphone" barely
exists yet — a classic vocabulary mismatch.

**Vector channel alone** gets the semantics right. The top hits are all about
the mobile phone market, and none of them contain the word "smartphone":

```
| 6322 | Worldwide mobile phone market posts healthy gains      | 0.5534 |
| 13494| Phone sales show no sign of slowing                    | 0.7318 |
| 8256 | Nokia Raises Outlook on Global Phone Sales             | 0.7393 |
| 8997 | Nokia Says Handset Market to Slow, Share to Rise       | 0.7507 |
```

**BM25 channel alone** falls off a cliff. It matches "sales growth"
literally — and returns Wal-Mart, Oracle, and Unilever:

```
| 19664| Back to School for Wal-Mart                            | 10.56  |
| 9832 | Holiday Online Sales Growth To Slow This Year          | 10.55  |
| 16850| Corning's Crystal-Clear Future                         | 10.24  |
```

The genuinely best answer — the worldwide mobile phone market story — doesn't
appear in the BM25 Top-50 **at all**.

**Hybrid (RRF) fusion** keeps both channels honest:

```
| 2111 | Samsung chip growth | Sci/Tech | rrf 0.02950 | vector #12 · bm25 #4  |
| 17872| Samsung Q3 sales    | Business | rrf 0.02460 | vector #17 · bm25 #26 |
| ...  |                     |          |             |                       |
| 6322 | Worldwide mobile phone market | rrf 0.01639 | vector #1  · —        |
| 19664| Wal-Mart sales      | Business | rrf 0.01639 | —          · bm25 #1  |
```

Items strong on **both** channels rise to the top; single-channel hits survive
instead of disappearing. The semantic winner stays on the list — BM25 alone
would have lost it.

## The fusion, in SQL

Reciprocal Rank Fusion: each document scores `1 / (k + rank)` per channel,
summed. `k = 60` is the canonical constant from the original RRF paper.

```sql
WITH v AS (
    SELECT id, ROW_NUMBER() OVER (ORDER BY _distance ASC) AS v_rank
    FROM vector_search(
        "table"        = "lance_demo.`default`.news",
        "column"       = "embedding",
        "query_vector" = "[-0.028, 0.007, …]",   -- 384-dim embedding of the query
        "top_k"        = "50",
        "metric"       = "cosine"
    )
),
t AS (
    SELECT id, ROW_NUMBER() OVER (ORDER BY _score DESC) AS t_rank
    FROM full_text_search(
        "table"  = "lance_demo.`default`.news",
        "column" = "description",
        "query"  = "smartphone sales growth",
        "top_k"  = "50"
    )
),
fused AS (
    SELECT COALESCE(v.id, t.id) AS id,
           COALESCE(1.0/(60 + v_rank), 0) + COALESCE(1.0/(60 + t_rank), 0) AS rrf,
           v_rank, t_rank
    FROM v FULL OUTER JOIN t ON v.id = t.id
)
SELECT n.id, n.title, n.category, ROUND(f.rrf, 5) AS rrf_score, f.v_rank, f.t_rank
FROM fused f
JOIN lance_demo.`default`.news n ON n.id = f.id   -- join back for payload columns
ORDER BY f.rrf DESC
LIMIT 10;
```

Three things worth noticing:

1. **Both channels are Top-K scans over real Lance indexes** — the IVF_PQ
   vector index and the inverted FTS index — executed as distributed index
   segments across BEs (see part 1 for the `EXPLAIN` evidence).
2. **Fusion is just a `FULL OUTER JOIN`** on document id. You can see each
   hit's rank per channel (`v_rank`, `t_rank`) — the fusion is inspectable,
   not a black box.
3. **The join-back** to the base table for `title`/`category` rides on Lance
   two-phase reads: payload columns are fetched only for the final Top-K.

## The other case: when both channels agree

Hybrid isn't only for vocabulary mismatch. With an entity-rich query like
"NASA shuttle launch", both channels already find the right cluster — and
fusion does the right thing there too: documents ranking high on **both**
lists outrank any single-channel favorite.

```
| 17610 | NASA Aims for May Space Shuttle Launch   | vector #1  · bm25 #1 |
| 488   | NASA aims to launch shuttle in March     | vector #2  · bm25 #2 |
| 3412  | NASA's Return to Flight on Track         | vector #3  · bm25 #3 |
| 6217  | Air Force says shuttle spectators at risk| vector #8  · bm25 #4 |
```

Vector-only ranks the spectator-safety piece 8th; BM25-only ranks it 4th;
fusion splits the difference — a compromise ranking instead of an arbitrary
channel choice.

## Quality check: 6 fixed queries, human-labeled

Hand-picked examples are easy to cherry-pick, so the demo fixes a 6-query set,
runs all three modes, and scores Top-10 against human relevance labels (rules
and labels in `demo-scripts/recall_check.py` — reproducible):

| query | semantic P@10 | bm25 P@10 | hybrid P@10 |
|---|---|---|---|
| smartphone sales growth | 1.00 | 0.10 | 0.20 |
| NASA shuttle launch | 0.70 | 1.00 | 1.00 |
| stock market rally and corporate earnings | 0.90 | 1.00 | 1.00 |
| climate change summit | 0.90 | 1.00 | 1.00 |
| football championship final | 1.00 | 0.40 | 0.60 |
| hurricane damage insurance claims | 0.80 | 0.70 | 0.80 |
| **average** | **0.88** | **0.70** | **0.77** |

Read the table honestly:

- BM25 collapses twice — vocabulary mismatch (0.10) and term ambiguity
  ("football final" pulls in tennis and golf, 0.40). Hybrid rescues both from
  the cliff.
- But fusion is not a free win. On "smartphone", the semantic channel was
  perfect alone and got diluted to 0.20 by mediocre double-channel hits. RRF
  rewards documents present in **both** lists; a document that tops one
  channel and misses the other gets pushed down.
- So fusion is a hedge, not a strategy by itself: it bounds your worst case
  and taxes your best case. Whether to tilt the weights toward one channel
  depends on your query distribution — which is exactly why having the fusion
  written in SQL matters: weights, k, and filters are your variables.

## Add a business filter, still one statement

The vector channel supports `prefilter` (scalar predicate *before* candidate
selection — part 1 covered it). It composes with fusion: restrict the semantic
channel to `Sci/Tech`, keep BM25 global, fuse:

```sql
-- inside the vector_search() call:
"filter" = "category = 'Sci/Tech'",
"prefilter" = "true"
```

On "smartphone sales growth" this surfaces the two 2004 articles that *do*
contain the word "smartphone" — both Nokia stories — alongside the semantic
neighbors. Filters, fusion, and payloads in one round trip.

## "But the docs say Hybrid Search: Not supported"

True — the [Lance Catalog docs](https://doris.apache.org/docs/4.x/lakehouse/catalogs/lance-catalog/)
list hybrid search as not supported. Read that as: there is no built-in
`hybrid_search()` function that picks a fusion policy for you. What 4.2 does
provide is both search primitives as composable SQL table functions, and SQL
is itself the fusion layer. RRF today, weighted scores tomorrow
(`0.7 * (1 - _distance) + 0.3 * normalized_bm25`), per-channel filters,
different `top_k` per channel — all of it lives in your SQL, no engine
changes required.

## Try it

Same prerequisites as part 1 (Docker with ≥ 8 GB memory, `mysql` client, python3). If you already ran part 1, the only addition is one SQL file — minutes to finish. No accounts, no cost.

```bash
git clone https://github.com/ixzc/doris-lance-vector-search-demo.git   # or git pull
cd doris-lance-vector-search-demo
docker compose up -d fe be
docker compose up dataset-installer        # prebuilt dataset, ~30 s
mysql -h127.0.0.1 -P9030 -uroot -t < sql/01_create_catalog.sql
python3 demo-scripts/render_queries.py sql/03_hybrid_search.sql | mysql -h127.0.0.1 -P9030 -uroot -t
```

The web UI (http://localhost:8080 after `docker compose up -d demo-app`) has a
new **Hybrid** toggle next to Semantic / BM25 — each result shows which
channels ranked it:

<video src="../assets/hybrid-demo.mp4" controls></video>

## Closing

Hybrid search used to be an integration project: two engines, two APIs, and
application-side merge logic that only your team understands. On Doris 4.2 ×
Lance it's a `WITH` clause. RRF itself is a few lines of arithmetic; the real
saving is that both indexes sit on the same files, in the same engine, behind
one `ORDER BY`.

---

*Apache Doris 4.2.0 · Lance storage format 2.1 · pylance 12.0.0 ·
all-MiniLM-L6-v2. RRF k = 60. Lance integration is experimental in 4.2.
Part 1: [Doris 4.2 × Lance: Distributed Vector Search in Plain SQL](./article-en.md).*
