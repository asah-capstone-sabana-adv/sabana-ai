# sabana-ai

Layanan AI untuk Sabana Adventure: mengubah chat WhatsApp menjadi draf booking
dan menjadi asisten untuk pegawai. Layanan ini hanya dipanggil oleh backend
dan tidak menulis ke database.

## Masalah yang diselesaikan
(Isi: masalahnya, siapa penggunanya, dan hasil yang diharapkan.)

## Structure plan
Template diambil dari https://github.com/wahyudesu/Fastapi-AI-Production-Template dan disesuaikan
```text
sabana-ai/
├── app/
│   ├── __init__.py              [ambil]  kosong
│   ├── main.py                  [ubah]   cuma create app, pasang auth + router + middleware
│   ├── config.py                [baru]   baca env (AI_API_KEY, LLM_API_KEY, model, timeout)
│   ├── security.py              [baru]   cek header X-API-Key
│   ├── logger.py                [ubah]   loguru ke stdout, tanpa file
│   ├── middleware.py            [ubah]   sisakan log request (path, method, durasi)
│   ├── schemas/                 [baru]   model Pydantic request/response
│   │   ├── __init__.py
│   │   ├── extract.py
│   │   └── assistant.py
│   ├── routers/
│   │   ├── __init__.py          [ambil]
│   │   ├── health.py            [baru]   GET /health
│   │   ├── extract.py           [baru]   pola dari chatbot.py
│   │   └── assistant.py         [baru]   pola dari chatbot.py
│   └── services/                [baru]
│       ├── __init__.py
│       ├── llm.py               [baru]   client LLM free-tier
│       └── prompts.py           [baru]
├── tests/                       [baru]   test_health, test_auth, test_extract
├── notebooks/                   [baru]   kosong; eksperimen prompt dan perbandingan model (bahan README Asah)
├── .github/
│   ├── dependabot.yml           [ambil]
│   └── workflows/ci.yml         [baru]   lint, test, build, push ke GHCR
├── .dockerignore                [ubah]   ditulis ulang
├── .env.example                 [ubah]   cuma variabel punya kita
├── .gitignore                   [ubah]   tambah app.log, .env, .venv
├── .pre-commit-config.yaml      [ambil]  buang hook yang nggak perlu
├── .python-version              [ambil]  3.12
├── Dockerfile                   [ubah]
├── LICENSE                      [ambil]  wajib dipertahankan (MIT)
├── README.md                    [baru]   format Asah + kredit template
├── pyproject.toml               [ubah]   nama, deps, dihapus yang berat
├── ruff.toml                    [ambil]  apa adanya
└── uv.lock                      [baru]   digenerate ulang dengan `uv lock`
```
Diambil dari template:

ruff.toml, .python-version, LICENSE, .github/dependabot.yml.
.pre-commit-config.yaml dan .gitignore (dengan sedikit penyesuaian).
app/__init__.py dan app/routers/__init__.py.
main.py, logger.py, middleware.py, Dockerfile, .env.example, dan pyproject.toml diambil sebagai kerangka lalu diubah.
chatbot.py cuma dijadikan contoh pola, nggak disalin.

Tidak diambil sama sekali:

k8s/, data/, images/, notebooks/ (isi demo-nya), dan app.log.
app/model/*.pkl, routers/agent.py, routers/mcp.py, routers/predict.py.
AGENTS.md, CLAUDE.md, .claude/, .agents/, skills-lock.json.
README.md bawaan, uv.lock lama, dan .github/workflows/pytest.yml.

## Cara menjalankan

Dengan Docker:

    cp .env.example .env
    docker build -t sabana-ai .
    docker run --env-file .env -p 8001:8001 sabana-ai

Tanpa Docker:

    python -m venv .venv
    source .venv/bin/activate
    pip install -r requirements.txt
    uvicorn app.main:app --port 8001 --reload

## Konfigurasi

| Variabel | Fungsi |
| --- | --- |
| AI_API_KEY | Kunci yang harus dikirim backend lewat header X-API-Key |
| LLM_API_KEY | Kunci API LLM gratis |

## Endpoint
Daftar lengkap ada di sabana-docs/contracts/openapi.yaml.
Pemeriksaan kesehatan: GET /health

## Preprocessing dan sumber data
(Isi.)

## Library yang dipakai
(Isi.)

## Tabel perbandingan model

| Model atau konfigurasi | Metrik | Hasil | Catatan |
| --- | --- | --- | --- |
|  |  |  |  |

## Serving
(Isi: URL deploy dan cara memanggilnya.)

## Pengujian

    pytest

## Pemilik
(Isi nama.)
