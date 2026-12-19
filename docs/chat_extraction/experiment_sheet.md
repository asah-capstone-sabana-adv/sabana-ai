# Experiment Sheet: Ekstraksi Chat WhatsApp menjadi Draf Booking

Dokumen ini mencatat cara dan hasil membandingkan pendekatan untuk fitur ekstraksi chat: pegawai menempel chat WhatsApp pelanggan, layanan AI mengembalikan draf booking (nama pelanggan, tanggal, daftar alat beserta jumlah). Isinya adalah keadaan **percobaan terakhir per 19 Des 2026**: matcher yang dipakai di produksi, angka hasil, dan keterbatasan yang belum teratasi. Riwayat varian per percobaan ada di Lampiran A.

Dokumen terkait: aturan pelabelan `docs/chat_extraction/labeling_guide.md`, langkah prapemrosesan `docs/preprocessing.md`, konfigurasi ranker `app/model/ranker_config.json`.

## 1. Tujuan

1. Memilih pendekatan pencocokan nama alat yang akurasinya layak untuk dipakai pegawai.
2. Memastikan draf booking cukup benar sehingga pegawai hanya perlu mengoreksi sedikit, dan kesalahan yang tersisa ditandai untuk dicek, bukan lolos diam-diam.
3. Menyediakan angka yang bisa dipertanggungjawabkan untuk tabel perbandingan di README.

## 2. Alur fitur dan kegunaan ranker

```text
chat ──► parser aturan (chat berformat formulir toko)
           │  tidak berformat toko, atau barang kosong
           └──► LLM (chat bebas; nomor telepon disamarkan dulu) ──► validasi skema JSON
                                    │
   nama barang mentah ──► RANKER ──► draf booking (+ peringatan)
```

**Ranker** adalah model yang memetakan nama barang seperti yang ditulis pelanggan ("tnda kap 4", "sb polar", "tongkat gunung") ke `item_id` di katalog toko. Untuk setiap nama, ranker mengambil sampai 10 kandidat dari katalog, menilai tiap pasangan (nama, kandidat) dengan classifier, lalu memutuskan satu dari tiga keadaan:

| Keputusan | Syarat | Yang dilihat pegawai |
| --- | --- | --- |
| cocok otomatis | skor kandidat teratas ≥ `t_auto` (0,90) dan tidak ada kembaran yang sama baiknya | alat langsung terisi |
| perlu dicek | skor di antara `t_review` (0,30) dan `t_auto`, atau ada kembaran | 2-3 kandidat untuk dipilih |
| tidak ditemukan | skor < `t_review` | barang ditandai tidak ada di katalog |

Ranker yang sama dipakai asisten pegawai untuk membaca nama alat di pertanyaan ("stok sb polar berapa"). Katalog dikirim backend di setiap request, sehingga ranker bisa menilai alat baru tanpa dilatih ulang.

## 3. Yang dibandingkan

### 3.1 Pencocokan nama alat

| Kode | Pendekatan | Status |
| --- | --- | --- |
| F | Fuzzy matching (rapidfuzz), tanpa latih | baseline |
| A | TF-IDF n-gram karakter + regresi logistik, satu kelas per alat (himpunan tertutup) | dibandingkan sampai data uji |
| B | Pemeringkat berfitur: kandidat dari beberapa skor fuzzy, classifier biner menilai pasangan (regresi logistik, random forest, gradient boosting) | dibandingkan sampai data uji; **gradient boosting dipakai** |
| E | Embedding | ditutup untuk capstone (ukuran dependensi dan hosting) |
| + alias | Kamus alias pelengkap (sinonim, singkatan, salah ketik), ditulis dari kata yang benar-benar muncul di data latih | dipakai di atas B sejak 16 Des |

### 3.2 Ekstraksi chat secara keseluruhan

| Kode | Konfigurasi | Status |
| --- | --- | --- |
| P | Parser aturan saja | diukur pada chat format toko |
| P+L | Parser aturan; LLM hanya untuk chat yang tidak berformat toko atau barangnya kosong | **dipakai**; diukur pada chat bebas |

Pencocokan nama alat di kedua konfigurasi memakai ranker B. LLM hanya membaca struktur chat (nama, tanggal, barang mentah, jumlah); pencocokan ke katalog tetap dikerjakan ranker lokal.

