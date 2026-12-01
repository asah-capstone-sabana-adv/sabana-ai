# Rencana Eksperimen: Ekstraksi Chat dan Pencocokan Nama Alat

Dokumen ini melengkapi "Draf Implementasi AI di MVP". Isinya cara membandingkan pendekatan pencocokan nama alat dan ekstraksi chat pada data Sabana, supaya keputusan model diambil dari hasil uji, bukan dari penilaian teori.

Status: usulan, belum disepakati. Bagian bertanda **(isi tim)** diisi oleh pemiliknya, karena belum ada dasar untuk menebaknya.

## 1. Tujuan

1. Memilih pendekatan pencocokan nama alat yang akurasinya layak untuk MVP.
2. Memastikan ekstraksi chat secara keseluruhan (nama alat, jumlah, tanggal) menghasilkan draf yang cukup benar sehingga pegawai hanya perlu mengoreksi sedikit.
3. Mengisi tabel perbandingan model di README sabana-ai dengan angka yang bisa dipertanggungjawabkan.

"Layak" harus punya angka. Target di bagian 5 disepakati **sebelum** eksperimen dimulai, supaya hasilnya bisa dibaca sebagai lolos atau belum.

## 2. Yang dibandingkan

### 2.1 Pencocokan nama alat

| Kode | Pendekatan | Catatan |
| --- | --- | --- |
| F | Fuzzy matching (rapidfuzz) | Baseline termurah, tanpa training |
| A | Model A: TF-IDF karakter + regresi logistik | Dilatih dari contoh berlabel, himpunan item tertutup |
| B | Model B: pemeringkat berfitur | Kandidat dari fuzzy dan TF-IDF, classifier biner menilai pasangan. Pilihan classifier: regresi logistik, random forest, gradient boosting |
| E | Embedding (side quest) | Dikerjakan hanya jika waktu cukup. Mulai dari fastText (belum diverifikasi: ukuran, paket Python 3.12, lisensi). Model kandidat ada di dokumen utama |

### 2.1a Kamus alias (sinonim dan singkatan)

Pelengkap untuk 2.1, bukan pendekatan terpisah. Dikerjakan oleh Andri (`research/aliases.py`, notebook `03_alias_dictionary.ipynb`).

**Tujuan.** Memetakan **kata yang dipakai pelanggan** ke alat di katalog untuk kasus yang tidak bisa diselesaikan kemiripan huruf, karena nama mentah dan nama katalog tidak berbagi kata sama sekali. Contoh dari analisis kesalahan baseline fuzzy:

| Nama mentah | Alat yang benar | Kenapa fuzzy gagal |
| --- | --- | --- |
| `tongkat hiking` | Trekking Pole Forclaz / Naturehike | sinonim, tidak ada huruf yang cukup sama |
| `steamer` | Alat Kukus Nasi Nesting Outdoor | sinonim bahasa |
| `gaiter` | Gaiter Cover Pelindung Sepatu | nama pendek, kalah oleh nama lain |
| `SB` | Sleeping Bag (`TDR-01` atau `TDR-02`) | singkatan, dan ambigu |

**Bentuk.** Banyak kata pelanggan menuju satu alat (banyak ke satu), bukan banyak kombinasi alias dari satu nama katalog. Satu entri: nama mentah yang sudah dinormalisasi -> daftar `item_id` (satu bila pasti, lebih dari satu bila ambigu, sehingga hasilnya `perlu dicek` dengan kandidat itu).

**Bukan** alias hasil pecahan nama katalog. Alias mekanis dari nama katalog (pecah `/`, isi kurung) sudah diuji pada notebook `01_fuzzy_baseline.ipynb` dan tidak membantu: tingkat 2 membaik 10 dan memburuk 27 baris (alias pendek jadi saingan palsu). Kamus ini ditulis manual dari kata yang benar-benar muncul, sehingga tiap entri bisa diukur.

**Sumber entri.**
- Analisis kesalahan pada data **latih** (dan validasi). **Jangan dari data uji**: kamus yang disusun dari kesalahan di data yang sama dengan yang dievaluasi membuat angka terlalu bagus.
- Daftar singkatan dan sebutan dari pegawai toko. Alias baru yang belum pasti ditandai untuk divalidasi dengan toko (`docs/chat_extraction/labeling_guide.md` 4.5).

