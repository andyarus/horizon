import asyncio

import pytest
from fastapi.testclient import TestClient

from app import inference
from app.engine import Engine
from app.main import app
from app.store import bundled


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setenv("SQLITE_PATH", str(tmp_path / "test.db"))
    monkeypatch.setenv("HORIZON_MODE", "light")


def test_history_feedback_persist_across_restarter(workspace):
    with TestClient(app) as c:
        first = c.get("/api/state").json()
        assert first["initial"]["status"] == "conflict"
        assert len(first["history"]) == 1
        assert c.get("/api/health").json()["documents"] == len(first["docs"])
        answer = c.post("/api/ask", json={"question": first["examples"][1]}).json()
        assert answer["mode"] == "extract" and "1,4 МПа" in answer["summary"]
        url = f"/api/history/{answer['id']}/feedback"
        assert c.put(url, json={"vote": 1}).json() == {"vote": 1}
        assert c.put(url, json={"vote": 2}).status_code == 422
        assert c.put(url, json={"vote": True}).status_code == 422
        assert (
            c.put("/api/history/missing/feedback", json={"vote": 1}).status_code == 404
        )
        assert "horizon_feedback_total" in c.get("/metrics").text
        assert answer["question"] not in c.get("/metrics").text
    with TestClient(app) as c:
        state = c.get("/api/state").json()
        assert state["history"][0]["vote"] == 1 and len(state["history"]) == 2
        assert c.put(url, json={"vote": 0}).is_success


def test_ingest_search_duplicates_and_isolation(workspace):
    from tools.export_demo import build

    with TestClient(app) as c:
        data = "Опытный участок Лазурный. Координатор проекта — Нина Павловна.".encode()
        files = {"file": ("группа.txt", data, "text/plain")}
        r = c.post("/api/documents", files=files)
        assert r.status_code == 201, r.text
        doc = r.json()
        assert c.post("/api/documents", files=files).status_code == 409
        assert c.get("/api/documents/" + doc["id"] + "/original").content == data
        answer = c.post("/api/ask", json={"question": "Координатор проекта?"}).json()
        assert answer["selected"] == [doc["chunks"][0]["id"]]
        assert "Нина Павловна" in answer["summary"]
        assert "Павловна" not in str(build())
        assert c.get("/api/documents/unknown/original").status_code == 404
        d = c.get("/api/state").json()["docs"][0]
        r = c.get(f"/api/documents/{d['id']}/original")
        assert (
            c.post(
                "/api/documents", files={"file": ("copy.pdf", r.content)}
            ).status_code
            == 409
        )


def test_incorrect_upload_and_input(workspace):
    with TestClient(app) as c:
        assert (
            c.post("/api/documents", files={"file": ("fake.pdf", b"bad")}).status_code
            == 422
        )
        assert (
            c.post("/api/documents", files={"file": ("a.exe", b"test")}).status_code
            == 422
        )
        assert (
            c.post(
                "/api/documents", files={"file": ("a.txt", b"1" * 10_600_000)}
            ).status_code
            == 413
        )
        for q in ["   ", "?", "x" * 601, "а\x00б"]:
            assert c.post("/api/ask", json={"question": q}).status_code == 422
        assert (
            c.post(
                "/api/ask",
                headers={"origin": "https://other.invalid"},
                json={"question": "test"},
            ).status_code
            == 403
        )


def test_fallback_on_outage_and_moderated_generation(monkeypatch):
    calls = []

    async def failure(*args):
        raise TimeoutError()

    async def fake(q, quotes):
        calls.append(quotes)
        return quotes[0] + " [1]."

    async def scenario():
        engine = Engine(bundled("corpus"), True)
        monkeypatch.setattr(inference, "index", failure)
        monkeypatch.setattr(inference, "search", failure)
        monkeypatch.setattr(inference, "generate", failure)
        await engine.sync()
        assert not engine.indexed
        engine.indexed = True
        prompts = [c["question"] for c in bundled("questions")]
        assert (await engine.ask(prompts[23]))["mode"] == "extract"
        monkeypatch.setattr(inference, "generate", fake)
        for i in (0, 2, 3):
            assert (await engine.ask(prompts[i]))["mode"] == "extract"
        assert not calls
        assert (await engine.ask(prompts[23]))["mode"] == "llm"
        assert len(calls) == 1

    asyncio.run(scenario())
