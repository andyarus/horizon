"""Bounded document ingestion. Nothing is written to disk by a parser."""
from __future__ import annotations

import hashlib
import io
import json
import re
import subprocess
import sys
import unicodedata
import zipfile
from datetime import UTC, datetime
from pathlib import Path

MAX_BYTES = 10 * 1024**2
MAX_UNPACKED = 32 * 1024**2
MAX_CHARS = 600_000
MAX_CHUNKS = 1_500
CHUNK_SIZE = 900
MAX_PAGES = 150
FORMATS = {"pdf": "PDF", "docx": "DOCX", "txt": "Текст", "md": "Markdown"}
INVALID = "Не удалось прочитать документ. Проверьте его формат и целостность."
LIMIT = "Документ слишком сложный. Разделите его на несколько файлов."
EMPTY = "Нет доступного текста. Для скана нужен PDF с текстовым слоем."


class _Rejected(ValueError):
    """Only messages raised by the application may be shown to the user."""


def _clean(value: str | None) -> str:
    text = unicodedata.normalize("NFC", value or "")
    text = re.sub(r"[\x00-\x08\x0e-\x1f\x7f-\x9f\xad\u200b-\u200f\u202a-\u202e\u2060-\u206f\ufeff]", "", text)
    return " ".join(text.split())


class _Blocks:
    """Collect paragraphs and tables without crossing source locations."""
    def __init__(self) -> None:
        self.title = ""
        self.created = ""
        self.section = "Основной текст"
        self.chunks: list[dict] = []
        self.length = 0

    def add(self, page: int, text: str, table: list[list[str]] | None = None) -> None:
        if not text:
            return
        self.length += len(text)
        if self.length > MAX_CHARS or len(self.chunks) >= MAX_CHUNKS:
            raise _Rejected(LIMIT)
        chunk = {"page": page, "section": self.section, "text": text}
        if table:
            chunk["table"] = table
        self.chunks.append(chunk)

    def heading(self, text: str) -> None:
        if clean := _clean(text):
            self.section = clean[:160]
            self.title = self.title or clean[:140]

    def paragraph(self, page: int, text: str) -> None:
        text = _clean(text)
        if len(text) > MAX_CHARS:
            raise _Rejected(LIMIT)
        start = 0
        while len(text) - start > CHUNK_SIZE:
            window = text[start:start + CHUNK_SIZE]
            split = max(window.rfind(sign) for sign in (". ", "! ", "? "))
            if split < CHUNK_SIZE // 2:
                split = window.rfind(" ")
            start_next = start + (split + 1 if split > 0 else CHUNK_SIZE)
            self.add(page, text[start:start_next].strip())
            start = start_next
        self.add(page, text[start:].strip())

    def table(self, page: int, rows: list[list[str | None]]) -> None:
        if len(rows) > 1000 or any(len(row) > 40 for row in rows):
            raise _Rejected(LIMIT)
        matrix = [[_clean(cell) for cell in row] for row in rows]
        matrix = [row for row in matrix if any(row)]
        if not matrix:
            return
        # Retain column labels on each group of rows. Never split a value in half.
        group: list[list[str]] = []
        lines: list[str] = []
        for row in matrix:
            line = " | ".join(row)
            if len(line) > CHUNK_SIZE:
                raise _Rejected(LIMIT)
            if len(group) > 1 and sum(map(len, lines)) + len(line) + len(lines) > CHUNK_SIZE:
                self.add(page, "\n".join(lines), group)
                group, lines = group[:1], lines[:1]
            if lines and len(lines[0]) + len(line) + 1 > CHUNK_SIZE:
                raise _Rejected(LIMIT)
            group.append(row)
            lines.append(line)
        self.add(page, "\n".join(lines), group)