**Cara dipakai.** Setelah `normalize`, nama mentah dicari di kamus. Bila ada, item yang terpetakan diberi skor tinggi sebagai kandidat (atau alias itu ditambahkan ke daftar alias item saat mencocokkan). Bila ambigu, kandidatnya lebih dari satu dan statusnya `perlu dicek`.

**Cara menilai.** Hitung berapa baris **membaik** dan **memburuk** dibanding tanpa kamus pada validasi (seperti analisis alias pada notebook 01), plus top-1 dan top-3, dan irisan `ambigu`. Tiap kelompok entri (sinonim, singkatan) boleh dinilai terpisah. Entri yang memburuk dibuang.

**Penyimpanan.** Di sisi AI (repo ini), karena katalog dari FS tidak memuat alias dan alias hampir pasti tidak ada di database FS. Dipetakan ke nama atau pola, bukan hanya `item_id` (3.4 poin 8).

**Risiko.**
- Kata dalam data sintetis ditulis oleh generator DS, belum tentu sama dengan kata pelanggan nyata. Kamus dari kesalahan sintetis bisa tidak berlaku di chat asli. Karena itu entri perlu divalidasi dengan toko, dan hasilnya dilaporkan sebagai batas atas.
- Entri yang terlalu umum (mis. satu kata) bisa menarik kueri lain, seperti masalah alias pendek pada notebook 01.

### 2.2 Ekstraksi chat secara keseluruhan

| Kode | Konfigurasi | Tujuan perbandingan |
| --- | --- | --- |
| P | Parser aturan saja | Seberapa jauh aturan tanpa LLM |
| P+L | Parser aturan, LLM gratis hanya untuk bagian yang tidak terbaca | Seberapa besar LLM menambah akurasi, dan seberapa sering dipanggil |

Pencocokan nama alat pada 2.2 memakai pendekatan terbaik dari 2.1.

Catatan: pencocokan lewat LLM dengan katalog di prompt dan rekomendasi alat sedang ditahan, jadi tidak diuji di sini.

## 3. Data

### 3.1 Aturan data

- Tidak ada data pribadi pelanggan (nama, nomor WhatsApp, alamat) di data uji, repo, notebook, maupun log.
- Chat asli hanya boleh dipakai setelah dianonimkan. Jika izin data belum jelas, gunakan data sintetis dulu.
- Data uji disimpan terpisah dari data latih dan **tidak** dipakai untuk melatih atau menyetel parameter.

### 3.2 Kumpulan data

| Kumpulan | Isi | Dipakai untuk | Jumlah |
| --- | --- | --- | --- |
| Daftar alat | Nama item dari master data admin (tabel `alat` join `kategori`) | Target pencocokan | 48 alat menurut kamus data DS (`scripts/table_db_guide.md`). Snapshot diekspor dengan `scripts/export_catalog.py` |
| Contoh nama berlabel | Nama mentah dan item yang benar, termasuk alias, singkatan, salah ketik | Melatih A dan B, menyetel F | (isi tim) |
| Chat berlabel | Teks chat, lalu nama alat, jumlah, dan tanggal yang benar | Menguji ekstraksi end-to-end | 750 chat sintetis dari DS (`data/synthetic_chat.jsonl`): 500 `format_toko`, 250 `casual`, 2.394 item, 121 nama unik. Label berupa `nama` tanpa `item_id` |
| Chat sulit | Format tidak biasa, beberapa pesanan dalam satu chat, barang di luar daftar | Menguji batas | (isi tim) |

Usulan: mulai dari beberapa puluh chat berlabel dan tambah bertahap. Jumlah akhir ditentukan tim.

### 3.3 Pembagian data

1. **Data latih:** melatih dan menyetel A dan B (boleh pakai validasi silang di dalamnya).
2. **Data uji:** dipisah sejak awal dan dipakai sekali di tahap akhir untuk membandingkan pendekatan.
3. **Uji item baru:** sebagian item sengaja tidak dimasukkan ke data latih, lalu diuji. Ini membedakan A (perlu latih ulang untuk item baru) dari B (bisa menilai item baru).
4. **Uji barang di luar daftar:** nama yang memang tidak ada di daftar alat, untuk mengukur kemampuan menolak (ITEM_NOT_FOUND).

### 3.4 Catatan desain dari temuan katalog (2026-11-23)

Sumber: kamus data DS (`scripts/table_db_guide.md`) dan review kode backend FS. Dampaknya pada rancangan sisi AI:

