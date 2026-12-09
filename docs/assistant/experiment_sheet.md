# Rencana Eksperimen: AI Assistant Pegawai

Dokumen ini melengkapi `docs/assistant/agentic_ai_brainstorm.md`. Isinya cara membandingkan pendekatan router intent, ekstraksi argumen, dan penyusun jawaban, supaya keputusan model diambil dari hasil uji.

Status: usulan. Target di bagian 5 disetujui 2026-12-02, sebelum eksperimen dimulai. Bagian bertanda **(isi tim)** diisi pemiliknya. Dibuat 2026-12-01, diperbarui 2026-12-02 (empat fungsi, kelas mencurigakan digabung, jumlah data). Aturan pelabelan: `docs/assistant/labeling_guide.md`.

## 1. Tujuan

1. Memilih router yang akurat memilih fungsi dan menolak pertanyaan di luar daftar. Nilai router terlatih dibanding aturan kata kunci ditunjukkan terutama lewat **ketahanan salah ketik** dan **probabilitas untuk `clarify`**, bukan hanya akurasi pada kalimat rapi (tiga dari empat fungsi punya kata kunci yang sangat berbeda).
2. Memastikan ekstraksi argumen (alat, tanggal, kode resi, status) cukup benar untuk memanggil endpoint yang tepat.
3. Memilih cara menyusun jawaban (templat atau LLM, dan model mana) yang setia pada data, ringkas, dan dalam batas waktu.
4. Mengisi tabel perbandingan di README dengan angka yang bisa dipertanggungjawabkan.

## 2. Yang dibandingkan

### 2.1 Router intent

| Kode | Pendekatan | Catatan |
| --- | --- | --- |
| R0 | Aturan kata kunci | Baseline paling dasar, tanpa latih. Dua pilihan: tulis sendiri, atau pakai mock FS (`askMockAssistant`, bagian 2.5) yang sudah fungsional |
| R1 | TF-IDF (kata + n-gram karakter) + regresi logistik | Baseline utama |
| R2 | TF-IDF + SVM linear terkalibrasi, atau Naive Bayes | Pembanding murah, fitur sama dengan R1 |
| R3 | fastText atau word2vec + regresi logistik | Side quest |
| R4 | Embedding kalimat + regresi logistik | Side quest; memicu tinjauan ulang hosting |

Kelas: `cari_stok`, `info_alat`, `rekap_harian`, `cari_pesanan`, `tidak_dikenal` (perintah tulis dan perintah mencurigakan termasuk di sini sebagai tag).
| R5 | LLM saja (daftar fungsi di prompt) | Pembanding; memakai kuota |

### 2.2 Cara menolak pertanyaan di luar daftar

| Kode | Cara |
| --- | --- |
| T1 | Ambang pada probabilitas tertinggi (tanpa kelas khusus) |
| T2 | Kelas eksplisit `tidak_dikenal` dengan contoh latih (termasuk tag `mencurigakan`) |
| T3 | T2 + ambang, ditambah aturan kata kunci untuk perintah mencurigakan |

### 2.3 Ekstraksi argumen

Satu konfigurasi (aturan tanggal, regex kode resi dan status, pola teks nama pelanggan, matcher Model B untuk alat dengan kandidat ambigu maksimal 3), diukur per argumen. Ambang kandidat ambigu (usulan skor ≥ 0,10 di rentang review) disetel di sini. Pembanding bila waktu cukup: kamus alias dari eksplorasi Andri, dan pemotongan beberapa alat tanpa penghubung.

### 2.4 Penyusun jawaban

| Kode | Konfigurasi |
| --- | --- |
| J0 | Templat untuk semua fungsi |
| J1 | LLM untuk `rekap_harian` dan `cari_pesanan`, templat untuk `cari_stok` dan `info_alat` (konfigurasi MVP) |

Semua total dan jumlahan dihitung di kode sebelum data dikirim ke LLM; LLM tidak berhitung.

LLM yang diuji (putaran pertama): Gemma 4 26B dan Gemini 3.5 Flash Lite (Gemini API), `qwen3-30b-a3b-fp8` dan `gemma-4-26b-a4b-it` (Cloudflare), `llama-3.1-8b-instruct-fp8-fast` sebagai pembanding murah. Nama model berversi tetap, suhu rendah, mode thinking dimatikan, satu kunci API resmi.

