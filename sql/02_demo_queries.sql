-- ============================================================================
-- Doris 4.2 + Lance vector search demo queries.
--
-- Vector placeholders (@VEC_SPACE@, @VEC_MARKET@, @VEC_FOOTBALL@) stand for
-- 384-dim MiniLM embeddings of:
--   @VEC_SPACE@    "space exploration and rocket launches"
--   @VEC_MARKET@   "stock market rally and corporate earnings"
--   @VEC_FOOTBALL@ "football championship final"
-- Render a runnable script with: demo-scripts/render_queries.py
-- ============================================================================

-- 1) Plain Top-10 semantic search over 20k news articles ----------------------
SELECT id, title, category, _distance
FROM vector_search(
    "table"        = "lance_demo.`default`.news",
    "column"       = "embedding",
    "query_vector" = "@VEC_SPACE@",
    "top_k"        = "10",
    "metric"       = "cosine"
)
ORDER BY _distance ASC;

-- 2) Same search, but restricted to Sci/Tech BEFORE candidate selection ------
--    prefilter=true pushes the scalar predicate into Lance before ANN search,
--    so you still get a full Top-K inside the filtered subset.
SELECT id, title, category, _distance
FROM vector_search(
    "table"        = "lance_demo.`default`.news",
    "column"       = "embedding",
    "query_vector" = "@VEC_SPACE@",
    "top_k"        = "10",
    "metric"       = "cosine",
    "filter"       = "category = 'Sci/Tech'",
    "prefilter"    = "true"
)
ORDER BY _distance ASC;

-- 3) Prove the ANN index is used: look for lanceSearchIndexSegments -----------
EXPLAIN
SELECT id, title, _distance
FROM vector_search(
    "table"        = "lance_demo.`default`.news",
    "column"       = "embedding",
    "query_vector" = "@VEC_SPACE@",
    "top_k"        = "10",
    "metric"       = "cosine",
    "use_index"    = "true"
)
ORDER BY _distance ASC;

-- 4) Retrieval + analytics in ONE statement -----------------------------------
--    Search results behave like a table: join them with a Doris internal
--    dimension table and aggregate, no data movement required.
CREATE DATABASE IF NOT EXISTS internal.demo_meta;
CREATE TABLE IF NOT EXISTS internal.demo_meta.category_desk (
    category VARCHAR(32) NOT NULL,
    desk     VARCHAR(64) NOT NULL,
    editor   VARCHAR(64) NOT NULL
)
UNIQUE KEY(category)
DISTRIBUTED BY HASH(category) BUCKETS 1
PROPERTIES ("replication_num" = "1");

INSERT INTO internal.demo_meta.category_desk VALUES
    ('World',    'International Desk', 'Amara'),
    ('Sports',   'Sports Desk',        'Diego'),
    ('Business', 'Finance Desk',       'Priya'),
    ('Sci/Tech', 'Technology Desk',    'Kenji');

WITH candidates AS (
    SELECT id, title, category, _distance
    FROM vector_search(
        "table"        = "lance_demo.`default`.news",
        "column"       = "embedding",
        "query_vector" = "@VEC_MARKET@",
        "top_k"        = "50",
        "metric"       = "cosine"
    )
)
SELECT d.desk,
       d.editor,
       COUNT(*)                AS hits,
       ROUND(AVG(c._distance), 4) AS avg_distance
FROM candidates c
JOIN internal.demo_meta.category_desk d ON d.category = c.category
GROUP BY d.desk, d.editor
ORDER BY hits DESC;

-- 5) BM25 full-text search reusing the Lance FTS inverted index ---------------
SELECT id, title, category, _score
FROM full_text_search(
    "table"  = "lance_demo.`default`.news",
    "column" = "description",
    "query"  = "climate change summit",
    "top_k"  = "10"
)
ORDER BY _score DESC;

-- 6) Phrase query (requires the FTS index built with token positions) --------
SELECT id, title, _score
FROM full_text_search(
    "table"  = "lance_demo.`default`.news",
    "column" = "description",
    "query"  = "\"world cup\"",
    "top_k"  = "10"
)
ORDER BY _score DESC;

-- 7) Ordinary OLAP scan straight against the Lance dataset --------------------
--    No search at all: column pruning + predicate pushdown + parallel fragments.
SELECT category, COUNT(*) AS articles
FROM lance_demo.`default`.news
GROUP BY category
ORDER BY articles DESC;
