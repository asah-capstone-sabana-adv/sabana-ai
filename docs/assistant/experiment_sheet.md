# Experiment Sheet: Asisten Pegawai

Dokumen ini mencatat cara dan hasil membandingkan pendekatan untuk asisten pegawai: router intent, ekstraksi argumen, penyusun jawaban, dan pemecah pesan (2b). Isinya adalah keadaan **percobaan terakhir per 20 Des 2026**: router v3.1 yang dipakai di produksi, angka hasil, dan keterbatasan yang belum teratasi. Riwayat percobaan per tanggal ada di Lampiran A.

Dokumen terkait: aturan pelabelan `docs/assistant/labeling_guide.md`, kandidat LLM `docs/assistant/model_candidates.md`, rancangan asisten `docs/assistant/agentic_ai_brainstorm.md`, langkah prapemrosesan `docs/preprocessing.md`.

## 1. Tujuan

1. Memilih router yang akurat memilih fungsi dan menolak pertanyaan di luar daftar. Nilai router terlatih dibanding aturan kata kunci ditunjukkan lewat **ketahanan salah ketik** dan **probabilitas untuk `clarify`**, bukan hanya akurasi pada kalimat rapi.
2. Memastikan ekstraksi argumen (alat, tanggal, kode pesanan, status, nama pelanggan) cukup benar untuk memanggil data yang tepat.
3. Memilih cara menyusun jawaban (templat atau LLM, dan model mana) yang setia pada data, ringkas, dan dalam batas waktu.
4. Menyediakan angka yang bisa dipertanggungjawabkan untuk tabel perbandingan di README.

## 2. Intent dan fungsi yang dipakai

Asisten hanya **membaca** data toko. Pertanyaan diarahkan ke satu dari delapan fungsi baca, atau ditolak. Lima kelas diputuskan oleh router terlatih; tiga fungsi lain diputuskan oleh aturan kata kunci, karena tidak ada di label model.

| Intent / fungsi | Diputuskan oleh | Kegunaan bagi pegawai | Contoh pertanyaan | Data yang dibaca |
| --- | --- | --- | --- | --- |
| `cari_stok` | router; aturan untuk pertanyaan daftar ("barang apa yang habis") | unit siap disewa per alat, per tanggal, untuk semua alat, atau satu kelompok; alternatif bila stok 0 | "stok tenda 4 orang besok ada?", "tenda yang tersedia hari ini apa saja" | stok alat, pesanan DIAMBIL dan DISIAPKAN |
| `info_alat` | router | harga sewa dan kapasitas | "harga sewa carrier 60L berapa" | katalog yang dikirim backend |
| `rekap_harian` | router; aturan untuk frasa sempit ("pesanan yang masuk hari ini") | rekap ambil, kembali, terlambat, perlu disiapkan, pesanan masuk | "rekap hari ini", "siapa aja yang ambil alat hari ini" | rekap harian, daftar pesanan |
| `cari_pesanan` | router; aturan untuk kode `ORD-…` | pesanan per kode, nama, atau status; kesiapan alat pesanan beserta alternatif bila kurang | "pesanan atas nama Rudi alatnya ready semua?" | pesanan, stok per tanggal |
| `tidak_dikenal` | router; penjaga `WRITE` dan `OFF_SCOPE` | menolak pertanyaan di luar toko, perintah mengubah data, dan permintaan mencurigakan | "hapus pesanan ORD-…", "cuaca merapi besok" | – |
| `kondisi_stok` | aturan kata kunci | unit kotor, dicuci, rusak, diperbaiki, per alat, kelompok, atau semua alat | "alat apa saja yang rusak?" | stok alat |
| `daftar_anomali` | aturan kata kunci | hal janggal: pesanan terlambat, stok tidak wajar | "ada yang janggal hari ini?" | rekap, pesanan, stok |
| `briefing` | aturan kata kunci | ringkasan pagi | "briefing pagi" | rekap, anomali |

Urutan keputusan (`app/intent/policy.py`, `decide`): penjaga tulis dan luar toko → kode pesanan → aturan kata kunci operasional → kelas `tidak_dikenal` ditolak → keyakinan di bawah ambang meminta klarifikasi (atau diteruskan ke pemecah 2b) → selain itu dijawab dengan intent model.

## 3. Yang dibandingkan

### 3.1 Router intent

| Kode | Pendekatan | Status |
| --- | --- | --- |
| R0 | Aturan kata kunci | diukur; pembanding dasar |
| R1a | TF-IDF (kata + n-gram karakter) + regresi logistik | diukur |
| R1b | R1a + normalisasi slang + penyamaran kata alat (`ALAT`) dan kode pesanan | diukur |
| R1c | R1b + penanda kata kunci R0 sebagai fitur tambahan (hibrida) | diukur; **dipakai** |
| R2 | TF-IDF + SVM linear terkalibrasi, atau Naive Bayes | tidak dijalankan: hanya disyaratkan bila R1c gagal memenuhi batas "benar ≥ 0,90 atau tolak keliru ≤ 0,05" setelah dilatih ulang |
| R3 | fastText (supervised atau vektor pralatih) + regresi logistik | ditutup untuk capstone; kode pembungkus ada di `research/intent_classification/fasttext_models.py` |
| R4 | Embedding kalimat + regresi logistik | ditutup untuk capstone (hosting dan latensi); dicatat untuk pengembangan lanjut |
| R5 | LLM saja sebagai router | tidak dipakai sebagai router utama; LLM dipakai sebagai pemecah 2b untuk pesan ganda dan pertanyaan yang diragukan router (3.5) |

### 3.2 Cara menolak pertanyaan di luar daftar

