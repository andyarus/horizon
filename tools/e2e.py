"""Browser checks of compiled Pages and live light mode. Isolated ephemeral storage."""

import os
import sys
import tempfile
import threading
import time
from contextlib import contextmanager
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from subprocess import Popen

import httpx
from playwright.sync_api import expect, sync_playwright

from app.store import ROOT, bundled


class Quiet(SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


@contextmanager
def servers():
    dist = ROOT / "web" / "dist"
    assert (dist / "index.html").exists(), "Run npm run build in web/ first"
    with (
        tempfile.TemporaryDirectory() as tmp,
        ThreadingHTTPServer(("127.0.0.1", 0), partial(Quiet, directory=dist)) as static,
    ):
        threading.Thread(target=static.serve_forever, daemon=True).start()
        with ThreadingHTTPServer(("127.0.0.1", 0), Quiet) as probe:
            port = probe.server_port
        api = f"http://127.0.0.1:{port}"
        env = {
            **os.environ,
            "HORIZON_MODE": "light",
            "SQLITE_PATH": str(Path(tmp) / "e2e.sqlite"),
            "DATABASE_URL": "",
        }
        proc = Popen(
            [
                sys.executable,
                "-m",
                "uvicorn",
                "app.main:app",
                "--port",
                str(port),
                "--log-level",
                "warning",
            ],
            env=env,
        )
        try:
            with httpx.Client(trust_env=False) as client:
                for _ in range(100):
                    try:
                        if client.get(api + "/api/health").is_success:
                            break
                    except httpx.ConnectError:
                        time.sleep(0.1)
                else:
                    raise RuntimeError("API startup timed out")
            yield f"http://127.0.0.1:{static.server_port}", api
        finally:
            proc.terminate()
            proc.wait(10)
            static.shutdown()


def test_page(browser, url, width, height, live=False):
    page = browser.new_page(viewport={"width": width, "height": height}, locale="ru-RU")
    page.set_default_timeout(6000)
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.on(
        "response",
        lambda r: errors.append(f"{r.status} {r.url}") if r.status >= 400 else None,
    )
    page.goto(url)
    expect(page.locator(".mode")).to_have_text(
        "Локальный режим" if live else "Демо-режим"
    )
    expect(page.locator(".summary")).to_contain_text("16 МПа")

    def button(name):
        return page.get_by_role("button", name=name, exact=True).first

    def nav(name):
        if width < 900:
            button("Открыть меню").click()
        page.locator("nav button").filter(has_text=name).click()

    def check_size():
        assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")

    check_size()
    button("Открыть цитату 2").click()
    expect(page.locator("mark")).to_contain_text("16 МПа")
    check_size()
    link = page.locator("a.original").get_attribute("href")
    assert link.endswith("#page=2")
    assert page.evaluate(
        """async url=>Array.from(new Uint8Array(await (await fetch(url)).arrayBuffer()).slice(0,4))""",
        link,
    ) == [37, 80, 68, 70]
    button("Предыдущая страница").click()
    expect(page.locator("mark")).to_have_count(0)
    page.locator(".back-to-cite").click()
    expect(page.locator("mark")).to_contain_text("16 МПа")
    button("Закрыть документ").click()
    for label, snippet in (
        ("Замер и предел", "1,4 МПа"),
        ("Дебит", "92 м³/сут"),
        ("Стоимость ремонта", "недостаточно данных"),
    ):
        button(label).click()
        expect(page.locator(".summary")).to_contain_text(snippet)
        check_size()
    expect(page.locator(".source")).to_have_count(0)
    page.locator("textarea").fill("Пористость по скважине 217?")
    page.locator("textarea").press("Enter")
    expect(page.locator(".summary")).to_contain_text("16,8")
    button("Полезно").click()
    expect(button("Полезно")).to_have_attribute("aria-pressed", "true")
    page.reload()
    expect(button("Полезно")).to_have_attribute("aria-pressed", "true")
    nav("История")
    expect(page.locator(".browse-row").first).to_contain_text("Пористость")
    page.locator(".browse-row").first.click()
    expect(page.locator(".summary")).to_contain_text("16,8")
    nav("Документы")
    page.locator("input[type=search]").fill("РГ-214")
    expect(page.locator(".browse-row")).to_have_count(2)
    check_size()
    if live:
        source = "Устьевое давление на скважине № 301 по замеру 17.11.2026 составило 12,3 МПа."
        page.locator("input[type=file]").set_input_files(
            {"name": "test.txt", "mimeType": "text/plain", "buffer": source.encode()}
        )
        expect(page.locator("mark")).to_contain_text("12,3")
        button("Закрыть документ").click()
        nav("Поиск и анализ")
        page.locator("textarea").fill("Какое устьевое давление у скважины 301?")
        page.locator("textarea").press("Enter")
        expect(page.locator(".summary")).to_contain_text("12,3")
    else:
        expect(page.locator("input[type=file]")).to_have_count(0)
        nav("Поиск и анализ")
        page.locator("textarea").fill(bundled("questions")[25]["question"])
        page.locator("textarea").press("Enter")
        expect(page.locator(".result-label")).to_contain_text("qwen3:4b")
    assert not errors, errors
    print(
        f"OK {width}x{height} {'API' if live else 'offline' if url.startswith('file:') else 'static'}"
    )
    page.close()


def main():
    with sync_playwright() as p:
        executable = os.getenv("CHROMIUM")
        browser = p.chromium.launch(executable_path=executable, headless=True)
        for width, height in [(1440, 900), (390, 844)]:
            with servers() as (static, api):
                test_page(browser, static, width, height)
                test_page(browser, api, width, height, True)
            standalone = ROOT / "web/offline/index.html"
            if standalone.exists():
                test_page(browser, standalone.as_uri(), width, height)
        browser.close()


if __name__ == "__main__":
    main()