## 4. Data

### 4.1 Sumber

Data dibuat oleh tim Data Science: **750 chat WhatsApp sintetis** (`data/synthetic_chat.jsonl`) dengan pola yang disepakati bersama tim AI:

- `kind`: 500 `format_toko` (mengikuti formulir booking toko) dan 250 `casual` (kalimat bebas), sekitar sepertiga casual;
- `tags` per chat untuk kasus tepi yang sengaja dimasukkan: `qty_format` (jumlah ditulis beragam), `qty_vs_size` (ukuran atau kapasitas bisa tertukar dengan jumlah), `singkatan`, `typo`, `atribut_kosong`, `tanggal_variasi`, `tanggal_hilang`, `judul_diubah` (judul isian formulir diubah), `item_tidak_ada` (barang tidak ada di katalog), `casual`;
- `order` per chat: pesanan di balik chat sebagai titik awal label;
- semua data fiktif, tanpa data pribadi pelanggan.

Label akhir (kunci jawaban) disusun tim AI mengikuti `labeling_guide.md`. Katalog evaluasi adalah snapshot ekspor database toko (`data/catalog/catalog_snapshot.json`, 48 alat).

### 4.2 Kumpulan data

| Kumpulan | Isi | Dipakai untuk | Jumlah |
| --- | --- | --- | --- |
| Chat berlabel | 750 chat, 2.394 barang, 121 nama unik | seluruh evaluasi | 750 |
| Pasangan ranker (latih) | baris nama barang dari chat latih | melatih model akhir | 1.335 baris |
| Pasangan ranker (latih + validasi) | dasar validasi silang | menyetel ambang (out-of-fold) | 1.644 baris (1.541 punya jawaban, 103 `tidak_ada`) |
| Pasangan ranker (uji) | dikunci sejak awal | angka akhir, dilihat sekali | 292 baris (273 punya jawaban, 19 `tidak_ada`) |
| Chat casual (P+L) | 212 latih + validasi, 38 uji | mengembangkan prompt dan mengukur jalur LLM | 250 |

### 4.3 Pembagian

1. Dibagi per `id` chat, sehingga baris dari chat yang sama tidak bocor antara latih dan uji; stratifikasi menurut `kind` dan ada tidaknya barang `tidak_ada`; seed 42 (`scripts/make_split.py`).
2. Ambang ranker disetel pada prediksi **out-of-fold** (`StratifiedGroupKFold` 5 lipatan per `chat_id`, di latih + validasi), lalu dikunci sebelum data uji disentuh. Skor pada data latih sendiri terlalu optimistis (wrong-auto sekitar 8 kali lebih rendah daripada out-of-fold).
3. Data uji pasangan dilihat sekali (25 Nov) dan tidak dipakai menyetel apa pun.
4. Ranker dan uji ekstraksi awal hanya memakai chat format toko, sehingga 38 chat casual uji belum pernah disentuh saat jalur LLM dikembangkan.

### 4.4 Keputusan desain dari temuan data

1. **Katalog evaluasi: semua 48 alat**, termasuk satu alat nonaktif, supaya baris berjawaban alat itu bisa ditemukan. Produksi hanya mengirim alat aktif (47), jadi untuk baris alat nonaktif hasil evaluasi adalah batas atas.
2. **Irisan `ambigu`.** Teks nama yang sama persis dilabeli DS ke dua alat berbeda (23 dari 610 teks unik, misalnya `tenda kap 4` ke TND-03 atau TND-04) karena katalog punya alat berkapasitas sama. Label dipakai apa adanya; baris seperti ini dinilai dengan top-3, karena perilaku yang benar adalah "perlu dicek" dengan kedua alat sebagai kandidat.
3. **121 nama unik vs 48 alat.** Sebagian nama berarti barang di luar katalog (tag `item_tidak_ada` muncul 154 kali) atau variasi penulisan. Barang di luar katalog diukur sebagai kemampuan menolak.
4. **`catalog_version` dari backend bukan penanda perubahan katalog yang dapat dipercaya** (ikut berubah setiap stok berubah). Layanan AI menghitung hash isi katalog sendiri; `catalog_version` hanya di-echo ke `meta`.
5. **Model A terikat pada himpunan alat saat dilatih.** Bila katalog berubah, A harus dilatih ulang. B menilai pasangan dari fitur, jadi cocok dengan katalog yang dikirim per request.
6. **`attribute` (ukuran) maksimal 20 karakter**, mengikuti kolom ukuran per baris pesanan di database.
7. **Alias disimpan di sisi AI** (`app/matching/aliases.py`), karena katalog toko tidak memuat alias.

