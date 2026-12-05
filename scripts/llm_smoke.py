"""Manual smoke test of the LLM gate with real provider keys from .env.

Sends three short Indonesian prompts without personal data through the gate and prints the
latency, tokens, and the start of each reply. With --all, calls every configured model once
through ChatClient instead, to check each provider endpoint and its extra request fields.
Uses real quota; not run in CI.

Run: uv run python -m scripts.llm_smoke
     uv run python -m scripts.llm_smoke --all
"""

import argparse
import asyncio
import time

import httpx

from app.config import get_settings
from app.llm.client import ChatClient
from app.llm.config import load_models
from app.llm.gate import build_gate

SYSTEM = ("Kamu asisten toko sewa alat pendakian. Jawab dalam bahasa Indonesia, satu kalimat, "
          "tanpa markdown.")
PROMPTS = ("Sebutkan satu kegunaan tenda dome.", "Apa fungsi sleeping bag?",
           "Kenapa matras dibawa saat mendaki?")
MAX_TOKENS = 120
TIMEOUT_S = 15.0


def preview(text: str) -> str:
    return text.replace("\n", " ")[:80]


async def check_gate(http: httpx.AsyncClient) -> None:
    settings = get_settings()
    gate = build_gate(settings, http)
    for prompt in PROMPTS:
        start = time.perf_counter()
        reply = await gate.generate("assistant", SYSTEM, prompt, MAX_TOKENS, TIMEOUT_S)
        latency = time.perf_counter() - start
        if reply is None:
            print(f"{latency:5.2f}s  None  (lihat {settings.llm_metering_path})")
        else:
            print(f"{latency:5.2f}s  {reply.model}  token {reply.tokens_in}/{reply.tokens_out}  "
                  f"{preview(reply.text)}")


async def check_all_models(http: httpx.AsyncClient) -> None:
    client = ChatClient(http)
    for model in load_models(get_settings()):
        result = await client.complete(model, SYSTEM, PROMPTS[0], MAX_TOKENS, TIMEOUT_S)
        text = result.text or ""
        print(f"{model.model:<34} {result.outcome:<17} HTTP {result.status_code}  {result.latency_ms:>5} ms  "
              f"token {result.tokens_in}/{result.tokens_out}  think={'<think>' in text.lower()}  {preview(text)}")


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--all", action="store_true", help="call every configured model once, bypassing the gate")
    args = parser.parse_args()
    if not load_models(get_settings()):
        raise SystemExit("Tidak ada kunci penyedia di .env (CLOUDFLARE_ACCOUNT_ID, CLOUDFLARE_API_TOKEN, GROQ_API_KEY).")
    async with httpx.AsyncClient() as http:
        await (check_all_models(http) if args.all else check_gate(http))


if __name__ == "__main__":
    asyncio.run(main())