def _pdf(raw: bytes, out: _Blocks) -> None:
    import pdfplumber

    if not raw.startswith(b"%PDF-") or b"%%EOF" not in raw[-2048:]:
        raise _Rejected(INVALID)
    with pdfplumber.open(io.BytesIO(raw)) as pdf:
        if len(pdf.pages) > MAX_PAGES:
            raise _Rejected(LIMIT)
        if (title := pdf.metadata.get("Title")) and str(title).casefold() != "untitled":
            out.title = _clean(title)[:140]
        created = str(pdf.metadata.get("CreationDate") or "")
        if match := re.match(r"(?:D:)?(\d{8})", created):
            try:
                out.created = datetime.strptime(match[1], "%Y%m%d").date().isoformat()
            except ValueError:
                pass
        for number, page in enumerate(pdf.pages, 1):
            before = len(out.chunks)
            if len(page.chars) > 60_000 or len(page.edges) > 3000:
                raise _Rejected(LIMIT)
            tables = [table for table in page.find_tables() if len(table.rows) > 1]
            if len(tables) > 50:
                raise _Rejected(LIMIT)

            def outside_tables(obj: dict, boxes=tuple(t.bbox for t in tables)) -> bool:
                x = (obj["x0"] + obj["x1"]) / 2
                y = (obj["top"] + obj["bottom"]) / 2
                return all(not (left <= x < right and top <= y < bottom)
                           for left, top, right, bottom in boxes)

            lines = page.filter(outside_tables).extract_text_lines()
            items = [(line["top"], line, None) for line in lines]
            items.extend((table.bbox[1], None, table) for table in tables)
            parts: list[str] = []
            prev_end = 0.0
            for top, line, table in sorted(items, key=lambda item: item[0]):
                if table is not None:
                    out.paragraph(number, " ".join(parts))
                    parts.clear()
                    out.table(number, table.extract())
                    continue
                text = line["text"]
                size = line["chars"][0]["size"]
                emphasis = size >= 14 or "bold" in line["chars"][0]["fontname"].lower()
                header = (len(text) < 130 and emphasis and not _MEASURE.search(text.lower())
                          and not text.endswith("."))
                if header or top - prev_end > max(4, size * 0.65):
                    out.paragraph(number, " ".join(parts))
                    parts.clear()
                if header:
                    out.heading(text)
                else:
                    parts.append(text)
                prev_end = line["bottom"]
            out.paragraph(number, " ".join(parts))
            if before == len(out.chunks) and lines:
                # A one-line note or a page composed entirely in large type.
                out.paragraph(number, " ".join(line["text"] for line in lines))
            page.close()


def _validate_docx(raw: bytes) -> None:
    from lxml import etree

    if not raw.startswith(b"PK\x03\x04"):
        raise _Rejected(INVALID)
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        names = archive.namelist()
        if not {"[Content_Types].xml", "word/document.xml", "_rels/.rels"} <= set(names):
            raise _Rejected(INVALID)
        if len(names) > 512 or len(set(names)) != len(names):
            raise _Rejected(LIMIT)
        total = 0
        for part in archive.infolist():
            name = part.filename.lower()
            total += part.file_size
            if total > MAX_UNPACKED or part.file_size > 250 * max(part.compress_size, 1):
                raise _Rejected(LIMIT)
            if (part.flag_bits & 1 or "\\" in name
                    or ".." in name.split("/") or "vbaproject" in name
                    or name.startswith(("/", "word/embeddings/", "word/activex/"))):
                raise _Rejected(INVALID)
            if not name.endswith((".xml", ".rels")):
                continue
            xml = archive.read(part)
            parser = etree.XMLParser(resolve_entities=False, load_dtd=False, no_network=True)
            root = etree.fromstring(xml, parser)
            if root.getroottree().docinfo.doctype or b"macroEnabled" in xml:
                raise _Rejected(INVALID)
            if name.endswith(".rels"):
                for rel in root:
                    if (rel.get("TargetMode") == "External"
                            and not rel.get("Type", "").endswith("/hyperlink")):
                        raise _Rejected(INVALID)