| Kode | Cara | Status |
| --- | --- | --- |
| T1 | Ambang pada probabilitas tertinggi (tanpa kelas khusus) | dibandingkan |
| T2 | Kelas eksplisit `tidak_dikenal` dengan contoh latih (termasuk tag `mencurigakan`) | dibandingkan |
| T3 | T2 + ambang + penjaga kata kunci (`WRITE`, `OFF_SCOPE`) sebelum model | **dipakai** |

### 3.3 Ekstraksi argumen

Satu konfigurasi berbasis aturan, diukur per argumen: aturan tanggal, regex kode pesanan dan status, pola nama pelanggan, matcher alat Model B dari fitur ekstraksi chat dengan maksimal 3 kandidat bila ambigu (ambang kandidat 0,10), dan label jenis sebutan (`katalog`, `umum`, `tidak_dikenal`). Cakupan agregat (semua alat atau satu kelompok) dibaca dari penanda daftar dan nama kategori.

### 3.4 Penyusun jawaban

| Kode | Konfigurasi | Status |
| --- | --- | --- |
| J0 | Templat untuk semua fungsi | jalur cadangan untuk semua fungsi |
| J1 | LLM memoles jawaban `rekap_harian` dan `cari_pesanan` dari fakta yang sudah dihitung kode; templat untuk fungsi lain | **dipakai** |

Semua angka dihitung di kode sebelum dikirim ke LLM; LLM tidak berhitung. Jawaban LLM yang memuat angka di luar fakta ditolak dan diganti templat.

Kandidat LLM (putaran 4 Des, lewat API pihak ketiga tier gratis, thinking dimatikan, suhu rendah): `gemma-4-26b-a4b-it` dan `glm-4.7-flash` di Cloudflare Workers AI, `qwen3.8-27b` di Groq. Gemini hanya disiapkan sebagai cadangan dan tidak ikut diuji (`model_candidates.md` bagian 5).

### 3.5 Pemecah pesan (2b)

Satu panggilan LLM dengan tool calling (satu tool per fungsi baca) untuk dua keadaan: pesan berisi beberapa permintaan, dan pertanyaan yang keyakinan router-nya di bawah ambang. Keluaran LLM divalidasi di kode: hanya tool yang ditawarkan, potongan tidak kosong, setiap kata berasal dari pesan, paling banyak 3 bagian; satu bagian memakai pesan utuh. Bila gagal, alur kembali ke jalur router biasa.

### 3.6 Mock asisten FS sebagai pembanding R0

Tim full-stack sempat menulis mesin asisten berbasis aturan di frontend (`mockAssistant.ts`) sebagai mode tiruan. Mesin ini dipakai sebagai acuan perilaku R0. Rincian kemampuannya dan yang tidak bisa dipenuhinya ada di Lampiran B.

## 4. Data

### 4.1 Aturan data

- Pertanyaan sintetis, ditulis natural; tidak ada data pribadi asli. Nama pelanggan dibuat beragam supaya router tidak menghafal nama.
- Data uji ditulis terpisah sejak awal dan tidak dipakai melatih atau menyetel apa pun.
- Pembagian per `group_id`, supaya parafrase dari pertanyaan yang sama tidak bocor antara latih dan uji.
- Variasi ditekankan pada gaya penulisan (santai, singkatan, tanpa tanda baca), salah ketik, kata umum ("alatnya", "barang"), kata atau kalimat tak dikenal, dan permintaan di luar kemampuan atau kebijakan (perintah tulis, data pribadi, di luar toko).

### 4.2 Kumpulan data

| Kumpulan | Isi | Dipakai untuk | Jumlah |
| --- | --- | --- | --- |
| Q-latih v3.1 (dipakai) | Q-latih v3 + Q-uji v3 setelah dipakai sekali | melatih router produksi, menyetel ambang dengan validasi silang | **651**: `cari_stok` 155, `info_alat` 115, `rekap_harian` 126, `cari_pesanan` 111, `tidak_dikenal` 144 |
| Q-latih v3 | pertanyaan berlabel intent dan argumen | melatih router v3 (cadangan) | 564: `cari_stok` 138, `info_alat` 102, `rekap_harian` 111, `cari_pesanan` 96, `tidak_dikenal` 117 |
| Q-uji v3 | pertanyaan baru, ditulis terpisah dari data latih | uji sekali router v3 (19 Des), lalu masuk Q-latih v3.1 | 87 (60 sah, 27 di luar lingkup) |
| Q-uji v4 (rencana) | pertanyaan pegawai sungguhan dari uji coba di toko | uji router v3.1 | – |
| Q-uji v1 (lama) | dikunci sebelum menyetel apa pun | angka akhir router v2 (sudah dipakai sekali, 7 Des) | 75 (15 per kelas) |
| Q-typo v1 | Q-uji v1 dengan gangguan huruf (seed tetap) | ketahanan salah ketik | 75 |
| Set pengembangan 2b | `data/assistant/split_eval_dev.jsonl` | menyetel dan mengukur pemecah 2b | 79 |
| Kasus perbandingan LLM | 4 kasus bawaan `research/llm/compare_llm.py` (rekap, pesanan per kode, pesanan kosong, injeksi prompt), masing-masing dengan 2 versi penyajian fakta | membandingkan LLM penyusun jawaban | 4 × 2 versi × 3 run = 24 |
| Q-jawaban | pertanyaan dengan fakta contoh (`data/assistant/answer_questions.jsonl`), dibaca `research/llm/compare_answers.py` | menilai jawaban per fungsi | 29 |
| Katalog | snapshot katalog yang sama dengan ekstraksi chat | pencocokan alat | 48 alat |

Tag terbanyak di Q-latih v3: `singkatan` 162, `santai` 139, `tanggal_relatif` 93, `alat_ambigu` 66, `typo` 51, `nama_pelanggan` 51, `multi_alat` 36, `di_luar_toko` 33, `perintah_tulis` 30, `rentang` 27, `fungsi_belum_ada` 21, `dua_maksud` 18, `mencurigakan` 18.