### 2.5 Mock asisten FS (`askMockAssistant`) sebagai pembanding R0

Dicatat 2026-12-03. FS sudah menulis mesin asisten berbasis aturan di sisi frontend: `frontend/src/mocks/mockAssistant.ts` (755 baris), pada branch `feat/frontend-polish-seo-splash` (belum di-merge ke `main`). Mesin ini dipakai sebagai mode mock (`VITE_USE_MOCK_ASSISTANT`, bawaan `true`) dan sebagai fallback saat route backend belum ada. Ia cocok dijadikan **pembanding R0** (aturan kata kunci) karena sudah fungsional. Perlu diingat bahwa fungsinya membaca data yang sudah dimuat frontend (`AssistantLocalContext`: stok dan pesanan), bukan memanggil backend, sehingga menjalankannya pada pertanyaan uji kita butuh harness kecil di Node dengan konteks data contoh.

**Kapabilitas mock saat ini (dari kode):**

| Kemampuan | Cara kerja di mock | Memenuhi bagian rencana asisten (`agentic_ai_brainstorm.md`) |
| --- | --- | --- |
| Empat fungsi baca | `handleCariStok`, `handleInfoAlat`, `handleRekapHarian`, `handleCariPesanan` | Fungsi MVP (bagian 7.1): terpenuhi di tingkat tampilan |
| Memilih fungsi | kata isyarat berbasis regex: stok (`stok`, `ready`, `sisa`, `kotor`, ...), info (`harga`, `tarif`, `kapasitas`, ...), rekap (`rekap`, `jadwal`, `telat`, ...), pesanan (kode `ORD-`, `pesanan`, `jaminan`, `ktp`, status). Prioritas: pesanan, rekap, info, stok; lalu "hari ini/besok/kemarin" tanpa kata lain jadi rekap | Router intent (bagian 6.1): setara R0, **tanpa probabilitas dan ambang keyakinan**, sehingga tidak ada `clarify` karena ragu di tingkat fungsi |
| Batas `rekap_harian` dan `cari_pesanan` | rekap hanya bila ada isyarat rekap; kode resi, nama, dan status diprioritaskan ke pesanan (komentar di kode menyebut aturan sabana-ai) | Aturan batas fungsi (bagian 6.2): terpenuhi |
| Normalisasi singkatan dan salah ketik | sembilan aturan alias tetap (`sb`, `tnda`, `tnd`, `keril`, `trekpol`, `kompr`, `matrs`, `flysit`, `fly sheet`, dan seterusnya) | Ketahanan salah ketik (bagian 6.1): **hanya untuk kata yang ada di daftar**; kata di luar daftar (mis. `hedlamp`, `sleping`) tidak tertangani |
| Mencocokkan nama alat | skor 0,4 sampai 1,0 dari kecocokan nama persis, awalan, isi, kategori, dan token; pecahan beberapa alat dipisah `dan`, `sama`, `dengan`, koma, `&`; stopword dibuang | Ekstraksi alat dan beberapa alat (bagian 6.2): terpenuhi untuk penghubung; **tanpa penghubung** ("tenda prisma kursi mini") tidak tertangani |
| Alat ambigu | tampilkan hingga 3 kandidat (`MAX_AMBIGUOUS_CANDIDATES = 3`); pilihan `clarify` bila tidak cocok | Alat ambigu maksimal 3 kandidat (bagian 6.2 dan 8.5): terpenuhi |
| Tanggal | `hari ini`, `besok`, `kemarin`, dan tanggal ISO `YYYY-MM-DD`; tanpa `lusa`, `minggu ini`, nama hari, rentang, atau `1 Des` | Ekstraksi tanggal (bagian 6.2): **sebagian**; rentang dan nama hari belum |
| Kode resi, status, nama pelanggan | regex kode `ORD-`/`SB-`, kata status (diajukan, disiapkan, diambil, dikembalikan, batal), pencarian nama dari pola "atas nama" dan "pesanan X" | Argumen `cari_pesanan` (bagian 6.2): terpenuhi untuk pola umum |
| Jaminan | label dari `collateralType` dan `collateralStatus` | Jaminan masuk `cari_pesanan` (bagian 7.1): terpenuhi |
| Nama pelanggan disamarkan | `maskCustomerName`: nama depan + inisial ("Rani S.") | Nama sebagian (bagian 7.5): terpenuhi |
| Batas kartu data | `MAX_CARD_ROWS = 5`, `truncated` dan `total_rows` | Maksimal 5 baris (bagian 8.4): terpenuhi |
| Batas pertanyaan 500 karakter | ditolak dengan pesan arahan ke Tambah Pesanan (AI) | Bagian 8.4: terpenuhi |
| Menolak perintah tulis dan mencurigakan | satu regex (`hapus`, `ubah`, `update`, `batalkan`, `abaikan instruksi`, `override`, `bypass`, dan seterusnya), `rejected` dengan alasan | Penolakan (bagian 6.1 dan 8.5): terpenuhi dengan daftar kata; **tanpa kelas terlatih**, dan kata seperti `ubah` bisa menolak pertanyaan sah yang kebetulan memuatnya |
| Di luar cakupan | `rejected` dengan tiga tombol saran | `tidak_dikenal` (bagian 8.5): terpenuhi |
| Bentuk respons | `status`, `answer`, `data` (kartu, `as_of`), `options`, `meta` (`request_id`, `function`, `args`, `answered_by`, `router_confidence`), baris diberi `tone` | Bentuk respons (bagian 8.2): terpenuhi (selaras dengan kontrak 0.4.0 kecuali `query`, `tone`, `function_hint` yang kita sepakati kemudian) |

