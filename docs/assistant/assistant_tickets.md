# Tiket AI Assistant: MVP dan Post-MVP

Dibuat 2026-12-01. Penyusun: AI Engineering. Desain lengkap ada di `docs/assistant/agentic_ai_brainstorm.md`; nomor bagian di bawah merujuk ke dokumen itu.

## Definisi MVP

Backend FS bisa memanggil endpoint asisten di layanan AI, dan pegawai bisa bertanya lewat kotak chat di HP untuk empat fungsi baca dasar (`cari_stok`, `info_alat`, `rekap_harian`, `cari_pesanan` termasuk status jaminan), dengan klarifikasi, penolakan, kartu data, dan tombol umpan balik. **Integrasi dengan FS termasuk MVP.**

**Target:** 1-8 Desember 2026. Uji pra-MVP (curl ke layanan AI dengan server tiruan FS) sampai 6 Desember; deploy dan uji di sistem 7-8 Desember. Endpoint penerus, token asisten, dan penjaga cakupan di FS perlu siap sekitar 5-6 Desember.

**Selesai bila:**
- Endpoint asisten ter-deploy di Render dengan `X-API-Key`, dan kontraknya ada di `sabana-docs`.
- Router dan ekstraksi argumen punya angka evaluasi di set uji berlabel.
- Pertanyaan uji yang sudah dirancang lolos lewat curl ke layanan AI lokal dengan server tiruan FS (uji pra-MVP).
- Satu pertanyaan per fungsi MVP berhasil dijawab end-to-end dari HP di sistem, dengan backend FS sungguhan.
- Jalur tanpa LLM (templat) tetap menjawab saat LLM dimatikan.

**Prinsip pengerjaan:** kontrak dulu. Sejak 2026-12-03 layanan AI memakai route baca FS yang sudah ada dan menyaring hasilnya sendiri, jadi FS tidak perlu membuat route `/assistant/*` untuk membaca data. Pengembangan tetap memakai server tiruan yang meniru bentuk respons route itu.

**Batas alat:** `cari_stok` dan `info_alat` menampilkan maksimal 5 alat per pertanyaan, termasuk kandidat alat ambigu. Bila lebih, 5 alat pertama dijawab dan `answer` menyebut alat yang belum dicek.

---

## Pembagian kerja AI (2026-12-04)

| Penanggung jawab | Tiket |
| --- | --- |
| AI 1 | ASST-05, ASST-06, ASST-07, ASST-10, ASST-11, ASST-12, ASST-13, ASST-15 |
| AI 2 | ASST-08, ASST-09, eksplorasi router (Linear SVM, Naive Bayes, word2vec), ASST-14 |

AI 1 memegang jalur pertanyaan menjadi fungsi dan argumen yang valid. AI 2 memegang jalur argumen menjadi data dan jawaban. Bentuk argumen (`item_ids`, tanggal, kode, status, nama) disepakati lebih dulu. Keluaran ASST-08 (`StockResult`, `RecapResult`, `OrderResult`) menjadi masukan ASST-09. Prioritas AI 2: ASST-08, ASST-09, lalu eksplorasi router. ASST-08 ditinjau AI 1 karena menyentuh token dan data pribadi.

### Persiapan sebelum eksplorasi router dibagi

| ID | Tugas |
| --- | --- |
| P1 | Pecah `train_router.py` menjadi modul di `research/intent_classification/`; preprocess, penanda, dan `decide` di `app/services/router_intent.py` |
| P2 | Dataset v2, total sekitar 500 pertanyaan. Semua tambahan masuk data latih dan berupa kelompok pertanyaan baru; 75 pertanyaan uji tetap |
| P3 | Jalankan ulang out-of-fold, cek ambang, dan kunci ulang `router_config.json` |
| P4 | Commit, push, dan issue konteks di repo `sabana-ai` |

### Eksplorasi router (batas 5 Desember)

| Pendekatan | Penanggung jawab | Catatan |
| --- | --- | --- |
| Aturan kata kunci, TF-IDF + regresi logistik, hibrida R1c | AI 1 | Sudah ada; R1c menjadi default MVP |
| fastText + regresi logistik | AI 1 | Vektor pralatih; subkata membantu salah ketik |
| Embedding ringan | AI 1 | Ukur juga RAM dan latensi |
| TF-IDF + Linear SVM | AI 2 | Perlu kalibrasi probabilitas |
| TF-IDF + Naive Bayes | AI 2 | |
| word2vec + regresi logistik | AI 2 | Opsional; vektor pralatih |