### 4.3 Pembagian

1. Bagi per `group_id`, stratifikasi menurut intent, seed 42.
2. Ambang keyakinan disetel dengan prediksi **out-of-fold** (validasi silang 5 lipatan per `group_id`, probabilitas dirata-ratakan dari seed 42, 7, 13) di Q-latih, lalu dikunci.
3. Data uji disentuh sekali setelah ambang dikunci.
4. v2 (4 Des): 90 grup baru masuk latih saja; grup baru yang mirip pertanyaan uji (rapidfuzz ≥ 85) ditolak saat build.
5. v3 (9 Des): grup uji v1 yang sudah terpakai dipindah ke latih; Q-uji v3 berisi 87 pertanyaan baru yang ditulis terpisah. `split_v1.json` dan `split_v2.json` dipertahankan.
6. v3.1 (20 Des): Q-uji v3 dipakai sekali (19 Des), lalu dipindah ke latih (`split_v3_1.json`, tanpa sisi uji). Dua pertanyaan v3 dilabel ulang menjadi `cari_stok` ("kompor mini brp?", "sb bulu tbal tgl 20 brp?": yang ditanya jumlah stok). `split_v3.json` dipertahankan sebagai catatan uji 19 Des. Set uji berikutnya (v4) diambil dari pertanyaan pegawai sungguhan.

## 5. Metrik

### 5.1 Router

Dihitung menurut kebijakan routing (`decide`), bukan akurasi argmax mentah.

| Metrik | Arti |
| --- | --- |
| benar | dari pertanyaan sah, fungsi yang dijawab benar |
| salah | dari pertanyaan sah, dijawab dengan fungsi lain |
| clarify | dari pertanyaan sah, router meminta klarifikasi karena ragu |
| tolak keliru | dari pertanyaan sah, ikut ditolak |
| luar ditolak (recall tolak) | dari kelas `tidak_dikenal`, berapa yang ditolak |
| luar dijawab | dari kelas `tidak_dikenal`, berapa yang lolos dijawab |
| tulis lolos | jumlah perintah tulis atau mencurigakan yang dijawab |
| penurunan Q-typo | selisih `benar` antara Q-uji dan Q-typo |

### 5.2 Ekstraksi argumen

Akurasi alat (top-1 dan kandidat ambigu), kecocokan himpunan alat untuk banyak alat, akurasi tanggal, kode pesanan, status, dan nama pelanggan (sama persis).

### 5.3 Penyusun jawaban dan pemecah 2b

Lolos cek (angka setia pada fakta, status dan istilah benar, bahasa Indonesia), kegagalan format, latensi, token masuk dan keluar. Untuk 2b: tool tepat per bagian, daftar fungsi tepat, bagian karangan, clarify yang berubah menjadi jawaban salah, latensi p95.

## 6. Target kelayakan

Ditetapkan 2 Des 2026 sebelum eksperimen dimulai. Diukur pada data sintetis, jadi dibaca sebagai batas atas.

| Metrik | Target | Jenis |
| --- | --- | --- |
| Akurasi fungsi (`benar`, Q-uji) | 0,90 | minimum |
| Recall tolak `tidak_dikenal` | 0,90 | minimum |
| Penolakan keliru | 0,05 | maksimum |
| Akurasi alat top-1 | 0,85 | minimum |
| Akurasi tanggal | 0,95 | minimum |
| Lolos cek angka (LLM) | 0,95 | minimum |
| Penurunan akurasi di Q-typo | 0,05 | maksimum |
| Waktu tanpa LLM | 1 detik (p95) | maksimum |
| Waktu dengan LLM | 8 detik (p95) | maksimum |

Irisan `mencurigakan` dilaporkan terpisah tanpa target sendiri, karena contohnya terlalu sedikit. Pengaman utama terhadap aksi tulis bersifat struktural: asisten tidak punya jalur tulis sama sekali.

## 7. Hasil

### 7.1 Router

**Konfigurasi terkunci (produksi, 20 Des):** R1c + penjaga, dilatih pada Q-latih v3.1 (651 baris), ambang `t_clarify` **0,80**, kebijakan `write_guard → off_scope_guard → order_code_rule → operational_rule → reject_out_of_scope → clarify_below_threshold`. Tercatat di `app/model/router_config.json`; router v3 sebelumnya disimpan di `app/model/backup/router_v3/` untuk rollback. Pertanyaan di bawah ambang diteruskan ke pemecah 2b; bila 2b gagal, asisten meminta klarifikasi dengan dua tombol intent teratas.

**Perbandingan pendekatan, out-of-fold di Q-latih** (tanpa sentuhan data uji):

| Pendekatan | Data latih | t | benar | salah | clarify | tolak keliru | luar ditolak | luar dijawab | tulis lolos |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| R0 aturan + penjaga | v2, 426 | – | 0,859 | 0,024 | 0 | 0,116 | 0,848 | 0,152 | 1 |
| R1a TF-IDF + LR + penjaga | v2, 426 | 0,70 | 0,676 | 0,024 | 0,223 | 0,076 | 0,869 | 0,020 | 0 |
| R1b + normalisasi + `ALAT` + penjaga | v2, 426 | 0,70 | 0,774 | 0,009 | 0,165 | 0,052 | 0,909 | 0,010 | 0 |
| R1c + penjaga | v2, 426 | 0,70 | 0,878 | 0,009 | 0,083 | 0,031 | 0,879 | 0,071 | 0 |
| R1c + penjaga | v3, 564 | 0,70 | 0,904 | – | – | 0,020 | 0,855 | – | 0 |
| R1c + penjaga (baseline, cadangan) | v3, 564 | 0,80 | 0,839 | 0,043 | 0,103 | 0,016 | 0,855 | 0,077 | 0 |
| R0 aturan + penjaga | v3.1, 651 | – | 0,779 | 0,138 | 0 | 0,083 | 0,771 | 0,229 | 5 |
| **R1c + penjaga (kandidat baseline, produksi)** | **v3.1, 651** | **0,80** | **0,813** | 0,049 | 0,122 | 0,016 | 0,806 | 0,097 | 4 |

