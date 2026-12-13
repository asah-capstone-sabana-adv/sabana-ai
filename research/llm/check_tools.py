"""
Cek apakah setiap model di `app/llm/models.json` menerima `tools` (tool calling) lewat endpoint
Chat Completions yang dipakai layanan, dan seberapa tepat pilihan tool-nya. Bahan keputusan G1/B2
(pemecah pesan lawan agen).

Skrip ini memanggil LLM sungguhan dengan kunci dari .env, tanpa lewat gerbang dan tanpa metering
layanan. Sekitar 4 pertanyaan x 3 model = 12 panggilan. Kunci tidak pernah dicetak.

Pakai (dari akar repo):
    uv run python -m research.llm.check_tools
    uv run python -m research.llm.check_tools --models gemma      # sebagian nama model
"""

import argparse
import asyncio
import json
import time

import httpx

from app.config import get_settings
from app.llm.config import ModelConfig, load_models

SYSTEM = (
    "Kamu asisten pegawai toko sewa alat outdoor. Untuk menjawab, panggil tool yang sesuai. "
    "Satu pesan boleh berisi beberapa permintaan; panggil satu tool per permintaan. "
    "Jangan mengarang data. Bila tidak ada tool yang cocok, jawab singkat tanpa memanggil tool."
)

TOOLS = [
    {"type": "function", "function": {
        "name": "cari_stok",
        "description": "Stok siap sewa satu atau beberapa alat.",
        "parameters": {"type": "object", "properties": {
            "alat": {"type": "array", "items": {"type": "string"}, "description": "nama alat seperti ditulis pegawai"},
        }, "required": ["alat"]},
    }},
    {"type": "function", "function": {
        "name": "rekap_harian",
        "description": "Rekap pesanan satu hari: diambil, dijadwalkan kembali, terlambat, belum diambil.",
        "parameters": {"type": "object", "properties": {
            "tanggal": {"type": "string", "description": "YYYY-MM-DD; kosong berarti hari ini"},
            "fokus": {"type": "string", "enum": ["semua", "terlambat", "diambil", "kembali", "belum_diambil"]},
        }, "required": ["fokus"]},
    }},
    {"type": "function", "function": {
        "name": "cari_pesanan",
        "description": "Cari pesanan lewat kode pesanan atau nama pelanggan.",
        "parameters": {"type": "object", "properties": {
            "kode": {"type": "string", "description": "mis. ORD-2026-0012"},
            "nama": {"type": "string"},
        }},
    }},
    {"type": "function", "function": {
        "name": "info_alat",
        "description": "Harga sewa dan keterangan satu alat.",
        "parameters": {"type": "object", "properties": {"alat": {"type": "string"}}, "required": ["alat"]},
    }},
]

# pertanyaan, lalu tool yang diharapkan (urutan tidak penting)
CASES = [
    ("stok tenda 4 orang berapa, terus yang telat siapa aja", {"cari_stok", "rekap_harian"}),
    ("sb sama carrier 60L msh ada brp", {"cari_stok"}),
    ("ORD-2026-0012 udh diambil blm", {"cari_pesanan"}),
    ("besok cuaca di merbabu gimana", set()),
]


async def ask(http: httpx.AsyncClient, model: ModelConfig, question: str) -> dict:
    """Satu panggilan berisi `tools`; hasil ringkas tanpa isi kunci."""
    body = {
        "model": model.model,
        "messages": [{"role": "system", "content": SYSTEM}, {"role": "user", "content": question}],
        "tools": TOOLS,
        "tool_choice": "auto",
        "temperature": 0,
        "max_tokens": 300,
        **model.extra_body,
    }
    started = time.perf_counter()
    try:
        response = await http.post(
            f"{model.base_url.rstrip('/')}/chat/completions",
            headers={"Authorization": f"Bearer {model.api_key}"},
            json=body,
            timeout=30.0,
        )
    except httpx.HTTPError as error:
        return {"error": type(error).__name__}
    seconds = round(time.perf_counter() - started, 2)
    if response.status_code != 200:
        return {"status": response.status_code, "seconds": seconds, "body": response.text[:300]}
    data = response.json()
    choice = (data.get("choices") or [{}])[0]
    message = choice.get("message") or {}
    calls = [
        {"name": c.get("function", {}).get("name"), "args": c.get("function", {}).get("arguments")}
        for c in message.get("tool_calls") or []
    ]
    return {
        "status": 200, "seconds": seconds, "finish": choice.get("finish_reason"),
        "tool_calls": calls, "text": (message.get("content") or "")[:120], "usage": data.get("usage"),
    }


async def main_async(args: argparse.Namespace) -> None:
    models = load_models(get_settings())
    if args.models:
        models = [m for m in models if any(part in m.model for part in args.models)]
    if not models:
        raise SystemExit("Tidak ada model terkonfigurasi (kunci provider kosong) atau filter --models tidak cocok.")

    async with httpx.AsyncClient() as http:
        for model in models:
            print(f"\n=== {model.provider} {model.model} ===")
            hits = 0
            for question, expected in CASES:
                result = await ask(http, model, question)
                got = {c["name"] for c in result.get("tool_calls", [])}
                ok = result.get("status") == 200 and got == expected
                hits += ok
                print(f"\n[{'OK ' if ok else 'BEDA'}] {question}")
                print(f"  harapan: {sorted(expected) or 'tanpa tool'}")
                print("  hasil  :", json.dumps(result, ensure_ascii=False))
                await asyncio.sleep(args.pause_s)
            print(f"\n  ringkas: {hits}/{len(CASES)} sesuai harapan")


def main() -> None:
    parser = argparse.ArgumentParser(description="Cek dukungan tool calling tiap model LLM.")
    parser.add_argument("--models", nargs="*", help="sebagian nama model, mis. gemma qwen glm")
    parser.add_argument("--pause-s", type=float, default=2.5, help="jeda antar panggilan (batas RPM Groq)")
    asyncio.run(main_async(parser.parse_args()))


if __name__ == "__main__":
    main()
