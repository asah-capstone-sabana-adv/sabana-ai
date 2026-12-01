# Tiket AI Assistant: MVP dan Post-MVP

Dibuat 2026-12-01. Penyusun: AI Engineering. Desain lengkap ada di `docs/assistant/agentic_ai_brainstorm.md`; nomor bagian di bawah merujuk ke dokumen itu.

## Definisi MVP

Backend FS bisa memanggil endpoint asisten di layanan AI, dan pegawai bisa bertanya lewat kotak chat di HP untuk empat fungsi baca dasar (`cari_stok`, `info_alat`, `rekap_harian`, `cari_pesanan` termasuk status jaminan), dengan klarifikasi, penolakan, kartu data, dan tombol umpan balik. **Integrasi dengan FS termasuk MVP.**

**Target:** 1-8 Desember 2026. Uji pra-MVP (curl ke layanan AI dengan server tiruan FS) sampai 6 Desember; deploy dan uji di sistem 7-8 Desember. Route FS perlu siap sekitar 5-6 Desember.

**Selesai bila:**
- Endpoint asisten ter-deploy di Render dengan `X-API-Key`, dan kontraknya ada di `sabana-docs`.
- Router dan ekstraksi argumen punya angka evaluasi di set uji berlabel.
- Pertanyaan uji yang sudah dirancang lolos lewat curl ke layanan AI lokal dengan server tiruan FS (uji pra-MVP).
- Satu pertanyaan per fungsi MVP berhasil dijawab end-to-end dari HP di sistem, dengan route FS sungguhan.
- Jalur tanpa LLM (templat) tetap menjawab saat LLM dimatikan.

**Prinsip pengerjaan:** kontrak dulu. Layanan AI dikembangkan terhadap server tiruan route baca FS, supaya tidak menunggu FS. Kontrak dan permintaan route dibawa ke rapat tim 2 Desember.

---

## Tiket MVP (sisi AI)

| ID | Tiket | Hasil | Bergantung pada | Target |
| --- | --- | --- | --- | --- |
| ASST-01 | Draf kontrak `POST /v1/assistant/ask` di kontrak AI 0.4.0 (request, header `X-API-Key` + `Authorization: Bearer <token turunan>`, respons `status`/`answer`/`data`/`options`/`meta`, kode galat) dan usulan empat route baca FS | PR di `sabana-docs` | A1 (diputuskan) | 2 Des |
| ASST-02 | Aturan pelabelan pertanyaan (`docs/assistant/labeling_guide.md`) | Diperbarui 2026-12-02; sisa butir bagian 9 | | 2 Des |
| ASST-03 | Lembar eksperimen (`docs/assistant/experiment_sheet.md`) | Diperbarui 2026-12-02; target bagian 5 disetujui | ASST-02 | 2 Des |
| ASST-04 | Set pertanyaan sintetis berlabel (sekitar 30 latih + 15 uji per kelas, 5 kelas; termasuk "tidak dikenal" dengan tag `mencurigakan`), pembagian per `group_id`, set uji salah ketik | Berkas data + statistik per kelas | ASST-02, DS-A1, DS-A2 | 2-3 Des |
| ASST-05 | Router: baseline aturan kata kunci dan TF-IDF + regresi logistik, ambang dari validasi silang out-of-fold, artefak model | Modul router + angka di lembar eksperimen | ASST-04 | 3 Des |
| ASST-06 | Ekstraksi argumen: tanggal dan rentang, beberapa alat (matcher Model B, kandidat ambigu maks 3), kode resi, status, nama pelanggan | Modul + tes | ASST-04 | 3-4 Des |
| ASST-07 | Policy engine: daftar putih fungsi, validasi argumen, batas 500 karakter dan 31 hari, daftar putih field, nama sebagian, tolak perintah tulis | Modul + tes | ASST-05, ASST-06 | 4 Des |
| ASST-08 | `fs_client.py`: fungsi pemanggil route baca FS (httpx, timeout, meneruskan token turunan, token tidak masuk log) + server tiruan untuk uji end-to-end | Modul + tiruan | ASST-01 | 4 Des |
| ASST-09 | Penyusun jawaban: templat untuk semua fungsi dan status (`cari_stok` dan `info_alat` selalu templat), panjang per fungsi, potong 5 baris, total dihitung di kode | Modul + tes | ASST-07 | 5 Des |
| ASST-10 | Gerbang LLM: ember RPM/TPM/RPD per hari penyedia, semaphore, retry berbatas tenggat, metering log, satu titik kait observability | `app/services/llm.py` + tes | | 5 Des |
| ASST-11 | Penyusun jawaban lewat LLM untuk `rekap_harian` dan `cari_pesanan`, cek angka, jatuh ke templat | Modul + tes | ASST-09, ASST-10 | 6 Des |
| ASST-12 | Endpoint asisten di FastAPI (`require_api_key`, tenggat internal 8-10 detik), tes end-to-end dengan server tiruan, uji pra-MVP lewat curl | Router FastAPI + tes | ASST-07 s.d. ASST-11 | 6 Des |
| ASST-13 | Matikan `/docs`, `/redoc`, `/openapi.json` di produksi; deploy ke Render; uji di sistem dari HP dengan route FS sungguhan | Deploy + uji sistem | ASST-12, FS-A1, FS-A1b, FS-A2, FS-A3 | 7-8 Des |
| ASST-14 | Uji kandidat model putaran pertama (20-30 pertanyaan, satu kunci resmi, model berversi tetap) | Tabel di lembar eksperimen | ASST-11 | 7-8 Des |
| ASST-15 | Hapus router chatbot lama (`app/routers/assistant.py`, Groq) | Kode bersih | ASST-12 | 6 Des |

## Kebutuhan dari FS untuk MVP

| ID | Tiket FS | Dibutuhkan untuk |
| --- | --- | --- |
| FS-A1 | Empat route baca asisten: `cari_stok` dan `info_alat` (daftar alat), `rekap_harian`, `cari_pesanan` (kode resi, status, atau nama; termasuk jaminan), tanpa nomor WA, membungkus fungsi yang sudah ada; rumus ready per alat dikurangi unit `DIAMBIL`. Target 5-6 Des | ASST-08 (tiruan dulu, route asli untuk ASST-13) |
| FS-A1b | Token turunan (60 detik, `assistant:read`) + middleware cek cakupan di route asisten | ASST-13 |
| FS-A2 | Endpoint backend yang meneruskan pertanyaan, tanggal hari ini, dan daftar alat ke layanan AI; timeout 15 detik | ASST-13 |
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
| Route FS belum siap 5-6 Des (integrasi termasuk MVP) | Kontrak dan permintaan dibawa ke rapat 2 Des; pengembangan AI tetap jalan dengan server tiruan; bila FS terlambat, uji sistem bergeser dan uji pra-MVP menjadi bukti sementara |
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

### Arah yang diusulkan

1. **Lengkapi tanya-jawab dulu** (POST-01 sampai POST-05): murah, memakai pola yang sama, dan langsung terasa di operasional harian.
2. **Lalu buka peran LLM yang lebih kuat** (POST-06, POST-07, POST-09): di sinilah LLM memberi nilai yang tidak bisa diberikan templat, yaitu membaca kalimat bebas dan menimbang pilihan.
3. **Aksi tulis (POST-07, POST-08) hanya setelah** perintah mencurigakan teruji, kartu konfirmasi ada, dan peran pegawai (POST-15) jelas.