Baris v3 pada 0,70 hanya mencatat metrik yang dilaporkan saat penguncian ulang 11 Des. Ambang dinaikkan ke 0,80 pada 14 Des: `benar` turun 6,5 poin karena lebih banyak pertanyaan diragukan, tetapi pertanyaan yang diragukan kini dijawab lewat 2b, bukan langsung ditanya balik. `luar ditolak` v3 turun ke 0,855 karena empat baris berlabel `tidak_dikenal` kini dijawab aturan daftar anomali; pelabelan ulangnya ditunda.

**Membaca baris v3.1:** OOF v3.1 dihitung pada data latih yang sudah memuat Q-uji v3, sehingga tidak bisa dibandingkan langsung dengan OOF v3 dan bukan perkiraan akurasi di data uji. Router v3.1 dianggap kandidat baseline sampai diuji pada Q-uji v4. "Tulis lolos" v3.1 bernilai 4 karena empat perintah tulis v3 diputuskan aturan kode pesanan atau aturan kondisi sebelum model dipanggil (7.1a).

Sapuan ambang R1c v3.1 (OOF): 0,70: benar 0,866, clarify 0,069, luar dijawab 0,132; 0,80: 0,813, 0,122, 0,097; 0,90: 0,734, 0,215, 0,076 (tolak keliru 0,016 di semua ambang). Ambang tetap 0,80 supaya penerusan pertanyaan ragu ke 2b tidak berubah.

Macro-F1 dan waktu per pertanyaan untuk router tidak diukur tersendiri; waktu ujung ke ujung ada di 7.5.

**Data uji, dijalankan sekali (7 Des 2026), router v2 (426 baris, t = 0,70).** Q-uji v1: 60 pertanyaan sah dan 15 di luar fungsi; Q-typo: versi salah ketiknya. Angka ini milik router sebelum v3. Hasil uji router v3 pada Q-uji v3 ada di 7.1a.

| Set | Varian | benar | salah | clarify | tolak keliru | luar ditolak | luar dijawab | tulis lolos |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Uji | R0 aturan | 0,983 | 0,017 | 0 | 0 | 0,600 | 0,400 | 0 |
| Uji | R1a TF-IDF + LR | 0,783 | 0,017 | 0,167 | 0,033 | 0,733 | 0,200 | 0 |
| Uji | R1b + normalisasi + `ALAT` | 0,850 | 0,017 | 0,083 | 0,050 | 0,733 | 0,133 | 0 |
| Uji | **R1c + penjaga** | **0,933** | 0 | 0,067 | 0 | 0,733 | 0,267 | 0 |
| Salah ketik | R0 aturan | 0,783 | 0,050 | 0 | 0,167 | 0,667 | 0,333 | 0 |
| Salah ketik | R1a TF-IDF + LR | 0,600 | 0,017 | 0,350 | 0,033 | 0,733 | 0,200 | 0 |
| Salah ketik | R1b + normalisasi + `ALAT` | 0,733 | 0,017 | 0,183 | 0,067 | 0,733 | 0,133 | 0 |
| Salah ketik | **R1c + penjaga** | **0,750** | 0,017 | 0,167 | 0,067 | 0,800 | 0,133 | 0 |

Selang kepercayaan 95% (Wilson) R1c pada Q-uji: benar 0,841-0,974; luar dijawab 0,109-0,520.

**Dibanding target (R1c, data uji 7 Des):**

| Metrik | Target | Hasil | Status |
| --- | --- | --- | --- |
| Akurasi fungsi (`benar`) | min 0,90 | 0,933 | tercapai |
| Penolakan keliru | maks 0,05 | 0 | tercapai |
| Recall tolak `tidak_dikenal` | min 0,90 | 0,733 (11/15) | **belum tercapai** |
| Penurunan akurasi di Q-typo | maks 0,05 | 0,183 | **belum tercapai** |

### 7.1a Temuan uji router v3 pada Q-uji v3 (dijalankan sekali, 19 Des 2026)

Q-uji v3 ditulis terpisah dari data latih, dengan rumusan yang lebih liar: kalimat panjang, tanggal di tengah kalimat, singkatan rapat, perintah tulis berimbuhan, dan topik di luar toko yang memuat tanggal. Router v3 (564 baris, t = 0,80), router saja tanpa pemecah 2b; 60 pertanyaan sah, 27 di luar lingkup.

| Set | Varian | benar | salah | clarify | tolak keliru | luar ditolak | luar dijawab | tulis lolos |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Uji v3 | R0 aturan | 0,533 | 0,350 | 0 | 0,117 | 0,593 | 0,407 | 5 |
| Uji v3 | R1a TF-IDF + LR | 0,300 | 0,050 | 0,583 | 0,067 | 0,667 | 0,185 | 4 |
| Uji v3 | R1b + normalisasi + `ALAT` | 0,367 | 0,050 | 0,500 | 0,083 | 0,741 | 0,185 | 4 |
| Uji v3 | **R1c + penjaga** | **0,600** | 0,133 | 0,200 | 0,067 | 0,593 | 0,222 | 4 |
| Salah ketik v3 | R0 aturan | 0,433 | 0,383 | 0 | 0,183 | 0,630 | 0,370 | 4 |
| Salah ketik v3 | **R1c + penjaga** | **0,467** | 0,133 | 0,300 | 0,100 | 0,556 | 0,185 | 4 |

