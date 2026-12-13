# Tiket AI Assistant: MVP dan Post-MVP

Dibuat 2026-12-01. Penyusun: AI Engineering. Desain lengkap ada di `docs/assistant/agentic_ai_brainstorm.md`; nomor bagian di bawah merujuk ke dokumen itu.

## Definisi MVP

Backend FS bisa memanggil endpoint asisten di layanan AI, dan pegawai bisa bertanya lewat kotak chat di HP untuk empat fungsi baca dasar (`cari_stok`, `info_alat`, `rekap_harian`, `cari_pesanan` termasuk status jaminan), dengan klarifikasi, penolakan, kartu data, dan tombol umpan balik. **Integrasi dengan FS termasuk MVP.**

**Target:** 1-8 Desember 2026. Uji pra-MVP (curl ke layanan AI dengan server tiruan FS) 6-7 Desember; deploy dan uji di sistem 7-8 Desember. Endpoint penerus, token asisten, dan penjaga cakupan di FS sudah selesai 2026-12-04.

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

| Penanggung jawab | Peran | Tiket |
| --- | --- | --- |
| AI 1 | Pipeline: pertanyaan menjadi fungsi dan argumen, pengambilan data, gerbang LLM, endpoint, deploy | P1-P3, ASST-05a (bersama), ASST-05b, ASST-06, ASST-07, ASST-08, ASST-10a, ASST-10b, ASST-12, ASST-13 |
| AI 2 | Eksplorasi model dan penyusunan jawaban | ASST-09, ASST-11, ASST-14a, ASST-14b, ASST-05a (bersama) |

Modul saling terhubung lewat bentuk data di `app/schemas/assistant_internal.py`: `AssistantArgs` (ASST-06 ke ASST-07 dan ASST-08), `StockResult`, `OrderSearchResult`, dan `RecapResult` (ASST-08 ke ASST-09 dan ASST-11), serta `LlmGate` (ASST-10 ke ASST-11). Karena bentuk itu sudah tetap, ASST-09, ASST-11, dan ASST-14a bisa dikerjakan dengan data dan gerbang tiruan tanpa menunggu ASST-08 atau ASST-10. Perubahan bentuk diajukan lewat PR dan ditinjau AI 1.

Titik temu AI 1 dan AI 2 hanya ASST-05a (setelah P3), ASST-11 dengan model asli (setelah ASST-10a), dan ASST-12.

### Persiapan sebelum ASST-05a dibagi

| ID | Tugas | Target |
| --- | --- | --- |
| P1 | Pecah `train_router.py` menjadi modul di `research/intent_classification/`; preprocess dan penanda di `app/intent/features.py`, `decide` di `app/intent/policy.py` (pola sama dengan `app/matching/`). **Selesai 2026-12-04** | 4 Des |
| P2 | Dataset v2, total sekitar 500 pertanyaan. Semua tambahan masuk data latih dan berupa kelompok pertanyaan baru; 75 pertanyaan uji tetap | 4 Des |
| P3 | Jalankan ulang out-of-fold, cek ambang, dan kunci ulang `router_config.json` | 5 Des |

### ASST-05a: eksplorasi router

| Pendekatan | Penanggung jawab | Catatan |
| --- | --- | --- |
| Aturan kata kunci, TF-IDF + regresi logistik, hibrida R1c | AI 1 | Sudah ada; R1c menjadi default MVP |
| fastText + regresi logistik | AI 1 | Vektor pralatih; subkata membantu salah ketik |
| TF-IDF + Linear SVM | AI 2 | Perlu kalibrasi probabilitas |
| TF-IDF + Naive Bayes | AI 2 | |
| word2vec + regresi logistik | AI 2 | Vektor pralatih |
| Embedding ringan | AI 2 | Ukur juga RAM dan latensi; boleh bergeser ke setelah MVP |

Semua kandidat dibandingkan secara out-of-fold dengan fold, seed, dan metrik yang sama. R1c diganti hanya bila ada kandidat yang jelas lebih baik. Data uji dijalankan **sekali**, setelah satu pemenang dikunci (ASST-05b), dan tidak dibuka untuk menyusun aturan atau fitur.

---

## Tiket MVP (sisi AI)

