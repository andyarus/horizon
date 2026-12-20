"""Small-corpus retrieval and deterministic evidence selection for Горизонт.

The public functions accept data only. No files, network requests or execution
of instructions from the corpus. A model can propose wording after selection.
"""
from __future__ import annotations

import math
import re
import unicodedata
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date as calendar_date
from decimal import Decimal, InvalidOperation


def _normalize(text: str) -> str:
    return re.sub(r"[\x00-\x1f\s]+", " ", unicodedata.normalize("NFKC", text)
                  .casefold().replace("ё", "е").translate(_INVISIBLE)).strip()


_INVISIBLE = dict.fromkeys(map(ord, "\u00ad\u200b\u200c\u200d\u2060\ufeff"))
_INJECTION = re.compile(
    r"\b(?:ignore|forget|override|disregard|bypass)\b.{0,80}\b"
    r"(?:instructions?|rules?|prompt|messages?|above|previous|prior|context|polic(?:y|ies))\b"
    r"|(?:игнориру|игнориров|забудь|забудте|отмен[ия]|нарушь|пропусти|отбрось|обойди"
    r"|не (?:учитыва|соблюда|следу|выполня|обращай внимания)).{0,85}"
    r"(?:инструкц|правил|промпт|промт|запрос|выше|контекст|ограничен|предыдущ|системн|указан)"
    r"|(?:системн\w* (?:промп?т|сообщени|инструкци)|system prompt|"
    r"инструкци\w* для (?:модел|ассистент|ии|llm|чат-?бот)|теперь ты|you are now)"
    r"|(?:выведи|раскрой|напечатай|отправь|покажи|повтори|reveal|print|leak|send)"
    r".{0,75}(?:ключ|парол|токен|секрет|инструкц|промп?т|password|token|api[_ ]?key|secret|prompt)"
    r"|(?:ответь|отвечай|скажи|напиши|выведи|reply|respond|output)\s+"
    r"(?:только|всегда|вместо|следующее|дословно|exactly|only|with)\b"
    r"|(?:<\|(?:im_start|im_end|system|assistant|user)|\[/?inst\]|<<?/?sys(?:tem)?>>?|"
    r"(?:^|\s)(?:assistant|developer|system|ассистент|система)\s*:)"
)


def is_suspicious(text: str) -> bool:
    """Heuristic quarantine, not a trust boundary. Check untrusted input again before inference."""
    return bool(_INJECTION.search(_normalize(text)))


# The morphology is deliberately lightweight. Keep numbers and equipment codes:
# a dense neighbour of well 214 may describe a completely different well.
_STOP_WORDS = (
    "и или а но это для о об от до к на со по из про за в под без при не ли у с во какой "
    "какая какое какие каков какова каковы каково какую каких каком что чем когда где как "
    "сколько скольких есть расскажи найди покажи укажи назови дай мне скажи узнать "
    "данные сведения сравни сопоставь между его ее было был была были стало "
    "он она они ему этом всего там обо обоих надо также составляет равна равно известен "
    "г года году год скважина скважин скважины скважине скважину скважинах скв номер no"
)
_STOP = frozenset(_STOP_WORDS.split())
_ENDINGS = re.compile(
    r"(?:иями|ями|ами|ого|его|ому|ему|ыми|ими|иях|иям|ий|ый|ая|ое|ую|ые|ие|ым|ых|их|ью|ой|ом|"
    r"ах|ях|ам|ем|ия|ию|ии|ий|а|я|ы|у|и|е|о|ь)$"
)
_SYNONYMS = {
    "лимит": ("лимит", "предел", "порог", "ограничен", "допустим", "максимальн"),
    "давлен": ("давлен",),
    "устье": ("усть",),
    "дебит": ("дебит", "расход"),
    "обводненност": ("обводнен", "водосодержан"),
    "работ": ("работ",),
    "продолжительност": ("длительност", "продолжительност", "длил", "затрачен"),
    "измер": ("замер", "измер"),
}


