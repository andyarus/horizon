"""Measure raw rankers independently and against the complete reranking pipeline."""

import argparse
import asyncio
import json
from pathlib import Path
from statistics import mean

from app import inference
from app.retrieval import _bm25, _index, _normalize, _terms, retrieve
from app.store import bundled


def rank_scores(gold, found):
    top = found[:5]
    positions = [1 / i for i, x in enumerate(top, 1) if x in gold]
    return {
        "recall": len(gold.intersection(top)) / len(gold),
        "rr": max(positions, default=0),
    }


async def compare():
    docs = bundled("corpus")
    rows = _index(docs)
    await inference.index(docs, evaluation=True)
    results = []
    for case in bundled("questions") + bundled("challenge"):
        if not case["expected"]:
            continue
        q = case["question"]
        lex = _bm25(set(_terms(_normalize(q))), rows)
        dense = await inference.search(q, evaluation=True)
        fused = {}
        for ranking in [lex, dense]:
            for i, key in enumerate(ranking, 1):
                fused[key] = fused.get(key, 0) + 1 / (60 + i)
        rankings = {
            "bm25": lex,
            "bge_m3": dense,
            "rrf": sorted(fused, key=fused.get, reverse=True),
            "light": retrieve(q, docs)["ranked"],
            "hybrid": retrieve(q, docs, dense)["ranked"],
        }
        results.append(
            {
                "question": q,
                "gold": case["expected"],
                "ranking": {k: v[:5] for k, v in rankings.items()},
            }
        )
    metrics = {}
    for key in results[0]["ranking"]:
        scores = [rank_scores(set(r["gold"]), r["ranking"][key]) for r in results]
        metrics[key] = {
            field: round(mean(s[field] for s in scores), 4)
            for field in ["recall", "rr"]
        }
    return {"n": len(results), "metrics": metrics, "results": results}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path)
    output = parser.parse_args().output
    result = asyncio.run(compare())
    print(json.dumps(result["metrics"], indent=2))
    if output:
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(
            json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