1. **`catalog_version` bukan penanda perubahan katalog yang dapat dipercaya.** Di FS versi dihitung dari `MAX(updated_at)` tabel `alat`, dan `updated_at` ikut berubah setiap stok berubah (kolom stok ada di tabel yang sama), padahal nama, kategori, dan kapasitas tetap. Sisi AI memperlakukan `catalog_version` hanya sebagai label yang di-echo ke `meta`. Kebenaran ditentukan dari hash isi katalog yang dihitung AI sendiri (`item_id`, `name`, `category`, `capacity`, diurutkan menurut `item_id`).
2. **Cache indeks pencocokan hanya untuk embedding.** Katalog hanya 48 baris, jadi membangun nama ternormalisasi dan matriks TF-IDF per request (F, A, B) diperkirakan hitungan milidetik: tanpa cache, ukur dulu. Meng-encode 48 nama dengan transformer di CPU jauh lebih mahal, jadi jalur embedding menyimpan vektor katalog di memori dengan kunci hash isi dari poin 1, bukan `catalog_version`.
3. **Model A menyimpan hash katalog saat dilatih.** A adalah klasifikasi himpunan tertutup. Jika hash katalog di request berbeda dari hash saat latih, A tidak dipakai dan sistem jatuh ke jalur yang tidak bergantung katalog tetap (F atau B). Ini juga bahan tabel perbandingan: kelemahan A adalah katalog yang berubah.
4. **Katalog evaluasi adalah snapshot ekspor DB, bukan daftar nama dari data sintetis.** Data DS berisi 121 nama unik, sedangkan katalog 48 alat. Sebagian nama berarti barang di luar katalog (tag `item_tidak_ada` muncul 154 kali) atau variasi penulisan. Cocokkan 121 nama ke snapshot lebih dulu, lalu tandai yang tidak cocok. Hasilnya menentukan isi uji barang di luar daftar (bagian 3.3 poin 4).
5. **`attribute` di respons berkaitan dengan `item_pesanan.ukuran`.** Di DB ukuran disimpan per baris pesanan (`varchar(20)`, default `ALL`), bukan di katalog. Keluaran `attribute` (ukuran sepatu, flysheet 3x3, dan sebagainya) harus berupa string pendek, maksimal 20 karakter, supaya bisa masuk ke kolom itu. Aturan ini masuk ke parser aturan sejak awal.
6. **Model B paling cocok dengan katalog per request.** B menilai pasangan (nama mentah, kandidat) dari fitur dan tidak bergantung pada himpunan item tertentu. A terikat pada kelas saat dilatih. Ini alasan tambahan untuk B di samping "item baru tanpa latih ulang".
7. **`meta.model` mencerminkan jalur yang dipakai.** Jika A dilewati karena hash katalog beda dan fuzzy yang menjawab, `meta.model` menyebut jalur yang terpakai, supaya log dan hasil evaluasi tidak menyesatkan. Persentase permintaan yang jatuh ke cadangan dicatat sebagai metrik operasional.
8. **Alias disimpan di sisi AI** (file di repo) karena katalog FS tidak memuat alias, dan dipetakan ke nama atau pola, bukan hanya `item_id`.
9. **Irisan `ambigu` (diputuskan 2026-11-23).** Pada data DS, teks nama yang sama persis dilabeli ke dua alat berbeda (23 dari 610 teks unik, mis. `tenda kap 4` ke `TND-03` atau `TND-04`), karena katalog punya alat berkapasitas sama. Label DS dipakai apa adanya. Baris yang teksnya terpetakan ke lebih dari satu alat di data ditandai irisan `ambigu` (hanya untuk irisan, bukan untuk melatih) dan dinilai dengan **top-3**, karena perilaku yang benar adalah `perlu dicek` dengan kedua alat sebagai kandidat. Top-1 dan top-3 dilaporkan terpisah untuk irisan itu. Asumsinya: pelanggan umumnya menyebut alat seperti pada contoh chat, jadi kasus ini dianggap tepi. Asumsi itu belum diuji pada chat nyata, jadi dicatat sebagai keterbatasan di README.
10. **Katalog evaluasi: semua 48 alat (`active_only=False`, diputuskan 2026-11-23).** Evaluasi memakai seluruh katalog hasil ekspor, termasuk `TND-01` yang nonaktif, sehingga baris berjawaban `TND-01` (75 baris di pasangan) dapat ditemukan. Konsekuensi yang perlu dicatat di README: produksi hanya mengirim alat aktif (47), jadi untuk baris `TND-01` hasil evaluasi adalah batas atas. Langit-langit top-1 menjadi 1,0 (bukan 0,952). Baris "tidak ada" tetap diambil dari `catatan: tidak_ada` milik DS. Semua anggota memakai nilai ini (konstanta `EVAL_ACTIVE_ONLY` di `research/data.py`).