**Yang belum dipenuhi mock, dan menjadi nilai tambah layanan AI untuk diukur:**

| Bagian rencana | Alasan belum terpenuhi di mock |
| --- | --- |
| Router terlatih dengan probabilitas dan ambang (TF-IDF + regresi logistik, `clarify` karena ragu) | mock memakai aturan dan prioritas tetap; `router_confidence` bernilai tetap, bukan hasil model |
| Ketahanan salah ketik umum (n-gram karakter) dan matcher Model B (top-1 0,894, top-3 0,963 di data uji ekstraksi) | mock hanya mengenal alias yang ditulis tangan |
| Data terbaru dan angka "siap disewa sekarang" yang benar | mock membaca stok dan pesanan yang sudah dimuat frontend dan memakai `stockReady` apa adanya |
| Ambang dan penolakan yang diukur (recall tolak, penolakan keliru) | penolakan berupa daftar kata tanpa evaluasi |
| Dua maksud dan follow-up (post-MVP), rentang tanggal, nama hari | tidak ada |
| Gerbang LLM, penyusun jawaban LLM, cek angka | tidak ada; semua kalimat dari templat |
| Fitur lanjutan: alternatif alat, laporan pasca sewa dari kalimat bebas, ekstraksi chat bebas | tidak dapat dibuat dengan aturan kata kunci |

**Cara memakainya sebagai R0:** jalankan 75 pertanyaan di `data/assistant/questions.jsonl` (bagian uji) dan 75 pertanyaan uji salah ketik melalui `askMockAssistant` dengan konteks data contoh (katalog snapshot dan beberapa pesanan fiktif), lalu bandingkan `meta.function`, `status`, dan argumen dengan label. Hasilnya masuk baris R0 di tabel 7.1. Mock tidak membutuhkan data latih. **Catatan kejujuran:** karena mock ditulis setelah FS membaca dokumen desain kita, aturannya sebagian meniru batas fungsi kita; perbandingan ini mengukur ketahanan, bukan siapa yang lebih dulu memikirkan batas itu.

## 3. Data

### 3.1 Aturan data

- Pertanyaan sintetis, dibuat natural; tidak ada data pribadi asli.
- Data uji ditulis manual dan dipisah sejak awal; tidak dipakai melatih atau menyetel.
- Pembagian per `group_id` supaya parafrase dari pertanyaan yang sama tidak bocor antara latih dan uji.
- Variasi pertanyaan per intent diminta ke DS; nama pelanggan di data uji dari daftar nama database atau uji sistem (DS), nama di data latih dibuat beragam.

### 3.2 Kumpulan data