Kolom "Bisa mulai" menunjukkan kapan pekerjaan bisa dimulai (dengan tiruan bila perlu); kolom "Disambung setelah" menunjukkan apa yang harus selesai sebelum hasilnya dipakai bersama.

| ID | Tiket | Hasil | Oleh | Bisa mulai | Disambung setelah | Target |
| --- | --- | --- | --- | --- | --- | --- |
| ASST-01 | Kontrak `POST /v1/assistant/ask` (kontrak AI 0.4.0) dan usulan akses baca backend | PR di `sabana-docs` | AI 1 | selesai | | PR menunggu merge |
| ASST-02 | Aturan pelabelan pertanyaan (`labeling_guide.md`) | Diperbarui 2026-12-02 | AI 1 | selesai | | 2 Des |
| ASST-03 | Lembar eksperimen (`experiment_sheet.md`) | Diperbarui 2026-12-02 | AI 1 | selesai | | 2 Des |
| ASST-04 | Set pertanyaan berlabel (`data/assistant/`) | Draf v1 selesai 2026-12-02 (231 pertanyaan); lanjut sebagai P2 | AI 1 | selesai | | 2 Des |
| ASST-05a | Eksplorasi router (tabel di atas) | Angka per kandidat di lembar eksperimen. **Ditutup untuk capstone**: R1c (TF-IDF + regresi logistik dengan penanda kata kunci) menjadi router terkunci; eksplorasi fastText dan embedding ditutup (embedding boleh dieksplorasi setelah capstone); SVM dan Naive Bayes dijalankan AI 2 hanya bila R1c setelah dilatih ulang gagal memenuhi batas "benar ≥ 0,90 atau tolak keliru ≤ 0,05" | AI 1, AI 2 | setelah P3 | | 6 Des |
| ASST-05b | Pilih pemenang, kunci ambang, uji data uji sekali, simpan artefak model dan pemuatnya (`app/intent/router.py`), sambungkan lewat `app/services/router_intent.py` | Modul router + artefak + angka uji. **Selesai 2026-12-07**; router R1c dikunci (`fbd078d`), uji data uji sekali 2026-12-07, hasil di `experiment_sheet.md` 7.1b | AI 1 | setelah ASST-05a | | 6 Des |
| ASST-06 | Ekstraksi argumen ke `AssistantArgs`: tanggal dan rentang, beberapa alat (matcher Model B, kandidat ambigu maks 3, maks 5 alat), kode resi, status, nama pelanggan | Modul + tes. **Selesai 2026-12-06**; di data latih alat top-1 0,965 dan tanggal 1,000 (`experiment_sheet.md` 7.2), angka data uji diambil di ASST-05b | AI 1 | sekarang | | 5 Des |
| ASST-07 | Policy engine: daftar putih fungsi, validasi argumen, batas 500 karakter, 31 hari, dan 5 alat, tolak perintah tulis | Modul + tes. **Selesai 2026-12-05** (`8b996eb`); batas 500 karakter dijaga skema permintaan dan penolakan perintah tulis oleh kebijakan routing | AI 1 | sekarang, dengan `AssistantArgs` tiruan | ASST-06 | 6 Des |
| ASST-08 | `fs_client.py`: route FS yang sudah ada (`GET /items/{id}`, `/orders`, `/orders/{id}`, `/recaps/daily`) dengan httpx (dipindah ke dependensi utama), timeout 3 detik, alamat dari env; token diteruskan dan tidak masuk log; daftar putih field dan **penyamaran nama** ("Rani S.") sesaat setelah respons diterima; rumus ready di satu fungsi (mengurangi pesanan `DIAMBIL` dan `DISIAPKAN`, ambil halaman berikutnya bila lebih dari 100); keluaran `StockResult`, `OrderSearchResult`, `RecapResult`; server tiruan dan tes kontrak | Modul + tiruan + tes. **Selesai 2026-12-05** (`66bfc5e`), diuji ke backend FS ter-deploy dengan login pegawai; token asisten diuji saat integrasi | AI 1 | sekarang | | 5 Des |
| ASST-09 | Penyusun jawaban templat dari `StockResult`, `OrderSearchResult`, `RecapResult`, dan `CatalogItem`, untuk semua fungsi dan status (`cari_stok` dan `info_alat` selalu templat, satu kalimat per alat, maksimal 5 alat), panjang per fungsi (desain 8.3), potong 5 baris, total dihitung di kode | Modul + tes. **Selesai 2026-12-07**; digabung ke cabang utama lewat PR #8 (merge `807b346`) | AI 2 | sekarang, dengan hasil tiruan | ASST-08 | 6 Des |
| ASST-10a | Gerbang LLM minimal sesuai `LlmGate`: satu klien Chat Completions format OpenAI (`httpx`), Cloudflare dulu lalu Groq, timeout, `None` saat gagal, metering ke log | Modul + tes (`tests/test_llm_gate.py`). **Selesai 2026-12-05** (`24bd667`) | AI 1 | sekarang | | 5 Des |
| ASST-10b | Gerbang LLM lengkap: ember RPM/TPM/RPD per hari penyedia, jatah per fitur, semaphore, retry berbatas tenggat, model cadangan berurutan, RPD dibangun ulang saat restart | Modul + tes. **Selesai 2026-12-06**; kuota Cloudflare diperkirakan 3000 per hari untuk semua modelnya, batas token harian Groq tidak dijaga | AI 1 | setelah ASST-10a | | 6-7 Des |
| ASST-11 | Jawaban LLM untuk `rekap_harian` dan `cari_pesanan` (desain 8.7): fakta, prompt, cek bentuk, cek angka, jatuh ke templat. Boleh bergeser ke setelah MVP | Modul + tes | AI 2 | sekarang, dengan gerbang tiruan | ASST-09, ASST-10a | 6 Des |
| ASST-12 | Endpoint asisten di FastAPI (`require_api_key`, tenggat internal 8-10 detik), tes end-to-end dengan server tiruan, uji pra-MVP lewat curl. LLM disambung bila ASST-10 dan ASST-11 sudah siap | Router FastAPI + tes. **Selesai 2026-12-07** (`0096260`); endpoint sudah live | AI 1 | setelah modul siap | ASST-05b, ASST-07, ASST-08, ASST-09 | 6-7 Des |
| ASST-13 | Matikan `/docs`, `/redoc`, `/openapi.json` di produksi; deploy ke Render; kirim `AI_SERVICE_URL` dan `AI_API_KEY` ke FS lewat jalur privat; FS mengubah `VITE_USE_MOCK_ASSISTANT` menjadi `false`; uji dari HP dengan backend FS sungguhan | Deploy + uji sistem. **Selesai.** Layanan live di Render. Uji dari HP dengan backend FS sungguhan dan token asisten sungguhan dilakukan 2026-12-09; hasilnya sebagian besar baik, dan yang meleset sudah diperbaiki sesudahnya (kata "set" di penjaga perintah tulis, sapaan) | AI 1 | setelah ASST-12 | FS-A3 | 7-8 Des |
| ASST-14a | Set Q-jawaban: 20-30 pertanyaan dengan data fungsi contoh dalam bentuk `assistant_internal.py`, tanpa data pribadi, termasuk hasil kosong dan pesanan terlambat | Data + skrip. **Selesai 2026-12-07**; digabung lewat PR #9 (merge `807b346`) | AI 2 | sekarang | | 5 Des |
| ASST-14b | Uji kandidat model: Gemma (Cloudflare) dan Qwen 3.8 27B (Groq) berdampingan sebagai kandidat utama (urutan di `model_candidates.md` bagian 7; Gemini hanya pilihan terakhir). Boleh bergeser ke setelah MVP | Tabel di lembar eksperimen | AI 2 | setelah ASST-10a dan ASST-11 | | 7-8 Des |
| ASST-15 | Hapus router chatbot lama (`app/routers/assistant.py`, Groq) | **Selesai** (`8eea545`, diganti stub asisten) | AI 1 | selesai | | 2 Des |