## 5. Metrik

### 5.1 Pencocokan nama alat

| Metrik | Arti |
| --- | --- |
| Top-1 | kandidat teratas benar |
| Top-3 | jawaban benar ada di 3 kandidat teratas (yang dilihat pegawai saat perlu dicek) |
| Presisi cocok otomatis | dari yang diputuskan cocok tanpa dicek, berapa yang benar; kesalahan termahal |
| Wrong-auto | proporsi baris yang cocok otomatis tetapi salah |
| % perlu dicek | seberapa sering pegawai harus memilih; terlalu tinggi berarti fitur tidak menghemat kerja |
| Recall `tidak_ada` | barang di luar katalog yang ditolak |
| Penolakan keliru | barang yang ada di katalog tetapi ikut ditolak |

### 5.2 Ekstraksi chat

Akurasi per bidang (nama pelanggan, tanggal, jumlah, barang), draf tepat (semua bidang benar), barang top-1 pada chat bebas, draf tanpa barang, persentase jatuh ke cadangan, dan waktu respons.

## 6. Target kelayakan

Ditetapkan 23 Nov 2026 sebelum model terlatih diukur. Diukur pada data sintetis, jadi dibaca sebagai batas atas.

| Metrik | Target | Jenis |
| --- | --- | --- |
| Top-3 pencocokan nama | 0,90 | minimum |
| Presisi cocok otomatis | 0,95 | minimum |
| % perlu dicek | 0,30 | maksimum |
| Draf tanpa kesalahan diam-diam (setiap bidang benar, atau salah tetapi ditandai perlu dicek) | 0,95 | minimum |
| Waktu respons | 2 detik tanpa LLM, 15 detik dengan LLM | maksimum |

Untuk jalur LLM (chat bebas) ditambah kriteria lolos: barang top-1 ≥ 0,70, draf tanpa barang ≤ 0,15, jatuh ke cadangan ≤ 0,10, waktu p95 ≤ 15 detik.

## 7. Hasil

### 7.1 Pencocokan nama alat: perbandingan utama

**Konfigurasi terkunci (produksi):** B gradient boosting (`HistGradientBoostingClassifier`, `max_iter=100`, `random_state=42`), fitur v2 (10 fitur: skor fuzzy, peringkat, selisih ke teratas, `token_set`, `partial`, tumpang tindih kata, rasio panjang, ada angka di nama, kandidat punya kapasitas, kecocokan angka), kandidat gabungan top-10 dari tiga skor fuzzy, ambang `t_auto` **0,90** dan `t_review` **0,30**, dikunci 25 Nov (`app/model/ranker_config.json`).

| Pendekatan | Evaluasi | Top-1 | Top-3 | Presisi otomatis | Wrong-auto | % perlu dicek | Recall `tidak_ada` | Penolakan keliru | Waktu p50 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| F fuzzy (`ratio`) | validasi, n=289 | 0,720 | 0,844 | – | – | – | – | – | 0,09 ms |
| A TF-IDF + LR | out-of-fold, n=1.644 | 0,937 | 0,997 | 0,989 | 0,007 | 0,248 | 0,573 | 0,073 | 1,8 ms |
| A TF-IDF + LR, hanya teks yang belum ada di lipatan latih | out-of-fold, n=397 | 0,897 | 0,987 | 0,986 | – | **0,398** | 0,944 | **0,203** | – |
| B gradient boosting (terkunci) | out-of-fold, n=1.644 | 0,905 | 0,978 | 0,976 | 0,012 | 0,285 | 0,883 | 0,051 | 1,5 ms |
| A TF-IDF + LR | **data uji, sekali**, n=292 | 0,927 | 0,996 | 0,973 | 0,017 | 0,288 | 0,579 (11/19) | 0,055 | 0,6 ms |
| **B gradient boosting (terkunci)** | **data uji, sekali**, n=292 | 0,894 | 0,963 | **0,989** | **0,007** | 0,308 | **0,842 (16/19)** | **0,040** | 2,1 ms |

