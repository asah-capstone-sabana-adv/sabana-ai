# sabana-ai

Layanan AI untuk Sabana Adventure, UMKM penyewaan perlengkapan camping dan hiking di Jombor.
Layanan ini punya dua fungsi:

- mengubah teks chat WhatsApp yang ditempel pegawai menjadi draf booking (ekstraksi chat), dan
- menjadi asisten untuk pegawai (fitur tambahan, belum dikerjakan).

Layanan ini hanya dipanggil oleh backend (`sabana-web`) dan **tidak menulis ke database**.
Backend membatasi pemanggilan layanan AI selama 25 detik. Jika layanan tidak merespons, atau gagal, backend dan panel beralih ke form manual, jadi sistem tetap bisa dipakai tanpa AI.
Isi chat pelanggan tidak disimpan dan tidak dicatat di log.

## Masalah yang diselesaikan

(Isi: masalahnya, siapa penggunanya, dan hasil yang diharapkan.)

## Posisi di sistem

```text
Frontend (React) --> Backend (Express) --> sabana-ai (FastAPI, port 8001) --> LLM gratis (cadangan)
                          |
                          +--> Database (hanya backend yang mengakses)
```

Backend mengirim daftar alat (katalog) dan teks chat di setiap request. Layanan AI tidak menarik atau menyimpan katalog, dan tidak menyimpan keadaan antar request.

## Status

| Bagian | Status |
| --- | --- |
| `POST /v1/extract-order` | Endpoint dan kontrak siap. Responsnya masih **tiruan** (data tetap) sampai pipeline pencocokan selesai |
| `GET /health`, `GET /health/ready` | Siap |
| Parser aturan chat format toko | Siap (`app/services/rule_parser.py`) |
| Pencocokan nama alat (fuzzy, model A, model B, embedding) | Dalam eksplorasi (`research/`, `notebooks/`) |
| Asisten pegawai | Ditahan |

## Struktur folder

```text
sabana-ai/
├── app/                         kode layanan (ini yang masuk ke image Docker)
│   ├── main.py                  membuat aplikasi, memasang router dan penangan error
│   ├── config.py                membaca environment (AI_API_KEY), gagal cepat jika tidak valid
│   ├── security.py              memeriksa header X-API-Key
│   ├── errors.py                penangan error: format {code, message, details}
│   ├── logger.py                loguru ke stdout dan logs/app.log (tanpa nilai variabel)
│   ├── routers/
│   │   ├── health.py            GET /health dan GET /health/ready
│   │   └── extract.py           POST /v1/extract-order
│   ├── schemas/                 model Pydantic request dan respons
│   │   ├── extract.py, errors.py, health.py
│   ├── services/
│   │   ├── rule_parser.py       parser aturan untuk chat berformat toko
│   │   └── health_check.py      pemeriksaan config dan model untuk readiness
│   └── middleware.py, routers/assistant.py, schemas/assistant.py,
│       services/llm.py, services/prompts.py    belum dipakai (sisa kerangka)
├── tests/                       pytest: auth, health, readiness, extract, rule_parser, eval, predict
├── research/                    kode eksplorasi model yang dipakai bersama (tidak masuk image)
│   ├── eval.py                  metrik pencocokan nama dari file prediksi
│   ├── data.py                  pemuat katalog, pasangan, dan split
│   ├── predict.py               menjalankan match() lalu menulis file prediksi
│   ├── matchers/                satu berkas per pendekatan (fuzzy.py, ...)
│   └── check_rule_parser.py     mengukur parser terhadap data DS
├── scripts/                     skrip data sekali jalan
│   ├── export_catalog.py        ekspor katalog dari TiDB (butuh akses DB)
│   ├── make_split.py            pembagian latih/validasi/uji per id chat
│   ├── make_pairs.py            pra-label pasangan raw_name -> item_id
│   └── table_db_guide.md        kamus data dari DS
├── notebooks/                   eksperimen (hasil akhir dipindah ke research/)
├── data/
│   ├── synthetic_chat.jsonl     chat sintetis dari DS
│   ├── catalog/                 snapshot katalog (48 alat)
│   ├── pairs/                   pasangan hasil pra-label
│   └── splits/                  daftar id per bagian
├── docs/
│   ├── draft_doc_for_ai.md      rencana implementasi AI (dokumen umum)
│   ├── chat_extraction/         lembar eksperimen dan panduan pelabelan ekstraksi chat
│   ├── assistant/               asisten pegawai (ide agentik)
│   └── archive/                 dokumen yang sebagian besar sudah digantikan kontrak 0.2.0
├── Dockerfile, docker-compose.yml, .dockerignore
├── pyproject.toml, uv.lock, .python-version, ruff.toml
└── .env.example
```