Semua kandidat dibandingkan secara out-of-fold dengan fold, seed, dan metrik yang sama. R1c diganti hanya bila ada kandidat yang jelas lebih baik. Data uji dijalankan **sekali**, setelah satu pemenang dikunci.

---

## Tiket MVP (sisi AI)

| ID | Tiket | Hasil | Bergantung pada | Target |
| --- | --- | --- | --- | --- |
| ASST-01 | Kontrak `POST /v1/assistant/ask` di kontrak AI 0.4.0 (request, header `X-API-Key` + `Authorization: Bearer <token asisten>`, respons `status`/`answer`/`data`/`options`/`meta`, kode galat) dan usulan akses baca ke backend FS (`contracts/proposal.assistant-read-routes.md`, diubah 2026-12-03) | PR di `sabana-docs` | A1 (diputuskan) | 2 Des; PR menunggu |
| ASST-02 | Aturan pelabelan pertanyaan (`docs/assistant/labeling_guide.md`) | Diperbarui 2026-12-02; sisa butir bagian 9 | | 2 Des |
| ASST-03 | Lembar eksperimen (`docs/assistant/experiment_sheet.md`) | Diperbarui 2026-12-02; target bagian 5 disetujui | ASST-02 | 2 Des |
| ASST-04 | Set pertanyaan sintetis berlabel (sekitar 30 latih + 15 uji per kelas, 5 kelas; termasuk "tidak dikenal" dengan tag `mencurigakan`), pembagian per `group_id`, set uji salah ketik | **Draf awal selesai 2026-12-02** (`scripts/build_assistant_questions.py`, `data/assistant/`: 231 pertanyaan, 156 latih, 75 uji, 75 uji salah ketik). Sisa: baca dan perbaiki data uji manual, tambah variasi dan nama dari DS | ASST-02, DS-A1, DS-A2 | 2-3 Des |
| ASST-05 | Router: baseline aturan kata kunci dan TF-IDF + regresi logistik, ambang dari validasi silang out-of-fold, artefak model | Modul router + angka di lembar eksperimen | ASST-04, P1-P3 | 5 Des |
| ASST-06 | Ekstraksi argumen: tanggal dan rentang, beberapa alat (matcher Model B, kandidat ambigu maks 3, maks 5 alat per pertanyaan), kode resi, status, nama pelanggan | Modul + tes | ASST-04 | 3-4 Des |
| ASST-07 | Policy engine: daftar putih fungsi, validasi argumen, batas 500 karakter dan 31 hari, daftar putih field, nama sebagian, tolak perintah tulis | Modul + tes | ASST-05, ASST-06 | 4 Des |
| ASST-08 | `fs_client.py`: pemanggil route FS yang sudah ada (`GET /items/{id}`, `/orders`, `/orders/{id}`, `/recaps/daily`) dengan httpx dan timeout 3 detik; alamat FS hanya dari env; maksimal 5 alat per pertanyaan; `httpx` dipindah ke dependensi utama; token diteruskan dan tidak masuk log; respons langsung disaring lewat daftar putih field (model Pydantic); rumus ready di satu fungsi; server tiruan dan tes kontrak bentuk respons | Modul + tiruan + tes | ASST-01 | 4 Des |
| ASST-09 | Penyusun jawaban: templat untuk semua fungsi dan status (`cari_stok` dan `info_alat` selalu templat, satu kalimat per alat, maksimal 5 alat), panjang per fungsi, potong 5 baris, total dihitung di kode | Modul + tes | Bentuk data dari ASST-08 | 5 Des |
| ASST-10 | Gerbang LLM: ember RPM/TPM/RPD per hari penyedia, semaphore, retry berbatas tenggat, metering log, satu titik kait observability | `app/services/llm.py` + tes | | 5 Des |
| ASST-11 | Penyusun jawaban lewat LLM untuk `rekap_harian` dan `cari_pesanan`, cek angka, jatuh ke templat | Modul + tes | ASST-09, ASST-10 | 6 Des |
| ASST-12 | Endpoint asisten di FastAPI (`require_api_key`, tenggat internal 8-10 detik), tes end-to-end dengan server tiruan, uji pra-MVP lewat curl | Router FastAPI + tes | ASST-07 s.d. ASST-11 | 6 Des |
| ASST-13 | Matikan `/docs`, `/redoc`, `/openapi.json` di produksi; deploy ke Render; uji di sistem dari HP dengan backend FS sungguhan | Deploy + uji sistem | ASST-12, FS-A1b, FS-A2, FS-A3 | 7-8 Des |
| ASST-14 | Uji kandidat model putaran pertama (20-30 pertanyaan, satu kunci resmi, model berversi tetap) | Tabel di lembar eksperimen | ASST-11 | 7-8 Des |
| ASST-15 | Hapus router chatbot lama (`app/routers/assistant.py`, Groq) | Kode bersih | ASST-12 | 6 Des |