Angka out-of-fold B pada baris di atas: top-1 dan top-3 dari ambang lama (0,85 / 0,5), sedangkan wrong-auto, % perlu dicek, recall `tidak_ada`, dan penolakan keliru dari ambang terkunci (0,90 / 0,30).

**Dibanding target (B, data uji):**

| Metrik | Target | Hasil | Status |
| --- | --- | --- | --- |
| Top-3 | min 0,90 | 0,963 | tercapai |
| Presisi cocok otomatis | min 0,95 | 0,989 | tercapai |
| % perlu dicek | maks 0,30 | 0,308 | **belum tercapai** (lebih 2-3 baris dari batas 87/292; selisih dengan out-of-fold 0,285 kurang dari satu galat baku, dibaca sebagai derau sampling; ambang tidak diganti) |
| Waktu tanpa LLM | maks 2 s | 2,1 ms (p50), 3,1 ms (p95) per nama | tercapai |

**Alasan memilih B, bukan A, walaupun top-1 A lebih tinggi:**
1. **A menghafal teks latih.** Pada teks yang belum pernah dilihat, % perlu dicek A naik ke 0,398 dan penolakan keliru ke 0,203, melewati batas kerja 0,30 dan 0,10. Chat pelanggan nyata akan penuh kata baru.
2. **A lemah menolak barang di luar katalog.** Recall `tidak_ada` A 0,579 dibanding B 0,842 di data uji. Barang yang tidak disewakan toko lebih sering lolos sebagai alat lain.
3. **A himpunan tertutup.** Setiap alat baru di katalog mengharuskan A dilatih ulang; B menilai pasangan sehingga katalog per request langsung terpakai.
4. **Kesalahan termahal adalah cocok otomatis yang salah.** B paling rendah di data uji (wrong-auto 0,007, 2 baris).

### 7.2 Pembaruan ranker 16 Des (alias, angka dieja, batas kembaran)

Tiga langkah ditambahkan di atas B tanpa mengubah model dan ambang: angka dieja diubah menjadi digit ("tenda empat orang"), kamus alias (satu alat = otomatis, beberapa alat = perlu dicek), dan aturan kembaran (nama yang cocok ke dua alat berkapasitas sama tidak boleh otomatis). Diukur pada 212 chat casual latih + validasi yang dibaca LLM (380 barang berlabel), **tanpa data uji**, dengan `uv run python -m research.eval_p09_offline`.

| Metrik | B saja | B + pembaruan (sekarang) |
| --- | --- | --- |
| Top-1 di katalog | 305/337 = 0,905 | 318/337 = 0,944 |
| Jawaban benar di peringkat 1-3 | 328/337 | 336/337 |
| Cocok otomatis tetapi salah | 5 | 2 |
| Otomatis / perlu dicek / tidak ditemukan | 218 / 113 / 49 | 227 / 115 / 38 |
| % perlu dicek | 0,297 | 0,303 |
| Barang di luar katalog ditolak | 35/43 | 35/43 |

Karena alias dan aturannya disusun dari kesalahan di data pengembangan yang sama, angka kolom kanan adalah batas atas; kamus alias tidak dinilai di data uji.

### 7.3 Ekstraksi chat

| Konfigurasi | Data | Hasil utama | Waktu |
| --- | --- | --- | --- |
| P parser aturan | 500 chat format toko | draf tepat 0,936 (468/500) untuk nama pelanggan, tanggal, dan jumlah; jumlah 0,979; tanggal 0,998; nama pelanggan 1,00; baris barang sejajar 1,00 | 0,02 ms (p50) |
| P parser aturan | 212 chat casual | barang top-1 0,027; draf tanpa barang 0,929 | – |
| **P+L parser + LLM (dipakai)** | 250 chat casual (212 pengembangan + 38 uji sekali), Gemma di Cloudflare | barang top-1 **0,872** (354/406); draf tanpa barang 0,004; jatuh ke cadangan 0,004 | 1,90 s (p50), 3,42 s (p95) |

Semua kriteria lolos jalur LLM tercapai (barang ≥ 0,70, tanpa barang ≤ 0,15, cadangan ≤ 0,10, p95 ≤ 15 s). Angka P+L adalah gabungan 250 chat, termasuk 212 chat yang dipakai mengembangkan prompt, jadi dibaca optimistis.