## 4. Metrik

### 4.1 Pencocokan nama alat

| Metrik | Arti |
| --- | --- |
| Akurasi top-1 | Kandidat teratas benar |
| Akurasi top-3 | Jawaban benar ada di 3 kandidat teratas (pegawai melihat 3 kandidat) |
| Presisi "cocok otomatis" | Dari yang diputuskan cocok tanpa dicek, berapa persen benar. Ini yang paling mahal jika salah |
| Persentase "perlu dicek" | Seberapa sering pegawai harus memilih dari kandidat. Terlalu tinggi berarti fitur tidak menghemat kerja |
| Recall dan presisi barang di luar daftar | Apakah nama yang tidak ada di daftar ditolak, dan nama yang ada tidak ikut ditolak |
| Akurasi item baru | Hasil pada item yang tidak ada di data latih |

Ambang skor (batas cocok, perlu dicek, tidak ditemukan) disetel di data latih, lalu dikunci sebelum menyentuh data uji.

### 4.2 Ekstraksi chat end-to-end

| Metrik | Arti |
| --- | --- |
| Akurasi per bidang | Nama alat, jumlah, tanggal mulai, tanggal selesai diukur terpisah |
| Draf tepat | Persentase chat yang seluruh bidangnya benar tanpa koreksi (definisi ketat, dilaporkan sebagai pembanding) |
| Draf tanpa kesalahan diam-diam | Persentase chat yang setiap bidangnya benar, atau salah tetapi ditandai perlu dicek. **Ini yang dipakai sebagai target** (bagian 5): kesalahan yang tidak ditandai tidak akan diperiksa pegawai |
| Jumlah koreksi per chat | Rata-rata bidang yang harus diubah pegawai |
| Persentase fallback LLM | Seberapa sering LLM dipanggil di konfigurasi P+L |
| Persentase gagal | Chat yang menghasilkan kegagalan layanan atau jalur manual |

### 4.3 Operasional (dicatat, bukan penentu utama)

- Waktu respons per permintaan, termasuk saat LLM dipanggil (batas 25 detik dari backend menurut kontrak 0.2.0, jadi timeout internal LLM sekitar 15 sampai 20 detik).
- Waktu membangun indeks pencocokan dari 48 item per request (menentukan perlu tidaknya cache, lihat 3.4 poin 2).
- Ukuran dependensi dan image Docker per pendekatan, terutama jika embedding memakai PyTorch.
- Sisa kuota LLM gratis dan perilaku saat kuota habis.

## 5. Target kelayakan

Ditetapkan Abyan pada 2026-11-23 sebelum model terlatih diukur. **Belum disepakati mentor**, dan akan ditinjau setelah ada hasil pada data validasi. Target diukur pada data sintetis dari DS sehingga merupakan batas atas, dan diuji ulang pada chat anonim yang nyata bila tersedia.

| Metrik | Target | Jenis | Disepakati oleh | Tanggal |
| --- | --- | --- | --- | --- |
| Akurasi top-3 pencocokan nama | **0,90** | minimum | Abyan | 2026-11-23 |
| Presisi "cocok otomatis" | **0,95** | minimum | Abyan | 2026-11-23 |
| Draf tanpa kesalahan diam-diam (end-to-end) | **0,95** | minimum | Abyan | 2026-11-23 |
| Persentase "perlu dicek" | **0,30** | maksimum | Abyan | 2026-11-23 |
| Waktu respons | **2 detik** tanpa LLM, **15 detik** dengan LLM | maksimum | Abyan | 2026-11-23 |

