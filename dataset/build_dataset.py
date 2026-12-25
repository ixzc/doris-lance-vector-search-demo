"""Build a Lance dataset for the Doris 4.2 vector search demo.

Pipeline: AG News (20k sample) -> MiniLM-L6-v2 embeddings -> Lance 2.1 dataset
with an IVF_PQ vector index, a scalar label index, and an FTS inverted index.

The dataset is written to a shared Docker volume that the Doris FE/BE containers
mount at /data/lance. Doris 4.2.0 reads Lance storage format 0.1/2.0/2.1/2.2 —
we pin the stable 2.1 writer format explicitly.
"""

import os

import lance
import pyarrow as pa
from datasets import load_dataset
from sentence_transformers import SentenceTransformer

WAREHOUSE = os.environ.get("LANC_WAREHOUSE", "/data/lance/warehouse")
DATASET_NAME = os.environ.get("LANC_DATASET", "news")
SAMPLE_SIZE = int(os.environ.get("SAMPLE_SIZE", "20000"))
EMBED_MODEL = "sentence-transformers/all-MiniLM-L6-v2"
EMBED_DIM = 384

CATEGORIES = {0: "World", 1: "Sports", 2: "Business", 3: "Sci/Tech"}

# AG News ships with HTML-escaped entities; clean the common ones for display.
_ENTITIES = [
    ("#39;", "'"),
    ("#36;", "$"),
    ("&quot;", '"'),
    ("&lt;", "<"),
    ("&gt;", ">"),
    ("&amp;", "&"),
]


def clean(text):
    for src, dst in _ENTITIES:
        text = text.replace(src, dst)
    return " ".join(text.split())


def shorten(text, limit=120):
    """Truncate at a word boundary so the UI never shows half a word."""
    text = text.strip()
    if len(text) <= limit:
        return text
    return text[:limit].rsplit(" ", 1)[0].rstrip(",;:")


def load_ag_news():
    ds = load_dataset("fancyzhx/ag_news", split="train")
    ds = ds.shuffle(seed=42).select(range(SAMPLE_SIZE))
    rows = []
    for i, rec in enumerate(ds):
        text = clean(rec["text"])
        # AG News has a single "text" field; use the first sentence-ish chunk as
        # the title so the demo UI has a short headline to render.
        head, _, _ = text.partition(" - ")
        title = shorten(head) or shorten(text)
        rows.append(
            {
                "id": i,
                "title": title,
                "description": text,
                "category": CATEGORIES[rec["label"]],
            }
        )
    return rows


def write_lance(rows, vecs):
    os.makedirs(WAREHOUSE, exist_ok=True)
    uri = os.path.join(WAREHOUSE, f"{DATASET_NAME}.lance")
    schema = pa.schema(
        [
            pa.field("id", pa.int64()),
            pa.field("title", pa.string()),
            pa.field("description", pa.string()),
            pa.field("category", pa.string()),
            pa.field("embedding", pa.list_(pa.float32(), EMBED_DIM)),
        ]
    )
    table = pa.Table.from_pylist(
        [
            {**r, "embedding": vecs[i].tolist()}
            for i, r in enumerate(rows)
        ],
        schema=schema,
    )
    # data_storage_version 2.1 = stable format readable by Doris 4.2.0
    ds = lance.write_dataset(table, uri, mode="overwrite", data_storage_version="2.1")
    print(f"wrote {ds.count_rows()} rows to {uri}")
    return ds


def build_indexes(ds):
    # Vector ANN index (IVF_PQ). num_sub_vectors must divide 384.
    # metric must match the metric used in Doris vector_search().
    ds.create_index(
        "embedding",
        index_type="IVF_PQ",
        metric="cosine",
        num_partitions=128,
        num_sub_vectors=96,
        replace=True,
    )
    print("vector index IVF_PQ created")
    # Scalar index for prefilter demos (BTree suits a low-cardinality string column).
    ds.create_scalar_index("category", "BTREE", replace=True)
    print("scalar index BTREE created")
    # BM25 full-text index with token positions (enables phrase queries).
    ds.create_scalar_index("description", "FTS", with_position=True, replace=True)
    print("FTS inverted index created")
    ds.checkout_latest()
    return ds


DEMO_QUERIES = {
    "VEC_SPACE": "space exploration and rocket launches",
    "VEC_MARKET": "stock market rally and corporate earnings",
    "VEC_FOOTBALL": "football championship final",
}


def write_query_vectors(model):
    """Precompute the demo query vectors used by sql/02_demo_queries.sql."""
    import json

    out = os.path.join(os.path.dirname(WAREHOUSE), "query_vectors.json")
    vectors = {
        key: [round(float(x), 6) for x in model.encode(text, normalize_embeddings=True)]
        for key, text in DEMO_QUERIES.items()
    }
    with open(out, "w") as f:
        json.dump(vectors, f)
    print(f"wrote {len(vectors)} demo query vectors to {out}")


def maybe_use_prebuilt():
    """Fast path: extract the shipped, pre-indexed dataset.

    Guarantees every reader queries the exact same bytes (and sees the exact
    same Top-K numbers) as the article/videos. Set REBUILD=1 to regenerate
    from scratch instead.
    """
    tarball = "/build/prebuilt/news.lance.tar.gz"
    vectors = "/build/prebuilt/query_vectors.json"
    if os.environ.get("REBUILD") == "1" or not os.path.exists(tarball):
        return False
    import shutil
    import tarfile

    dest = os.path.dirname(WAREHOUSE)
    os.makedirs(WAREHOUSE, exist_ok=True)
    with tarfile.open(tarball) as tf:
        tf.extractall(dest, filter="data")
    shutil.copy(vectors, os.path.join(dest, "query_vectors.json"))
    print(f"extracted prebuilt dataset from {tarball} (REBUILD=1 to regenerate)")
    return True


def main():
    if maybe_use_prebuilt():
        return
    # Deterministic embeddings: same machine + same image -> bit-identical
    # vectors across rebuilds, so demo outputs are reproducible.
    os.environ["TOKENIZERS_PARALLELISM"] = "false"
    import torch

    torch.manual_seed(42)
    torch.set_num_threads(1)
    torch.use_deterministic_algorithms(True, warn_only=True)

    rows = load_ag_news()
    print(f"loaded {len(rows)} AG News rows")
    model = SentenceTransformer(EMBED_MODEL)
    # Cache embeddings in the shared volume so re-runs (e.g. index tweaks)
    # skip the expensive encode step.
    import numpy as np

    cache_dir = os.path.join(os.path.dirname(WAREHOUSE), ".embed_cache")
    cache = os.path.join(cache_dir, f"emb_{SAMPLE_SIZE}_v2.npy")
    if os.path.exists(cache):
        vecs = np.load(cache)
        print(f"reused cached embeddings from {cache}")
    else:
        corpus = [f"{r['title']}. {r['description'][:512]}" for r in rows]
        vecs = model.encode(
            corpus, batch_size=256, show_progress_bar=True, normalize_embeddings=True
        )
        os.makedirs(cache_dir, exist_ok=True)
        np.save(cache, vecs)
    ds = write_lance(rows, vecs)
    ds = build_indexes(ds)
    ds.optimize.compact_files()
    write_query_vectors(model)
    print("done")


if __name__ == "__main__":
    main()