Target "draf tanpa kesalahan diam-diam" belum diukur sebagai satu angka gabungan ujung ke ujung; yang ada adalah akurasi per bidang di atas dan wrong-auto ranker.

## 8. Temuan dan keterbatasan

- **% perlu dicek di batas.** Data uji 0,308 (batas 0,30), pengembangan setelah pembaruan 0,303. Pegawai masih memilih dari kandidat pada sekitar sepertiga barang; ini harga dari menahan cocok otomatis yang salah.
- **Alat kembar.** Katalog punya alat berkapasitas sama (misalnya dua tenda "4-5 Orang"); nama "tenda 4 orang" tidak bisa diputuskan dari teks, dan hasil terbaiknya perlu dicek dengan dua kandidat.
- **Barang di luar katalog yang mirip alat nyata** (sleeping bag bayi, sandal outdoor, speaker portable) masuk perlu dicek, tidak pernah otomatis.
- **Data sintetis.** Kata dalam chat ditulis generator DS; kamus alias dan angka perlu divalidasi dengan chat pelanggan nyata.
- **Kamus alias belum dinilai di data uji**, dan beberapa entri (carrier besar, lampu kepala, ayunan, tongkat trekking, sb polar) masih perlu dikonfirmasi toko.

## 9. Risiko

- **Data berlabel sedikit.** Hasil bisa naik turun; jumlah data dilaporkan di samping tiap angka.
- **Kebocoran data.** Dicegah dengan pembagian per chat dan penguncian data uji sebelum menyetel.
- **Daftar alat berubah.** Ranker B tidak perlu dilatih ulang, tetapi kamus alias dan angka evaluasi perlu ditinjau.
- **Kuota LLM gratis.** Saat kuota habis atau LLM lambat, hasil parser dikembalikan dengan peringatan, sehingga pegawai tetap bisa mengisi manual.
- **Angka kapasitas dan jumlah.** "Kap 4" bisa tertukar dengan jumlah 4; ditangani lewat fitur kecocokan angka dan aturan di prompt LLM, dengan validasi skema di kode.

---

## Lampiran A. Log eksplorasi pencocokan nama alat

Angka dari data validasi atau validasi silang, diperbarui seiring eksperimen; data uji disentuh sekali sesudah ambang dikunci (25 Nov). Kecuali disebut lain, ambang yang dipakai adalah 0,85 / 0,5 dan belum disetel.