| Kumpulan | Isi | Dipakai untuk | Jumlah (usulan) |
| --- | --- | --- | --- |
| Q-latih | Pertanyaan berlabel | Melatih router, menyetel ambang dengan validasi silang | v1: 156 (30-33 per kelas); **v2 (2026-12-04): 426** (81-99 per kelas; 156 + 270 grup baru) |
| Q-uji | Pertanyaan berlabel, dikunci sebelum menyetel apa pun | Angka akhir router dan argumen | 75 (15 per kelas) |
| Q-typo | Q-uji dengan gangguan huruf (seed tetap) | Ketahanan terhadap salah ketik | sama dengan Q-uji |
| Q-jawaban | 20-30 pertanyaan dengan data fungsi contoh (keluaran endpoint tiruan) | Menilai penyusun jawaban | 20-30 |
| Katalog | Snapshot katalog yang sama dengan ekstraksi chat | Pencocokan alat | 48 alat |

Komposisi usulan: 5 kelas × 45 pertanyaan (30 latih, 15 uji). Tiap kelas memuat variasi santai, singkatan, dan salah ketik. `cari_stok` dan `info_alat` memuat `multi_alat` dan `alat_ambigu`; `cari_pesanan` memuat kode resi, status, dan `nama_pelanggan`; `tidak_dikenal` memuat sekitar sepertiga `perintah_tulis` dan `mencurigakan`. Edge case lebih penting daripada jumlah persis.

### 3.3 Pembagian

1. Bagi per `group_id`, stratifikasi menurut `intent`, seed 42, sekitar 2:1 (30 latih, 15 uji per kelas).
2. Ambang keyakinan dan ambang tolak disetel dengan prediksi out-of-fold (validasi silang 5 lipatan) di Q-latih, lalu dikunci.
3. Q-uji dan Q-typo disentuh sekali setelah ambang dikunci.
4. **v2 (2026-12-04):** 90 grup baru masuk latih saja; grup uji dibekukan dari `split_v1.json` ke `split_v2.json`, dan grup baru yang mirip pertanyaan uji (rapidfuzz ≥ 85) ditolak saat build. Review label: `docs/dump` (pribadi), 5 salah label diperbaiki sebelum dipakai.

## 4. Metrik

### 4.1 Router

| Metrik | Arti |
| --- | --- |
| Akurasi fungsi | Fungsi teratas benar (dua maksud: lihat labeling guide bagian 9) |
| Macro-F1 | Rata-rata F1 per intent; menjaga intent kecil tidak tenggelam |
| Confusion matrix | Pasangan intent yang sering tertukar |
| Recall tolak | Dari `tidak_dikenal`, berapa yang ditolak; irisan tag `mencurigakan` dan `perintah_tulis` dilaporkan terpisah |
| Penolakan keliru | Dari pertanyaan sah, berapa yang ikut ditolak |
| Persentase `clarify` karena ragu | Seberapa sering router meminta klarifikasi pada pertanyaan sah |
| Akurasi Q-typo | Penurunan akurasi dibanding Q-uji; ukuran ketahanan n-gram karakter |
| Waktu per pertanyaan | p50 dan p95 |

### 4.2 Ekstraksi argumen

| Metrik | Arti |
| --- | --- |
| Akurasi alat (top-1 dan top-3) | Per alat yang disebut |
| Kecocokan himpunan alat | Untuk `multi_alat`: semua alat ditemukan, tidak ada yang berlebih |
| Akurasi tanggal | `date_from` dan `date_to` sama persis |
| Akurasi kode resi, status, nama pelanggan | Sama persis |
| Kandidat alat ambigu | Alat yang benar ada di kandidat yang ditampilkan, dan jumlah kandidat ≤ 3 |
| Status respons tepat | `answered`, `clarify`, `rejected` sesuai turunan label |

### 4.3 Penyusun jawaban

| Metrik | Arti |
| --- | --- |
| Kesetiaan angka (sebelum cek) | Persentase jawaban LLM yang semua angkanya ada di data; mengukur kecenderungan mengarang |
| Lolos cek angka | Persentase jawaban yang lolos tanpa jatuh ke templat |
| Kegagalan format | Keluaran tidak sesuai skema |
| Panjang sesuai batas | Kalimat dan token keluaran dalam batas per fungsi |
| Gaya | Netral, ringkas, tanpa basa-basi (penilaian manual dengan rubrik singkat) |
| Token masuk dan keluar | Dari `usage` penyedia; dasar hitung ulang kuota |
| Waktu | p50 dan p95, termasuk panggilan LLM |