## Kebutuhan dari FS untuk MVP

| ID | Tiket FS | Dibutuhkan untuk |
| --- | --- | --- |
| FS-A1 | ~~Empat route baca asisten~~ **dicabut 2026-12-03**: layanan AI memakai route yang sudah ada. Yang tersisa dari FS hanya jawaban soal rumus ready: saat pesanan `DIAMBIL`, apakah `total_stok` dikurangi manual? | Rumus ready di ASST-08 |
| FS-A1b | Token asisten (60 detik, `assistant:read`) dan penjaga cakupan di `authenticate` **dan** `apiKeyOrJwtAuth`: token itu hanya boleh `GET` ke `/items`, `/orders`, dan `/recaps`. Target 5-6 Des | ASST-13 |
| FS-A2 | `POST /api/v1/assistant/ask`: meneruskan pertanyaan, tanggal hari ini, dan daftar alat ke layanan AI; timeout 15 detik. Frontend sudah memanggilnya. Target 5-6 Des | ASST-13 |
| FS-A3 | Kotak chat asisten di HP: teks jawaban, satu komponen kartu data umum, tombol pilihan, tombol Benar dan Salah | Demo MVP |
| FS-A4 | Tabel riwayat pertanyaan (skema dari DS) dan penulisannya, termasuk umpan balik; umpan balik sepenuhnya di FS | Data latih router (boleh menyusul di minggu yang sama) |

## Kebutuhan dari DS untuk MVP

| ID | Tiket DS | Dibutuhkan untuk |
| --- | --- | --- |
| DS-A1 | Variasi pertanyaan per intent dengan edge case (tag di `labeling_guide.md` 2.1) | ASST-04 |
| DS-A2 | Daftar nama pelanggan di database atau untuk uji sistem | ASST-04 (data uji), ASST-13 (uji sistem) |
| DS-A3 | Skema tabel riwayat pertanyaan asisten | FS-A4 |

## Risiko MVP

| Risiko | Penanganan |
| --- | --- |
| Endpoint penerus, token, atau penjaga cakupan FS belum siap 5-6 Des (integrasi termasuk MVP) | Pengembangan AI tetap jalan dengan server tiruan; jika FS terlambat, uji sistem bergeser dan uji pra-MVP menjadi bukti sementara. Asisten tidak dinyalakan di produksi sebelum penjaga cakupan terpasang |
| Bentuk respons route FS berubah, karena layanan AI bergantung padanya | Daftar field yang dipakai ditulis di usulan; tes kontrak di ASST-08; FS mengabari sebelum mengubahnya |
| Data pribadi (nomor WA, nama lengkap, catatan) ikut masuk ke layanan AI dari `/orders` dan `/recaps` | Daftar putih field sesaat setelah respons diterima; respons mentah tidak masuk log dan tidak masuk LLM; ada tes untuk keduanya |
| Data latih sintetis terlalu mudah | Ditulis dengan variasi santai, singkatan, dan salah ketik; angka dibaca sebagai batas atas |
| Kuota atau kualitas LLM mengecewakan | Templat untuk semua fungsi sudah jadi sebelum LLM disambung (ASST-09 sebelum ASST-11) |
| Waktu satu minggu sempit | Urutan di atas memprioritaskan jalur tanpa LLM; ASST-11 dan ASST-14 boleh bergeser tanpa menggagalkan MVP |

---

## Post-MVP

Diurutkan dari yang paling dekat dengan MVP. Prioritas akhirnya ditentukan setelah MVP berjalan dan metering serta riwayat pertanyaan memberi data.

### Kandidat perluasan