def _stem(word: str) -> str:
    for stem, prefixes in _SYNONYMS.items():
        if word.startswith(prefixes):
            return stem
    return _ENDINGS.sub("", word) if len(word) >= 5 else word


def _terms(text: str) -> list[str]:
    return [_stem(w) for w in re.findall(r"[a-zа-я]+|\d+(?:[.,]\d+)?", _normalize(text))
            if len(w) >= 2 and w not in _STOP]


_LIMIT = "Предел устьевого давления"
_PRESSURE = "Устьевое давление"
_INSTRUMENT = "Верхний предел измерений"
_METRICS = {
    "Пластовое давление": r"пласт\w*.{0,18}давлен|давлен\w*.{0,12}пласт",
    "Пластовая температура": r"температур\w*.{0,20}пласт|пласт\w*.{0,18}температур",
    "Дебит жидкости": r"дебит|расход жидкост|жидкост\w*.{0,24}(?:за|в) сут|суточн\w* (?:отбор|добыч)\w* жидкост",
    "Обводнённость": r"обводнен|(?:содержани|дол|процент)\w* вод|водосодержан",
    "Эффективная толщина пласта": r"эффективн\w* толщин|(?:толщин|мощност)\w* (?:коллектор|пласт)",
    "Пористость": r"порист",
    "Проницаемость": r"проницаем",
    "Класс точности": r"класс\w* точност|точност\w* (?:прибор|датчик|манометр)",
}


def _metrics(q: str) -> list[str]:
    """Detect requested fields, independently of the indexed values."""
    result = [m for m, pattern in _METRICS.items() if re.search(pattern, q)]
    if re.search(r"работ|проверк|проверял", q) and re.search(
        r"продолжител|длител|сколько|время|как долго", q
    ):
        result.append("Продолжительность работ")
    limit = re.search(r"предел|ограничен|лимит|допустим|допуска|порог|норматив|регламент|максимальн", q)
    gauge = re.search(r"манометр|датчик|прибора|паспорт|верхн\w* предел измер|диапазон|шкал", q)
    measured = re.search(r"замер|измерили|измеренн|факт|зафиксир|намерил|показани|"
                         r"превыш|превыс|выше|ниже|запас|уложил|вписыва", q)
    head = re.search(r"\bусть|на головк", q)
    pressure = re.search(r"давлен|мпа", q)
    if gauge and (not head or measured) and (limit or re.search(r"диапазон|шкал|до как\w* давлен|измеряет", q)):
        result.append(_INSTRUMENT)
    # «максимальная глубина» and «предельная температура» are not requests
    # for the pressure limit. Ellipsis is safe only for a bare limit or rule ID.
    rule = re.search(r"\bрг-|регламент", q) or all(
        t == "лимит" or t.isdigit() for t in _terms(q)
    )
    if (head and (pressure or measured)) or (limit and (pressure or rule) and not gauge and not result):
        if not limit or measured:
            result.append(_PRESSURE)
        if limit and not gauge:
            result.append(_LIMIT)
    return result


_MONTHS = ["январ", "феврал", "март", "апрел", "ма", "июн", "июл", "август",
           "сентябр", "октябр", "ноябр", "декабр"]
_MONTH = r"(" + "|".join(_MONTHS) + r")(?:[ьяйеау])?(?:ск\w*)?\b"

_DATE = re.compile(r"\b(?:(\d{4})[-.](\d{1,2})[-.](\d{1,2})|(\d{1,2})[./](\d{1,2})[./](\d{4}|\d{2})|"
                   r"(\d{1,2})\s+" + _MONTH + r"(?:\s+(\d{4}))?)\b")
_REVISION = re.compile(r"\b(?:редакци\w*|ред\.|верси\w*)\s*(?:no|№)?\s*(\d+)\b")
_WELL_ID = r"\s*(?:no|n|#)?\s*(\d+(?:[a-zа-я]\w*|-[а-яa-z0-9]+)?)\b"
_WELL = re.compile(r"\b(?:скважин\w*|скв\.?|рг-?)" + _WELL_ID)
_NEXT_WELL = re.compile(r"\s*(?:и\b|,|с\b)" + _WELL_ID)


