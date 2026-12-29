#!/usr/bin/env python3
"""Search-quality comparison: Semantic vs BM25 vs Hybrid (RRF).

Runs a fixed 6-query set against the demo API and reports Precision@10 per
mode. Relevance labels are HUMAN annotations (see LABELS below; labeler and
date recorded), made on the prebuilt golden dataset — rerun against the same
dataset to reproduce the numbers in docs/demo-design.md.

Usage:
    python3 demo-scripts/recall_check.py collect          # print hits for labeling
    python3 demo-scripts/recall_check.py                  # compute P@10 table
    APP_URL=http://localhost:9030 ...                     # custom app URL
"""

import json
import os
import sys
import urllib.parse
import urllib.request

APP_URL = os.environ.get("APP_URL", "http://localhost:8080")
TOP_K = 10

# (display text sent to BOTH channels, vector key in sql/query_vectors.json)
QUERIES = [
    ("smartphone sales growth", "VEC_SMARTPHONE"),
    ("NASA shuttle launch", "VEC_NASA"),
    ("stock market rally and corporate earnings", "VEC_MARKET"),
    ("climate change summit", "VEC_CLIMATE"),
    ("football championship final", "VEC_FOOTBALL"),
    ("hurricane damage insurance claims", "VEC_HURRICANE"),
]

# Human relevance labels, annotated by Darren on 2026-12-30 against the
# golden dataset (release v1.0.0). A doc is relevant if a user issuing the
# query would plausibly consider it a good answer (topic-level judgment).
# Format: {query_text: {doc_id: 1 relevant / 0 not}}
LABELS = {
    "smartphone sales growth": {
        6322: 1, 13494: 1, 8256: 1, 8997: 1, 14643: 1, 9667: 1, 13355: 1,
        283: 1, 11449: 1, 1513: 1, 2447: 1,
        19664: 0, 9832: 0, 16850: 0, 2111: 0, 12484: 0, 2841: 0, 8293: 0,
        14727: 0, 12055: 0, 17872: 0, 720: 0, 695: 0,
    },
    "NASA shuttle launch": {
        17610: 1, 488: 1, 3412: 1, 1843: 1, 17919: 1, 10631: 1, 6217: 1,
        5630: 1, 18191: 1, 16034: 1, 16520: 1, 7398: 1,
        13740: 0, 9749: 0, 11980: 0,
    },
    "stock market rally and corporate earnings": {
        1765: 1, 18828: 1, 14042: 1, 10525: 1, 8527: 1, 2969: 1, 5369: 1,
        17691: 1, 4669: 1, 19517: 1, 19100: 1, 9197: 1, 10875: 1, 18015: 1,
        18663: 1, 16553: 1, 11811: 1,
        9569: 0,
    },
    "climate change summit": {
        18637: 1, 13111: 1, 18654: 1, 5294: 1, 5656: 1, 749: 1, 10546: 1,
        9229: 1, 13801: 1, 18306: 1, 293: 1, 14957: 1, 14158: 1, 9103: 1,
        10613: 1, 2278: 1, 13225: 1, 11843: 1,
        4860: 0,
    },
    "football championship final": {
        593: 1, 6121: 1, 12007: 1, 16600: 1, 10373: 1, 936: 1, 7271: 1,
        12615: 1, 10287: 1, 19987: 1, 12764: 1, 4332: 1, 8523: 1,
        5429: 0, 5818: 0, 3545: 0, 6093: 0, 2179: 0, 14869: 0,
    },
    "hurricane damage insurance claims": {
        16156: 1, 16241: 1, 4506: 1, 13825: 1, 9081: 1, 3171: 1, 18272: 1,
        13211: 1,
        18102: 0, 13017: 0, 946: 0, 8180: 0, 3238: 0,
    },
}


def fetch(path, params):
    url = f"{APP_URL}{path}?{urllib.parse.urlencode(params)}"
    with urllib.request.urlopen(url, timeout=60) as r:
        return json.load(r)


def collect():
    out = {}
    for text, _ in QUERIES:
        modes = {
            "semantic": fetch("/api/search", {"q": text, "top_k": TOP_K})["results"],
            "bm25": fetch("/api/fulltext", {"q": text, "top_k": TOP_K})["results"],
            "hybrid": fetch("/api/hybrid", {"q": text, "top_k": TOP_K})["results"],
        }
        out[text] = modes
        print(f"\n### {text}")
        seen = {}
        for mode, hits in modes.items():
            for h in hits:
                seen.setdefault(h["id"], h["title"])
        for did, title in seen.items():
            print(f"  {did}\t{title[:90]}")
    return out


def report():
    labels = LABELS
    rows = []
    totals = {m: [] for m in ("semantic", "bm25", "hybrid")}
    for text, _ in QUERIES:
        row = [text]
        for mode, path in (("semantic", "/api/search"), ("bm25", "/api/fulltext"), ("hybrid", "/api/hybrid")):
            hits = fetch(path, {"q": text, "top_k": TOP_K})["results"]
            qlabels = labels.get(text, {})
            labeled = [h for h in hits if h["id"] in qlabels]
            if len(labeled) < len(hits):
                missing = [h["id"] for h in hits if h["id"] not in qlabels]
                raise SystemExit(f"unlabeled ids for '{text}': {missing} — run `collect` and update LABELS")
            p = sum(qlabels[h["id"]] for h in hits) / len(hits) if hits else 0
            totals[mode].append(p)
            row.append(f"{p:.2f}")
        rows.append(row)
    rows.append(["**average**"] + [f"{sum(v)/len(v):.2f}" for v in totals.values()])
    print("| query | semantic P@10 | bm25 P@10 | hybrid P@10 |")
    print("|---|---|---|---|")
    for r in rows:
        print(f"| {r[0]} | {r[1]} | {r[2]} | {r[3]} |")


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "collect":
        collect()
    else:
        report()