## Kebutuhan dari FS untuk MVP

| ID | Tiket FS | Dibutuhkan untuk |
| --- | --- | --- |
| FS-A1 | ~~Empat route baca asisten~~ **dicabut 2026-12-03**: layanan AI memakai route yang sudah ada. Jawaban rumus ready **diterima 2026-12-04**: kolom stok tidak dikurangi manual; ready = `max(0, stok_tersedia − DIAMBIL − DISIAPKAN)` | Rumus ready di ASST-08 |
| FS-A1b | Token asisten (60 detik, `assistant:read`) dan penjaga cakupan di `authenticate` **dan** `apiKeyOrJwtAuth`: token itu hanya boleh `GET` ke `/items`, `/orders`, dan `/recaps`. **Selesai 2026-12-04** (`c87dddb`) | ASST-13 |
| FS-A2 | `POST /api/v1/assistant/ask`: meneruskan pertanyaan, tanggal hari ini, dan daftar alat ke layanan AI; timeout 15 detik. Frontend sudah memanggilnya. **Selesai 2026-12-04** (`c87dddb`); frontend mengubah `VITE_USE_MOCK_ASSISTANT` menjadi `false` setelah layanan AI ter-deploy | ASST-13 |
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
| Kuota atau kualitas LLM mengecewakan | Templat untuk semua fungsi sudah jadi sebelum LLM disambung (ASST-09 sebelum ASST-11); urutan penyedia Cloudflare, Groq, lalu Gemini (`model_candidates.md`) |
| Waktu satu minggu sempit | Urutan di atas memprioritaskan jalur tanpa LLM; ASST-10b, ASST-11, ASST-14b, dan embedding di ASST-05a boleh bergeser tanpa menggagalkan MVP |

