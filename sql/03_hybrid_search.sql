-- ============================================================================
-- Hybrid search: vector + BM25 fused with RRF, in one SQL statement.
-- Follow-up to 02_demo_queries.sql. Same dataset, same indexes — nothing new
-- to build; the fusion is pure SQL over the two search TVFs.
--
-- Vector placeholders (@VEC_SMARTPHONE@, @VEC_NASA@) are 384-dim MiniLM
-- embeddings of the same query strings, from sql/query_vectors.json.
-- Render with: python3 demo-scripts/render_queries.py sql/03_hybrid_search.sql
-- ============================================================================

-- ---------------------------------------------------------------------------
-- Demo query A: "smartphone sales growth"
-- The corpus is 2004-era AG News — the word "smartphone" barely exists yet.
-- This is the classic vocabulary-mismatch case where keyword search fails.
-- ---------------------------------------------------------------------------

-- A1. Vector channel alone: finds the right neighborhood
--     (Nokia / mobile phone market stories), even though none of them
--     contain the word "smartphone".
SELECT id, LEFT(title, 72) AS title, ROUND(_distance, 4) AS dist
FROM vector_search(
    "table"        = "lance_demo.`default`.news",
    "column"       = "embedding",
    "query_vector" = "@VEC_SMARTPHONE@",
    "top_k"        = "8",
    "metric"       = "cosine"
)
ORDER BY _distance ASC;

-- A2. BM25 channel alone: keyword-literal hits on "sales growth" —
--     Wal-Mart, Oracle, Unilever. Topically wrong. The best answer
--     (id 6322, the mobile phone market story) never appears at all.
SELECT id, LEFT(title, 72) AS title, ROUND(_score, 2) AS score
FROM full_text_search(
    "table"  = "lance_demo.`default`.news",
    "column" = "description",
    "query"  = "smartphone sales growth",
    "top_k"  = "8"
)
ORDER BY _score DESC;

-- A3. Hybrid: fuse both channels with Reciprocal Rank Fusion (RRF).
--     rrf_score = 1/(k + vector_rank) + 1/(k + bm25_rank), k = 60.
--     Items strong on BOTH channels rise; single-channel hits survive.
WITH v AS (
    SELECT id, ROW_NUMBER() OVER (ORDER BY _distance ASC) AS v_rank
    FROM vector_search(
        "table"        = "lance_demo.`default`.news",
        "column"       = "embedding",
        "query_vector" = "@VEC_SMARTPHONE@",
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
           COALESCE(1.0 / (60 + v_rank), 0) + COALESCE(1.0 / (60 + t_rank), 0) AS rrf,
           v_rank, t_rank
    FROM v FULL OUTER JOIN t ON v.id = t.id
)
SELECT n.id, LEFT(n.title, 60) AS title, n.category,
       ROUND(f.rrf, 5) AS rrf_score, f.v_rank, f.t_rank
FROM fused f
JOIN lance_demo.`default`.news n ON n.id = f.id
ORDER BY f.rrf DESC
LIMIT 10;

-- ---------------------------------------------------------------------------
-- Demo query B: "NASA shuttle launch"
-- The entity-heavy case: BM25 nails the literal matches, vector adds
-- semantic coverage (private spaceflight, launch delays). Hybrid keeps
-- keyword precision AND semantic breadth.
-- ---------------------------------------------------------------------------
WITH v AS (
    SELECT id, ROW_NUMBER() OVER (ORDER BY _distance ASC) AS v_rank
    FROM vector_search(
        "table"        = "lance_demo.`default`.news",
        "column"       = "embedding",
        "query_vector" = "@VEC_NASA@",
        "top_k"        = "50",
        "metric"       = "cosine"
    )
),
t AS (
    SELECT id, ROW_NUMBER() OVER (ORDER BY _score DESC) AS t_rank
    FROM full_text_search(
        "table"  = "lance_demo.`default`.news",
        "column" = "description",
        "query"  = "NASA shuttle launch",
        "top_k"  = "50"
    )
),
fused AS (
    SELECT COALESCE(v.id, t.id) AS id,
           COALESCE(1.0 / (60 + v_rank), 0) + COALESCE(1.0 / (60 + t_rank), 0) AS rrf,
           v_rank, t_rank
    FROM v FULL OUTER JOIN t ON v.id = t.id
)
SELECT n.id, LEFT(n.title, 60) AS title,
       ROUND(f.rrf, 5) AS rrf_score, f.v_rank, f.t_rank
FROM fused f
JOIN lance_demo.`default`.news n ON n.id = f.id
ORDER BY f.rrf DESC
LIMIT 10;

-- ---------------------------------------------------------------------------
-- Bonus: hybrid + scalar prefilter (business context in one shot).
-- Same fusion, but both channels are restricted to Sci/Tech first.
-- ---------------------------------------------------------------------------
WITH v AS (
    SELECT id, ROW_NUMBER() OVER (ORDER BY _distance ASC) AS v_rank
    FROM vector_search(
        "table"        = "lance_demo.`default`.news",
        "column"       = "embedding",
        "query_vector" = "@VEC_SMARTPHONE@",
        "top_k"        = "50",
        "metric"       = "cosine",
        "filter"       = "category = 'Sci/Tech'",
        "prefilter"    = "true"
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
           COALESCE(1.0 / (60 + v.v_rank), 0) + COALESCE(1.0 / (60 + t.t_rank), 0) AS rrf
    FROM v FULL OUTER JOIN t ON v.id = t.id
)
SELECT n.id, LEFT(n.title, 60) AS title, n.category,
       ROUND(f.rrf, 5) AS rrf_score
FROM fused f
JOIN lance_demo.`default`.news n ON n.id = f.id
ORDER BY f.rrf DESC
LIMIT 10;