Catatan:
- "Minimum" berarti hasil harus sama atau lebih besar. "Maksimum" berarti hasil harus sama atau lebih kecil.
- **Draf tanpa kesalahan diam-diam** adalah persentase chat yang setiap bidangnya benar, atau salah tetapi ditandai perlu dicek (lihat 4.2). Definisi ketat "semua bidang benar tanpa koreksi" tidak dipakai sebagai target: parser aturan saja sudah hanya 0,936 untuk nama, tanggal, dan jumlah, dan dengan rata-rata 3,87 item per chat, 0,95 membutuhkan sekitar 98,7% benar per item.
- Presisi "cocok otomatis" dan persentase "perlu dicek" ditinjau bersamaan: presisi tinggi mudah dicapai bila hampir semua item diserahkan ke pegawai.
- Batas waktu backend 25 detik. Waktu dengan LLM dihitung termasuk panggilan LLM (timeout internal sekitar 15 sampai 20 detik).

## 6. Urutan pengerjaan

1. Buat data uji dan data latih, lalu kunci data uji.
2. Jalankan F lalu A sebagai baseline. Catat hasil di tabel bagian 7.
3. Jalankan B dengan regresi logistik, lalu gradient boosting atau random forest bila hasilnya kurang.
4. Pilih pendekatan pencocokan nama terbaik, lalu uji ekstraksi end-to-end konfigurasi P dan P+L.
5. Jika waktu cukup, uji E (embedding) sebagai side quest dan bandingkan dengan pilihan terbaik.
6. Isi tabel perbandingan di README dan perbarui bagian keputusan di dokumen utama.

Setiap pendekatan dijalankan pada data uji yang sama, dengan fitur dan data pasangan latih dibuat sekali untuk semua pilihan B.

## 7. Tabel hasil (diisi saat eksperimen)

### 7.1 Pencocokan nama alat

*Angka sementara dari data **validasi** (bukan data uji), diperbarui seiring eksperimen. Data uji baru disentuh setelah ambang dikunci.*

| Pendekatan | Top-1 | Top-3 | Presisi cocok otomatis | % perlu dicek | Item baru | Barang di luar daftar | Waktu per nama | Catatan |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| F: fuzzy (nama penuh dinormalisasi, `ratio`) | 0,720 | 0,844 | - | - | - | - | 0,09 ms (p50) | validasi, 48 alat, n=289. Ambang belum disetel, jadi presisi cocok otomatis, % perlu dicek, dan barang di luar daftar belum diisi. Irisan ambigu: top-3 0,630 (n=27). Ablasi alias pecahan `/` tidak membantu (lihat notebook 01) |
| A: TF-IDF + regresi logistik (validasi silang 5 lipatan di train+val, ambang terkunci) | 0,937 | 0,997 | 0,989 (n=1065) | 0,248 | tidak berlaku (himpunan tertutup) | 0,573 (n=103) | 1,8 ms (p50) | prediksi out-of-fold atas 1.644 baris (1.541 punya jawaban, 103 `tidak_ada`), pembagi sama dengan Model B (`StratifiedGroupKFold` per `chat_id`, seed 42). Ambang 0,85 / 0,55 dipilih dari out-of-fold: wrong-auto terkecil di antara pasangan dengan perlu dicek ≤ 0,30 dan penolakan keliru ≤ 0,10 (aturan berbeda dari Model B). Wrong-auto 0,007, penolakan keliru 0,073 (n=1541), perlu dicek per lipatan 0,210 sampai 0,268. **Hanya teks yang belum ada di lipatan latih (n=397):** top-1 0,897, top-3 0,987, presisi otomatis 0,986 (n=145), perlu dicek **0,398**, penolakan keliru **0,203**, recall `tidak_ada` 0,944 (n=18), jadi melewati batas 0,30 dan 0,10. A menghafal teks latih, sehingga angka semua baris lebih bagus dari kemampuan pada kata baru |
| A: TF-IDF + regresi logistik (**data uji**, ambang terkunci) | 0,927 | 0,996 | 0,973 (n=182) | 0,288 | tidak berlaku | 0,579 (n=19) | 0,6 ms (p50), 1,4 ms (p95) | **data uji, dilihat satu kali**, n=292 (273 punya jawaban, 19 `tidak_ada`). Dilatih di `train` saja (1.335 baris), n-gram karakter 2 sampai 4, C=10. Otomatis 182 (62%), perlu dicek 84 (29%), ditolak 26 (9%). Wrong-auto 0,017 (5 baris), penolakan keliru 0,055 (15/273), `review_hit3` 1,000 (n=78). Dari 19 `tidak_ada`: 11 ditolak. Satu baris `tidak_ada` bernilai 0,053 di n=19, jadi recall kasar |
| B: regresi logistik | | | | | | | | |
| B: random forest | | | | | | | | |
| B: gradient boosting | | | | | | | | |
| E: embedding (side quest) | | | | | | | | |
| F + kamus alias (Andri) | 0,761 | 0,875 | - | - | - | - | - | validasi, n=309. Dibanding F: membaik 12 / memburuk 0; pada teks baru (n=70) 0 / 0. Kamus = tabel ambigu dari data latih + entri manual di `research/aliases.py`, jadi batas atas. Ambang F belum disetel (0,85 dan 0,5). Pada Model A kamus membaik 10 / memburuk 0 (top-1 0,945 jadi 0,948, ambang sementara 0,8 / 0,6 sebelum ambang out-of-fold). Kamus tidak dinilai di data uji |

