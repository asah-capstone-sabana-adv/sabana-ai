# Kandidat Penyedia dan Model LLM untuk Asisten Pegawai

Dibuat 2026-11-28, dipindah ke `docs/assistant/` dan diperbarui 2026-12-04 (Groq ditambahkan, kebijakan data dicek ke dokumentasi resmi). Penyusun: AI Engineering. Dipakai untuk gerbang LLM (ASST-10), jawaban LLM (ASST-11), dan uji kandidat model (ASST-14).

Semua angka kuota adalah **estimasi dari asumsi**, bukan hasil ukur. Batas free tier bisa berubah dan berbeda antar akun, jadi nama model dan batasnya disimpan di konfigurasi, bukan di kode.

## 1. Ringkasan keputusan (2026-12-04)

| Keputusan | Status |
| --- | --- |
| Urutan penyedia asisten: Cloudflare Workers AI, lalu Groq, lalu Gemini API sebagai pilihan terakhir | Diputuskan |
| Eksplorasi dan percobaan memakai Cloudflare dan Groq; Gemini hanya bila keduanya tidak tersedia | Diputuskan |
| Groq dipakai sebagai cadangan, bukan utama, karena TPD-nya paling sempit | Diputuskan |
| Pembagian kuota antarfitur: Cloudflare untuk asisten, Groq untuk ekstraksi chat (post-MVP), sehingga jatah asisten di Cloudflare tidak lagi 40% | Usulan, menunggu volume ekstraksi |
| Model Groq yang dipertimbangkan: `qwen/qwen3.8-27b` dan `openai/gpt-oss-20b` | Keduanya masuk uji |
| Zero Data Retention di Groq dinyalakan | Diputuskan (tidak ada fitur penyimpanan yang dipakai) |
| Gerbang memakai format Chat Completions OpenAI, sehingga ketiga penyedia cukup dibedakan lewat base URL, kunci, dan nama model | Usulan (ASST-10a) |

## 2. Asumsi perhitungan

- Satu pertanyaan = satu panggilan LLM (router TF-IDF tidak memanggil LLM).
- **Profil terburuk: 2.000 token masukan dan 300 token keluaran** (2.300 token). **Profil normal: 900 dan 150** (1.050 token). Prompt ASST-11 (bagian 8.7 dokumen desain) diperkirakan lebih kecil dari profil normal; ukur token asli.
- Kebutuhan awal: **100 pertanyaan per hari**, jam operasional 12 jam.
- Jatah asisten **40%** dari kuota penyedia bila kuota dipakai bersama ekstraksi chat dan ringkasan dashboard. Bila satu penyedia khusus untuk asisten, pakai kolom 100%.
- Mode thinking mati. Kalau menyala, token keluaran bisa jauh di atas asumsi.

## 3. Perbandingan penyedia

| | Cloudflare Workers AI | Gemini API (free tier) | Groq (free tier) |
| --- | --- | --- | --- |
| Prompt dipakai melatih model | **Tidak** untuk pemrosesan Cloudflare. Model pihak ketiga tetap tunduk pada lisensinya | **Ya.** Unpaid Services dipakai untuk mengembangkan produk Google dan bisa dibaca peninjau manusia; Google meminta tidak mengirim data pribadi | **Tidak** |
| Penyimpanan | Tidak disimpan setelah respons, kecuali kewajiban hukum | Lihat syarat Gemini API | Tidak disimpan secara bawaan; log sementara maks 30 hari untuk troubleshooting atau penyalahgunaan; bisa Zero Data Retention |
| Bentuk kuota | 10.000 neuron per hari **per akun, dipakai bersama semua model** | RPM, TPM, RPD **per model** | RPM, RPD, TPM, TPD **per model** |
| Reset harian | 00:00 UTC (07:00 WIB) | **(cek)** | Siklus 24 jam; waktu reset dibaca dari header `x-ratelimit-reset-requests` **(cek di respons asli)** |
| Kuota habis | HTTP 429, kode 3036 | HTTP 429 | HTTP 429 dengan `retry-after` |
| Format OpenAI | `https://api.cloudflare.com/client/v4/accounts/{account_id}/ai/v1`, model `@cf/...` | `https://generativelanguage.googleapis.com/v1beta/openai/` | `https://api.groq.com/openai/v1` |

**Catatan Gemini.** Jawaban asisten hanya mengirim nama pendek ("Rani S."), bukan nama lengkap atau nomor WhatsApp. Meski begitu, prompt free tier Gemini bisa dibaca manusia, jadi Gemini ditempatkan sebagai **pilihan terakhir**, baik di produksi maupun di eksperimen.

## 4. Shortlist per penyedia (profil terburuk)

### 4.1 Cloudflare Workers AI

