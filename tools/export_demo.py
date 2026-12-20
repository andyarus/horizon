"""Build a standalone snapshot, explicitly allowlisting only the synthetic seed."""

import base64
import json
from pathlib import Path

from app.retrieval import retrieve
from app.store import DATA, ROOT, bundled


def build():
    docs = bundled("corpus")
    answers = []
    records = DATA / "recorded.json"
    generated = (
        json.loads(records.read_text(encoding="utf-8")) if records.exists() else {}
    )
    for case in bundled("questions"):
        question = case["question"]
        result = retrieve(question, docs)
        result.update(question=question, mode="extract")
        recorded = generated.get(question)
        if (
            recorded
            and result["selected"] == recorded["selected"]
            and result["status"] == "answer"
        ):
            result.update(
                mode="recorded", model=recorded["model"], summary=recorded["summary"]
            )
        answers.append(result)
    files = {
        doc["id"]: base64.b64encode(
            (DATA / "originals" / doc["file"]).read_bytes()
        ).decode()
        for doc in docs
    }
    return {"docs": docs, "answers": answers, "files": files}


if __name__ == "__main__":
    output: Path = ROOT / "web/src/demo.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(
        json.dumps(build(), ensure_ascii=False, separators=(",", ":")), encoding="utf-8"
    )
    print("web/src/demo.json", output.stat().st_size, "bytes")