Folder `docs/dump/` dan `logs/` ada di `.gitignore`.

## Cara menjalankan

Layanan butuh variabel `AI_API_KEY` dengan panjang **minimal 32 karakter**. Jika kosong atau lebih pendek, layanan sengaja berhenti saat start.

```bash
cp .env.example .env
# isi AI_API_KEY di .env, mis. hasil dari:
openssl rand -hex 32
```

**Dengan Docker Compose (disarankan):**

```bash
docker compose up --build -d
docker compose ps                  # STATUS harus healthy
curl http://localhost:8001/health
docker compose logs -f ai-service
docker compose down
```

**Dengan Docker saja:**

```bash
docker build -t sabana-ai .
docker run --rm -p 8001:8001 --env-file .env sabana-ai
```

**Tanpa Docker** (butuh [uv](https://docs.astral.sh/uv/) dan Python 3.12):

```bash
uv sync
uv run uvicorn app.main:app --port 8001 --reload
```

Jangan commit file `.env`.

## Konfigurasi

| Variabel | Wajib | Fungsi |
| --- | --- | --- |
| `AI_API_KEY` | ya | Kunci yang harus dikirim backend lewat header `X-API-Key`. Minimal 32 karakter |

Variabel untuk LLM cadangan (kunci API, model, batas waktu) belum ditambahkan, dan akan ditulis di sini bersama `.env.example` dan `app/config.py` saat jalur LLM dibuat. Untuk menjalankan `scripts/export_catalog.py`, isi juga `DB_HOST`, `DB_PORT`, `DB_USER`, `DB_PASSWORD`, `DB_NAME`, dan `DB_SSL` di `.env` (hanya untuk skrip itu, bukan untuk layanan).

## Endpoint

Kontrak lengkap (request, respons, kode error) ada di
`sabana-docs/contracts/openapi.ai-service.yaml` (versi 0.2.0). Semua endpoint memerlukan header `X-API-Key`, kecuali `GET /health` dan `GET /health/ready`.

```bash
# pemeriksaan kesehatan (tanpa key)
curl http://localhost:8001/health

# ekstraksi chat (respons masih tiruan)
curl -X POST http://localhost:8001/v1/extract-order \
  -H "X-API-Key: $AI_API_KEY" \
  -H "X-Request-ID: $(uuidgen)" \
  -H "Content-Type: application/json" \
  -d '{
    "chat_text": "Halo mas, mau sewa tenda kap 4 besok, SB 2 biji",
    "today": "2026-11-28",
    "catalog_version": "2026-11-14T09:30:00Z",
    "catalog": [
      {"item_id": "TND-04", "name": "Tenda Tendaki Borneo / Java 4", "category": "Tenda", "capacity": "4-5 Orang"}
    ]
  }'
```

Dokumentasi interaktif (Swagger) tersedia di `http://localhost:8001/docs` saat layanan berjalan.

Bentuk error seragam (`{"code", "message", "details"}`): `400` JSON rusak, `401` kunci salah, `422` validasi, `500` galat tak terduga, dan seterusnya sesuai kontrak.

## Pengembangan

```bash
uv sync                                   # dependensi layanan dan grup dev (pytest, ruff, httpx)
uv run pytest                             # seluruh tes
uv run pytest tests/test_rule_parser.py   # satu berkas
uv run ruff check app tests research scripts          # lint
uv run ruff check app tests research scripts --fix    # perbaiki yang bisa otomatis
```

**Pemeriksaan tipe:** belum ada pemeriksa tipe (mypy atau pyright) yang dipasang. `ruff` adalah linter dan tidak memeriksa tipe. Anotasi tipe tetap ditulis, dan Pydantic memvalidasi data di runtime.

### Grup dependensi

| Grup | Isi | Dipasang oleh |
| --- | --- | --- |
| (utama) | fastapi, uvicorn, pydantic, scikit-learn, pydantic-settings, loguru | `uv sync`, dan image Docker |
| `dev` | pytest, pytest-asyncio, httpx, ruff | `uv sync` (grup bawaan), tidak masuk image (`--no-dev`) |
| `research` | torch, transformers, sentence-transformers, pandas, pymysql, dan lainnya | `uv sync --group research`, tidak masuk image |

Grup `research` besar (torch). Image Docker memasang `uv sync --locked --no-dev`, jadi grup itu tidak ikut. Jangan menambahkan `research` ke grup bawaan (`default-groups`), karena `--no-dev` tidak membuangnya dan image akan membengkak. `uv sync` bersifat tepat: ia membuang paket yang tidak ada di grup yang diminta, jadi setelah `uv sync --group research`, gunakan `uv sync --group research` lagi (bukan `uv sync` polos) bila ingin mempertahankannya.

## Data dan eksperimen

Urutan untuk menyiapkan ulang bahan eksplorasi (semua skrip dijalankan dari akar repo):

```bash
uv run --group research python scripts/export_catalog.py   # katalog dari TiDB (butuh DB_* di .env)
uv run python scripts/make_split.py                        # data/splits/split_v1.json
uv run python scripts/make_split.py --verify               # periksa split terhadap data
uv run python scripts/make_pairs.py --sample 20            # data/pairs/pairs_v1.jsonl + contoh untuk dicek
PYTHONPATH=. uv run python research/check_rule_parser.py   # ukur parser aturan terhadap data DS
```

Di notebook, pola yang dipakai:

```python
from research.data import EVAL_ACTIVE_ONLY, load_catalog, load_pairs
from research.matchers.fuzzy import match
from research.predict import run
from research.eval import evaluate, format_report

catalog = load_catalog(active_only=EVAL_ACTIVE_ONLY)
preds = run(match, catalog, load_pairs("val"), out="research/predictions/fuzzy_val.jsonl")
print(format_report(evaluate(preds, t_auto=0.85, t_review=0.5)))
```

Catatan:
- Notebook dijalankan dari folder `notebooks/`, jadi sel pertama perlu menambahkan akar repo ke `sys.path` dan pindah ke akar repo (lihat sel pertama `notebooks/01_fuzzy_baseline.ipynb`).
- Katalog yang dibaca untuk evaluasi adalah **semua 48 alat** (`EVAL_ACTIVE_ONLY = False` di `research/data.py`), bukan hanya alat aktif seperti yang dikirim backend ke layanan. Alasan keputusan dan dampaknya ada di `docs/chat_extraction/experiment_sheet.md` bagian 3.4 (poin 10).
- Kontrak `match(raw_name, catalog) -> [(item_id, skor 0..1), ...]` dijelaskan di `research/predict.py`.
- Panduan lengkap (data, pembagian latih/validasi/uji, metrik, target kelayakan, dan hasil sementara) ada di `docs/chat_extraction/experiment_sheet.md`. Aturan pelabelan ada di `docs/chat_extraction/labeling_guide.md`.

## Preprocessing dan sumber data

(Isi.)

## Library yang dipakai

(Isi.)

## Tabel perbandingan model

| Model atau konfigurasi | Data uji | Metrik | Hasil | Catatan |
| --- | --- | --- | --- | --- |
|  |  |  |  |  |

Catatan keterbatasan: data uji adalah data sintetis dari DS, jadi angka dibaca sebagai batas atas. Irisan `ambigu` (teks sama dengan label ke alat berbeda) dilaporkan terpisah dan dinilai dengan top-3.

## Serving

(Isi: URL deploy dan cara memanggilnya.)

## Kredit

Kerangka awal layanan diadaptasi dari
[Fastapi-AI-Production-Template](https://github.com/wahyudesu/Fastapi-AI-Production-Template) (lisensi MIT).
