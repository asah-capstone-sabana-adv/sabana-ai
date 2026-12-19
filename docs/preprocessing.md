# Prapemrosesan Data

Dokumen ini menjelaskan langkah prapemrosesan sebelum data dipakai model AI di layanan sabana-ai, untuk dua fitur: ekstraksi chat WhatsApp menjadi draf booking, dan asisten pegawai. Tiap fitur punya dua tahap: prapemrosesan **data latih** (sekali, sebelum melatih dan mengevaluasi) dan prapemrosesan **saat inferensi** (setiap request).

Prinsip yang dipakai di kedua fitur: fungsi prapemrosesan yang sama dipakai saat melatih (`research/`, `scripts/`) dan saat melayani (`app/`), sehingga model tidak melihat teks dengan bentuk yang berbeda di produksi.

Hasil eksperimen ada di `docs/chat_extraction/experiment_sheet.md` dan `docs/assistant/experiment_sheet.md`.

## 1. Ekstraksi chat menjadi draf booking

### 1.1 Data latih

| Langkah | Isi | Kode |
| --- | --- | --- |
| Data mentah | 750 chat sintetis dari tim Data Science (`data/synthetic_chat.jsonl`), dengan `kind` (`format_toko` atau `casual`), `tags` kasus tepi, dan `order` sebagai titik awal label | – |
| Snapshot katalog | daftar alat diekspor dari database toko (tabel alat dan kategori) menjadi `data/catalog/catalog_snapshot.json`, 48 alat | `scripts/export_catalog.py` |
| Pembagian data | per `id` chat, stratifikasi menurut `kind` dan ada tidaknya barang di luar katalog, seed 42; data uji dikunci sebelum menyetel apa pun | `scripts/make_split.py` |
| Pasangan berlabel | parser aturan membaca baris barang chat format toko; baris ke-i dipasangkan dengan barang ke-i di `order`; nama resmi diturunkan menjadi `item_id` lewat snapshot; barang di luar katalog diberi `item_id` kosong dan catatan `tidak_ada` | `scripts/make_pairs.py` |
| Pasangan untuk ranker | setiap nama mentah dipasangkan dengan sampai 10 kandidat katalog; label 1 bila kandidat adalah jawaban, 0 bila bukan; barang `tidak_ada` hanya menghasilkan label 0 | `app/matching/features.py` |
| Irisan `ambigu` | teks nama yang sama dilabeli ke dua alat berbeda ditandai, hanya untuk dinilai dengan top-3, tidak untuk melatih | `research/data.py` |

### 1.2 Saat inferensi

1. **Pemilihan jalur.** Chat yang punya baris `Nama` dan `Tanggal` khas formulir toko dibaca parser aturan. Chat tanpa kedua baris itu, atau yang barangnya kosong setelah diparse, dikirim ke LLM (`app/services/extractor.py`).
2. **Parser aturan** (`app/services/rule_parser.py`): normalisasi Unicode, membaca nama, tanggal ambil (beragam format, termasuk nama bulan dan tanggal relatif terhadap hari ini), dan baris barang bernomor; memisahkan jumlah ("2 biji", "x2", "dua") dari ukuran atau kapasitas ("uk 40", "4 orang", "3x3", "60L"); ukuran dipotong maksimal 20 karakter.
3. **Penyamaran nomor telepon sebelum LLM** (`mask_phone` di `app/services/extract_llm.py`): nomor seluler Indonesia (`08…`, `+62 8…`, dengan pemisah spasi, titik, atau tanda hubung) diganti `[telepon]`; tanggal seperti `08-12-2026` dibiarkan. Nomor dan kota pelanggan dibaca dari chat asli oleh parser, bukan oleh LLM.
4. **Keluaran LLM divalidasi** dengan skema Pydantic: nama barang tidak kosong dan maksimal 80 karakter, jumlah bilangan bulat 1-50, tanggal berformat ISO. Keluaran yang tidak sah dibuang dan hasil parser dikembalikan dengan peringatan.
5. **Normalisasi nama barang** (`normalize` di `app/matching/fuzzy.py`), diterapkan pada nama mentah dan nama katalog: `×` menjadi `x`, huruf kecil, karakter non-alfanumerik menjadi spasi, spasi berlebih dibuang.
6. **Angka dieja menjadi digit** (`app/matching/numbers.py`): "tenda empat orang" menjadi "tenda 4 orang", "carrier enam puluh liter" menjadi "carrier 60 liter" (1 sampai 199).
7. **Kandidat dan fitur** (`app/matching/features.py`): gabungan top-10 dari tiga skor fuzzy (`ratio`, `token_set_ratio`, `partial_ratio`), lalu 10 fitur per pasangan: skor fuzzy, peringkat, selisih ke skor teratas, `token_set`, `partial`, porsi kata yang tumpang tindih, rasio panjang, ada angka di nama, kandidat punya kapasitas, dan porsi angka yang cocok dengan kapasitas kandidat ("60l" cocok dengan "60 Liter").
8. **Kamus alias dan aturan kembaran** (`app/matching/aliases.py`, `app/matching/ambiguity.py`), diterapkan setelah classifier: sinonim, singkatan, dan salah ketik yang dikenal dipetakan ke alat; alias ambigu disaring dengan angka di nama; nama yang cocok sama baiknya ke dua alat berkapasitas sama tidak boleh cocok otomatis.