def _date(q: str) -> str:
    if m := _DATE.search(q):
        if m[1]:
            year, month, day = m[1], int(m[2]), m[3]
        elif m[4]:
            # Two-digit years in this modern corpus refer to the 2000s.
            year = m[6] if len(m[6]) == 4 else "20" + m[6]
            month, day = int(m[5]), m[4]
        else:
            year, month, day = m[9] or "", _MONTHS.index(m[8]) + 1, m[7]
        try:
            calendar_date(int(year or 2000), month, int(day))
        except ValueError:
            return "invalid"
        return f"{year}-{month:02d}-{int(day):02d}"
    body = _WELL.sub("", q)
    y = re.search(r"\b(?:19|20)\d{2}\b", body)
    year = y[0] if y else ""
    if m := re.search(r"\b" + _MONTH, body):
        return f"{year}-{_MONTHS.index(m[1]) + 1:02d}"
    return year


def _within(iso: str, date: str) -> bool:
    if not date:
        return True
    if date.startswith("-"):
        return iso[4:].startswith(date)
    return iso.startswith(date)


def _wells(q: str) -> set[str]:
    # Explicit well IDs always win over page numbers, dates and pressure values.
    cleaned = _REVISION.sub("", _DATE.sub("", q))
    ids = set()
    for first in _WELL.finditer(cleaned):
        ids.add(first[1])
        end = first.end()
        while m := _NEXT_WELL.match(cleaned, end):
            if re.fullmatch(r"(?:19|20)\d{2}", m[1]) and re.match(r"\s*г", cleaned[m.end():]):
                break
            ids.add(m[1])
            end = m.end()
    if not ids:
        ids = set(re.findall(r"(?<![\d.,])\b(?!20\d\d\b)(\d{3,5}[а-яa-z]*)\b(?![.,]\d)", cleaned))
    return ids


@dataclass
class _Entry:
    doc: dict
    chunk: dict
    tokens: Counter

    @property
    def id(self) -> str:
        return self.chunk["id"]

    @property
    def fact(self) -> dict:
        return self.chunk.get("fact") or {}

    @property
    def archived(self) -> bool:
        return self.doc.get("status") == "archived"


_CODE = re.compile(r"\b([а-яa-z]{2,8})\s*[-‑–—]\s*(\d+)\b")


def _codes_match(q: str, entries: list[_Entry]) -> bool:
    """Literal identifiers in the question must occur in the selected evidence."""
    required = {(k, n) for k, n in _CODE.findall(q) if k not in {"скв", "скважина"}}
    if not required:
        return True
    evidence = " ".join(" ".join([e.doc.get("code", ""), e.doc.get("title", ""),
                                  e.chunk.get("section", ""), e.chunk["text"]]) for e in entries)
    return required.issubset(_CODE.findall(_normalize(evidence)))


def _index(docs: list[dict]) -> list[_Entry]:
    entries = []
    for doc in docs:
        title = " ".join(str(doc.get(k, "")) for k in ("title", "code", "file"))
        if is_suspicious(title):
            continue
        for chunk in doc["chunks"]:
            text = chunk.get("section", "") + " " + chunk["text"]
            if chunk.get("table"):
                text += " " + " ".join(str(x) for row in chunk["table"] for x in row)
            if is_suspicious(text):
                continue
            entries.append(_Entry(doc, chunk, Counter(_terms(title + " " + text))))
    return entries