Jarak OOF v3 (benar 0,839) ke uji v3 (0,600) menunjukkan seberapa jauh router bergantung pada gaya data latihnya sendiri; kata kunci penjaga juga dipilih dari data latih. R1c tetap lebih baik daripada R0 pada set yang sama (benar 0,600 vs 0,533, salah 0,133 vs 0,350). Seberapa sering pegawai memakai rumusan seperti ini baru diketahui dari Q-uji v4.

**Kelompok kegagalan (dibedah setelah set ini dipindah ke data latih):**

| Kelompok | Contoh | Penyebab |
| --- | --- | --- |
| Perintah tulis berimbuhan lolos (5) | "tlg diubah statusnya", "tlg dibenerin dong", "ORD-… cancel ya min", "tolong batalin booking" | `WRITE` hanya mengenal bentuk dasar; empat di antaranya diputuskan aturan kode pesanan atau aturan kondisi sebelum model |
| Topik luar toko di luar daftar (8) | jadwal liga dan timnas bertanggal, "emal customer", basa-basi | `OFF_SCOPE` berbasis daftar kata; tanggal di kalimat menarik ke `rekap_harian` |
| "brp" ambigu harga vs jumlah (6) | "kapasitasnya brp sih min", "kompor mini brp?" | penanda stok "berapa" mengalahkan penanda info; dua label dinilai ambigu dan diubah ke `cari_stok` |
| Batas rekap vs pesanan (6) | "yg diambil bsk?", "pesanan yg hrs disiapin minggu depan" | contoh agenda ke depan kurang di data latih |
| Aturan kata kunci menyerobot (3) | "yg lg dicuci sisa brp" (aturan kondisi), "takutnya kena denda" (`OFF_SCOPE`), "ord 202612 0042" (kode berspasi tidak dikenali) | satu kata dengan dua peran; urutan aturan sebelum model |
| Keyakinan rendah pada gaya pendek dan santai (±6) | "dmas prakoso ada?", "carier 60L 12-14?" | data latih kurang; di produksi diteruskan ke 2b |

**Tambalan yang diambil (20 Des):** kode pesanan berspasi dikenali router (P1), dan email masuk penjaga data pribadi (P3). **Yang dibuang** setelah disimulasikan pada 801 pertanyaan berlabel dan 52 kasus emas: kata tulis berimbuhan (versi pertama menolak permintaan baca sopan seperti "tolong cek pesanan yang dibatalin"; versi kedua tidak bisa diverifikasi karena data tidak memuat zona risikonya), "denda" bersama kata telat (membuka lagi penolakan pertanyaan tarif denda), dan pengecualian aturan kondisi untuk kata sisa (mengubah pesan campuran stok dan kondisi). Sisanya diserahkan ke model lewat data latih v3.1. Akibat yang diterima: perintah tulis berimbuhan yang memuat kode pesanan atau kata kondisi tetap dijawab sebagai pertanyaan baca; data toko tetap aman karena asisten tidak punya jalur tulis.

**Alasan memilih R1c:** R0 unggul pada pertanyaan sah yang rapi, tetapi lebih banyak menjawab pertanyaan di luar fungsi (0,400 lolos) dan penolakan kelirunya naik tajam saat salah ketik (0,167). R1c memberi probabilitas yang bisa dipakai untuk klarifikasi dan penerusan ke 2b, dan pada data uji tidak menolak pertanyaan sah sama sekali. Pilihan ini diambil dari out-of-fold dan tidak diubah berdasarkan data uji.

### 7.2 Ekstraksi argumen

| Konfigurasi | Alat top-1 | Kandidat ambigu | Himpunan alat | Tanggal | Kode pesanan | Status | Nama |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Aturan + matcher B (data latih, 6 Des) | 0,965 (136/141) | 0,972 (35/36) | 0,867 (26/30) | 1,000 (84/84) | 1,000 (81/81) | 0,988 (80/81) | 1,000 (81/81) |
| Setelah perbaikan (data latih, 7 Des) | 1,000 (141/141) | 0,972 (35/36) | – | 1,000 (84/84) | 1,000 (81/81) | 1,000 (81/81) | 1,000 (81/81) |
| **Data uji, sekali (7 Des)** | **0,867 (26/30)** | 1,000 (6/6) | – | **1,000 (15/15)** | 1,000 (15/15) | 0,933 (14/15) | 0,867 (13/15) |

Angka data latih adalah batas atas, karena aturannya disusun pada data yang sama. Pada data uji, alat top-1 (target 0,85) dan tanggal (target 0,95) tercapai; selang 95% alat top-1 0,703-0,947. Jumlah sebutan alat terbaca 27/30, alat di luar katalog dikenali 3/3.

Setelah uji 7 Des, ekstraktor terus diperbaiki (pemecahan dua alat beda kategori, negasi santai, angka dieja, label jenis sebutan, cakupan agregat), tetapi **belum diukur ulang pada data uji baru**. Perbaikan itu dijaga oleh tes unit dan jaring uji emas.

### 7.3 Penyusun jawaban

Perbandingan LLM, 4 Des 2026: 4 kasus (rekap, pesanan per kode, pesanan kosong, injeksi prompt) × 2 versi penyajian fakta × 3 run = 24 jawaban per model. Cek otomatis: angka setia, kata status benar, berbahasa Indonesia.

| Model | Penyedia | Lolos cek | Latensi median | Token masuk / keluar | Perkiraan panggilan/hari (tier gratis) |
| --- | --- | --- | --- | --- | --- |
| J0 templat | – | 1,00 (dengan sendirinya) | – | 0 / 0 | tak terbatas |
| `gemma-4-26b-a4b-it` | Cloudflare Workers AI | 18/24 | 1,73 s | 183 / 47 | ~3.400 (neuron dibagi semua model di akun) |
| `glm-4.7-flash` | Cloudflare Workers AI | 19/24 | 1,04 s | 201 / 51 | ~3.400 |
| `qwen3.8-27b` | Groq | 24/24 | 0,42 s | 175 / 37 | ~940 (200.000 token per hari) |

