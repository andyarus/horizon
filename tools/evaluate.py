"""Release metrics on an annotated set. Never use labels for retrieval."""

import argparse
import asyncio
import json
import re
import statistics
import time
from pathlib import Path

from app.retrieval import retrieve
from app.store import bundled


def score(case, result, chunks):
    ids = result["selected"]
    gold = set(case["expected"])
    top = result["ranked"][:5]
    refs = set(map(int, re.findall(r"\[(\d+)\]", result["summary"])))
    supported = refs == set(range(1, len(ids) + 1)) and all(i in chunks for i in ids)
    evidence = " ".join(chunks.get(i, "") for i in ids)
    exact = set(ids) == gold and all(s in evidence for s in case["contains"])
    return {
        "status_ok": case["status"] == result["status"],
        "sources_ok": exact,
        "links_ok": supported,
        "recall": len(set(top) & gold) / len(gold) if gold else None,
        "rr": next((1 / i for i, key in enumerate(top, 1) if key in gold), 0)
        if gold
        else None,
        "refusal": not gold,
    }


async def evaluate(hybrid=False, cases=None):
    if cases is None:
        cases = bundled("questions")
    docs = bundled("corpus")
    chunks = {c["id"]: c["text"] for d in docs for c in d["chunks"]}
    if hybrid:
        from app import inference

        await inference.index(docs, evaluation=True)
    rows = []
    for case in cases:
        t = time.perf_counter()
        q = case["question"]
        dense = await inference.search(q, evaluation=True) if hybrid else None
        result = retrieve(q, docs, dense)
        ms = round(1000 * (time.perf_counter() - t), 2)
        rows.append(
            dict(question=q, result=result, ms=ms, **score(case, result, chunks))
        )
    positive = [r for r in rows if not r["refusal"]]
    negative = [r for r in rows if r["refusal"]]
    durations = [r["ms"] for r in rows]
    stats = {
        "profile": "bge-m3 + Qdrant + BM25" if hybrid else "BM25 + character trigrams",
        "n": len(rows),
        "answerable": len(positive),
        "recall_at_5": round(statistics.mean(r["recall"] for r in positive), 4),
        "mrr_at_5": round(statistics.mean(r["rr"] for r in positive), 4),
        "correct_status": sum(r["status_ok"] for r in rows),
        "exact_sources": sum(r["sources_ok"] for r in rows),
        "valid_links": sum(r["links_ok"] for r in rows),
        "refused": sum(r["status_ok"] and r["sources_ok"] for r in negative),
        "unanswerable": len(negative),
        "median_ms": round(statistics.median(durations), 2),
        "p95_ms": round(
            statistics.quantiles(durations, n=20, method="inclusive")[18], 2
        ),
    }
    return {"stats": stats, "queries": rows}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument(
        "--challenge", action="store_true", help="Use the extra regression set"
    )
    p.add_argument("--check", action="store_true")
    p.add_argument(
        "--hybrid",
        action="store_true",
        help="Build or reuse the dedicated horizon_eval_dense test index.",
    )
    p.add_argument("--output", type=Path)
    args = p.parse_args()
    report = asyncio.run(
        evaluate(args.hybrid, bundled("challenge" if args.challenge else "questions"))
    )
    stats = report["stats"]
    print(json.dumps(stats, ensure_ascii=False, indent=2))
    if args.output:
        args.output.parent.mkdir(exist_ok=True, parents=True)
        args.output.write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
    for row in report["queries"]:
        if not all(row[k] for k in ("sources_ok", "status_ok", "links_ok")):
            print(row["question"], row["result"])
    if args.check and (
        stats["recall_at_5"] < 0.85
        or stats["refused"] != stats["unanswerable"]
        or any(
            stats[k] != stats["n"]
            for k in ("correct_status", "exact_sources", "valid_links")
        )
    ):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
