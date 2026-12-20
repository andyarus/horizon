"""CPU check with actual weights. Run after pulling the model into Ollama."""

import asyncio
import os
import time

from app.inference import generate


async def main() -> None:
    model = os.environ.setdefault("LLM_MODEL", "qwen3:0.6b")
    start = time.monotonic()
    reply = await generate(
        "Какое устьевое давление указано в журнале?",
        ["Устьевое давление составляет 12,6 МПа."],
    )
    if not reply or "12,6 МПа" not in reply or "[1]" not in reply:
        raise SystemExit(f"{model} не вернула проверяемый ответ")
    print(f"{model} · {time.monotonic() - start:.2f} с · {reply}")


if __name__ == "__main__":
    asyncio.run(main())