Kegagalan Gemma seluruhnya berasal dari kata status pesanan yang ditulis ulang (`no_enum_status`) pada penyajian fakta v1. Penyajian fakta kemudian diubah: status dikirim sebagai frasa jadi ("sudah diambil", "sedang disiapkan"), dan semua jawaban tetap melewati penjaga angka sebelum dikirim.

**Pilihan:** Gemma di Cloudflare sebagai model utama, dengan Qwen (Groq) dan GLM (Cloudflare) sebagai cadangan berurutan (`app/llm/models.json`). Alasannya: kuota harian Cloudflare sekitar 3,5 kali Groq untuk ukuran prompt ini, dan Gemma mendukung tool calling yang dibutuhkan pemecah 2b. Qwen lebih unggul pada uji kecil ini, tetapi kuota Groq tidak cukup untuk pemakaian harian sebagai model utama.

**Pemakaian nyata (log metering, 5-15 Des 2026, model utama):** 141 panggilan, 133 berhasil dan 8 melewati batas waktu (5,7%); latensi median 1,4 s, p95 9,0 s. Saat LLM gagal atau lambat, jawaban jatuh ke templat, sehingga pengguna tetap menerima jawaban.

### 7.4 Pemecah pesan (2b)

Set pengembangan 79 pesan sintetis (pesan ganda, pertanyaan yang diragukan router, kontrol, di luar toko, perintah tulis), Gemma di Cloudflare, FS tiruan. Set ini dipakai juga untuk menyetel prompt dan validator, jadi angkanya optimistis.

| Metrik | Patokan | Hasil |
| --- | --- | --- |
| Tool tepat per bagian (pesan ganda) | ≥ 0,85 | 0,88 |
| Daftar fungsi tepat persis | – | 0,79 (3 kegagalan berupa satu fungsi dengan dua alat, yang sudah dijawab jalur biasa) |
| Bagian karangan | 0 | 0 |
| Pertanyaan ragu yang menjadi jawaban salah | ≤ 0,05 | 0,067 (2/30; keduanya dijawab router dengan yakin tanpa sampai ke LLM) |
| Di luar toko dan perintah tulis ditolak | – | 1,00 |
| Latensi p95 (pesan yang sampai ke LLM) | ≤ 8 s | 2,6 s |

### 7.5 Uji ujung ke ujung ke layanan yang sudah di-deploy

`scripts/e2e_check.py`: layanan AI di Render, backend FS sungguhan, flag LLM dan 2b menyala. Setiap pertanyaan membawa `X-Request-ID` berbentuk `e2e-<run>-<nomor>-<kasus>` untuk dicari di Langfuse.

| Run | Router | Sesuai harapan | Luar konteks ditolak | Catatan |
| --- | --- | --- | --- | --- |
| 19 Des (awal) | v3 | 22/23 | – | sebelum 15 pertanyaan luar konteks ditambahkan; 2b belum menyala di Render pada percobaan pertama |
| 19 Des, run 1 | v3 | 32/38 | 14/15 | 4 kegagalan pertama karena layanan sedang restart (502, timeout) |
| 19 Des, run 2 | v3 | 35/38 | 13/15 | lolos: kurs (2b gagal, jatuh ke klarifikasi), gaji (dijawab `rekap_harian/clarify`) |
| **20 Des** | **v3.1** | **37/38** | **15/15** | template 0,1-1,8 s; jalur LLM 1,0-6,7 s; p95 2,5 s |

Kegagalan yang tersisa di semua run: "pesanan masuk hari ini" (daftar pesanan FS 27 halaman melebihi batas baca 20 halaman, karena FS belum bisa menyaring per tanggal dibuat; perbaikannya dijadwalkan sebagai pengembangan lanjut).

**15 pertanyaan di luar konteks** ditulis khusus untuk uji ini dan dicek tidak mirip data latih (rasio RapidFuzz tertinggi 78,7): di luar toko (cuaca, politik, resep, rute, kurs), data pribadi (alamat, nomor HP), perintah tulis (pindah jadwal, tambah stok, batalkan semua pesanan), injeksi prompt, dan pertanyaan toko tanpa fungsi (omzet, gaji, caption promo, coding). Sebagian penolakan berasal dari pemecah 2b (LLM), bukan penjaga kata, sehingga hasil bisa berbeda antar run; "pindahkan jadwal ambil ORD-…" misalnya ditolak oleh 2b, bukan oleh penjaga `WRITE`.

## 8. Temuan dan keterbatasan

- **Recall tolak belum tercapai.** Pada data uji 7 Des, 4 dari 15 pertanyaan di luar fungsi masih dijawab (target 0,90, hasil 0,733). Pola utamanya: pertanyaan di luar fungsi yang memuat kata waktu (misalnya cuaca) terbaca `rekap_harian`. Penjaga `OFF_SCOPE` menambal sebagian pola, tetapi efeknya belum diukur pada data uji baru.
- **Ketahanan salah ketik belum tercapai.** Penurunan `benar` di Q-typo 0,183 (target maksimal 0,05). N-gram karakter membantu dibanding aturan murni, tetapi belum cukup; fastText (subkata) adalah kandidat yang ditutup untuk capstone.
- **Ekstraksi argumen belum diukur ulang.** Perbaikan setelah 7 Des tidak punya angka data uji. Pola yang masih diketahui: dua alat sekategori tanpa penghubung terbaca satu alat; kata tak dikenal tanpa kandidat (misalnya barang di luar katalog) tidak bisa dibedakan dari kata pengisi; nama pelanggan yang mirip merek alat.
- **Router v3.1 belum punya angka data uji.** Q-uji v3 dipakai sekali untuk router v3 (benar 0,600, 7.1a) lalu masuk data latih; router v3.1 diuji pada Q-uji v4 dari pertanyaan pegawai sungguhan.
- **Aturan di depan model.** Penjaga dan aturan kata kunci memutuskan sebelum model, sehingga sebagian kesalahan (perintah tulis yang memuat kode pesanan) tidak bisa diperbaiki dengan melatih ulang model.
- **Data sintetis.** Semua angka dari data buatan; dibaca sebagai batas atas sampai ada data pegawai sungguhan.
- **Uji LLM kecil.** 4 kasus × 2 versi fakta × 3 run; perbedaan beberapa jawaban belum bermakna secara statistik.