| ID | Perluasan | Nilai | Biaya | Bergantung pada |
| --- | --- | --- | --- | --- |
| POST-01 | **Follow-up dengan slot carry-over**: tawaran maksud kedua, "kalau besok?", "yang 2 orang?", jawaban ketikan "iya" | Percakapan terasa alami | Sedang (perubahan kontrak, sesi di FS) | MVP |
| POST-02 | **Stok per tanggal** lewat `rekap_harian_stok` | Pertanyaan paling umum soal booking | Rendah | Endpoint FS |
| POST-03 | ~~Status penyewa dan jaminan~~: **masuk MVP** sebagai bagian `cari_pesanan` (2026-12-02) | | | |
| POST-04 | **Daftar anomali** (terlambat kembali, jaminan belum dikembalikan, stok tidak konsisten, belum disiapkan menjelang ambil) | Tindak lanjut harian | Rendah di AI, sedang di FS (aturan backend) | Aturan FS |
| POST-05 | **Briefing pagi**: rekap + anomali dalam satu ringkasan | Dipakai setiap hari | Rendah | POST-04 |
| POST-06 | **Rekomendasi alternatif** saat alat tidak tersedia (kategori, kapasitas, tanggal) | Mencegah pesanan hilang | Sedang | POST-02, matcher |
| POST-07 | **Laporan pasca sewa** dari kalimat bebas ("tenda 1 sobek, SB 2 kotor") menjadi usulan perubahan, dikonfirmasi pegawai, dieksekusi FS | Peran LLM paling kuat; memangkas input manual | Tinggi (endpoint tulis, kartu konfirmasi, guardrail) | Endpoint tulis FS |
| POST-08 | **Ubah kondisi stok** (kotor ke dicuci ke ready) dengan pola yang sama | Operasional gudang | Sedang | POST-07 |
| POST-09 | **LLM untuk chat bebas di ekstraksi pesanan** (F1), warning `LLM_SKIPPED` | Menutup celah terbesar ekstraksi | Sedang | Gerbang LLM (ASST-10) |
| POST-10 | **Ringkasan dashboard** dari fakta DS | Panel Ringkasan | Sedang | Data DS |
| POST-11 | **Observability dengan Langfuse**: tracing per tahap, dataset evaluasi, perbandingan prompt | Debug dan evaluasi lebih cepat | Rendah-sedang | ASST-10 |
| POST-12 | **Router v2**: pembanding embedding, latih ulang dari umpan balik pegawai | Akurasi pada kalimat yang tidak terduga | Sedang | Riwayat pertanyaan |
| POST-13 | **Bahasa Jawa, Inggris, dan campuran** (hanya bila riwayat pertanyaan menunjukkan kebutuhan) | Cakupan pegawai | Sedang | POST-12, riwayat pertanyaan |
| POST-14 | **Draf balasan WhatsApp** dari draf pesanan + stok | Menghemat waktu membalas pelanggan | Sedang (teks pelanggan masuk ke LLM) | POST-02, POST-06 |
| POST-15 | **Peran pegawai dan batas laju per pegawai** di policy engine | Keamanan saat aksi tulis dibuka | Rendah di AI | Kolom peran di FS |
| POST-16 | **Deploy di Raspberry Pi** dengan lapisan keamanan (bagian 4.6) | Eksplorasi ops | Sedang | |
| POST-17 | **Model pencocokan v3** (fitur TF-IDF n-gram karakter + kamus alias, latih ulang, ambang dari OOF) | Matcher lebih baik untuk ekstraksi dan asisten | Sedang | Kamus alias dan eksplorasi TF-IDF selesai |
| POST-18 | **Warna baris kartu** (`rows[].tone`: `default`, `warning`, `danger`, `success`), opsional di kontrak, kontrak 0.5.0. Ditunda dari MVP 2026-12-02: di MVP nilainya kecil, di `daftar_anomali` dan briefing menjadi prioritas visual. Aturan deterministik di penyusun jawaban (terlambat atau stok habis → `danger`) | Prioritas visual untuk anomali dan daftar campuran | Rendah (satu field + aturan + tes) | POST-04; FS sudah menyiapkan tampilannya (`AssistantDataCard`) |
| POST-19 | **`options[].function_hint`**: penanda fungsi pada tombol agar ketukan melewati router. Ditunda 2026-12-02: FS belum memakainya di logika UI. Dipertimbangkan hanya bila teks tombol sering salah diklasifikasi router | Mencegah tombol memicu `clarify` berulang | Sedang (mengubah kontrak request, jalur kedua di router) | ASST-05 selesai dan terukur |

### Arah yang diusulkan

1. **Lengkapi tanya-jawab dulu** (POST-01 sampai POST-05): murah, memakai pola yang sama, dan langsung terasa di operasional harian.
2. **Lalu buka peran LLM yang lebih kuat** (POST-06, POST-07, POST-09): di sinilah LLM memberi nilai yang tidak bisa diberikan templat, yaitu membaca kalimat bebas dan menimbang pilihan.
3. **Aksi tulis (POST-07, POST-08) hanya setelah** perintah mencurigakan teruji, kartu konfirmasi ada, dan peran pegawai (POST-15) jelas.