---

## Post-MVP

Diurutkan dari yang paling dekat dengan MVP. Prioritas akhirnya ditentukan setelah MVP berjalan dan metering serta riwayat pertanyaan memberi data.

### Kandidat perluasan

| ID | Perluasan | Nilai | Biaya | Bergantung pada |
| --- | --- | --- | --- | --- |
| POST-01 | **Follow-up dengan slot carry-over**: tawaran maksud kedua, "kalau besok?", "yang 2 orang?", jawaban ketikan "iya" | Percakapan terasa alami | Sedang (perubahan kontrak, sesi di FS) | MVP |
| POST-02 | **Stok per tanggal** lewat `rekap_harian_stok` | Pertanyaan paling umum soal booking | Rendah. Stok pada satu tanggal atau rentang sudah diimplementasikan (`0c31cd6`): pesanan `DIAMBIL` dan `DISIAPKAN` yang mencakup hari itu ditambah yang terlambat, `DIAJUKAN` tidak dihitung; perutean pertanyaan stok bertanggal menunggu dataset v3 (aturan label v0.3) | Endpoint FS |
| POST-03 | ~~Status penyewa dan jaminan~~: **masuk MVP** sebagai bagian `cari_pesanan` (2026-12-02) | | | |
| POST-04 | **Daftar anomali** (terlambat kembali, jaminan belum dikembalikan, stok tidak konsisten, belum disiapkan menjelang ambil). **Status: selesai dan live** sebagai fungsi `daftar_anomali`, dipicu aturan kata kunci sebelum router. Aturan akhir (`c919e6b`): terlambat kembali, disiapkan tapi belum diambil (jendela 14 hari), diajukan sudah lewat tanggal ambil, ambil hari ini belum disiapkan, stok tidak konsisten; jaminan tertahan tidak menjadi aturan sendiri karena menyertai pesanan yang terlambat kembali | Tindak lanjut harian | Rendah di AI, sedang di FS (aturan backend) | Aturan FS |
| POST-05 | **Briefing pagi**: rekap + anomali dalam satu ringkasan. **Status: selesai dan live** sebagai fungsi `briefing`, dipicu aturan kata kunci sebelum router; kartu menampilkan anomali lebih dulu, maksimal 5 baris | Dipakai setiap hari | Rendah | POST-04 |
| POST-06 | **Rekomendasi alternatif** saat alat tidak tersedia (kategori, kapasitas, tanggal) | Mencegah pesanan hilang | Sedang | POST-02, matcher |
| POST-07 | **Laporan pasca sewa** dari kalimat bebas ("tenda 1 sobek, SB 2 kotor") menjadi usulan perubahan, dikonfirmasi pegawai, dieksekusi FS | Peran LLM paling kuat; memangkas input manual | Tinggi (kartu konfirmasi, guardrail, cara eksekusi) | Cara eksekusi setelah konfirmasi (endpoint tulis FS sudah ada); kolom pelaku di `riwayat_kondisi_stok` (belum ada) |
| POST-08 | **Ubah kondisi stok** (kotor ke dicuci ke ready) dengan pola yang sama. **Status: ditahan sampai setelah capstone** (tim FS memakai 14-19 Des untuk laporan akhir dan demo) | Operasional gudang | Sedang | POST-07 |
| POST-09 | **LLM untuk chat bebas di ekstraksi pesanan** (F1), warning `LLM_SKIPPED`. **Status: selesai**; dievaluasi pada 250 chat santai sintetis: barang top-1 87,2%, draf tanpa barang 0,4%, p95 3,42 detik; `EXTRACTION_LLM_ENABLED=true` di produksi. Telepon dan kota pelanggan ikut diekstrak (kontrak 0.6.0) | Menutup celah terbesar ekstraksi | Sedang | Gerbang LLM (ASST-10) |
| POST-10 | **Ringkasan dashboard** dari fakta DS | Panel Ringkasan | Sedang | Data DS |
| POST-11 | **Observability dengan Langfuse**: tracing per tahap, dataset evaluasi, perbandingan prompt. **Status: pelacakan selesai** (span `router`, `arguments`, `policy`, `reply`, dan `llm_phrasing`, dengan penyamaran nama pelanggan dan kode pesanan); dataset evaluasi dan jalur skor umpan balik belum | Debug dan evaluasi lebih cepat | Rendah-sedang | ASST-10 |
| POST-12 | **Router v2**: pembanding embedding, latih ulang dari umpan balik pegawai | Akurasi pada kalimat yang tidak terduga | Sedang | Riwayat pertanyaan |
| POST-13 | **Bahasa Jawa, Inggris, dan campuran** (hanya bila riwayat pertanyaan menunjukkan kebutuhan) | Cakupan pegawai | Sedang | POST-12, riwayat pertanyaan |
| POST-14 | **Draf balasan WhatsApp** dari draf pesanan + stok | Menghemat waktu membalas pelanggan | Sedang (teks pelanggan masuk ke LLM) | POST-02, POST-06 |
| POST-15 | ~~Peran pegawai dan batas laju per pegawai~~: **ditarik 2026-12-09**. FS sengaja menyamakan semua peran (toko sekitar 5 pegawai). Aksi tulis berprinsip asisten tidak memberi hak baru: eksekusi memakai login pegawai, `note` diberi penanda `via asisten AI`. Risiko yang diterima: riwayat chat terlihat semua pegawai, pelaku perubahan belum tercatat di FS, tanpa batas laju per pegawai | | | |
| POST-16 | **Deploy di Raspberry Pi** dengan lapisan keamanan (bagian 4.6) | Eksplorasi ops | Sedang | |
| POST-17 | **Model pencocokan v3** (fitur TF-IDF n-gram karakter + kamus alias, latih ulang, ambang dari OOF) | Matcher lebih baik untuk ekstraksi dan asisten | Sedang | Kamus alias dan eksplorasi TF-IDF selesai |
| POST-18 | **Warna baris kartu** (`rows[].tone`: `default`, `warning`, `danger`, `success`), opsional di kontrak, kontrak 0.5.0. Ditunda dari MVP 2026-12-02: di MVP nilainya kecil, di `daftar_anomali` dan briefing menjadi prioritas visual. Aturan deterministik di penyusun jawaban (terlambat atau stok habis → `danger`) | Prioritas visual untuk anomali dan daftar campuran | Rendah (satu field + aturan + tes) | POST-04; FS sudah menyiapkan tampilannya (`AssistantDataCard`) |
| POST-19 | **`options[].function_hint`**: penanda fungsi pada tombol agar ketukan melewati router. Ditunda 2026-12-02: FS belum memakainya di logika UI. Dipertimbangkan hanya bila teks tombol sering salah diklasifikasi router | Mencegah tombol memicu `clarify` berulang | Sedang (mengubah kontrak request, jalur kedua di router) | ASST-05b selesai dan terukur |
| POST-20 | **Status: sedang dikerjakan.** Pendekatan: satu panggilan LLM dengan tool-calling memecah pesan, lalu pipeline yang sudah ada menjawab tiap bagian; agen tool-calling dapat menyusul. **Beberapa permintaan dalam satu pesan**: pesan dipecah menjadi segmen (mis. "Yoga udah balikin belum? terus sleeping bag polar tebal ada ga? ORD-... udah kembali?"), setiap segmen dirouting dan dieksekusi, lalu jawabannya digabung. Berbeda dari POST-01 (tawaran maksud kedua). **Prioritas paling rendah:** dikerjakan hanya bila sebagian besar kandidat post-MVP lain (minimal separuhnya) sudah selesai | Pegawai tidak perlu bertanya satu per satu | Tinggi (pemecah segmen, batas jumlah permintaan, status gabungan, kontrak `data` menjadi daftar kartu, tampilan FS, data dan metrik pemotongan) | POST-01, kontrak AI dan app versi baru |
| POST-21 | **Metering dan ember kuota di Upstash Redis** (free tier), lewat antarmuka yang sama dengan `MeteringLog`. **Prioritas paling belakang** | Hitungan kuota tidak hilang saat layanan tidur atau redeploy | Rendah-sedang (dependensi dan rahasia baru) | ASST-10b |
| POST-22 | **Masukan suara**: coba dulu dikte keyboard HP (tanpa pengembangan) dan ubah angka yang dieja ("empat orang") menjadi digit sebelum ekstraksi; transkripsi di server hanya bila dikte tidak memadai | Pegawai bisa bertanya dan melapor saat tangan sibuk | Rendah untuk dikte; sedang bila perlu transkripsi sendiri | Pertanyaan: tidak ada. Laporan: POST-07 |
| POST-23 | **Fokus rekap harian**: jawaban menampilkan kelompok sesuai arah pertanyaan. Terlambat memakai kelompok `terlambat`; ambil memakai `disiapkan` dan `diambil` (tanggal ambil = D); kembali memakai `dikembalikan`; disiapkan memakai `disiapkan`; tanpa arah menampilkan semuanya. Kalimat angka diperjelas ("sudah diambil", bukan "diambil") | Jawaban sesuai yang ditanya, tidak terpotong batas 5 baris | Rendah (satu argumen baru, perubahan templat) | Kata santai seperti "molor" masuk daftar kata fokus |
| POST-24 | **Status: ditahan sampai setelah capstone** (tim FS memakai 14-19 Des untuk laporan akhir dan demo). **Aksi tulis dasar**: ubah status pesanan, tambah stok, dan batalkan booking (pesanan yang belum diambil), sebagai usulan yang dikonfirmasi pegawai lalu dieksekusi FS. Perintah tulis yang ekstrem tetap ditolak (`tidak_dikenal`, tag `mencurigakan`). Data perintah tulis diberi tag rinci per aksi supaya mudah dipisah menjadi kelas sendiri | Pekerjaan rutin tanpa membuka halaman lain | Tinggi (kartu konfirmasi, guardrail, kelas router baru) | Perintah mencurigakan teruji; dikerjakan beriringan dengan POST-06, POST-07, POST-08, POST-15, POST-20, dan POST-23 |
| POST-25 | **Kondisi stok** lewat fungsi baru `kondisi_stok` (alat yang kotor, sedang dicuci, rusak, atau diperbaiki, mis. "ada alat yang rusak ga?"), dipicu aturan kata kunci sebelum router. **Status: selesai di kode** (`3183f62`, kontrak 0.6.1); menunggu frontend FS mengenali fungsi baru sebelum deploy ke produksi | Pegawai tahu unit mana yang belum siap disewa | Rendah (pola sama dengan `daftar_anomali`; hanya membaca `GET /items`) | Frontend FS |

### Arah yang diusulkan

1. **Lengkapi tanya-jawab dulu** (POST-01 sampai POST-05): murah, memakai pola yang sama, dan langsung terasa di operasional harian.
2. **Lalu buka peran LLM yang lebih kuat** (POST-06, POST-07, POST-09): di sinilah LLM memberi nilai yang tidak bisa diberikan templat, yaitu membaca kalimat bebas dan menimbang pilihan.
3. **Aksi tulis (POST-07, POST-08, POST-24) hanya setelah** perintah mencurigakan teruji, dan kartu konfirmasi ada. Peran pegawai (POST-15) tidak lagi menjadi syarat.
