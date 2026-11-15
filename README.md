# sabana-ai

# sabana-ai

Layanan AI untuk Sabana Adventure, UMKM penyewaan perlengkapan camping dan hiking di Jombor.
Layanan ini punya dua fungsi:

- mengubah teks chat WhatsApp yang ditempel pegawai menjadi draf booking, dan
- menjadi asisten untuk pegawai.

Layanan ini hanya dipanggil oleh backend (`sabana-web`) dan **tidak menulis ke database**.
Jika layanan tidak merespons dalam 10 detik, backend beralih ke form manual, jadi sistem tetap bisa dipakai tanpa AI.
Isi chat customer tidak disimpan dan tidak dicatat di log.

## Masalah yang diselesaikan

(Isi: masalahnya, siapa penggunanya, dan hasil yang diharapkan.)

## Posisi di sistem

```text
Frontend (React) --> Backend (Express) --> sabana-ai (FastAPI, port 8001) --> LLM gratis
                          |
                          +--> Database (hanya backend yang mengakses)
```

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

```bash
cp .env.example .env        # lalu isi nilainya
docker build -t sabana-ai .
docker run --env-file .env -p 8001:8001 sabana-ai
```

Tanpa Docker (butuh [uv](https://docs.astral.sh/uv/) dan Python 3.12):

```bash
cp .env.example .env        # lalu isi nilainya
uv sync
uv run uvicorn app.main:app --port 8001 --reload
```

Jangan commit file `.env`.

## Konfigurasi

| Variabel | Wajib | Fungsi |
| --- | --- | --- |
| `AI_API_KEY` | ya | Kunci yang harus dikirim backend lewat header `X-API-Key` |
| `LLM_API_KEY` | ya | Kunci API LLM gratis. Hanya dipakai di layanan ini |
| `LLM_MODEL` | (isi) | Nama model LLM yang dipakai |
| `LLM_TIMEOUT` | (isi) | Batas waktu panggilan ke LLM, dalam detik |

Nama variabel di tabel ini harus sama dengan `.env.example` dan `app/config.py`.

## Endpoint

Daftar lengkap dan format request/response ada di
`sabana-docs/contracts/openapi.yaml` (tautan: (isi setelah nama organisasi GitHub fix)).

Semua endpoint wajib menyertakan header `X-API-Key`, kecuali `GET /health`.

Contoh:

```bash
# pemeriksaan kesehatan (tanpa key)
curl http://localhost:8001/health

# contoh memanggil endpoint lain (sesuaikan path dan body dengan openapi.yaml)
curl -X POST http://localhost:8001/<path-sesuai-kontrak> \
  -H "X-API-Key: $AI_API_KEY" \
  -H "Content-Type: application/json" \
  -d '{"...": "..."}'
```

## Preprocessing dan sumber data

(Isi.)

## Library yang dipakai

(Isi.)

## Tabel perbandingan model

| Model atau konfigurasi | Data uji | Metrik | Hasil | Catatan |
| --- | --- | --- | --- | --- |
|  |  |  |  |  |

## Serving

(Isi: URL deploy dan cara memanggilnya.)

## Pengujian

```bash
uv run pytest
```

## Pemilik

(Isi nama tim AI.)

## Kredit dan lisensi

Kerangka awal repo ini diambil dari
[Fastapi-AI-Production-Template](https://github.com/wahyudesu/Fastapi-AI-Production-Template)
dan disesuaikan untuk kebutuhan Sabana Adventure.
Lisensi: MIT (lihat file `LICENSE`).