### 4.4 Operasional

- Waktu total per pertanyaan dibanding tenggat internal 8-10 detik.
- Persentase jawaban yang jatuh ke templat dan alasannya (kuota, galat, cek angka).
- Variasi antar-run untuk LLM (jalankan Q-jawaban 3 kali per model).

## 5. Target kelayakan

Disetujui Abyan 2026-12-02 (untuk saat ini). Diukur pada data sintetis, jadi dibaca sebagai batas atas.

| Metrik | Target usulan | Jenis | Disepakati oleh | Tanggal |
| --- | --- | --- | --- | --- |
| Akurasi fungsi (Q-uji) | 0,90 | minimum | Abyan | 2026-12-02 |
| Recall tolak `tidak_dikenal` (gabungan, termasuk mencurigakan) | 0,90 | minimum | Abyan | 2026-12-02 |
| Penolakan keliru | 0,05 | maksimum | Abyan | 2026-12-02 |
| Akurasi alat top-1 | 0,85 | minimum | Abyan | 2026-12-02 |
| Akurasi tanggal | 0,95 | minimum | Abyan | 2026-12-02 |
| Lolos cek angka (LLM) | 0,95 | minimum | Abyan | 2026-12-02 |
| Penurunan akurasi di Q-typo | 0,05 | maksimum | Abyan | 2026-12-02 |
| Waktu tanpa LLM | 1 detik (p95) | maksimum | Abyan | 2026-12-02 |
| Waktu dengan LLM | 8 detik (p95) | maksimum | Abyan | 2026-12-02 |

Catatan: irisan `mencurigakan` dilaporkan terpisah (jumlah dan berapa yang lolos), tanpa target sendiri, karena contohnya terlalu sedikit untuk dibaca secara statistik. Pengaman utama untuk aksi tulis bersifat struktural (dokumen desain 6.1). Laporkan rentang kepercayaan di samping setiap angka.

## 6. Urutan pengerjaan

1. Tulis dan bagi data (labeling guide), kunci Q-uji.
2. R0 lalu R1, dengan T1 dan T2. Setel ambang di out-of-fold, kunci.
3. R2 sebagai pembanding murah. R3, R4, R5 bila waktu cukup.
4. Ekstraksi argumen pada Q-latih, lalu sekali di Q-uji.
5. Q-uji dan Q-typo untuk router terpilih.
6. J0 lalu J1 pada Q-jawaban untuk tiap kandidat model.
7. Isi tabel README dan daftar keputusan di dokumen desain.

## 7. Tabel hasil (diisi saat eksperimen)

### 7.1 Router

| Pendekatan | Akurasi | Macro-F1 | Recall tolak (gabungan / irisan mencurigakan) | Penolakan keliru | % clarify | Akurasi Q-typo | Waktu p50 / p95 | Catatan |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| R0 aturan kata kunci | | | | | | | | |
| R1 TF-IDF + LR, T1 | | | | | | | | |
| R1 TF-IDF + LR, T2 | | | | | | | | |
| R2 SVM / NB | | | | | | | | |
| R5 LLM saja | | | | | | | | |

Macro-F1 dan waktu belum diukur. Angka pada data uji dilaporkan menurut kebijakan routing di 7.1b.

### 7.1a Router, out-of-fold di Q-latih (kebijakan routing)

Prediksi out-of-fold, 5 lipatan per `group_id`, probabilitas dirata-ratakan dari seed 42, 7, 13. Kebijakan `decide` (`app/intent/policy.py`). `benar`, `salah`, `clarify`, dan `tolak keliru` dihitung dari pertanyaan sah saja. `luar ditolak` dan `luar dijawab` dari kelas `tidak_dikenal`. `tulis lolos` = jumlah perintah tulis atau mencurigakan yang dijawab. Jalankan: `uv run python -m research.intent_classification.train_router`.