### 7.2 Ekstraksi end-to-end

| Konfigurasi | Draf tepat | Nama alat | Jumlah | Tanggal | Koreksi per chat | % fallback LLM | % gagal | Waktu | Catatan |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| P: parser aturan (hanya chat format_toko, 500 chat) | 0,936 (468/500) | - | 0,979 | 0,998 | 0,08 | - | 0 | 0,02 ms (p50) | nama pelanggan 100%, baris barang sejajar 100%. "Draf tepat" di sini hanya mencakup nama, tanggal, dan jumlah (nama alat belum ada karena matcher belum tersambung). Chat casual (250) belum dicakup. Tanpa LLM |
| P+L: parser dan LLM | | | | | | | | | |

## 8. Risiko dan hal yang perlu dijaga

- **Data berlabel sedikit.** Hasil bisa naik turun besar. Laporkan jumlah data uji di samping tiap angka dan hindari menarik kesimpulan dari selisih kecil.
- **Kebocoran data.** Contoh yang sama atau hampir sama di data latih dan uji membuat hasil terlalu bagus. Pisahkan sebelum menyetel apa pun.
- **Data sintetis tidak sama dengan chat asli.** Hasil pada data sintetis perlu diuji ulang pada chat anonim yang nyata bila memungkinkan.
- **Daftar alat belum final.** Jika daftar berubah, A perlu dilatih ulang dan semua angka diukur ulang. Perubahan dideteksi lewat hash isi katalog (3.4 poin 1 dan 3), bukan `catalog_version` dari FS.
- **Kuota LLM gratis.** Konfigurasi P+L bisa terhenti saat kuota habis. Catat perilaku jalur manualnya.
- **Angka kapasitas dan jumlah.** "Kap 4" bisa tertukar dengan jumlah 4. Sediakan contoh khusus untuk kasus ini.

## 9. Pemilik

| Pekerjaan | Pemilik |
| --- | --- |
| Daftar alat dan master data | Full Stack |
| Data berlabel dan set uji | AI Engineering, bantuan DS |
| Eksperimen F (fuzzy, selesai) dan **B utuh** (fitur, pasangan, classifier, ablasi) | Abyan |
| Eksperimen **A** (TF-IDF + regresi logistik) | Andri |
| **Kamus alias** untuk sinonim | Andri |
| Eksperimen embedding (side quest, mulai dari fastText) | Andri |
| Ekstraksi end-to-end | AI Engineering |
| Kesepakatan target di bagian 5 | Tim dan mentor |

## 10. Keputusan yang masih perlu diambil

- [x] Target angka kelayakan (bagian 5). **Ditetapkan Abyan 2026-11-23**, menunggu tinjauan mentor.
- [ ] Sumber dan izin data chat untuk set uji.
- [ ] Jumlah data berlabel yang cukup untuk set uji.
- [ ] Apakah embedding tetap side quest atau naik prioritas setelah hasil baseline.
- [ ] Perlu tidaknya cache indeks pencocokan (putuskan setelah mengukur waktu bangun indeks, 3.4 poin 2).
- [ ] Cara Model A menangani katalog yang berubah: tolak lalu jatuh ke F atau B (3.4 poin 3), atau latih ulang otomatis.
- [ ] Hasil pencocokan 121 nama unik data DS ke snapshot katalog (3.4 poin 4).
- [x] Katalog evaluasi: semua 48 alat (`active_only=False`). **Diputuskan 2026-11-23** (3.4 poin 10).
- [ ] fastText untuk embedding: ukuran vektor pra-latih bahasa Indonesia, paket untuk Python 3.12, lisensi. Belum diverifikasi.
