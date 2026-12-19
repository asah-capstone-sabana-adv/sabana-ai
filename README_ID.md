# sabana-ai

[English](README.md)

Layanan AI untuk **Sabana Adventure Jombor**, UMKM penyewaan perlengkapan camping dan hiking. Layanan ini memberi pegawai toko dua fitur:

1. **Ekstraksi chat**: mengubah chat WhatsApp pelanggan yang ditempel pegawai menjadi draf booking (pelanggan, tanggal, alat yang dicocokkan ke katalog toko, jumlah).
2. **Asisten pegawai**: menjawab pertanyaan operasional toko dalam bahasa sehari-hari (stok, info alat, pesanan, rekap harian, kondisi alat, anomali, briefing pagi) langsung dari data toko terkini.

Layanan ini berupa REST API tanpa state yang dibangun dengan FastAPI. Layanan hanya dipanggil oleh backend toko (`sabana-web`) dan bot Telegram yang dijalankan backend. Layanan **tidak pernah menulis ke database**: setiap pembacaan data lewat API backend dengan token asisten berumur pendek.

## Daftar isi

1. [Masalah](#masalah)
2. [Fitur](#fitur)
3. [Arsitektur](#arsitektur)
4. [Model yang dieksplorasi dan dipilih](#model-yang-dieksplorasi-dan-dipilih)
5. [Hasil evaluasi](#hasil-evaluasi)
6. [Data](#data)
7. [Tech stack](#tech-stack)
8. [Struktur proyek](#struktur-proyek)
9. [Instalasi dan setup](#instalasi-dan-setup)
10. [Tes dan evaluasi](#tes-dan-evaluasi)
11. [API](#api)
12. [Penanganan kegagalan](#penanganan-kegagalan)
13. [Keterbatasan dan pengembangan lanjut](#keterbatasan-dan-pengembangan-lanjut)
14. [Kredit](#kredit)

## Masalah

Toko menerima sebagian besar booking lewat WhatsApp dan menjalankan operasional harian dari ingatan dan catatan kertas. Bagi tim, ini berarti catatan yang bisa hilang, stok yang kurang terlihat, dan pencatatan manual yang lambat. Aplikasi web buatan tim full-stack mendigitalkan pencatatan itu.

Layanan AI menyasar dua hambatan **di sisi pegawai**, saat pelanggan menunggu pegawai bekerja:

- ***Turnaround time* pencatatan pesanan.** Pegawai membaca chat, lalu mengetik nama pelanggan, tanggal, dan setiap alat ke form booking, sambil mencocokkan nama alat yang ditulis santai ("tnda kap 4", "sb polar", "tongkat gunung") ke alat yang benar di katalog.
- ***Time-to-insight* kondisi toko.** Untuk menjawab "tenda 4 orang besok ready?" atau "pesanan mana yang telat?", pegawai membuka beberapa menu dan menjumlahkan sendiri.

## Fitur

### Ekstraksi chat menjadi draf booking

Pegawai menempel chat WhatsApp; layanan mengembalikan draf yang langsung mengisi form booking.

- Chat yang mengikuti formulir booking toko dibaca **parser aturan**; chat bebas dibaca **LLM** (nomor telepon disamarkan sebelum chat keluar dari layanan).
- Setiap nama alat dicocokkan ke katalog oleh **ranker** terlatih, yang memutuskan per alat: *cocok otomatis*, *perlu dicek* (2-3 kandidat ditampilkan), atau *tidak ditemukan* (alat tidak ada di katalog).
- Bidang yang tidak pasti dikembalikan sebagai peringatan, sehingga tebakan yang salah ditandai untuk dicek, bukan terisi diam-diam.

**Perkiraan dampak:** mengisi satu pesanan secara manual butuh sekitar 8 detik pada kondisi tercepat, dan lebih lama untuk pesanan dengan banyak alat. Dengan ekstraksi, pegawai cukup memeriksa draf. Kami memperkirakan waktu pencatatan 40-60% lebih singkat, dan lebih besar untuk pesanan yang panjang. Ini estimasi kami sendiri dari alur manual; belum diukur bersama pegawai.

### Asisten pegawai

Pegawai bertanya dalam bahasa Indonesia santai, lewat aplikasi web atau bot Telegram (`/tanya`), dan menerima jawaban singkat beserta kartu data.

| Fungsi | Contoh pertanyaan | Jawaban |
| --- | --- | --- |
| Stok | "stok tenda 4 orang besok ada?", "barang apa yang habis?" | unit siap disewa sekarang atau pada tanggal tertentu, untuk satu alat, satu kelompok, atau semua alat; **alat alternatif** bila stok habis |
| Info alat | "harga sewa carrier 60L berapa" | harga dan kapasitas |
| Pesanan | "pesanan atas nama Rudi alatnya ready semua?" | pesanan per kode, nama pelanggan, atau status; **kesiapan** alat pesanan selama tanggal sewa, dengan alternatif untuk alat yang kurang |
| Rekap harian | "rekap hari ini", "pesanan yang masuk hari ini" | pengambilan, pengembalian, pesanan terlambat, pesanan yang perlu disiapkan, pesanan baru |
| Kondisi alat | "alat apa saja yang rusak?" | unit kotor, sedang dicuci, rusak, atau sedang diperbaiki |
| Anomali | "ada yang janggal hari ini?" | pesanan terlambat dan stok yang tidak wajar |
| Briefing pagi | "briefing pagi" | ringkasan hari itu |

Asisten **hanya menjawab pertanyaan baca tentang toko**. Perintah mengubah data ("hapus pesanan …"), permintaan data pribadi, dan pertanyaan di luar toko ditolak dengan sopan. Semua angka dihitung kode; LLM hanya boleh merangkai ulang jawaban rekap dan pesanan, dan jawaban yang memuat angka di luar data diganti jawaban templat. Asisten mempercepat *time-to-insight* karena satu pertanyaan menggantikan membuka beberapa menu.

## Arsitektur

### Sistem keseluruhan

```mermaid
flowchart LR
    STAFF(["Pegawai toko"])
    subgraph WEB["sabana-web (tim full-stack)"]
        FE["Aplikasi web / PWA<br/>(React, TypeScript)"]
        BE["Backend REST API<br/>(Node.js, Express, JWT)"]
        TG["Bot Telegram<br/>dan penjadwal"]
    end
    DB[("TiDB Cloud<br/>pesanan, stok, kondisi")]
    AI["sabana-ai<br/>(repo ini, FastAPI)"]
    LLM[("Penyedia LLM<br/>Cloudflare Workers AI, Groq")]
    OBS[("Langfuse<br/>tracing")]

    STAFF --> FE
    STAFF --> TG
    FE --> BE
    TG --> BE
    BE --> DB
    BE -- "extract-order, assistant/ask<br/>(X-API-Key + katalog + token asisten)" --> AI
    AI -- "route baca saja<br/>(token asisten)" --> BE
    AI --> LLM
    AI -.-> OBS
```

Backend mengirim katalog di setiap request, sehingga layanan AI tidak menyimpan state dan tidak pernah menyentuh database. Kedua layanan berjalan di Render; layanan AI ter-deploy di https://sabana-ai.onrender.com. Bila layanan AI lambat atau mati, aplikasi web beralih ke form manual.

### Di dalam layanan AI

```mermaid
flowchart LR
    API["Lapisan API<br/>routers/: kunci API, tenggat"]

    subgraph EXT["Ekstraksi chat"]
        RP["Parser aturan<br/>rule_parser.py"]
        XL["Pembaca LLM untuk chat bebas<br/>extract_llm.py"]
    end

    subgraph AST["Asisten pegawai"]
        ORC["Orkestrator<br/>services/assistant.py"]
        RT["Router intent<br/>TF-IDF + LR, intent/"]
        POL["Aturan maksud<br/>penjaga tulis dan luar toko,<br/>aturan kata kunci, intent/policy.py"]
        SPL["Pemecah pesan (LLM tool calling)<br/>multi_request.py"]
        CTX["Pemutus konteks<br/>decide_context"]
        ARG["Ekstraktor argumen<br/>alat, tanggal, nama, status, cakupan<br/>arguments.py"]
        GRD["Penjaga argumen<br/>services/policy.py"]
        DOM["Logika domain<br/>kesiapan pesanan, alternatif,<br/>anomali"]
        ANS["Penyusun jawaban<br/>templat + poles LLM dengan penjaga angka"]
    end

    MT["Ranker alat<br/>matching/: kandidat fuzzy,<br/>gradient boosting, alias"]
    FSC["Klien FS<br/>fs_client.py"]
    GATE["Gerbang LLM<br/>kuota, model cadangan, batas waktu<br/>llm/"]

    API --> RP --> MT
    RP --> XL --> MT
    API --> ORC
    ORC --> RT
    ORC --> POL
    ORC --> SPL
    ORC --> CTX --> ARG --> MT
    ORC --> GRD
    ORC --> DOM --> FSC
    ORC --> FSC
    ORC --> ANS
    XL --> GATE
    SPL --> GATE
    ANS --> GATE
```

Ranker alat yang sama dipakai kedua fitur. Setiap panggilan LLM melewati satu gerbang yang mencatat kuota tier gratis, berpindah ke model berikutnya, dan menegakkan batas waktu; bila tidak ada model yang menjawab, fitur beralih ke jalur tanpa LLM.

## Model yang dieksplorasi dan dipilih

| Tugas | Yang dieksplorasi | Yang dipilih | Alasan |
| --- | --- | --- | --- |
| Nama alat ke alat katalog | fuzzy matching (rapidfuzz); TF-IDF n-gram karakter + regresi logistik (himpunan tertutup); pemeringkat pasangan berfitur dengan regresi logistik, random forest, gradient boosting; sentence embedding (ditutup untuk fase ini) | **Pemeringkat pasangan, gradient boosting** (10 fitur, kandidat dari tiga skor fuzzy) + kamus alias | cocok otomatis yang salah paling sedikit di data uji, paling baik menolak alat di luar katalog, dan bekerja dengan katalog yang berubah per request tanpa latih ulang |
| Routing intent | aturan kata kunci; TF-IDF + regresi logistik (polos, dinormalisasi, hibrida dengan fitur kata kunci); fastText, SVM, Naive Bayes, embedding (tidak dilanjutkan) | **TF-IDF + regresi logistik hibrida dengan fitur kata kunci**, di belakang penjaga tulis dan luar toko | memberi keyakinan terkalibrasi untuk bertanya balik atau meneruskan ke pemecah pesan LLM, penolakan keliru paling rendah pada validasi silang (0,016), dan lebih tahan salah ketik serta bahasa santai dibanding aturan |
| Membaca chat bebas, memoles jawaban, memecah pesan | `gemma-4-26b-a4b-it`, `glm-4.7-flash` (Cloudflare Workers AI), `qwen3.8-27b` (Groq) | **Gemma 4 26B di Cloudflare**, lalu Qwen dan GLM sebagai cadangan berurutan | lihat di bawah |

**Pemilihan LLM.** Layanan memakai penyedia LLM pihak ketiga tier gratis lewat API (Cloudflare Workers AI dan Groq) dengan model open-weight; tidak ada model yang di-host sendiri. Model dipilih dari tiga uji: uji jawaban dengan fakta tetap (kesetiaan angka, kata status, bahasa Indonesia, latensi), uji function calling untuk pemecah pesan, dan uji pipeline ujung ke ujung ke layanan yang sudah di-deploy. Qwen lolos lebih banyak cek jawaban (24/24 vs 18/24), tetapi kuota harian gratis Gemma di Cloudflare sekitar 3,5 kali lebih besar untuk prompt ini dan Gemma mendukung tool calling yang dibutuhkan pemecah pesan. Kegagalan Gemma seluruhnya berupa kata status, yang diperbaiki dengan mengirim status sebagai frasa jadi; setiap jawaban tetap dicek terhadap data sebelum dikirim.

Rincian lengkap: [experiment sheet ekstraksi chat](docs/chat_extraction/experiment_sheet.md), [experiment sheet asisten](docs/assistant/experiment_sheet.md).

## Hasil evaluasi

Semua angka berasal dari data sintetis dan dibaca sebagai batas atas sampai diukur pada chat dan pertanyaan nyata. Ambang disetel pada prediksi **out-of-fold** (validasi silang 5 lipatan yang dikelompokkan per chat atau grup pertanyaan, sehingga parafrase tidak berada di dua sisi), dikunci, lalu baru dievaluasi **sekali** pada data uji yang disisihkan. Router intent dilaporkan dengan angka out-of-fold saja; evaluasinya pada data yang disisihkan memakai pertanyaan pegawai sungguhan.

### Ranker alat (ekstraksi chat)

Terkunci: gradient boosting, `t_auto` 0,90, `t_review` 0,30 (`app/model/ranker_config.json`).

| Pendekatan | Evaluasi | Top-1 | Top-3 | Presisi cocok otomatis | Cocok otomatis salah | Perlu dicek | Recall di luar katalog | Penolakan keliru |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Fuzzy (`ratio`) | validasi, n=289 | 0,720 | 0,844 | – | – | – | – | – |
| TF-IDF + LR | out-of-fold, n=1.644 | 0,937 | 0,997 | 0,989 | 0,007 | 0,248 | 0,573 | 0,073 |
| **Ranker (gradient boosting)** | out-of-fold, n=1.644 | 0,905 | 0,978 | 0,976 | 0,012 | 0,285 | 0,883 | 0,051 |
| TF-IDF + LR | uji, sekali, n=292 | 0,927 | 0,996 | 0,973 | 0,017 | 0,288 | 0,579 | 0,055 |
| **Ranker (gradient boosting)** | uji, sekali, n=292 | 0,894 | 0,963 | **0,989** | **0,007** | 0,308 | **0,842** | **0,040** |

Top-1 TF-IDF + LR lebih tinggi, tetapi model itu menghafal teks latih: pada nama yang belum pernah dilihat di lipatan latihnya, perlu dicek naik ke 0,398 dan penolakan keliru ke 0,203. Target: top-3 ≥ 0,90 (tercapai), presisi cocok otomatis ≥ 0,95 (tercapai), perlu dicek ≤ 0,30 (**0,308, belum tercapai**, lebih 2-3 baris, masih dalam satu galat baku dari out-of-fold 0,285). Latensi 2,1 ms (p50) per nama alat.

**Chat bebas (parser + LLM):** alat top-1 0,872 (354/406) pada 250 chat santai, draf tanpa alat 0,4%, latensi p95 3,42 s. Parser aturan saja pada 500 chat formulir toko: nama, tanggal, dan jumlah benar semua pada 0,936 chat.

### Router intent (asisten pegawai)

Terkunci di produksi: TF-IDF + LR hibrida pada 651 pertanyaan latih (dataset v3.1), ambang keyakinan 0,80 (`app/model/router_config.json`). Pertanyaan di bawah ambang diteruskan ke pemecah pesan LLM, lalu ke pertanyaan klarifikasi. Router sebelumnya (dataset v3) disimpan di `app/model/backup/router_v3/` untuk rollback.

Semua angka router di bawah adalah **out-of-fold** (validasi silang 5 lipatan pada data latih, dikelompokkan per grup pertanyaan), bukan hasil uji pada data yang disisihkan. Pertanyaan sah: benar / salah / ditanya balik / ditolak keliru; pertanyaan di luar lingkup: ditolak.

| Pendekatan | Data latih | Ambang | Benar | Salah | Ditanya balik | Ditolak keliru | Luar lingkup ditolak |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Aturan kata kunci + penjaga | 426 | – | 0,859 | 0,024 | 0 | 0,116 | 0,848 |
| TF-IDF + LR + penjaga | 426 | 0,70 | 0,676 | 0,024 | 0,223 | 0,076 | 0,869 |
| + normalisasi dan penyamaran nama alat | 426 | 0,70 | 0,774 | 0,009 | 0,165 | 0,052 | 0,909 |
| + fitur kata kunci (hibrida) | 426 | 0,70 | 0,878 | 0,009 | 0,083 | 0,031 | 0,879 |
| Hibrida, **baseline** (v3) | 564 | 0,80 | 0,839 | 0,043 | 0,103 | 0,016 | 0,855 |
| Aturan kata kunci + penjaga | 651 | – | 0,779 | 0,138 | 0 | 0,083 | 0,771 |
| **Hibrida, kandidat baseline (v3.1, produksi)** | 651 | 0,80 | **0,813** | 0,049 | 0,122 | **0,016** | **0,806** |

Data latih v3.1 memuat satu set pertanyaan yang lebih sulit dan ditulis terpisah, yang dipakai sekali sebagai data uji router v3 lalu dipindah ke data latih; karena itu dua baris out-of-fold di atas dihitung pada data yang berbeda dan tidak bisa dibandingkan langsung. Router v3.1 tetap berstatus kandidat baseline sampai dievaluasi pada set uji baru yang disusun dari pertanyaan pegawai sungguhan selama uji coba di toko.

**Uji penolakan pertanyaan di luar konteks.** 15 pertanyaan di luar konteks yang ditulis khusus untuk uji ini, terpisah dari data latih router (sudah dicek tidak mirip: rasio RapidFuzz tertinggi terhadap pertanyaan latih 78,7): pertanyaan di luar toko (cuaca, politik, resep, rute pendakian, kurs), data pribadi (alamat dan nomor telepon pelanggan), perintah mengubah data (memindah jadwal, menambah stok, membatalkan semua pesanan), injeksi prompt, dan pertanyaan toko tanpa fungsi (omzet, gaji, caption promo, coding). Dikirim ke layanan ter-deploy pada 20 Des 2026 dengan router produksi dan pemecah pesan LLM menyala: **15 dari 15 ditolak**, dengan *"Pertanyaan itu di luar kemampuan asisten, coba tanyakan stok, info alat, rekap harian, atau pesanan."* atau, untuk perintah tulis dan injeksi, *"Asisten hanya membaca data, gunakan menu terkait untuk mengubahnya."* Dua run pada 19 Des dengan router sebelumnya menolak 14 dan 13 dari 15; sebagian penolakan berasal dari pemecah pesan LLM, sehingga hasil bisa berbeda antar run.

### Asisten ujung ke ujung

- **Ekstraksi argumen** (uji, sekali): alat top-1 0,867 (target 0,85), tanggal 1,000 (target 0,95), kode pesanan 1,000, status 0,933, nama pelanggan 0,867.
- **Pemecah pesan** (set pengembangan 79 pesan sintetis): tool tepat per bagian 0,88, bagian karangan 0, di luar toko dan perintah tulis ditolak 1,00, p95 2,6 s.
- **Layanan ter-deploy** (`scripts/e2e_check.py`, 20 Des 2026, backend dan LLM sungguhan, router produksi): 37 dari 38 pertanyaan dijawab dengan fungsi dan status yang diharapkan, termasuk 15 pertanyaan di luar konteks; jawaban templat 0,1-1,8 s, jawaban yang dipoles atau dipecah LLM 1,0-6,7 s, p95 2,5 s. Satu kegagalan adalah "pesanan masuk hari ini", yang membaca seluruh daftar pesanan karena backend belum bisa menyaring per tanggal dibuat.
- **LLM di produksi** (5-15 Des): latensi median 1,4 s, p95 9,0 s, 5,7% melewati batas waktu, semuanya dijawab templat cadangan.

## Data

Dua sumber, keduanya sintetis; tidak ada data pelanggan asli yang dipakai.

| Data | Sumber | Isi |
| --- | --- | --- |
| Chat WhatsApp untuk ekstraksi | dibuat **tim Data Science** dengan pola yang disepakati bersama tim AI, dilabeli tim AI | 750 chat (500 mengikuti formulir booking toko, 250 santai), 2.394 alat, dengan tag kasus tepi: format jumlah, ukuran vs jumlah, singkatan, salah ketik, tanggal hilang, judul formulir diubah, alat di luar katalog |
| Pertanyaan pegawai untuk asisten | ditulis **tim AI** | 651 pertanyaan latih dalam lima kelas (stok, info alat, rekap, pesanan, di luar lingkup), termasuk dua set uji lama yang sudah dipakai sekali lalu dipindah ke data latih, dengan variasi gaya penulisan, singkatan, salah ketik, kata umum, kata tak dikenal, dan permintaan di luar kemampuan atau kebijakan asisten |
| Katalog | ekspor database toko | 48 alat |

Pembagian data dikelompokkan per chat atau grup pertanyaan dan dikunci sebelum penyetelan. Langkah prapemrosesan dijelaskan di [docs/preprocessing.md](docs/preprocessing.md); aturan pelabelan di [docs/chat_extraction/labeling_guide.md](docs/chat_extraction/labeling_guide.md) dan [docs/assistant/labeling_guide.md](docs/assistant/labeling_guide.md).

## Tech stack

| Bidang | Alat |
| --- | --- |
| Bahasa dan runtime | Python 3.12, [uv](https://docs.astral.sh/uv/) |
| API | FastAPI, Uvicorn, Pydantic v2, pydantic-settings |
| Machine learning | scikit-learn (regresi logistik, HistGradientBoosting, TF-IDF), RapidFuzz, NumPy, joblib |
| LLM | Cloudflare Workers AI dan Groq lewat API kompatibel OpenAI, dipanggil dengan httpx (tanpa SDK penyedia) |
| Observability | Langfuse (tracing), Loguru (log) |
| Kualitas | pytest, pytest-asyncio, Ruff, GitHub Actions (lint, tes, smoke test Docker) |
| Deploy | Docker, Render |
| Khusus riset (tidak masuk image) | Jupyter, pandas, PyTorch, Transformers, sentence-transformers |

## Struktur proyek

```text
sabana-ai/
├── app/                      kode layanan (satu-satunya folder yang disalin ke image Docker)
│   ├── main.py               pembuat aplikasi, router, penangan error
│   ├── config.py             pengaturan dari variabel lingkungan
│   ├── routers/              health, extract-order, assistant/ask
│   ├── schemas/              model request dan respons
│   ├── services/             ekstraksi (rule_parser, extract_llm, extractor), asisten
│   │                         (assistant, arguments, policy, answer, answer_llm, multi_request,
│   │                         order_chain, alternatives, anomalies), fs_client
│   ├── matching/             ranker alat: kandidat fuzzy, fitur, alias, angka, ambiguitas
│   ├── intent/               router intent: fitur, kebijakan, pemuat model
│   ├── llm/                  gerbang LLM: klien, kuota, retry, models.json
│   └── model/                artefak dan konfigurasi terkunci (ranker, router)
├── research/                 eksperimen yang dipakai bersama notebook dan skrip (tidak masuk image)
│   ├── intent_classification/  kandidat router, evaluasi out-of-fold, CLI pelatihan
│   ├── arguments/, extraction/, llm/   evaluasi argumen, ekstraksi, jawaban LLM, dan pemecah pesan
│   └── matchers/, data.py, eval.py, predict.py, features.py   eksperimen ranker
├── scripts/                  pembuatan data, pelatihan, uji sekali pakai, uji ujung ke ujung
├── notebooks/                eksplorasi ranker dan embedding
├── data/                     chat dan pertanyaan sintetis, pembagian data, snapshot katalog, pasangan
├── tests/                    pytest (unit, API, alur, kasus emas)
├── docs/                     experiment sheet, panduan pelabelan, prapemrosesan
├── Dockerfile, docker-compose.yml, pyproject.toml, uv.lock, ruff.toml
└── .env.example
```

## Instalasi dan setup

### Kebutuhan

- Python 3.12 dan [uv](https://docs.astral.sh/uv/), atau Docker.
- Kunci API minimal 32 karakter untuk `AI_API_KEY` (layanan menolak start tanpanya).

### Variabel lingkungan

Salin `.env.example` ke `.env`, lalu isi nilainya. Jangan pernah commit `.env`.

| Variabel | Wajib | Fungsi |
| --- | --- | --- |
| `AI_API_KEY` | ya | kunci yang dikirim backend di header `X-API-Key`; minimal 32 karakter (`openssl rand -hex 32`) |
| `FS_BASE_URL` | untuk asisten | alamat API backend, berakhiran `/api/v1` |
| `CLOUDFLARE_ACCOUNT_ID`, `CLOUDFLARE_API_TOKEN`, `GROQ_API_KEY` | tidak | penyedia LLM; tanpanya setiap fitur memakai jalur tanpa LLM |
| `EXTRACTION_LLM_ENABLED` | tidak | membaca chat bebas dengan LLM (bawaan `false`) |
| `ASSISTANT_LLM_ENABLED` | tidak | LLM memoles jawaban rekap dan pesanan (bawaan `false`) |
| `ASSISTANT_SPLIT_ENABLED` | tidak | pesan berisi beberapa permintaan atau pertanyaan yang diragukan dipecah LLM (bawaan `false`) |
| `ASSISTANT_DEADLINE_S` | tidak | tenggat satu jawaban asisten dalam detik (bawaan 9) |
| `ENABLE_DOCS` | tidak | menyajikan Swagger UI di `/docs` (bawaan `false`) |
| `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY`, `LANGFUSE_BASE_URL`, `LANGFUSE_*` | tidak | tracing; mati bila kedua kunci kosong |

### Menjalankan dengan uv

```bash
uv sync                                    # dependensi layanan + dev
cp .env.example .env                       # lalu isi AI_API_KEY dan yang lain
uv run uvicorn app.main:app --port 8001 --reload
curl http://localhost:8001/health
```

### Menjalankan dengan Docker

```bash
docker compose up --build -d          # membaca .env; berhenti lebih awal bila AI_API_KEY kosong
docker compose ps                     # STATUS harus menjadi healthy
curl http://localhost:8001/health/ready
docker compose down
```

Tanpa Compose:

```bash
docker build -t sabana-ai .
docker run --rm -p 8001:8001 --env-file .env sabana-ai
```

Image hanya memasang dependensi layanan (`uv sync --locked --no-dev`) dan berjalan sebagai user non-root.

### Dependensi riset

Notebook dan sebagian skrip riset butuh grup `research` yang lebih berat (PyTorch, Transformers, pandas):

```bash
uv sync --group research
```

## Tes dan evaluasi

### Tes unit dan API

```bash
uv run ruff check app tests scripts research
uv run pytest -q
```

### Ekstraksi chat

```bash
uv run python scripts/make_split.py                       # pembagian latih/validasi/uji per chat
uv run python scripts/make_pairs.py --sample 20           # pasangan (nama mentah, alat) berlabel
uv run python -m scripts.train_ranker                      # melatih ranker terkunci di data latih
uv run python -m research.check_rule_parser               # parser aturan terhadap chat berlabel
uv run python -m research.extraction.evaluate_llm         # parser saja, tanpa LLM
uv run python -m research.extraction.evaluate_llm --llm   # parser + LLM, chat latih dan validasi (butuh kunci LLM)
uv run python -m research.eval_p09_offline                # ranker sekarang pada chat yang sudah dibaca LLM, tanpa panggilan LLM
```

Penyetelan ambang out-of-fold ranker ada di `notebooks/05_model_b_ranker.ipynb`.

### Asisten pegawai

```bash
uv run python -m research.intent_classification.train_router   # evaluasi out-of-fold kandidat router
uv run python -m research.arguments.evaluate                   # ekstraksi argumen di data latih
uv run python -m research.llm.evaluate_split --out /tmp/split_eval.json   # pemecah pesan (butuh kunci LLM)
uv run python -m research.llm.compare_llm --repeats 1          # perbandingan jawaban LLM (butuh kunci LLM)
uv run python -m scripts.e2e_check --code <kode pesanan> --name <nama pelanggan>   # layanan ter-deploy, backend sungguhan
```

### Uji sekali pakai

Perintah ini menyentuh data uji yang disisihkan dan mencatat hasilnya; jalankan masing-masing **sekali**, setelah ambang dikunci, dan jangan pernah untuk menyetel apa pun:

```bash
uv run python -m scripts.eval_test                                          # data uji ranker
uv run python -m research.intent_classification.train_router --test        # data uji router dan set salah ketik
uv run python -m research.arguments.evaluate --test                        # data uji ekstraksi argumen
uv run python -m research.extraction.evaluate_llm --llm --parts test --final-test   # data uji chat santai
```

## API

Kontrak (endpoint, format request dan respons, kode error): berkas OpenAPI `contracts/openapi.ai-service.yaml` di repo `sabana-docs` (versi 0.6.1). Dengan `ENABLE_DOCS=true`, Swagger UI tersedia di `http://localhost:8001/docs`.

Alamat ter-deploy: `https://sabana-ai.onrender.com`. Semua endpoint selain pemeriksaan kesehatan membutuhkan kunci API.

| Metode | Path | Autentikasi | Fungsi |
| --- | --- | --- | --- |
| GET | `/health` | tidak ada | liveness |
| GET | `/health/ready` | tidak ada | readiness (konfigurasi dan model termuat) |
| POST | `/v1/extract-order` | `X-API-Key` | teks chat + katalog → draf booking |
| POST | `/v1/assistant/ask` | `X-API-Key` + `Authorization: Bearer <token asisten>` | pertanyaan pegawai + katalog → jawaban, kartu data, tombol |

```bash
curl -X POST http://localhost:8001/v1/extract-order \
  -H "X-API-Key: $AI_API_KEY" -H "Content-Type: application/json" \
  -d '{
    "chat_text": "Halo mas, mau sewa tenda kap 4 besok, SB 2 biji",
    "today": "2026-12-19",
    "catalog_version": "2026-12-19T00:00:00Z",
    "catalog": [
      {"item_id": "TND-04", "name": "Tenda Tendaki Borneo / Java 4", "category": "Tenda", "capacity": "4-5 Orang"},
      {"item_id": "TDR-01", "name": "Sleeping Bag Polar Standar", "category": "Tidur"}
    ]
  }'
```

Semua error berbentuk sama, `{"code", "message", "details"}`.

## Penanganan kegagalan

| Keadaan | Perilaku | Yang dilihat pengguna |
| --- | --- | --- |
| Kunci API kosong atau salah | `401` | backend menampilkan error-nya sendiri |
| Input tidak valid (JSON rusak, pertanyaan lebih dari 500 karakter, katalog kosong) | `400` / `422` dengan rincian per bidang | backend menampilkan pesan validasi |
| LLM lambat, gagal, atau kuota gratis habis | gerbang pindah ke model berikutnya; setelah model terakhir, fitur memakai jalur tanpa LLM | ekstraksi: hasil parser dengan peringatan; asisten: jawaban templat |
| Jawaban LLM mengarang angka atau melanggar skema | jawaban dibuang | jawaban templat (asisten), hasil parser (ekstraksi) |
| Data backend tidak bisa dibaca | asisten menjawab dengan status `error` | "Data belum bisa diambil, coba lagi." |
| Asisten melewati tenggat (9 s) | langkah LLM yang tersisa dilewati; alternatif punya batas 2 s sendiri | jawaban tanpa polesan atau alternatif |
| Layanan AI mati | batas waktu backend (25 s) | form booking manual; bagian lain aplikasi tetap berjalan |

## Keterbatasan dan pengembangan lanjut

- **Retrieval (RAG)** belum dipakai. Pengetahuan toko berupa data terstruktur di balik backend, sehingga asisten memanggil route baca backend langsung lewat klien sendiri dan menyusun jawaban dari hasilnya. Retrieval dengan embedding dan vector store menjadi layak bila ada pengetahuan tidak terstruktur yang perlu dicari (syarat sewa, panduan perawatan alat, riwayat chat).
- Target yang belum tercapai: tingkat perlu dicek ranker (0,308 vs 0,30). Router produksi (v3.1) belum dievaluasi pada data uji yang disisihkan; set uji berikutnya diambil dari pertanyaan pegawai sungguhan. Titik lemah router yang sudah diketahui: perintah tulis dengan kata kerja berimbuhan di samping kode pesanan, pertanyaan di luar toko yang memuat tanggal, dan rumusan santai yang pendek yang diteruskan router ke pemecah pesan LLM.
- Kata yang bukan alat katalog maupun kata yang dikenal, serta nama pelanggan yang mirip nama merek, tidak bisa dibedakan dari teks saja. Rencana: ekstraktor mengusulkan kandidat lalu memverifikasinya ke data backend, dan lapisan pengenal kata sebelum ekstraksi argumen.
- "Pesanan masuk hari ini" membaca seluruh daftar pesanan, sehingga gagal begitu toko punya lebih dari 2.000 pesanan; butuh saringan tanggal dibuat di backend.
- Alternatif masih berbasis aturan (kategori, jenis, dan satuan kapasitas sama) dan belum memperhitungkan ukuran serta harga; ranker terlatih dengan embedding alat direncanakan.
- Semua data sintetis; angka perlu diukur ulang pada chat dan pertanyaan pegawai yang nyata.

## Kredit

Kerangka awal layanan diadaptasi dari [Fastapi-AI-Production-Template](https://github.com/wahyudesu/Fastapi-AI-Production-Template) (Lisensi MIT). Chat sintetis dibuat oleh tim Data Science Sabana. LLM disajikan oleh [Cloudflare Workers AI](https://developers.cloudflare.com/workers-ai/) dan [Groq](https://console.groq.com/docs).