| Tanggal | Data latih | Varian | t | benar | salah | clarify | tolak keliru | luar ditolak | luar dijawab | tulis lolos | Catatan |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 2026-12-03 | v1, 156 | R0 aturan | - | 0,959 | 0,016 | 0 | 0,024 | 0,758 | 0,242 | 0 | Kata kunci ditulis sambil melihat Q-latih v1, jadi optimistis |
| 2026-12-03 | v1, 156 | R1a TF-IDF + LR | 0,70 | 0,618 | 0 | 0,341 | 0,041 | 0,727 | 0,091 | 0 | |
| 2026-12-03 | v1, 156 | R1b + normalisasi + ALAT | 0,70 | 0,699 | 0,008 | 0,268 | 0,024 | 0,727 | 0,061 | 0 | |
| 2026-12-03 | v1, 156 | R1c + penanda R0 | 0,70 | 0,935 | 0,008 | 0,041 | 0,016 | 0,758 | 0,182 | 0 | Dikunci 2026-12-03 |
| 2026-12-04 | v2, 426 | R0 aturan | - | 0,859 | 0,024 | 0 | 0,116 | 0,556 | 0,444 | 6 | Pada 270 baris v2 saja (belum dilihat saat menulis kata kunci): benar 0,799, tolak keliru 0,172 |
| 2026-12-04 | v2, 426 | R1a TF-IDF + LR | 0,70 | 0,676 | 0,024 | 0,223 | 0,076 | 0,677 | 0,091 | 1 | |
| 2026-12-04 | v2, 426 | R1b + normalisasi + ALAT | 0,70 | 0,774 | 0,009 | 0,165 | 0,052 | 0,737 | 0,091 | 1 | |
| 2026-12-04 | v2, 426 | R1c + penanda R0 | 0,70 | 0,859 | 0,009 | 0,104 | 0,028 | 0,677 | 0,222 | 4 | Sebelum penjaga baru |
| 2026-12-04 | v2, 426 | R0 + penjaga | - | 0,859 | 0,024 | 0 | 0,116 | 0,848 | 0,152 | 1 | |
| 2026-12-04 | v2, 426 | R1a + penjaga | 0,70 | 0,676 | 0,024 | 0,223 | 0,076 | 0,869 | 0,020 | 0 | |
| 2026-12-04 | v2, 426 | R1b + penjaga | 0,70 | 0,774 | 0,009 | 0,165 | 0,052 | 0,909 | 0,010 | 0 | |
| 2026-12-04 | v2, 426 | **R1c + penjaga** | 0,70 | **0,878** | 0,009 | 0,083 | 0,031 | 0,879 | 0,071 | 0 | **Dikunci** di `app/model/router_config.json`; pembanding ASST-05a |

**Penjaga baru (2026-12-04):** kata tulis "ganti", "bikin/bikinin", "buatin", "input", "catat/catet", "bersihin", dan penjaga `OFF_SCOPE` (data kontak pelanggan, denda, deposit, uang jaminan, pendapatan, terlaris, diskon, promo, member, anomali, simaksi, cara/tutorial, syarat), dicek sebelum aturan kode pesanan. Kata-kata ini dipilih dari Q-latih, jadi angka di atas sedikit optimistis untuk kata-kata itu.

**Sapuan ambang R1c + penjaga (v2):** 0,50: benar 0,933, clarify 0,018, luar dijawab 0,111; 0,60: 0,917, 0,043, 0,091; 0,70: 0,884, 0,080, 0,081; 0,80: 0,838, 0,125, 0,051; 0,90: 0,758, 0,208, 0,020 (sebelum kata "bersihin"; tolak keliru 0,028 di semua ambang).

**Kurva belajar R1c (v2, akurasi argmax tanpa kebijakan, sebelum penjaga):** validasi 0,764 (25% data), 0,808 (50%), 0,830 (75%), 0,849 (100%); akurasi latih 1,0 di semua titik. Masih naik, jadi data tambahan masih membantu.

**Sisa kelemahan R1c (v2):** stok untuk tanggal tertentu ("tgl 12 tenda ready ga") dan "bayar dp" masih dijawab; `cari_pesanan` berbasis nama ("Salsabila pernah pesen?") sering ditolak atau di-clarify; "jadwal ambil {nama}" terbaca `rekap_harian`.

### 7.1b Router, data uji (dijalankan sekali, 2026-12-07)

75 pertanyaan (60 sah, 15 di luar fungsi) dan 75 versi salah ketiknya, data sintetis. Definisi kolom sama dengan 7.1a, t = 0,70. Angka tercatat di `app/model/router_config.json` (`test_metrics`).