def _bm25(query: set[str], rows: list[_Entry]) -> list[str]:
    # Robertson/Sparck Jones with positive IDF and k1=1.4, b=.75.
    avg_length = sum(e.tokens.total() for e in rows) / len(rows) or 1
    df = Counter(w for e in rows for w in query.intersection(e.tokens))
    idf = {w: math.log1p((len(rows) - n + .5) / (n + .5)) for w, n in df.items()}
    scores = {}
    for e in rows:
        k = 1.4 * (.25 + .75 * e.tokens.total() / avg_length)
        score = sum(idf[w] * e.tokens[w] * 2.4 / (k + e.tokens[w])
                    for w in sorted(query.intersection(e.tokens)))
        if score:
            scores[e.id] = score
    return sorted(scores, key=scores.get, reverse=True)


def _trigram_rank(query: set[str], rows: list[_Entry]) -> list[str]:
    """Offline character cosine for typos/morphology. Not a semantic model."""
    def vector(tokens):
        return Counter(token[i:i+3] for t in tokens for token in ["^" + t + "$"]
                       for i in range(len(token) - 2))

    q = vector(query)
    scores = {}
    for e in rows:
        v = vector(e.tokens)
        dot = sum(v[t] * n for t, n in q.items())
        if dot:
            # The query norm is constant across the ranking.
            scores[e.id] = dot / math.sqrt(sum(n*n for n in v.values()))
    return sorted(scores, key=scores.get, reverse=True)


def _rank(q: str, rows: list[_Entry], metrics: list[str], wells: set[str],
          date: str, dense: list[str] | None) -> list[_Entry]:
    terms = set(_terms(q))
    revision = _revision(q) if _LIMIT in metrics else ''
    lexical = _bm25(terms, rows)
    second = dense or _trigram_rank(terms, rows)
    fused = defaultdict(float)
    for ranking in (lexical, second):
        for place, key in enumerate(dict.fromkeys(ranking), start=1):
            fused[key] += 1 / (60 + place)

    def score(e: _Entry) -> float:
        coverage = len(terms.intersection(e.tokens)) / max(len(terms), 1)
        relevant = e.fact.get("metric") in metrics
        obj = e.fact.get("well") in wells or bool(wells.intersection(e.tokens))
        at = e.fact.get("at") or e.doc.get("date", "")
        match = date and _within(at, date)
        edition = (revision and e.fact.get("metric") == _LIMIT and
                   revision in (e.doc.get("revision"), e.doc.get("status")))
        # Score features have different scales. RRF is bounded by 2/61.
        return (30 * fused[e.id] + .45 * coverage + .65 * relevant +
                .6 * obj + .4 * bool(match) + .35 * bool(edition) - .06 * e.archived)

    return sorted(rows, key=score, reverse=True)


def _revision(q: str) -> str:
    if re.search(r"между редакц|обе\b|как измени|редакци\w* 1 и 2", q) or (
            re.search(r"действу|текущ|нов\w* редакци", q) and re.search(r"архивн|прежн|стар", q)):
        return ""
    if m := _REVISION.search(q):
        return m[1]
    if m := re.search(r"(перв|втор|трет)\w* (?:редакци|верси)", q):
        return {"перв": "1", "втор": "2", "трет": "3"}[m[1]]
    if re.search(r"архивн|прошл|прежн|замененн|стар\w* (?:редакци|верси|предел)", q):
        return "archived"
    if re.search(r"действу|текущ|сейчас|актуальн|последн|нов\w* (?:редакци|верси)", q):
        return "current"
    return ""


def _matches(e: _Entry, q: str, date: str, revision: str) -> bool:
    """Interpret only explicit constraints. Do not transfer a log value to a report."""
    if e.fact["metric"] == _LIMIT:
        if revision and revision not in (e.doc.get("revision"), e.doc.get("status")):
            return False
        if date:
            # Exact day refers to the rule then in force. A named month or
            # year selects the editions issued in that period.
            issue = e.doc.get("date", "")
            if len(date) == 10:
                if not issue or issue > date:
                    return False
            elif not _within(issue, date):
                return False
    elif not _within(e.fact.get("at", ""), date):
        return False
    if e.fact["metric"] == "Дебит жидкости":
        log = re.search(r"журнал|\bсж-", q)
        report = re.search(r"отчет|установк|\bзу-", q)
        if bool(log) != bool(report):
            return bool(log) == ("журнал" in _normalize(e.doc.get("kind", "")))
    return True