## 2. Asisten pegawai

### 2.1 Data latih

| Langkah | Isi | Kode |
| --- | --- | --- |
| Pembuatan pertanyaan | pertanyaan sintetis ditulis per grup parafrase, berlabel intent dan argumen (alat, tanggal, kode pesanan, status, nama pelanggan), dengan variasi gaya santai, singkatan, salah ketik, kata umum, kata tak dikenal, dan permintaan di luar kemampuan atau kebijakan | `scripts/build_assistant_questions.py`, `docs/assistant/labeling_guide.md` |
| Pembagian data | per `group_id`, stratifikasi menurut intent, seed 42 | `scripts/build_assistant_questions.py` |
| Penjaga kebocoran | grup latih baru yang teksnya sama dengan pertanyaan lama, atau mirip pertanyaan uji (rapidfuzz `ratio` ≥ 85 setelah huruf kecil), ditolak saat build | `scripts/build_assistant_questions.py` |
| Set salah ketik | setiap pertanyaan uji diberi satu gangguan huruf dengan seed tetap, untuk mengukur ketahanan salah ketik | `scripts/build_assistant_questions.py` |
| Daftar kata alat | kata dari nama katalog disimpan sebagai daftar tetap, supaya image produksi tidak perlu membaca data latih | `app/model/router_alat_words.json` |

### 2.2 Router intent (latih dan inferensi)

Pipeline model R1c (`research/intent_classification/models.py`), dengan fungsi prapemrosesan dari `app/intent/features.py`:

1. **Huruf kecil dan penyamaran kode pesanan:** `ORD-202612-0007` menjadi `kodepesanan`, supaya router belajar pola "ada kode pesanan", bukan kode tertentu.
2. **Tokenisasi** kata dan tanda baca.
3. **Normalisasi slang:** `brp` → berapa, `yg` → yang, `udh` → sudah, `tgl` → tanggal, `gmn`/`gimana` → bagaimana, `ga`/`gak` → tidak, `org` → orang, `kap` → kapasitas, `hrg` → harga, `sb` → sleeping bag; partikel `dong` dan `sih` dibuang.
4. **Penyamaran kata alat:** kata yang ada di nama katalog diganti `ALAT`, supaya router belajar bentuk pertanyaan, bukan nama alat tertentu.
5. **Fitur teks:** TF-IDF n-gram karakter 2-4 (`char_wb`, untuk ketahanan salah ketik) digabung TF-IDF kata 1-2.
6. **Fitur penanda kata kunci:** satu kolom biner per daftar kata (tulis, kode pesanan, rekap, pesanan, info, stok, di luar toko), dihitung dari pertanyaan mentah.
7. **Penjaga sebelum model** (`app/intent/policy.py`): perintah tulis dan permintaan di luar toko ditolak sebelum model dipanggil; kode pesanan dan kata kunci operasional (briefing, anomali, kondisi stok, frasa rekap sempit, daftar stok) diputuskan aturan.

### 2.3 Ekstraksi argumen (inferensi)

Dijalankan setelah fungsi diputuskan (`app/services/arguments.py`):

1. **Angka dieja menjadi digit** ("enam puluh lima" → 65).
2. **Pemotongan segmen** di kata sambung ("dan", "sama", "terus", koma) dan pembuangan kata tanya serta kata henti; segmen tiga kata atau lebih tanpa penghubung dipotong dengan pencocokan terpanjang ("flysheet 3x3 hammock").
3. **Koreksi ejaan ke kosakata katalog:** kata yang tidak dikenal diganti dua kata katalog yang tergabung ("gaskaleng") atau kata katalog yang sangat mirip ("sentr" → senter).
4. **Pencocokan alat** dengan ranker yang sama dengan fitur ekstraksi; tiap sebutan diberi label jenis: `katalog` (cocok ke alat), `umum` (kata seperti "alat", "barangnya"), atau `tidak_dikenal` (tidak cocok, dengan kandidat lemah bila ada).
5. **Tanggal relatif dan rentang** ("besok", "lusa", "tgl 15", nama hari, "12-14 Des") dihitung dari tanggal hari ini (WIB).
6. **Kode pesanan, status, dan nama pelanggan:** kode dinormalkan ke `ORD-YYYYMM-N`; status dari ungkapan santai ("udah diambil", "belum balik"); nama pelanggan berhenti di kata umum dan kata henti ("pesanan atas nama Rudi alatnya ready" → "Rudi").
7. **Cakupan agregat:** pertanyaan semua alat atau satu kelompok ("barang apa yang habis", "tenda apa aja yang rusak") dibaca sebagai cakupan, dengan saringan semua, tersedia, habis, atau menipis.

### 2.4 Sebelum LLM memoles jawaban

Semua angka, total, dan daftar dihitung di kode. LLM hanya menerima fakta yang sudah jadi di dalam tag fakta, status pesanan sebagai frasa jadi ("sudah diambil"), dan nama pelanggan yang disingkat (nama depan dan inisial). Jawaban LLM yang memuat angka di luar fakta ditolak dan diganti templat.
