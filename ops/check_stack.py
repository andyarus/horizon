"""Acceptance check for a clean local stack. Writes two queries and one vote."""

import argparse
import json
import os
import re
import time
from urllib.error import URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

API = f"http://127.0.0.1:{int(os.getenv('HORIZON_PORT', '8000'))}"
GRAFANA = f"http://127.0.0.1:{int(os.getenv('GRAFANA_PORT', '3000'))}"


def request(url, payload=None, method="GET", timeout=8):
    data = json.dumps(payload).encode() if payload is not None else None
    headers = {"Content-Type": "application/json"} if data else {}
    with urlopen(
        Request(url, data, headers, method=method), timeout=timeout
    ) as response:
        return response.read().decode()


def wait_for(url, ready, seconds):
    deadline = time.monotonic() + seconds
    while True:
        try:
            data = json.loads(request(url))
            if ready(data):
                return data
            reason = str(data)[:200]
        except (URLError, TimeoutError, ConnectionError) as exc:
            reason = str(exc)
        if time.monotonic() >= deadline:
            raise SystemExit(f"Нет готовности за {seconds} с. {url} · {reason}")
        time.sleep(3)


def check_metrics():
    """Query through the provisioned datasource, including panels with no samples."""
    wait_for(
        GRAFANA + "/api/datasources/uid/horizon/health",
        lambda d: d["status"] == "OK",
        90,
    )
    dashboard = json.loads(request(GRAFANA + "/api/dashboards/uid/horizon"))[
        "dashboard"
    ]
    proxy = GRAFANA + "/api/datasources/proxy/uid/horizon/api/v1/query?"
    expr = "sum(horizon_queries_total)"
    wait_for(
        proxy + urlencode({"query": expr}),
        lambda d: any(float(s["value"][1]) >= 2 for s in d["data"]["result"]),
        90,
    )
    for panel in dashboard["panels"]:
        for target in panel["targets"]:
            result = json.loads(request(proxy + urlencode({"query": target["expr"]})))
            if result.get("status") != "success":
                raise SystemExit(f"Ошибка панели {panel['title']}")
    print(f"Проверено панелей Grafana: {len(dashboard['panels'])}")


def check_result(doc, question, status, ids, full):
    if doc["status"] != status or set(doc["selected"]) != ids:
        raise SystemExit(f"Неверный результат для '{question}'")
    if doc["retrieval"] != ("hybrid" if full else "local"):
        raise SystemExit("Не получен результат ожидаемого режима поиска")
    expected_mode = "llm" if full and ids else "extract"
    if doc["mode"] != expected_mode:
        raise SystemExit(f"Ожидался режим {expected_mode}, получен {doc['mode']}")
    if ids and (
        "[1]" not in doc["summary"] or not re.search(r"\b16[,.]8\s*%", doc["summary"])
    ):
        raise SystemExit("В ответе нет проверяемого значения пористости")


def check_stack(mode):
    full = mode == "full"
    state = wait_for(
        API + "/api/health",
        lambda d: d["status"] == "ok" and (not full or d["indexed"]),
        900 if full else 90,
    )
    if state["mode"] != mode or state["documents"] < 10:
        raise SystemExit(f"Неверный профиль или неполный корпус. {state}")
    if 'name="horizon-api"' not in request(API + "/"):
        raise SystemExit("Отсутствует локальная сборка интерфейса")
    cases = [
        (
            "Какова пористость коллектора по скважине 217?",
            "answer",
            {"geo217-porosity"},
        ),
        ("Сколько стоил ремонт скважины 214?", "insufficient", set()),
    ]
    for question, status, ids in cases:
        doc = json.loads(
            request(API + "/api/ask", {"question": question}, "POST", timeout=300)
        )
        check_result(doc, question, status, ids, full)
        if ids:
            request(f"{API}/api/history/{doc['id']}/feedback", {"vote": 1}, "PUT")
            history = json.loads(request(API + "/api/state"))["history"]
            if not any(row["id"] == doc["id"] and row["vote"] == 1 for row in history):
                raise SystemExit("Оценка не сохранилась в истории")
        print(question, doc["status"], doc["retrieval"], doc["mode"], doc["ms"])
    if full:
        check_metrics()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["light", "full"])
    check_stack(parser.parse_args().mode)