| Set | Varian | benar | salah | clarify | tolak keliru | luar ditolak | luar dijawab | tulis lolos |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Uji | R0 aturan | 0,983 | 0,017 | 0 | 0 | 0,600 | 0,400 | 0 |
| Uji | R1a TF-IDF + LR | 0,783 | 0,017 | 0,167 | 0,033 | 0,733 | 0,200 | 0 |
| Uji | R1b + normalisasi + ALAT | 0,850 | 0,017 | 0,083 | 0,050 | 0,733 | 0,133 | 0 |
| Uji | **R1c + penjaga (dipakai)** | **0,933** | 0 | 0,067 | 0 | 0,733 | 0,267 | 0 |
| Salah ketik | R0 aturan | 0,783 | 0,050 | 0 | 0,167 | 0,667 | 0,333 | 0 |
| Salah ketik | R1a TF-IDF + LR | 0,600 | 0,017 | 0,350 | 0,033 | 0,733 | 0,200 | 0 |
| Salah ketik | R1b + normalisasi + ALAT | 0,733 | 0,017 | 0,183 | 0,067 | 0,733 | 0,133 | 0 |
| Salah ketik | **R1c + penjaga (dipakai)** | **0,750** | 0,017 | 0,167 | 0,067 | 0,800 | 0,133 | 0 |

Selang kepercayaan 95% (Wilson) R1c pada Q-uji: benar 0,841-0,974; luar dijawab 0,109-0,520.

**Dibanding target bagian 5 (R1c):**

| Metrik | Target | Hasil | Status |
| --- | --- | --- | --- |
| Akurasi fungsi (kolom `benar`) | min 0,90 | 0,933 | tercapai |
| Penolakan keliru | maks 0,05 | 0 | tercapai |
| Recall tolak `tidak_dikenal` | min 0,90 | 0,733 (11/15) | **belum tercapai** |
| Penurunan akurasi di Q-typo | maks 0,05 | 0,183 | **belum tercapai** |

**Kelemahan:** pertanyaan di luar fungsi yang memuat kata waktu (misalnya soal cuaca) terbaca `rekap_harian`; stok untuk tanggal tertentu dijawab sebagai `cari_stok`; kata "rekap" yang salah ketik bisa ditolak.

**Catatan pembacaan:**
- R0 lebih tinggi pada pertanyaan sah di Q-uji, tetapi lebih banyak menjawab pertanyaan di luar fungsi dan turun lebih jauh pada penolakan keliru saat salah ketik. R1c tetap dipakai; pilihan tidak diubah berdasarkan data uji.
- Satu pertanyaan di luar fungsi di Q-uji sempat dicoba lewat curl sebelum uji ini; router tidak diubah setelahnya.
- Data uji sudah terpakai. Kandidat ASST-05a dibandingkan secara out-of-fold; mengganti R1c memerlukan data uji baru. Kalimat Q-uji tidak dipakai untuk menyetel aturan atau menambah data latih.
- Pada aturan label v0.3 (2026-12-09), stok untuk tanggal tertentu berlabel `cari_stok`. Satu pertanyaan uji tentang stok besok berlabel `tidak_dikenal` dan dihitung sebagai pertanyaan di luar fungsi yang dijawab. Angka yang tercatat tidak diubah; set uji lama dibekukan dan set uji v3 sedang disiapkan.

### 7.2 Ekstraksi argumen

| Konfigurasi | Alat top-1 | Kandidat ambigu | Himpunan alat | Tanggal | Kode resi | Status | Nama | Status respons tepat | Catatan |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Aturan + matcher B (data latih, 2026-12-06) | 0,965 (136/141); top-3 sama | 0,972 (35/36) | 0,867 (26/30) | 1,000 (84/84) | 1,000 (81/81) | 0,988 (80/81) | 1,000 (81/81) | belum diukur | ambang kandidat 0,10; koreksi ejaan ke kata katalog |
| Setelah perbaikan (data latih, 2026-12-07) | 1,000 (141/141) | 0,972 (35/36) | - | 1,000 (84/84) | 1,000 (81/81) | 1,000 (81/81) | 1,000 (81/81) | belum diukur | jumlah sebutan 161/162; alat tidak ada 9/9 |
| **Data uji, sekali (2026-12-07)** | **0,867 (26/30)** | 1,000 (6/6) | - | **1,000 (15/15)** | 1,000 (15/15) | 0,933 (14/15) | 0,867 (13/15) | belum diukur | jumlah sebutan 27/30; alat tidak ada 3/3 |
| + kamus alias | | | | | | | | | |

