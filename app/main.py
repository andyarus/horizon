"""Local HTTP application. No external accounts or remote storage."""

import asyncio
import hashlib
import os
from contextlib import asynccontextmanager, suppress
from urllib.parse import quote, urlsplit

from fastapi import FastAPI, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from pydantic import BaseModel, ConfigDict, Field

from app.engine import Engine, feedback
from app.ingest import MAX_BYTES, ingest
from app.store import DATA, ROOT, Store, bundled

DIST = ROOT / "web/dist"


class Query(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    question: str = Field(min_length=2, max_length=600, pattern=r"^[^\x00]+$")


class Rating(BaseModel):
    vote: int = Field(strict=True, ge=-1, le=1)


async def maintain(engine):
    while engine.full:
        await engine.sync()
        await asyncio.sleep(30)


@asynccontextmanager
async def lifespan(app):
    store = Store()
    docs = await asyncio.to_thread(store.initialize)
    app.state.store = store
    app.state.engine = engine = Engine(
        docs, os.getenv("HORIZON_MODE", "light") == "full"
    )
    app.state.upload_lock = asyncio.Lock()
    app.state.initial_lock = asyncio.Lock()
    app.state.examples = [row["question"] for row in bundled("questions")]
    app.state.seed_hashes = {
        hashlib.sha256((DATA / "originals" / d["file"]).read_bytes()).hexdigest()
        for d in bundled("corpus")
    }
    task = asyncio.create_task(maintain(engine))
    try:
        yield
    finally:
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task


app = FastAPI(title="Горизонт", version="1.0.0", lifespan=lifespan, redoc_url=None)


@app.middleware("http")
async def local_only(request: Request, call_next):
    origin = request.headers.get("origin")
    if (
        request.method not in ("GET", "HEAD")
        and origin
        and urlsplit(origin).netloc != request.headers.get("host")
    ):
        return JSONResponse(
            {"detail": "Ожидается запрос со страницы приложения."}, status_code=403
        )
    if request.url.path == "/api/documents" and request.method == "POST":
        length = request.headers.get("content-length", "")
        if not length.isdigit() or int(length) > MAX_BYTES + 65536:
            return JSONResponse(
                {"detail": "Проверьте размер файла. Лимит 10 МиБ."}, status_code=413
            )
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    if request.url.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"
    return response


@app.get("/api/health")
async def health():
    engine = app.state.engine
    return {
        "status": "ok",
        "mode": "full" if engine.full else "light",
        "indexed": engine.indexed,
        "documents": len(engine.docs),
    }


@app.get("/metrics", include_in_schema=False)
async def metrics():
    return Response(generate_latest(), headers={"Content-Type": CONTENT_TYPE_LATEST})


@app.get("/api/state")
async def state():
    async with app.state.initial_lock:
        history = await asyncio.to_thread(app.state.store.history)
        if not history:
            initial = await app.state.engine.ask(app.state.examples[0], use_model=False)
            await asyncio.to_thread(app.state.store.save, initial)
            history = [initial]
    return {
        "docs": app.state.engine.docs,
        "examples": app.state.examples,
        "history": history,
        "initial": history[0],
        "live": True,
    }


@app.post("/api/ask")
async def ask(body: Query):
    answer = await app.state.engine.ask(body.question)
    await asyncio.to_thread(app.state.store.save, answer)
    return answer


@app.put("/api/history/{answer_id}/feedback")
async def rate(answer_id: str, body: Rating):
    if not await asyncio.to_thread(app.state.store.feedback, answer_id, body.vote):
        raise HTTPException(404, "Запрос не найден.")
    feedback.labels(str(body.vote)).inc()
    return {"vote": body.vote}


@app.post("/api/documents", status_code=201)
async def upload(file: UploadFile):
    async with app.state.upload_lock:
        data = await file.read(MAX_BYTES + 1)
        if len(data) > MAX_BYTES:
            raise HTTPException(413, "Лимит загрузки 10 МиБ.")
        digest = hashlib.sha256(data).hexdigest()
        if digest in app.state.seed_hashes or any(
            d["id"] == "up-" + digest for d in app.state.engine.docs
        ):
            raise HTTPException(409, "Этот документ уже есть в базе.")
        try:
            doc = await asyncio.to_thread(ingest, file.filename or "", data)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        if not await asyncio.to_thread(app.state.store.add, doc, data):
            raise HTTPException(409, "Этот документ уже есть в базе.")
        app.state.engine.append(doc)
        return doc


@app.get("/api/documents/{doc_id}/original")
async def original(doc_id: str):
    doc = next((d for d in app.state.engine.docs if d["id"] == doc_id), None)
    if not doc:
        raise HTTPException(404, "Документ не найден.")
    is_pdf = doc["file"].lower().endswith(".pdf")
    disposition = "inline" if is_pdf and not doc_id.startswith("up-") else "attachment"
    return Response(
        await asyncio.to_thread(app.state.store.original, doc_id),
        media_type="application/pdf" if is_pdf else "application/octet-stream",
        headers={
            "Content-Disposition": f"{disposition}; filename*=UTF-8''{quote(doc['file'], safe='')}"
        },
    )


@app.get("/index.html", include_in_schema=False)
@app.get("/", include_in_schema=False)
async def index():
    if not (DIST / "index.html").is_file():
        return JSONResponse(
            {"info": "Соберите интерфейс по инструкции README.", "api": "/docs"}
        )
    content = (DIST / "index.html").read_text(encoding="utf-8")
    return HTMLResponse(
        content.replace("<head>", '<head><meta name="horizon-api" content="local">', 1),
        headers={"Cache-Control": "no-cache"},
    )


if DIST.exists():
    app.mount("/", StaticFiles(directory=str(DIST)), name="web")