| Pendekatan | Top-1 | Top-3 | Presisi otomatis | % perlu dicek | Barang di luar daftar | Waktu per nama | Catatan |
| --- | --- | --- | --- | --- | --- | --- | --- |
| F: fuzzy (nama penuh dinormalisasi, `ratio`) | 0,720 | 0,844 | - | - | - | 0,09 ms (p50) | validasi, 48 alat, n=289. Irisan ambigu: top-3 0,630 (n=27). Alias hasil pecahan nama katalog (`/`, isi kurung) tidak membantu: membaik 10, memburuk 27 baris (notebook 01) |
| A: TF-IDF + LR (out-of-fold, ambang terkunci) | 0,937 | 0,997 | 0,989 (n=1065) | 0,248 | 0,573 (n=103) | 1,8 ms (p50) | 1.644 baris, `StratifiedGroupKFold` per `chat_id`, seed 42. Ambang 0,85 / 0,55 dipilih dari out-of-fold. Wrong-auto 0,007, penolakan keliru 0,073, perlu dicek per lipatan 0,210-0,268. Pada teks yang belum ada di lipatan latih (n=397): top-1 0,897, top-3 0,987, perlu dicek 0,398, penolakan keliru 0,203, recall `tidak_ada` 0,944 (n=18) |
| A: TF-IDF + LR (data uji, ambang terkunci) | 0,927 | 0,996 | 0,973 (n=182) | 0,288 | 0,579 (n=19) | 0,6 ms (p50), 1,4 ms (p95) | n=292. Dilatih di `train` saja (1.335 baris), n-gram karakter 2-4, C=10. Otomatis 62%, perlu dicek 29%, ditolak 9%. Wrong-auto 0,017 (5 baris), penolakan keliru 0,055 |
| B: LR (fitur v1, kandidat top-10 `ratio`) | 0,779 | 0,910 | 0,922 (n=129) | 0,239 | 0,800 (n=20) | 0,44 ms (p50) | 7 fitur, `StandardScaler` + `LogisticRegression`. Batas atas recall@10 0,955. Wrong-auto 0,032 |
| B: random forest (fitur v1, top-10 `ratio`) | 0,882 | 0,945 | 0,959 (n=219) | 0,120 | 1,000 (n=20) | 35,3 ms (p50) | 300 pohon, `n_jobs=-1` (waktu tinggi dari overhead paralel saat inferensi). Selisih 100 vs 300 pohon sekitar 1 poin (derau) |
| B: gradient boosting (fitur v1, top-10 `ratio`) | 0,886 | 0,941 | 0,986 (n=218) | 0,123 | 1,000 (n=20) | 1,0-1,6 ms (p50) | `max_iter=100`. Wrong-auto 0,010. Top-3 hampir menyentuh batas recall@10 |
| B: LR (fitur v1, kandidat gabungan 3 skor) | 0,772 | 0,938 | 0,899 (n=129) | 0,236 | 0,800 (n=20) | 0,87 ms (p50) | kandidat gabungan `ratio`, `token_set_ratio`, `partial_ratio`: recall kandidat 0,955 → 0,993 |
| B: random forest (fitur v1, gabungan) | 0,907 | 0,972 | 0,969 (n=224) | 0,129 | 1,000 (n=20) | 35,2 ms (p50) | wrong-auto 0,023 |
| B: gradient boosting (fitur v1, gabungan) | 0,924 | 0,976 | 0,982 (n=226) | 0,123 | 1,000 (n=20) | 1,4 ms (p50) | kesalahan top-1 33 → 22 (8 irisan ambigu, 6 sinonim atau typo, 5 kapasitas, 3 lain) |
| B: LR (fitur v2 kapasitas, gabungan) | 0,803 | 0,976 | 0,861 (n=122) | 0,317 | 0,900 (n=20) | 0,89 ms (p50) | % perlu dicek melewati batas 0,30; dipertahankan sebagai pembanding |
| B: random forest (fitur v2, gabungan) | 0,917 | 0,983 | 0,966 (n=233) | 0,123 | 1,000 (n=20) | 35,6 ms (p50) | fitur v2 = v1 + `q_has_num`, `c_has_cap`, `num_match` |
| B: gradient boosting (fitur v2, gabungan) | 0,927 | 0,986 | 0,987 (n=234) | 0,120 | 1,000 (n=20) | 1,5 ms (p50) | 3 dari 5 kasus kapasitas sasaran membaik; selisih bersih masih dalam derau pada n=289 |
| B: gradient boosting (fitur v2, out-of-fold 5 lipatan) | 0,905 | 0,978 | 0,976 (n=1142) | 0,172 | 0,922 (n=103) | 1,5 ms (p50) | top-1 per lipatan 0,896-0,922. Pada ambang terkunci (0,90 / 0,30): wrong-auto 0,012, perlu dicek 0,285, recall `tidak_ada` 0,883, penolakan keliru 0,051 |
| **B: gradient boosting (fitur v2, model akhir, data uji, ambang terkunci)** | 0,894 | 0,963 | 0,989 (n=175) | 0,308 | 0,842 (n=19) | 2,1 ms (p50), 3,1 ms (p95) | dilihat sekali (25 Nov). Otomatis 60%, perlu dicek 31%, ditolak 9%. Wrong-auto 0,007 (2 baris), penolakan keliru 0,040, `review_hit3` 0,977. Sensitivitas `t_review` 0,35: perlu dicek 0,305, tidak menolong |
| F + kamus alias | 0,761 | 0,875 | - | - | - | - | validasi, n=309. Dibanding F: membaik 12, memburuk 0; pada teks baru (n=70) 0 / 0. Pada A: top-1 0,945 → 0,948. Kamus disusun dari data latih, jadi batas atas |

Aturan pemilihan ambang terkunci: `t_auto` di tengah dataran wrong-auto terendah (≤ minimum + 0,005) di bawah batas perlu dicek 0,30; `t_review` terkecil yang membuat perlu dicek ≤ 0,30 di setiap lipatan, dengan toleransi satu baris (`notebooks/05_model_b_ranker.ipynb`).
