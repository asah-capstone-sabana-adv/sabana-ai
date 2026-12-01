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
| R0 | Aturan kata kunci | Baseline paling dasar, tanpa latih |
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

## 3. Data

### 3.1 Aturan data

- Pertanyaan sintetis, dibuat natural; tidak ada data pribadi asli.
- Data uji ditulis manual dan dipisah sejak awal; tidak dipakai melatih atau menyetel.
- Pembagian per `group_id` supaya parafrase dari pertanyaan yang sama tidak bocor antara latih dan uji.
- Variasi pertanyaan per intent diminta ke DS; nama pelanggan di data uji dari daftar nama database atau uji sistem (DS), nama di data latih dibuat beragam.

### 3.2 Kumpulan data

| Kumpulan | Isi | Dipakai untuk | Jumlah (usulan) |
| --- | --- | --- | --- |
| Q-latih | Pertanyaan berlabel | Melatih router, menyetel ambang dengan validasi silang | sekitar 30 per kelas (sekitar 150) |
| Q-uji | Pertanyaan berlabel, dikunci sebelum menyetel apa pun | Angka akhir router dan argumen | sekitar 15 per kelas (sekitar 75) |
| Q-typo | Q-uji dengan gangguan huruf (seed tetap) | Ketahanan terhadap salah ketik | sama dengan Q-uji |
| Q-jawaban | 20-30 pertanyaan dengan data fungsi contoh (keluaran endpoint tiruan) | Menilai penyusun jawaban | 20-30 |
| Katalog | Snapshot katalog yang sama dengan ekstraksi chat | Pencocokan alat | 48 alat |

Komposisi usulan: 5 kelas × 45 pertanyaan (30 latih, 15 uji). Tiap kelas memuat variasi santai, singkatan, dan salah ketik. `cari_stok` dan `info_alat` memuat `multi_alat` dan `alat_ambigu`; `cari_pesanan` memuat kode resi, status, dan `nama_pelanggan`; `tidak_dikenal` memuat sekitar sepertiga `perintah_tulis` dan `mencurigakan`. Edge case lebih penting daripada jumlah persis.

### 3.3 Pembagian

1. Bagi per `group_id`, stratifikasi menurut `intent`, seed 42, sekitar 2:1 (30 latih, 15 uji per kelas).
2. Ambang keyakinan dan ambang tolak disetel dengan prediksi out-of-fold (validasi silang 5 lipatan) di Q-latih, lalu dikunci.
3. Q-uji dan Q-typo disentuh sekali setelah ambang dikunci.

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

### 7.2 Ekstraksi argumen

| Konfigurasi | Alat top-1 | Kandidat ambigu | Himpunan alat | Tanggal | Kode resi | Status | Nama | Status respons tepat | Catatan |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Aturan + matcher B | | | | | | | | | |
| + kamus alias | | | | | | | | | |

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