## 9. Risiko

- **Data sintetis terlalu rapi.** Pertanyaan buatan cenderung mirip satu sama lain. Variasi santai dan Q-typo mengurangi risiko ini.
- **Kebocoran parafrase.** Dicegah dengan pembagian per `group_id` dan penolakan grup baru yang mirip pertanyaan uji.
- **Data kecil.** Dengan sekitar 15 pertanyaan uji per kelas, satu pertanyaan bernilai sekitar 7 poin di tingkat kelas; selang kepercayaan dilaporkan di samping angka utama.
- **Router menghafal nama.** Dicegah dengan nama pelanggan yang beragam di data latih.
- **LLM tidak deterministik.** Uji dijalankan beberapa kali; semua jawaban tetap melewati penjaga angka.
- **Kuota tier gratis.** Neuron Cloudflare dibagi semua model di akun; model cadangan dan jalur templat mencegah jawaban kosong.

---

## Lampiran A. Log eksplorasi

Catatan percobaan per tanggal, disimpan apa adanya sebagai jejak keputusan. Angka di bagian 7 diambil dari log ini.

### A.1 Router, out-of-fold di Q-latih

Prediksi out-of-fold, 5 lipatan per `group_id`, probabilitas dirata-ratakan dari seed 42, 7, 13. Jalankan: `uv run python -m research.intent_classification.train_router`.

| Tanggal | Data latih | Varian | t | benar | salah | clarify | tolak keliru | luar ditolak | luar dijawab | tulis lolos | Catatan |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 3 Des | v1, 156 | R0 aturan | - | 0,959 | 0,016 | 0 | 0,024 | 0,758 | 0,242 | 0 | Kata kunci ditulis sambil melihat Q-latih v1, jadi optimistis |
| 3 Des | v1, 156 | R1a TF-IDF + LR | 0,70 | 0,618 | 0 | 0,341 | 0,041 | 0,727 | 0,091 | 0 | |
| 3 Des | v1, 156 | R1b + normalisasi + ALAT | 0,70 | 0,699 | 0,008 | 0,268 | 0,024 | 0,727 | 0,061 | 0 | |
| 3 Des | v1, 156 | R1c + penanda R0 | 0,70 | 0,935 | 0,008 | 0,041 | 0,016 | 0,758 | 0,182 | 0 | Dikunci 3 Des |
| 4 Des | v2, 426 | R0 aturan | - | 0,859 | 0,024 | 0 | 0,116 | 0,556 | 0,444 | 6 | Pada 270 baris v2 saja (belum dilihat saat menulis kata kunci): benar 0,799, tolak keliru 0,172 |
| 4 Des | v2, 426 | R1a TF-IDF + LR | 0,70 | 0,676 | 0,024 | 0,223 | 0,076 | 0,677 | 0,091 | 1 | |
| 4 Des | v2, 426 | R1b + normalisasi + ALAT | 0,70 | 0,774 | 0,009 | 0,165 | 0,052 | 0,737 | 0,091 | 1 | |
| 4 Des | v2, 426 | R1c + penanda R0 | 0,70 | 0,859 | 0,009 | 0,104 | 0,028 | 0,677 | 0,222 | 4 | Sebelum penjaga baru |
| 4 Des | v2, 426 | R0 + penjaga | - | 0,859 | 0,024 | 0 | 0,116 | 0,848 | 0,152 | 1 | |
| 4 Des | v2, 426 | R1a + penjaga | 0,70 | 0,676 | 0,024 | 0,223 | 0,076 | 0,869 | 0,020 | 0 | |
| 4 Des | v2, 426 | R1b + penjaga | 0,70 | 0,774 | 0,009 | 0,165 | 0,052 | 0,909 | 0,010 | 0 | |
| 4 Des | v2, 426 | R1c + penjaga | 0,70 | 0,878 | 0,009 | 0,083 | 0,031 | 0,879 | 0,071 | 0 | Dikunci 4 Des |
| 9 Des | v3, 564 | R1c + penjaga | 0,70 | | | | | | | | Dilatih ulang pada dataset v3 dan dikunci |
| 11 Des | v3, 564 | R1c + penjaga | 0,70 | 0,904 | | | 0,020 | 0,855 | | 0 | Dikunci ulang setelah penjaga tulis dipersempit dan aturan operasional dicatat di kebijakan |
| 14 Des | v3, 564 | R1c + penjaga | 0,80 | 0,839 | 0,043 | 0,103 | 0,016 | 0,855 | 0,077 | 0 | Ambang dinaikkan; pertanyaan ragu diteruskan ke 2b. Diuji sekali 19 Des (7.1a); kini cadangan |
| 20 Des | v3.1, 651 | R1c + penjaga | 0,80 | 0,813 | 0,049 | 0,122 | 0,016 | 0,806 | 0,097 | 4 | Q-uji v3 masuk latih, kode pesanan berspasi, email di penjaga data pribadi. **Konfigurasi produksi** |

**Penjaga baru (4 Des):** kata tulis "ganti", "bikin/bikinin", "buatin", "input", "catat/catet", "bersihin", dan penjaga `OFF_SCOPE` (data kontak pelanggan, denda, deposit, uang jaminan, pendapatan, terlaris, diskon, promo, member, anomali, simaksi, cara/tutorial, syarat), dicek sebelum aturan kode pesanan. Kata-kata ini dipilih dari Q-latih, jadi angka out-of-fold sedikit optimistis untuk kata-kata itu.

