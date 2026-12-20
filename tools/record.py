"""Generate review candidates from synthetic sources only. No publishing or uploads."""

import argparse
import asyncio
import json
import os
from pathlib import Path

from app import inference
from app.retrieval import retrieve
from app.store import bundled


async def record(indices: list[int]) -> dict:
    """Match the browser's source selection, ask the live model, reject invalid output."""
    docs = bundled("corpus")
    cases = bundled("questions")
    chunks = {chunk["id"]: chunk["text"] for doc in docs for chunk in doc["chunks"]}
    results = {}
    for i in dict.fromkeys(indices):
        if not 0 <= i < len(cases):
            raise ValueError(f"Нет вопроса с индексом {i}")
        question = cases[i]["question"]
        result = retrieve(question, docs)
        if result["status"] != "answer" or not result["selected"]:
            raise ValueError(f"Вопрос {i} не допускает генерации")
        quotes = [chunks[key] for key in result["selected"]]
        reply = await inference.generate(question, quotes)
        if not reply:
            raise ValueError(f"Ответ на вопрос {i} отклонён при проверке")
        print(f"{i}. {question}\n{reply}", flush=True)
        results[question] = {
            "model": os.getenv("LLM_MODEL", "qwen3:4b"),
            "summary": reply,
            "selected": result["selected"],
        }
    return results


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--indexes",
        nargs="+",
        type=int,
        default=[25, 28, 29, 16, 18],
        help="Zero-based indexes in data/questions.json",
    )
    parser.add_argument("--output", type=Path, default=Path("recorded.review.json"))
    args = parser.parse_args()
    if args.output.exists():
        parser.error("Для проверки укажите новое имя файла")
    results = asyncio.run(record(args.indexes))
    with args.output.open("x", encoding="utf-8") as out:
        json.dump(results, out, ensure_ascii=False, indent=2)
        out.write("\n")
    print(f"Сверьте {args.output} с источниками до переноса в data/recorded.json.")


if __name__ == "__main__":
    main()