def _docx(raw: bytes, out: _Blocks) -> None:
    from docx import Document
    from docx.table import Table

    _validate_docx(raw)
    doc = Document(io.BytesIO(raw))
    out.title = _clean(doc.core_properties.title)[:140]
    if stamp := doc.core_properties.created:
        out.created = stamp.date().isoformat()
    for number, item in enumerate(doc.iter_inner_content(), 1):
        if isinstance(item, Table):
            if len(item.rows) > 1000 or len(item.columns) > 40:
                raise _Rejected(LIMIT)
            out.table(number, [[cell.text for cell in row.cells] for row in item.rows])
        elif item.style and item.style.name.lower().startswith(("title", "heading", "заголовок")):
            out.heading(item.text)
        else:
            out.paragraph(number, item.text)


def _plain(raw: bytes, out: _Blocks, markdown: bool) -> None:
    if raw.startswith((b"%PDF-", b"PK\x03\x04")):
        raise _Rejected(INVALID)
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise _Rejected("Сохраните текстовый документ в кодировке UTF-8.") from None
    if re.search(r"[\x00-\x08\x0b\x0e-\x1f\x7f-\x9f]", text):
        raise _Rejected(INVALID)
    if len(text) > MAX_CHARS:
        raise _Rejected(LIMIT)
    lines = text.splitlines()
    i = 0
    while i < len(lines):
        line = lines[i].strip()
        i += 1
        if markdown and re.match(r"^#{1,6}\s", line):
            out.heading(line.lstrip("# "))
        elif (markdown and "|" in line and i < len(lines) and "|" in lines[i]
              and re.fullmatch(r"[\s|:\-]+", lines[i]) and "---" in lines[i]):
            first = i
            rows = [line.strip("|").split("|")]
            i += 1
            while i < len(lines) and "|" in lines[i]:
                rows.append(lines[i].strip().strip("|").split("|"))
                i += 1
            out.table(first, rows)
        else:
            out.paragraph(i, line)


def _worker(suffix: str) -> None:
    if sys.platform.startswith("linux"):
        import resource

        resource.setrlimit(resource.RLIMIT_AS, (768 * 1024**2,) * 2)
        resource.setrlimit(resource.RLIMIT_CPU, (12, 12))
    out = _Blocks()
    try:
        raw = sys.stdin.buffer.read(MAX_BYTES + 1)
        {"pdf": _pdf, "docx": _docx}[suffix](raw, out)
        result = {"title": out.title, "created": out.created, "chunks": out.chunks}
    except _Rejected as exc:
        result = {"error": str(exc)}
    sys.stdout.buffer.write(json.dumps(result, ensure_ascii=False).encode("utf-8"))


def _extract(raw: bytes, suffix: str) -> tuple[str, str, list[dict]]:
    if suffix in ("md", "txt"):
        out = _Blocks()
        _plain(raw, out, suffix == "md")
        return out.title, out.created, out.chunks
    # Do not install a preexec_fn in the multithreaded ASGI process.
    try:
        proc = subprocess.run(
            [sys.executable, "-I", str(Path(__file__).resolve()), suffix],
            input=raw, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=18, check=False,
        )
        if proc.returncode != 0:
            raise _Rejected(LIMIT if proc.returncode < 0 else INVALID)
        parsed = json.loads(proc.stdout)
    except subprocess.TimeoutExpired:
        raise _Rejected(LIMIT) from None
    except (OSError, json.JSONDecodeError, UnicodeError):
        raise _Rejected(INVALID) from None
    if "error" in parsed:
        raise _Rejected(parsed["error"])
    return parsed["title"], parsed["created"], parsed["chunks"]


_METRICS = {
    "предел устьевого давления": ("Предел устьевого давления", "МПа"),
    "устьевое давление": ("Устьевое давление", "МПа"),
    "пластовое давление": ("Пластовое давление", "МПа"),
    "дебит жидкости": ("Дебит жидкости", "м³/сут"),
    "пластовая температура": ("Пластовая температура", "°C"),
    "обводненность": ("Обводнённость", "%"),
    "пористость": ("Пористость", "%"),
    "эффективная толщина пласта": ("Эффективная толщина пласта", "м"),
    "проницаемость": ("Проницаемость", "мД"),
    "верхний предел измерений": ("Верхний предел измерений", "МПа"),
    "продолжительность работ": ("Продолжительность работ", "мин"),
    "класс точности": ("Класс точности", ""),
}
_WELL = re.compile(r"\bскв(?:ажин[аыеу])?\.?\s*№?\s*(\d{1,7})(?![\w-])")
_MEASURE = re.compile(r"(?<![\d.,+-])(\d{1,6}(?:[,.]\d{1,5})?)\s*(мпа|м[³3]/сут|°[сc]|%|мд|мин|м)(?!\w)")
_DATE = re.compile(r"\b(\d{4}-\d\d-\d\d|\d\d\.\d\d\.\d{4})\b")