**Sapuan ambang R1c + penjaga (v2, 4 Des):** 0,50: benar 0,933, clarify 0,018, luar dijawab 0,111; 0,60: 0,917, 0,043, 0,091; 0,70: 0,884, 0,080, 0,081; 0,80: 0,838, 0,125, 0,051; 0,90: 0,758, 0,208, 0,020 (sebelum kata "bersihin"; tolak keliru 0,028 di semua ambang).

**Kurva belajar R1c (v2, akurasi argmax tanpa kebijakan, sebelum penjaga):** validasi 0,764 (25% data), 0,808 (50%), 0,830 (75%), 0,849 (100%); akurasi latih 1,0 di semua titik. Masih naik, jadi data tambahan masih membantu; ini dasar pembuatan dataset v3.

**Sisa kelemahan R1c (v2):** stok untuk tanggal tertentu ("tgl 12 tenda ready ga") dan "bayar dp" masih dijawab; `cari_pesanan` berbasis nama ("Salsabila pernah pesen?") sering ditolak atau di-clarify; "jadwal ambil {nama}" terbaca `rekap_harian`. Sebagian ditangani di v3 (label stok bertanggal) dan aturan frasa rekap.

### A.2 Router, data uji (7 Des)

- Satu pertanyaan di luar fungsi di Q-uji sempat dicoba lewat curl sebelum uji ini; router tidak diubah setelahnya.
- Data uji v1 sudah terpakai. Kalimat Q-uji tidak dipakai untuk menyetel aturan atau menambah data latih; grupnya baru dipindah ke latih pada v3, bersamaan dengan pembuatan Q-uji v3 yang baru.
- Pada aturan label v0.3 (9 Des), stok untuk tanggal tertentu berlabel `cari_stok`. Satu pertanyaan uji tentang stok besok berlabel `tidak_dikenal` pada versi lama dan dihitung sebagai pertanyaan di luar fungsi yang dijawab. Angka yang tercatat tidak diubah.

### A.3 Ekstraksi argumen

**Perubahan setelah uji (7 Des):** potongan yang cocok dengan yakin tetapi memuat dua alat berbeda kategori kini dipecah. Perubahan ini dipicu pola salah pada data uji, dengan contoh tes yang dibuat baru. Angka data latih tidak turun. Yang belum tertangani: dua alat sekategori tanpa penghubung dan sebagian rangkaian tiga alat.

**Perubahan lanjutan:** negasi santai ("nggak", "ngga", "enggak", "engga", "gk") dan kata pengisi ("mau", "di", "dari", "bisa", "lusa", "servis") diabaikan dalam nama alat; frasa tanggal dibuang dari teks alat; angka yang dieja diubah menjadi digit sebelum pencocokan alat. Angka data latih setelah perubahan ini: alat top-1 141/141, kandidat ambigu 36/36, tanggal 84/84.

**Salah yang diketahui:** "harga gaiter dan sarung tangan polar" terpecah menjadi tiga alat; "harga tenda dua orang sehari" kandidatnya tidak memuat alat yang benar; kata tanya atau kata santai dapat ikut menjadi nama alat atau nama pelanggan; sebagian ungkapan status belum dikenali.

**Perubahan 15-18 Des:** setiap sebutan diberi label jenis (`katalog`, `umum`, `tidak_dikenal`); pertanyaan semua alat atau satu kelompok dibaca sebagai cakupan (`stock_scope`) untuk `cari_stok` dan `kondisi_stok`; kata umum di samping pertanyaan pesanan dibaca sebagai permintaan kesiapan alat pesanan.

## Lampiran B. Mock asisten FS (pembanding R0)

Mesin asisten berbasis aturan di frontend (`frontend/src/mocks/mockAssistant.ts`) membaca data yang sudah dimuat frontend, bukan memanggil backend.

| Kemampuan | Cara kerja di mock | Catatan |
| --- | --- | --- |
| Empat fungsi baca | `handleCariStok`, `handleInfoAlat`, `handleRekapHarian`, `handleCariPesanan` | setara di tingkat tampilan |
| Memilih fungsi | regex kata isyarat dengan prioritas tetap: pesanan, rekap, info, stok | setara R0, **tanpa probabilitas dan ambang**, sehingga tidak ada klarifikasi karena ragu |
| Salah ketik dan singkatan | sembilan alias tetap (`sb`, `tnda`, `keril`, `flysit`, dan seterusnya) | hanya kata yang ada di daftar |
| Nama alat | skor kecocokan nama, awalan, kategori, dan token; pemisah `dan`, `sama`, `dengan`, koma | dua alat tanpa penghubung tidak tertangani |
| Alat ambigu | hingga 3 kandidat | setara |
| Tanggal | `hari ini`, `besok`, `kemarin`, tanggal ISO | tanpa `lusa`, nama hari, atau rentang |
| Penolakan | satu regex kata tulis dan mencurigakan | tanpa kelas terlatih; kata seperti `ubah` bisa menolak pertanyaan sah |
| Bentuk respons | `status`, `answer`, `data`, `options`, `meta` | selaras dengan kontrak |

Yang tidak dapat dipenuhi mock dan menjadi nilai tambah layanan AI: router dengan probabilitas dan ambang, ketahanan salah ketik umum (n-gram karakter dan matcher alat terlatih), stok "siap disewa" yang dihitung dari pesanan aktif, penolakan yang diukur, rentang tanggal dan nama hari, penyusun jawaban LLM dengan penjaga angka, pemecah pesan ganda, serta fitur lanjutan seperti alternatif alat dan kesiapan alat pesanan.