| Model | Peran | Neuron/permintaan | Permintaan/hari (100%) | Permintaan/hari (40%) | Cukup 100/hari pada 40%? |
| --- | --- | --- | --- | --- | --- |
| `qwen3-30b-a3b-fp8` | Kandidat utama | 18,39 | 544 | 217 | ya |
| `gemma-4-26b-a4b-it` | Kandidat utama | 26,36 | 379 | 152 | ya |
| `llama-3.1-8b-instruct-fp8-fast` | Pembanding murah | 18,70 | 535 | 214 | ya |
| `glm-4.7-flash` | Kandidat tambahan | 21,92 | 456 | 182 | ya |
| `glm-5.3-flash` | Kandidat tambahan | 40,91 | 244 | 98 | mepet |
| `gpt-oss-20b` | Kandidat tambahan | 44,55 | 224 | 90 | tidak |
| `llama-4-scout-17b-16e-instruct` | Pembanding kualitas | 72,27 | 138 | 55 | tidak |
| `gemma-sea-lion-v4-27b-it` | Pembanding kualitas bahasa | 78,90 | 127 | 51 | tidak |

Neuron per permintaan = (2.000 × harga neuron masukan + 300 × harga neuron keluaran) / 1 juta. Permintaan per hari = 10.000 / neuron per permintaan. Karena kuota per akun, angka ini berlaku untuk **satu model saja**; memakai beberapa model membagi kuota yang sama.

### 4.2 Gemini API

| Model | Peran | RPM | TPM | RPD | RPM efektif | Pertanyaan/hari (100%) | Pada 40% | Cukup 100/hari pada 40%? |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Gemma 4 26B | Kandidat utama | 30 | 16K | 14.400 | 7,0 | 5.009 | 2.003 | ya |
| Gemma 4 31B | Kandidat tambahan | 30 | 16K | 14.400 | 7,0 | 5.009 | 2.003 | ya |
| Gemini 3.5 Flash Lite | Kandidat utama | 15 | 250K | 500 | 15,0 | 500 | 200 | ya |
| Gemini 3.1 Flash Lite | Kandidat cadangan | 15 | 250K | 500 | 15,0 | 500 | 200 | ya |
| Gemini 3.6 Flash | Pembanding kualitas saja | 5 | 250K | 20 | 5,0 | 20 | 8 | tidak |
| Gemini 3.8 Flash | Pembanding kualitas saja | 5 | 250K | 20 | 5,0 | 20 | 8 | tidak |

RPM efektif = yang lebih kecil antara RPM dan TPM / 2.300. Pertanyaan per hari = yang lebih kecil antara RPD dan RPM efektif × 720 menit.

### 4.3 Groq

Batas dari konsol Groq (2026-12-04). Dari model free tier, hanya tiga yang bisa menyusun jawaban teks; sisanya model suara (`whisper`, `orpheus`) atau pengklasifikasi keamanan (`llama-prompt-guard-2`, `gpt-oss-safeguard-20b`).

| Model | Peran | RPM | RPD | TPM | TPD | Pertanyaan/hari (100%) terburuk / normal | Pada 40% terburuk / normal | Cukup 100/hari pada 40%? |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `qwen/qwen3.8-27b` | Kandidat cadangan | 30 | 1.000 | 8K | 200K | 87 / 190 | 35 / 76 | tidak |
| `openai/gpt-oss-20b` | Kandidat cadangan | 30 | 1.000 | 8K | 200K | 87 / 190 | 35 / 76 | tidak |
| `openai/gpt-oss-120b` | Pembanding kualitas | 30 | 1.000 | 8K | 200K | 87 / 190 | 35 / 76 | tidak |

Penghambatnya TPD: 200.000 / 2.300 ≈ 87 (terburuk), 200.000 / 1.050 ≈ 190 (normal). RPM efektif = 8.000 / 2.300 ≈ 3,5. `gpt-oss` punya mode penalaran yang menambah token keluaran, jadi angka sebenarnya bisa lebih kecil.

`meta-llama/llama-prompt-guard-2-86m` (14.400 RPD) bisa jadi pengaman prompt injection post-MVP.

## 5. Kapasitas untuk eksperimen

Untuk uji kandidat model (ASST-14b), yang penting adalah berapa panggilan per hari per model, bukan jatah 40%. Satu putaran = 20-30 pertanyaan × 3 kali jalan ≈ **90 panggilan per model**. Hitungan memakai profil terburuk dan 24 jam.

