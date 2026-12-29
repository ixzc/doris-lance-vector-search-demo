"""Semantic search demo API: text -> embedding -> Doris vector_search()."""

import os
import time
from contextlib import asynccontextmanager

import mysql.connector
from fastapi import FastAPI, Query
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from sentence_transformers import SentenceTransformer

DORIS_HOST = os.environ.get("DORIS_HOST", "localhost")
DORIS_PORT = int(os.environ.get("DORIS_PORT", "9030"))
DORIS_USER = os.environ.get("DORIS_USER", "root")
DORIS_PASSWORD = os.environ.get("DORIS_PASSWORD", "")
MODEL_NAME = "sentence-transformers/all-MiniLM-L6-v2"

model = None


@asynccontextmanager
async def lifespan(app: FastAPI):
    global model
    model = SentenceTransformer(MODEL_NAME)
    yield


app = FastAPI(title="Doris + Lance Semantic Search", lifespan=lifespan)


def doris_conn():
    return mysql.connector.connect(
        host=DORIS_HOST,
        port=DORIS_PORT,
        user=DORIS_USER,
        password=DORIS_PASSWORD,
        connection_timeout=10,
    )


def vector_literal(vec) -> str:
    return "[" + ",".join(f"{float(x):.6f}" for x in vec) + "]"


def display_sql(sql: str, vec: str | None = None) -> str:
    """SQL shown in the UI 'View SQL' panel: full statement, vector truncated."""
    if vec:
        head = ",".join(vec[1:-1].split(",")[:6])
        sql = sql.replace(vec, f"[{head}, …  # 384 dims]")
    return " ".join(sql.split())


@app.get("/api/health")
def health():
    try:
        conn = doris_conn()
        cur = conn.cursor()
        cur.execute("SELECT COUNT(*) FROM lance_demo.`default`.news")
        rows = cur.fetchone()[0]
        conn.close()
        return {"ok": True, "documents": rows}
    except Exception as e:  # noqa: BLE001 - surface the cause in the demo UI
        return JSONResponse({"ok": False, "error": str(e)}, status_code=503)


@app.get("/api/search")
def search(
    q: str = Query(..., min_length=1, max_length=500),
    category: str | None = Query(None),
    top_k: int = Query(10, ge=1, le=100),
):
    t0 = time.perf_counter()
    vec = vector_literal(model.encode(q, normalize_embeddings=True))
    embed_ms = (time.perf_counter() - t0) * 1000

    filters = []
    if category and category != "All":
        safe = category.replace("'", "''")
        filters.append(f"category = '{safe}'")
    filter_clause = " AND ".join(filters)

    params = [
        '"table" = "lance_demo.`default`.news"',
        '"column" = "embedding"',
        f'"query_vector" = "{vec}"',
        f'"top_k" = "{top_k}"',
        '"metric" = "cosine"',
        '"use_index" = "true"',
    ]
    if filter_clause:
        params.append(f'"filter" = "{filter_clause}"')
        params.append('"prefilter" = "true"')

    sql = (
        "SELECT id, title, category, _distance FROM vector_search("
        + ", ".join(params)
        + ") ORDER BY _distance ASC"
    )

    t1 = time.perf_counter()
    conn = doris_conn()
    cur = conn.cursor()
    cur.execute(sql)
    results = [
        {"id": r[0], "title": r[1], "category": r[2], "distance": round(float(r[3]), 4)}
        for r in cur.fetchall()
    ]
    conn.close()
    search_ms = (time.perf_counter() - t1) * 1000

    return {
        "query": q,
        "category": category or "All",
        "embed_ms": round(embed_ms, 1),
        "search_ms": round(search_ms, 1),
        "count": len(results),
        "results": results,
        "sql": display_sql(sql, vec),
    }


