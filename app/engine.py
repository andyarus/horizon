"""The retrieval decision and citation order are independent of free-form generation."""

import asyncio
import logging
import os
import time
import uuid
from datetime import UTC, datetime

import httpx
from prometheus_client import Counter, Gauge, Histogram

from app import inference
from app.retrieval import retrieve

MODEL_FAILURES = (
    httpx.HTTPError,
    TimeoutError,
    ValueError,
    KeyError,
    TypeError,
    IndexError,
    AttributeError,
)
log = logging.getLogger("horizon")
queries = Counter("horizon_queries", "Completed answers", ["status", "mode"])
duration = Histogram(
    "horizon_query_seconds",
    "Wall time including generation",
    buckets=(0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2, 5, 10, 30, 60, 120, 240),
)
feedback = Counter("horizon_feedback", "Submitted ratings", ["vote"])
ready = Gauge("horizon_index_ready", "Dense index synchronized with current corpus")
errors = Counter(
    "horizon_model_errors", "Unavailable or rejected model stages", ["stage"]
)


def failed(stage: str, exc: Exception) -> None:
    errors.labels(stage).inc()
    log.warning(
        "Stage %s failed (%s), using local extraction", stage, type(exc).__name__
    )


class Engine:
    def __init__(self, docs: list[dict], full: bool):
        self.docs = docs
        self.full = full
        self.indexed = False
        self.index_lock = asyncio.Lock()
        self.model_slot = asyncio.Semaphore(1)
        ready.set(0)

    async def sync(self) -> None:
        if not self.full:
            return
        async with self.index_lock:
            if self.indexed:
                return
            docs = self.docs
            try:
                await inference.index(docs)
                self.indexed = docs is self.docs
                ready.set(int(self.indexed))
            except MODEL_FAILURES as exc:
                failed("index", exc)

    def append(self, doc: dict) -> None:
        self.docs = [*self.docs, doc]
        self.indexed = False
        ready.set(0)

    async def ask(self, question: str, *, use_model: bool = True) -> dict:
        start = time.perf_counter()
        docs = self.docs
        dense = None
        if self.indexed:
            try:
                dense = await inference.search(question)
            except MODEL_FAILURES as exc:
                failed("search", exc)
                self.indexed = False
                ready.set(0)
        result = await asyncio.to_thread(retrieve, question, docs, dense)
        result["mode"] = "extract"
        result["retrieval"] = "hybrid" if dense else "local"
        # Never let a model arbitrate contradictions or bypass abstention.
        facts = {c["id"]: c.get("fact", {}) for d in docs for c in d["chunks"]}
        fields = {facts[i].get("metric") for i in result["selected"]}
        calculated = fields == {"Устьевое давление", "Предел устьевого давления"}
        if (
            self.full
            and use_model
            and not calculated
            and result["status"] == "answer"
            and result["selected"]
        ):
            texts = {c["id"]: c["text"] for d in docs for c in d["chunks"]}
            quotes = [texts[i] for i in result["selected"]]
            try:
                async with self.model_slot:
                    generated = await inference.generate(question, quotes)
                if generated:
                    result.update(
                        summary=generated,
                        mode="llm",
                        model=os.getenv("LLM_MODEL", "qwen3:4b"),
                    )
                else:
                    errors.labels("validation").inc()
            except MODEL_FAILURES as exc:
                failed("generation", exc)
        elapsed = time.perf_counter() - start
        queries.labels(result["status"], result["mode"]).inc()
        duration.observe(elapsed)
        return dict(
            result,
            id=uuid.uuid4().hex,
            question=question,
            vote=0,
            ms=round(elapsed * 1000, 1),
            created=datetime.now(UTC).isoformat(),
        )