| Urutan | Penyedia dan model | Panggilan/hari per model | Penghambat | Putaran per hari |
| --- | --- | --- | --- | --- |
| 1 | Gemini: Gemma 4 26B, Gemma 4 31B | ~10.000 | TPM 16K | sangat banyak |
| 2 | Cloudflare: `qwen3-30b-a3b-fp8`, `llama-3.1-8b-instruct-fp8-fast` | ~540, **dibagi semua model di akun** | neuron harian | sekitar 6 untuk satu model, atau satu putaran untuk 5-6 model |
| 3 | Gemini: 3.5 Flash Lite, 3.1 Flash Lite | 500 | RPD | sekitar 5 |
| 4 | Groq: `qwen3.8-27b`, `gpt-oss-20b`, `gpt-oss-120b` | ~87 | TPD 200K | sekitar 1, mepet |
| 5 | Gemini: 3.6 Flash, 3.8 Flash | 20 | RPD | kurang dari 1 |

Gemma 4 lewat Gemini API paling longgar kuotanya, tetapi **eksperimen memakai Cloudflare dan Groq** (keputusan 2026-12-04). Gemini dipakai hanya bila keduanya tidak tersedia, dan hanya dengan data contoh tanpa data pribadi. Dengan kuota Cloudflare dibagi semua model di akun dan Groq sekitar satu putaran per model per hari, rencanakan putaran uji lintas beberapa hari atau bagi model antarakun AI engineer (aturan kunci di dokumen desain bagian 4.4).

## 6. Urutan pengerjaan gerbang (ASST-10a)

1. **Satu klien Chat Completions format OpenAI** (`httpx`, tanpa SDK penyedia). Penyedia dibedakan lewat base URL, kunci, dan nama model di konfigurasi.
2. **Penyedia pertama: Cloudflare** (`qwen3-30b-a3b-fp8`), karena menjadi penyedia utama asisten dan kebijakan datanya aman untuk nama pendek.
3. **Kedua: Groq**, untuk memastikan klien yang sama jalan di penyedia lain dan untuk membaca header reset kuota.
4. **Terakhir: Gemini**, hanya sebagai pilihan terakhir (bagian 3).

Tes gerbang ada di `tests/test_llm_gate.py`.

## 7. Urutan uji model (ASST-14)

1. Cek dokumentasi resmi: dukungan prompt sistem, cara mematikan thinking, dan batas per menit Cloudflare untuk model non-frontier.
2. Siapkan set Q-jawaban: 20-30 pertanyaan dengan data fungsi contoh (bentuk di `app/schemas/assistant_internal.py`), tanpa data pribadi, termasuk hasil kosong dan pesanan terlambat.
3. **Putaran pertama (Cloudflare dan Groq):** `qwen3-30b-a3b-fp8` dan `gemma-4-26b-a4b-it` (Cloudflare), `qwen3.8-27b` dan `gpt-oss-20b` (Groq), serta `llama-3.1-8b-instruct-fp8-fast` sebagai pembanding murah. Satu model berversi tetap per putaran, suhu 0, thinking mati.
4. **Ukur** token masukan dan keluaran asli, latensi, lolos cek angka, dan kegagalan format. Hitung ulang kapasitas dengan token asli.
5. **Nilai kualitas** dengan metrik di `docs/assistant/experiment_sheet.md` bagian 4.3.
6. **Putaran kedua** hanya bila perlu: `glm-4.7-flash`, `gpt-oss-120b`, lalu `gemma-sea-lion-v4-27b-it`. Model Gemini (Gemma 4 26B, 3.5 Flash Lite) hanya bila kandidat Cloudflare dan Groq tidak ada yang layak.
7. **Putuskan** model utama dan cadangan (urutan tetap, bukan round robin), lalu catat di log keputusan dokumen desain.

## 8. Yang masih perlu dicek

- Waktu reset RPD Gemini.
- Batas per menit Cloudflare untuk model non-frontier, dan model mana yang hanya tersedia di paket berbayar (403, kode 5035).
- Nilai header reset Groq di respons asli.
- Dukungan prompt sistem dan cara mematikan thinking untuk tiap kandidat, termasuk Gemma 4 lewat format OpenAI di Gemini.
- Apakah TPM Gemini menghitung masukan saja atau masukan dan keluaran (di sini dihitung total).
- Token keluaran `gpt-oss` dengan mode penalaran.

## Sumber

- Cloudflare: [Data usage](https://developers.cloudflare.com/workers-ai/platform/data-usage/), [Pricing](https://developers.cloudflare.com/workers-ai/platform/pricing/), [Errors](https://developers.cloudflare.com/workers-ai/platform/errors/), [OpenAI compatible endpoints](https://developers.cloudflare.com/workers-ai/configuration/open-ai-compatibility/)
- Gemini: [Additional Terms of Service](https://ai.google.dev/gemini-api/terms), [OpenAI compatibility](https://ai.google.dev/gemini-api/docs/openai)
- Groq: [Your Data in GroqCloud](https://console.groq.com/docs/your-data), [Terms of Sale](https://console.groq.com/docs/terms-of-sale), [Rate Limits](https://console.groq.com/docs/rate-limits), [OpenAI Compatibility](https://console.groq.com/docs/openai)