@app.get("/api/fulltext")
def fulltext(q: str = Query(..., min_length=1, max_length=200), top_k: int = Query(10, ge=1, le=100)):
    safe = q.replace('"', '\\"')
    sql = (
        'SELECT id, title, category, _score FROM full_text_search('
        '"table" = "lance_demo.`default`.news", '
        '"column" = "description", '
        f'"query" = "{safe}", '
        f'"top_k" = "{top_k}") ORDER BY _score DESC'
    )
    t0 = time.perf_counter()
    conn = doris_conn()
    cur = conn.cursor()
    cur.execute(sql)
    results = [
        {"id": r[0], "title": r[1], "category": r[2], "score": round(float(r[3]), 3)}
        for r in cur.fetchall()
    ]
    conn.close()
    return {
        "query": q,
        "search_ms": round((time.perf_counter() - t0) * 1000, 1),
        "count": len(results),
        "results": results,
        "sql": display_sql(sql),
    }


@app.get("/api/hybrid")
def hybrid(
    q: str = Query(..., min_length=1, max_length=500),
    category: str | None = Query(None),
    top_k: int = Query(10, ge=1, le=100),
    rrf_k: int = Query(60, ge=1, le=1000),
):
    """RRF fusion of vector_search() and full_text_search() in one statement."""
    t0 = time.perf_counter()
    vec = vector_literal(model.encode(q, normalize_embeddings=True))
    embed_ms = (time.perf_counter() - t0) * 1000

    v_params = [
        '"table" = "lance_demo.`default`.news"',
        '"column" = "embedding"',
        f'"query_vector" = "{vec}"',
        '"top_k" = "50"',
        '"metric" = "cosine"',
    ]
    if category and category != "All":
        safe = category.replace("'", "''")
        v_params.append(f'"filter" = "category = \'{safe}\'"')
        v_params.append('"prefilter" = "true"')

    safe_q = q.replace('"', '\\"')
    t_params = [
        '"table" = "lance_demo.`default`.news"',
        '"column" = "description"',
        f'"query" = "{safe_q}"',
        '"top_k" = "50"',
    ]

    sql = f"""
    WITH v AS (
        SELECT id, ROW_NUMBER() OVER (ORDER BY _distance ASC) AS v_rank
        FROM vector_search({", ".join(v_params)})
    ),
    t AS (
        SELECT id, ROW_NUMBER() OVER (ORDER BY _score DESC) AS t_rank
        FROM full_text_search({", ".join(t_params)})
    ),
    fused AS (
        SELECT COALESCE(v.id, t.id) AS id,
               COALESCE(1.0 / ({rrf_k} + v_rank), 0) + COALESCE(1.0 / ({rrf_k} + t_rank), 0) AS rrf,
               v_rank, t_rank
        FROM v FULL OUTER JOIN t ON v.id = t.id
    )
    SELECT n.id, n.title, n.category, f.rrf, f.v_rank, f.t_rank
    FROM fused f
    JOIN lance_demo.`default`.news n ON n.id = f.id
    {f"WHERE n.category = '{category}'" if category and category != "All" else ""}
    ORDER BY f.rrf DESC
    LIMIT {top_k}
    """

    t1 = time.perf_counter()
    conn = doris_conn()
    cur = conn.cursor()
    cur.execute(sql)
    results = [
        {
            "id": r[0],
            "title": r[1],
            "category": r[2],
            "rrf": round(float(r[3]), 5),
            "v_rank": r[4],
            "t_rank": r[5],
        }
        for r in cur.fetchall()
    ]
    conn.close()

    return {
        "query": q,
        "category": category or "All",
        "rrf_k": rrf_k,
        "embed_ms": round(embed_ms, 1),
        "search_ms": round((time.perf_counter() - t1) * 1000, 1),
        "count": len(results),
        "results": results,
        "sql": display_sql(sql, vec),
    }


@app.get("/")
def index():
    return FileResponse("static/index.html")


app.mount("/static", StaticFiles(directory="static"), name="static")