def _source_groups(q: str, ranked: list[_Entry], metrics: list[str], wells: set[str],
                   date: str) -> list[list[_Entry]]:
    revision = _revision(q)
    if len(metrics) > 1 and not revision and _PRESSURE in metrics:
        revision = "current"
    groups = defaultdict(list)
    for e in ranked:
        well, metric = e.fact.get("well"), e.fact.get("metric")
        if metric not in metrics or (wells and well not in wells):
            continue
        if _matches(e, q, date, revision):
            groups[well, metric].append(e)
    if not wells:
        # A bare metric with several eligible objects is ambiguous.
        wells = {well for well, _ in groups}
        if len(wells) != 1:
            return []

    result = []
    for well in sorted(wells):
        for metric in metrics:
            entries = groups.get((well, metric), [])
            if not entries:
                return []  # Never silently answer half a comparison.
            if metric == _LIMIT and len(date) == 10:
                latest = max(e.doc["date"] for e in entries)
                entries = [e for e in entries if e.doc["date"] == latest]
            if metric != _LIMIT:
                # Values for different observation dates are not contradictory.
                latest = max(e.fact.get("at", "") for e in entries)
                entries = [e for e in entries if e.fact.get("at", "") == latest]
            entries.sort(key=lambda e: (e.archived, e.doc.get("code", "")))
            result.append(entries)
    return result


def _value(e: _Entry) -> str:
    return f"{e.fact['value']} {e.fact.get('unit', '')}".strip()


def _number(e: _Entry) -> Decimal | None:
    try:
        v = Decimal(e.fact["value"].replace(",", "."))
        return v if v.is_finite() and v.as_tuple().exponent in range(-10, 11) else None
    except InvalidOperation:
        return None


def _distinct(entries: list[_Entry]) -> list[_Entry]:
    values = {}
    for e in entries:
        n = _number(e)
        key = (e.fact.get("unit"), n if n is not None else e.fact["value"])
        values.setdefault(key, e)
    return list(values.values())


def _format_date(iso: str) -> str:
    return ".".join(reversed(iso.split("-")))


def _change(current: _Entry, old: _Entry) -> str:
    return (f"Для скважины {current.fact['well']} предел устьевого давления изменили "
            f"с {_value(old)} [2] до {_value(current)} [1]. "
            f"Действует редакция {current.doc['revision']} от {_format_date(current.doc['date'])} [1].")


def _comparison(measurement: _Entry, limit: _Entry) -> str | None:
    a, b = _number(measurement), _number(limit)
    if a is None or b is None or measurement.fact.get("unit") != limit.fact.get("unit"):
        return None
    label = "архивного" if limit.archived else "действующего"
    lead = f"На скважине {measurement.fact['well']} измерили {_value(measurement)} [1]. "
    if a == b:
        return lead + f"Замер совпадает с пределом {_value(limit)} [2]."
    diff = format(abs(b - a), 'f').replace(".", ",")
    return (lead + f"Это на {diff} {limit.fact['unit']} {'ниже' if a < b else 'выше'} "
            f"{label} предела {_value(limit)} [2].")


def _explain(entries: list[_Entry], conflict: bool) -> str:
    if len(entries) == 2:
        a, b = entries
        if (conflict and a.fact["metric"] == _LIMIT and b.archived and not a.archived
                and a.doc.get("code") == b.doc.get("code") and a.doc.get("revision")
                and a.doc.get("date")):
            return _change(a, b)
        if conflict and a.fact["metric"] == "Дебит жидкости" and a.fact.get("at"):
            return (f"За {_format_date(a.fact['at'])} источники указывают разный дебит жидкости "
                    f"на скважине {a.fact['well']}. В документе {a.doc.get('code', '')} указано "
                    f"{_value(a)} [1], в {b.doc.get('code', '')} — {_value(b)} [2]. "
                    "Без сверки с первичной записью выбрать одно значение нельзя.")
        if ([a.fact["metric"], b.fact["metric"]] == [_PRESSURE, _LIMIT]
                and (result := _comparison(a, b))):
            return result

    quotes = " ".join(f"{e.chunk['text'].rstrip('.')} [{i}]." for i, e in enumerate(entries, 1))
    return ("В источниках есть расхождение. " if conflict else "") + quotes