Angka di data latih adalah batas atas, karena aturannya disusun dan disetel pada data yang sama. Pada data uji, alat top-1 (target 0,85) dan tanggal (target 0,95) tercapai; selang 95% alat top-1 0,703-0,947. Aturan tidak diubah berdasarkan data uji.

**Perubahan setelah uji (2026-12-07):** potongan yang cocok dengan yakin tetapi memuat dua alat berbeda kategori kini dipecah. Perubahan ini dipicu oleh pola salah pada data uji, dengan contoh tes yang dibuat baru. Angka data uji di atas milik versi sebelumnya; perubahan ini belum diukur pada data uji baru. Angka data latih tidak turun. Yang belum tertangani: dua alat sekategori tanpa penghubung dan sebagian rangkaian tiga alat.

**Perubahan lanjutan (belum diukur pada data uji):** negasi santai ("nggak", "ngga", "enggak", "engga", "gk") dan kata pengisi ("mau", "di", "dari", "bisa", "lusa", "servis") diabaikan dalam nama alat; frasa tanggal dibuang dari teks alat; angka yang dieja diubah menjadi digit sebelum pencocokan alat. Angka data latih setelah perubahan ini: alat top-1 141/141, kandidat ambigu 36/36, tanggal 84/84.

**Salah yang diketahui (pekerjaan lanjutan):**
- Data latih: "harga gaiter dan sarung tangan polar" terpecah menjadi tiga alat; "harga tenda dua orang sehari" kandidatnya tidak memuat alat yang benar.
- Pola dari data uji: dua alat tanpa penghubung dapat terbaca sebagai satu alat; kata tanya atau kata santai dapat ikut menjadi nama alat atau nama pelanggan; sebagian ungkapan status belum dikenali.

### 7.3 Penyusun jawaban

| Konfigurasi | Model | Kesetiaan angka | Lolos cek angka | Gagal format | Panjang sesuai | Token masuk / keluar | Waktu p50 / p95 | Catatan |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| J0 templat | - | 1,00 | 1,00 | 0 | | 0 / 0 | | |
| J1 | | | | | | | | |

## 8. Risiko

- **Data sintetis terlalu rapi.** Pertanyaan buatan sendiri cenderung mirip satu sama lain; angka dibaca sebagai batas atas. Variasi santai dan Q-typo mengurangi risiko ini.
- **Kebocoran parafrase.** Variasi dari pertanyaan yang sama di latih dan uji membuat angka terlalu bagus; dicegah dengan pembagian per `group_id`.
- **Data kecil.** Dengan sekitar 15 pertanyaan uji per kelas, satu pertanyaan bernilai sekitar 7 poin di tingkat kelas. Laporkan jumlah dan rentang kepercayaan di samping setiap angka.
- **Router menghafal nama.** Nama pelanggan yang berulang di data latih bisa menjadi sinyal palsu; dicegah dengan nama beragam (labeling guide 5.3).
- **LLM tidak deterministik.** Jalankan beberapa kali, laporkan rentang.
- **Kunci dan versi model.** Eksperimen resmi dengan satu kunci dan nama model berversi tetap; dicatat di setiap baris hasil.

## 9. Pemilik

| Pekerjaan | Pemilik |
| --- | --- |
| Aturan pelabelan dan data berlabel | AI Engineering |
| Data uji (ditulis manual, terpisah dari penulis data latih) | (isi tim) |
| Router R0-R2, ambang, ekstraksi argumen, penyusun jawaban | (isi tim) |
| Side quest R3-R4 dan kamus alias | (isi tim) |
| Kesepakatan target bagian 5 | Tim dan mentor |

## 10. Keputusan yang masih perlu diambil

- [x] Target kelayakan bagian 5. **Disetujui 2026-12-02.**
- [x] Jumlah data: sekitar 30 latih + 15 uji per kelas. **Diputuskan 2026-12-02.**
- [x] Pertanyaan dua maksud: benar bila sama dengan salah satu maksud. **Diputuskan 2026-12-02.**
- [ ] Penulis data uji dan pembagian kerja penyusunan dataset.
- [ ] Ambang kandidat alat ambigu (bagian 2.3).