def _fact(text: str) -> dict | None:
    """Conservative annotation of one explicit observation in a single phrase."""
    text = text.lower().replace("ё", "е")
    wells = _WELL.findall(text)
    measures = _MEASURE.findall(text)
    dates = _DATE.findall(text)
    metrics = [name for name in _METRICS if name in text]
    if len(wells) != 1 or len(metrics) != 1:
        return None
    metric, unit = _METRICS[metrics[0]]
    values = _WELL.sub("объект", _DATE.sub("дата", text))
    if re.search(
        r"[!?<>≤≥≈±−]|\b(не|до|около|выше|ниже|более|менее|примерно)\b"
        r"|\d\s*(?:[-–—…]|\.\.|и|или)\s*\d",
        values,
    ):
        return None
    if not unit and not measures and (
        match := re.search(r"(?:составляет|—|:)\s*(\d{1,2}(?:[,.]\d{1,3})?)\.?$", text)
    ):
        measures = [(match[1], "")]
    if len(measures) != 1:
        return None
    value, actual = measures[0]
    if actual.replace("3", "³").replace("°с", "°c") != unit.lower():
        return None
    at = ""
    if dates and metric != "Предел устьевого давления":
        if len(dates) != 1:
            return None
        fmt = "%Y-%m-%d" if "-" in dates[0] else "%d.%m.%Y"
        try:
            at = datetime.strptime(dates[0], fmt).date().isoformat()
        except ValueError:
            return None
    return {"well": wells[0], "metric": metric, "value": value, "unit": unit, "at": at}


def ingest(filename: str, raw: bytes) -> dict:
    """Parse one upload, rejecting unsupported or suspicious material atomically."""
    from app.retrieval import is_suspicious

    if not raw:
        raise _Rejected(EMPTY)
    if len(raw) > MAX_BYTES:
        raise _Rejected("Размер файла превышает 10 МиБ.")
    stem, _, suffix = filename.replace("\\", "/").rsplit("/", 1)[-1].rpartition(".")
    suffix = suffix.lower()
    if not stem or suffix not in FORMATS:
        raise _Rejected("Поддерживаются PDF, DOCX, TXT и MD.")
    stem = re.sub(r"[^\w() -]", "_", _clean(stem))[:90].strip(" _") or "Документ"
    title, created, chunks = _extract(raw, suffix)
    if not chunks or not any(re.search(r"\w", ch["text"]) for ch in chunks):
        raise _Rejected(EMPTY)
    # Include both metadata and adjacent blocks to catch instructions split across lines.
    body = "\n".join(ch["text"] for ch in chunks)
    with_headings = "\n".join(f"{ch['section']} {ch['text']}" for ch in chunks)
    if any(is_suspicious(s) for s in (stem, title, body, with_headings)):
        raise _Rejected("Обнаружены подозрительные инструкции. Документ не добавлен.")
    digest = hashlib.sha256(raw).hexdigest()
    doc_id = "up-" + digest
    for idx, chunk in enumerate(chunks, 1):
        chunk["id"] = f"{doc_id}-{idx}"
        if "table" not in chunk and (fact := _fact(chunk["text"])):
            chunk["fact"] = fact
    return {
        "id": doc_id, "title": title or stem, "code": f"ЗГ-{digest[:8].upper()}",
        "kind": FORMATS[suffix], "date": created or datetime.now(UTC).date().isoformat(),
        "date_source": "metadata" if created else "upload",
        "revision": "1", "status": "current", "file": f"{stem}.{suffix}", "chunks": chunks,
    }


if __name__ == "__main__":
    _worker(sys.argv[1])