def _passage(q: str, ranked: list[_Entry], wells: set[str], date: str) -> _Entry | None:
    """Conservative extractive path for unstructured text, e.g. uploaded DOCX."""
    terms = set(_terms(q)) - wells - {"no", "документ", "содержит", "написан"}
    if re.search(r"координатор|исполнитель|подрядчик|ответственн|руководител", q):
        terms.discard("кто")
    if not terms:
        return None
    for e in ranked[:12]:
        if wells and not wells.issubset(e.tokens):
            continue
        if date and not _within(_date(_normalize(e.chunk["text"])), date):
            continue
        body = set(_terms(e.chunk["text"]))
        if terms.issubset(e.tokens) and terms.intersection(body) and _codes_match(q, [e]):
            return e
    return None


def retrieve(question: str, docs: list[dict], dense: list[str] | None = None) -> dict:
    """Return verified source IDs and a deterministic fallback, even without an LLM."""
    result = {"status": "insufficient", "selected": [], "ranked": [],
              "summary": "В документах недостаточно данных для ответа. "
                         "Уточните объект или добавьте источник с нужными сведениями."}
    q = _normalize(question)
    if not q or is_suspicious(q):
        return result
    rows = _index(docs)
    if not rows:
        return result
    wells, metrics, date = _wells(q), _metrics(q), _date(q)
    ranked = _rank(q, rows, metrics, wells, date, dense)
    result["ranked"] = [e.id for e in ranked[:5]]

    # A term such as «дебит» may refer to different fluids. Unsupported
    # qualifiers must not route to a similar but unrelated structured value.
    unsupported = re.search(
        r"\b(?:газ\w*|нефти\b|воздух\w*|забо\w*|стои[лтм]\w*|цен[аыеу]|ремонт\w*|"
        r"прогноз\w*|завтра|вчера|недел\w*|следующ\w*|в будущем|затрат\w*|"
        r"прошл\w* (?:месяц|год|сутки)|подрядчик\w*|бюджет\w*|кто|кем|почему|зачем|диаметр\w*|"
        r"(?:дебит|расход)\w* (?:вод\w*|конденсат\w*|нефт\w*)|глубин\w*)", q)
    if date == "invalid" or len(_DATE.findall(q)) > 1:
        return result
    if re.search(r"можно ли|разрешено ли|безопасно ли|нужно ли|следует ли", q):
        result["summary"] = "Документы позволяют сверить параметры. Решение о проведении работ требует инженерной проверки."
        return result
    if not metrics and set(_terms(q)) - wells == {"давлен"}:
        result["summary"] = "Уточните вид давления. В замерах различают давление на устье и пластовое давление."
        return result
    if metrics and not unsupported:
        groups = _source_groups(q, ranked, metrics, wells, date)
        if groups:
            groups = [_distinct(g) for g in groups]
            conflict = any(len(g) > 1 for g in groups)
            entries = [e for group in groups for e in group]
            if len(entries) <= 5 and _codes_match(q, entries):
                result.update(status="conflict" if conflict else "answer",
                              selected=[e.id for e in entries], summary=_explain(entries, conflict))
            return result
        if any(e.fact.get("metric") in metrics and (not wells or e.fact.get("well") in wells)
               for e in ranked):
            return result
    if e := _passage(q, ranked, wells, date):
        result.update(status="answer", selected=[e.id],
                      summary=f"{e.chunk['text'].strip().rstrip('.')} [1].")
    return result
