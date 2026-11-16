# Draf Implementasi AI di MVP

> Versi markdown dari dokumen "Draf Implementasi AI di MVP" untuk bahan development dan sesi RnD. Diagram di dokumen asli ditulis ulang sebagai Mermaid (render di GitHub, VS Code dengan ekstensi Mermaid, atau mermaid.live) dan isinya mengikuti diagram aslinya. Status: draf usulan dari sisi AI Engineering, belum disepakati tim.

Dibuat 2026-10-23, diekspor ke markdown 2026-11-16 (revisi dokumen 64). Penyusun: Abyan (PM)

Draf untuk bahan diskusi tim tentang implementasi fitur AI di MVP aplikasi toko sewa alat hiking. Semua isi di sini usulan awal dari sisi AI Engineering dan belum disepakati. Kontrak API khususnya perlu dibahas bersama Full Stack, dan kebutuhan data bersama Data Science. Urutan dokumen: ekstraksi chat (inti), asisten untuk pegawai (tambahan), lalu fitur yang masih dipertimbangkan atau ditahan, diikuti penanganan error, evaluasi, ketergantungan antar path, dan keputusan.

## Fitur AI di MVP

Fitur inti AI di MVP adalah ekstraksi chat untuk admin. Asisten untuk pegawai menjadi fitur tambahan yang dikerjakan setelah fitur Full Stack dan ekstraksi chat selesai. Rekomendasi alat untuk pelanggan ditahan karena bergantung pada katalog pelanggan, yang belum pasti dibuat: scope sisi admin (inventori dan manajemen pesanan) sudah besar. Ketik cepat dan ekstraksi nota lama masih berupa pertimbangan.

| Fitur | Pengguna | Endpoint | Status |
| --- | --- | --- | --- |
| Ekstraksi chat menjadi draf pesanan | Admin | `POST /ai/extract-order` | Inti (Wajib), dikerjakan lebih dulu |
| Asisten AI untuk pegawai | Admin | Ditentukan setelah kontrak fungsi disepakati dengan Full Stack | Tambahan, setelah fitur Full Stack dan ekstraksi chat selesai |
| Ketik cepat | Admin | Memakai mesin ekstraksi yang sama | Pertimbangan, belum diputuskan |
| Ekstraksi nota lama | Admin | `POST /ai/extract-receipt` | Opsi, jika waktu tersisa |
| Rekomendasi alat | Pelanggan | `POST /ai/recommend-gear` | Ditahan, menunggu keputusan katalog pelanggan |

Catatan istilah: di dokumen ini, "katalog" berarti daftar alat (master data produk) dari sistem admin, bukan halaman katalog untuk pelanggan. Karena itu ekstraksi chat dan asisten tidak bergantung pada keputusan katalog pelanggan. Field `catalog_version` di kontrak berarti versi daftar alat itu, dan namanya bisa diganti jika Full Stack setuju. Pencocokan nama alat lewat LLM dengan katalog di prompt ikut ditahan bersama rekomendasi alat.

## Arsitektur dan batas tanggung jawab

**Diagram: Hanya backend yang memanggil layanan AI**

```mermaid
flowchart LR
  W["Website pelanggan<br/>Katalog (belum pasti)"] --> B
  P["Panel admin<br/>Tempel chat, draf"] --> B
  B["Backend Full Stack<br/>Sumber kebenaran data:<br/>pesanan, stok, hari sewa,<br/>harga, database"] --> A
  A["Layanan AI (FastAPI)<br/>POST /ai/extract-order<br/>Asisten pegawai (tambahan)"] --> L
  L["API LLM proprietary<br/>mis. Gemini atau OpenAI"]
  style A fill:#e7f1fb,stroke:#2563eb,stroke-width:2px
```


Website dan panel hanya memanggil backend Full Stack, yang memegang database dan menghitung stok, hari sewa, serta harga. Backend memanggil layanan AI, yang memanggil API LLM. Layanan AI tidak menulis ke database.

Layanan AI juga memanggil satu endpoint baca di backend untuk mengambil daftar alat (master data produk) dan menyimpannya per versi. Arah panggilannya dibalik, tetapi layanan AI tetap tidak menyentuh database. Mekanisme, pilihan pembaruan cache, dan permintaan ke Full Stack ada di dokumen terpisah `Mekanisme-AI-Mengambil-Daftar-Alat-dari-Backend.md`.

## Stack sisi AI

Sisi AI berupa satu layanan Python (FastAPI) yang dipanggil backend Full Stack, tidak langsung oleh frontend. Stack Full Stack ditentukan timnya, dan yang disepakati bersama hanya kontrak API.

| Komponen | Pilihan | Catatan |
| --- | --- | --- |
| Layanan | Python, FastAPI, Pydantic, Uvicorn | FastAPI membuat OpenAPI spec otomatis untuk kontrak dengan Full Stack. Pydantic memvalidasi masukan dan keluaran |
| LLM | API proprietary (Gemini, OpenAI, atau sejenisnya) lewat SDK resmi | Structured output dengan skema JSON dan temperature rendah. Cek kuota gratis dan batas penggunaan terbaru, karena sering berubah |
| Pencocokan nama alat | rapidfuzz, scikit-learn (TF-IDF, regresi logistik), dan sentence-transformers hanya untuk side quest | Fuzzy, model terlatih, dan pemeringkat kecil yang dilatih dari data DS |
| Evaluasi | pandas, pytest, notebook | Hasilnya masuk tabel perbandingan di README |
| Deploy | Docker di hosting gratis | Hosting gratis biasanya tertidur saat sepi, jadi permintaan pertama bisa lambat. Kunci API disimpan di environment variable, bukan di repo |

## Fitur 1: ekstraksi chat menjadi draf pesanan

Endpoint ini mengubah teks chat yang ditempel pegawai menjadi draf pesanan terstruktur. Layanan tidak mengecek stok, menghitung hari sewa atau harga, dan tidak menyimpan pesanan. Semua itu tetap tugas backend.

**Cara kerja secara singkat**

Pelanggan memesan lewat WhatsApp dengan teks bebas. Pegawai menempel teks itu di panel, lalu layanan AI mengubahnya menjadi draf pesanan: nama, tanggal ambil, tanggal kembali, dan daftar alat beserta jumlahnya. Pegawai memeriksa draf, memperbaiki bagian yang ditandai, lalu menyimpannya sebagai pesanan.

- Aturan lebih dulu. Parser aturan membaca bagian yang formatnya pasti (label template, baris bernomor, jumlah, dan ukuran), jadi cepat, tidak memakai kuota, dan hasilnya sama setiap kali.
- LLM gratis hanya sebagai cadangan, khusus untuk bagian yang tidak terbaca aturan, supaya kuota hemat dan pesan yang sudah rapi tidak berubah-ubah hasilnya.
- Pencocokan nama alat mengubah nama mentah (misalnya "tenda kap 4") menjadi item di daftar alat toko, lengkap dengan skor keyakinan. Bagian ini yang diukur dan dibandingkan antar model untuk syarat Asah AI.
- Pegawai tetap memeriksa. Bagian yang ragu ditandai dan diberi tiga kandidat, bukan diputuskan sendiri oleh sistem.

**Tahapan di dalam layanan**

1. **Preprocessing:** merapikan spasi dan emoji, membuang cap waktu WhatsApp, dan menyeragamkan "x2", "2x", "2 buah". Parser aturan lalu membaca label template dan baris bernomor (jumlah dalam kurung, ukuran seperti 3x3), dan bagian yang terbaca tidak dikirim ke LLM.
2. **Ekstraksi LLM** sebagai cadangan, hanya untuk bagian yang tidak terbaca parser aturan, dengan skema JSON: nama, tanggal ambil, tanggal kembali, dan daftar alat (nama mentah dan jumlah).
3. **Pencocokan ke katalog:** tiap nama mentah dicari kandidat teratasnya lewat fuzzy dan TF-IDF karakter (embedding sebagai side quest), lalu pemeringkat memilih satu. Skor di bawah ambang ditandai perlu dicek, beserta tiga kandidat.
4. **Validasi:** tanggal kembali tidak boleh sebelum tanggal ambil, tanggal ambil tidak di masa lalu, dan jumlah harus bilangan bulat positif.
5. **Keluaran:** draf pesanan beserta tanda untuk bagian yang tidak jelas.

**Diagram: Pegawai selalu memeriksa draf sebelum pesanan disimpan**

```mermaid
flowchart TD
  A["Pegawai menempel chat<br/>di panel admin"] --> B["Backend meneruskan<br/>teks, tanggal, request_id"]
  B --> C["Layanan AI<br/>teks jadi draf dan tanda"]
  C --> D["Draf tampil di panel<br/>kolom terisi, tanda disorot"]
  C -. "AI gagal" .-> F["Jika AI gagal<br/>form kosong, isi manual"]
  D --> E["Pegawai memeriksa<br/>koreksi, lalu simpan"]
  F -.-> E
  E --> G["Backend memproses<br/>cek stok, hari sewa, harga"]
  G --> H["Pesanan tersimpan<br/>muncul di dashboard"]
  style A fill:#e7f1fb,stroke:#2563eb
  style D fill:#e7f1fb,stroke:#2563eb
  style E fill:#e7f1fb,stroke:#2563eb,stroke-width:3px
  style C fill:#efedff,stroke:#7c3aed
  style F fill:#f9eeda,stroke:#d97706
```

Garis putus-putus: jalur gagal. Jika AI gagal, pegawai mengisi form kosong secara manual.


Layanan AI menyusun draf dari teks yang ditempel, dan pegawai yang memeriksa lalu menyimpannya. Stok, hari sewa, dan harga tetap dikerjakan backend.

Di dalam layanan AI, parser aturan membaca pesan lebih dulu. LLM hanya dipanggil untuk bagian atau baris yang tidak terbaca aturan, dan embedding adalah side quest yang opsional. Field parse_route di respons belum ada di draf kontrak di bawah, dan menunggu persetujuan tim.

**Diagram: LLM hanya dipanggil untuk bagian yang tidak terbaca aturan**

```mermaid
flowchart TD
  A["Preprocessing<br/>rapikan teks, cap waktu"] --> B["Parser aturan<br/>label dan baris bernomor"]
  B --> C{"Semua terbaca aturan?<br/>bagian dan baris barang"}
  C -- ya --> E
  C -- tidak --> D["LLM mengisi sisanya<br/>yang belum terbaca"]
  D --> E["Normalisasi nama<br/>huruf kecil, alias, angka"]
  E --> F["Fuzzy matching<br/>kandidat teratas per nama"]
  F --> G["Pemeringkat dan ambang<br/>model terlatih, batas skor"]
  F -.-> H["Embedding (side quest)<br/>fitur tambahan, opsional"]
  H -.-> G
  G --> I["Validasi<br/>tanggal, jumlah, atribut"]
  I --> J["Respons ke backend<br/>draf, tanda, parse_route"]
  style B fill:#e7f1fb,stroke:#2563eb
  style F fill:#e7f1fb,stroke:#2563eb
  style D fill:#efedff,stroke:#7c3aed
  style H fill:#efedff,stroke:#7c3aed,stroke-dasharray:5 3
```

Garis putus-putus: embedding adalah side quest yang opsional.


**Draf kontrak: POST /ai/extract-order**

Request

| Field | Tipe | Wajib | Keterangan |
| --- | --- | --- | --- |
| request_id | string | ya | Id pelacakan, dibuat backend |
| text | string | ya | Teks chat, usulan maksimal 4000 karakter |
| today | date (YYYY-MM-DD) | ya | Acuan untuk tanggal relatif seperti "besok" |

Response

| Field | Tipe | Keterangan |
| --- | --- | --- |
| request_id | string | Sama dengan request |
| customer_name | string atau null | Null jika tidak disebut |
| pickup_date | date atau null | Tanggal ambil |
| return_date | date atau null | Null jika tidak disebut |
| items | array | Tiap item: raw_name, quantity, matched_item_id, matched_item_name, match_score (0 sampai 1), needs_review, dan candidates (item_id, name, score) |
| flags | array of string | Kode: NAME_MISSING, RETURN_DATE_MISSING, PICKUP_DATE_PAST, ITEM_NOT_FOUND, LOW_CONFIDENCE |
| catalog_version | string | Versi katalog yang dipakai untuk pencocokan |
| model_version | string | Versi konfigurasi model |

Contoh (id katalog hanya ilustrasi):

```json
{
  "request": {
    "request_id": "req-001",
    "text": "Kak mau sewa, nama Rizky, ambil Jumat besok. Tenda kap 4 x1, carrier 60L x2",
    "today": "2026-10-22"
  },
  "response": {
    "request_id": "req-001",
    "customer_name": "Rizky",
    "pickup_date": "2026-10-23",
    "return_date": null,
    "items": [
      {"raw_name": "tenda kap 4", "quantity": 1, "matched_item_id": "tenda-4", "matched_item_name": "Tenda kapasitas 4", "match_score": 0.93, "needs_review": false, "candidates": []},
      {"raw_name": "carrier 60L", "quantity": 2, "matched_item_id": "carrier-60", "matched_item_name": "Carrier 60L", "match_score": 0.97, "needs_review": false, "candidates": []}
    ],
    "flags": ["RETURN_DATE_MISSING"],
    "catalog_version": "v1",
    "model_version": "extract-0.1"
  }
}
```

#### Contoh pesan sesuai format dari toko

Contoh ini mengikuti formulir booking WhatsApp toko (nama, tanggal ambil, daftar barang bernomor). Nama pelanggan fiktif, id alat hanya ilustrasi, dan kode `QUANTITY_MISSING` serta `ATTRIBUTE_MISSING` adalah usulan baru yang belum ada di daftar kode flag.

```json
{
  "request": {
    "request_id": "req-003",
    "text": "CONTOH format boking lewat whatsapp\nNama (nama sesuai nomor yg wa): ARYA\ntanggal ambil dan kisaran jam ambil barang: 21-10-2026\nkirim list barang yang mau disewa:\n\n1. tenda kap 4 (1)\n2. sepatu\n3. matras (1)\n4. SB (1)\n5. headlamp (1)\n6. refil gass (2)\n7. Flyseet (3x3)",
    "today": "2026-10-19"
  },
  "response": {
    "request_id": "req-003",
    "customer_name": "ARYA",
    "pickup_date": "2026-10-21",
    "return_date": null,
    "items": [
      {"raw_name": "tenda kap 4", "quantity": 1, "matched_item_id": "tenda-4", "matched_item_name": "Tenda kapasitas 4", "match_score": 0.95, "needs_review": false, "candidates": []},
      {"raw_name": "sepatu", "quantity": 1, "matched_item_id": "sepatu", "matched_item_name": "Sepatu", "match_score": 0.9, "needs_review": false, "candidates": []},
      {"raw_name": "matras", "quantity": 1, "matched_item_id": "matras", "matched_item_name": "Matras", "match_score": 0.98, "needs_review": false, "candidates": []},
      {"raw_name": "SB", "quantity": 1, "matched_item_id": "sleeping-bag", "matched_item_name": "Sleeping bag", "match_score": 0.9, "needs_review": false, "candidates": []},
      {"raw_name": "headlamp", "quantity": 1, "matched_item_id": "headlamp", "matched_item_name": "Headlamp", "match_score": 0.98, "needs_review": false, "candidates": []},
      {"raw_name": "refil gass", "quantity": 2, "matched_item_id": "refill-gas", "matched_item_name": "Refill gas", "match_score": 0.88, "needs_review": false, "candidates": []},
      {"raw_name": "Flyseet (3x3)", "quantity": 1, "matched_item_id": "flysheet-3x3", "matched_item_name": "Flysheet 3x3", "match_score": 0.86, "needs_review": false, "candidates": []}
    ],
    "flags": ["RETURN_DATE_MISSING", "QUANTITY_MISSING", "ATTRIBUTE_MISSING"],
    "catalog_version": "v1",
    "model_version": "extract-0.1"
  }
}
```

#### Catatan: kandidat perubahan kontrak (belum diputuskan)

Kontrak di atas belum diubah. Aturan parser adalah urusan di dalam layanan AI dan tidak masuk kontrak, tetapi format booking toko dan keputusan cache daftar alat memunculkan beberapa kandidat perubahan pada hal yang terlihat dari luar. Daftar ini bahan brainstorm, bukan keputusan.

| # | Kandidat perubahan | Alasan | Pertanyaan untuk dibahas | Perlu untuk MVP |
| --- | --- | --- | --- | --- |
| 1 | Request: tambah `catalog_version` | Hanya jika cache daftar alat memakai opsi versi di request | Opsi pembaruan cache mana yang dipilih bersama FS? | Tergantung opsi |
| 2 | Flag baru `QUANTITY_MISSING` dan `ATTRIBUTE_MISSING` | Barang tanpa jumlah atau tanpa ukuran, mis. "sepatu" | Perlu dua flag terpisah atau satu flag umum? | Berguna |
| 3 | Arti `quantity` saat tidak ditulis | Perlu satu aturan yang sama di AI dan FS | Diisi 1 dengan flag, atau `null`? | Ya, harus diputuskan |
| 4 | Nasib flag `RETURN_DATE_MISSING` | Formulir toko tidak menanyakan tanggal kembali, jadi flag selalu menyala dan jadi noise | Durasi sewa ditentukan dari mana, dan siapa yang menghitungnya? Flag hanya untuk chat casual? | Ya, bergantung jawabannya |
| 5 | Field kisaran jam ambil, mis. `pickup_time` | Formulir memintanya, response belum punya tempatnya | Perlu disimpan, atau cukup diabaikan? | Opsional |
| 6 | Atribut per item (ukuran flysheet 3x3, ukuran sepatu) | Belum ada tempatnya di `items` | Ukuran bagian dari nama item di master data, atau field terpisah? | Tergantung FS |
| 7 | Flag per item, bukan hanya di tingkat atas | Sekarang pegawai tidak tahu item mana yang jumlahnya kosong | Cukup `flags` per item, atau tetap global? | Opsional, membantu tampilan draf |
| 8 | `parse_route` di response | Sudah tertulis sebagai usulan yang menunggu persetujuan tim | Masih perlu, atau cukup untuk log internal? | Opsional |
| 9 | Kode error `CATALOG_UNAVAILABLE` | Saat daftar alat tidak bisa diambil dan cache kosong | Nama kode dan perilaku backend (beralih ke form manual) | Ya, bila AI yang mengambil daftar |

Dari sembilan butir, yang perlu diputuskan sebelum kontrak dipakai: nomor 3, 4, 9, dan nomor 1 bergantung pada opsi cache. Sisanya bisa menyusul. Kontrak yang ada tetap berlaku, jadi ini penyesuaian kecil, bukan perombakan.


## Pencocokan nama alat (bagian dari ekstraksi)

Catatan: diagram dan penjelasan di section ini dibuat sebelum aturan bahwa embedding masuk side quest, jadi jalur embedding di sini dibaca sebagai opsional. Model yang dipertimbangkan ada di section Pertimbangan model di bawahnya.

Setelah parser aturan atau LLM mengeluarkan nama mentah (misalnya "tenda kap 4"), tiap nama dicocokkan ke katalog toko dengan dua metode yang berjalan paralel. Pemeringkat terlatih lalu memutuskan hasilnya.

**Diagram: Fuzzy dan embedding mencari kandidat, pemeringkat yang memutuskan**

```mermaid
flowchart TD
  A["Nama mentah<br/>mis. tenda kap 4"] --> B["Normalisasi<br/>huruf kecil, alias, angka"]
  B --> C["Fuzzy matching<br/>rapidfuzz: mirip tulisan"]
  B --> D["Embedding<br/>transformers: mirip arti"]
  C --> E["Gabung kandidat<br/>union top-k keduanya"]
  D --> E
  E --> F["Pemeringkat dan ambang<br/>regresi logistik, batas skor"]
  F --> G["Cocok<br/>dipakai di draf"]
  F --> H["Perlu dicek<br/>tampilkan 3 kandidat"]
  F --> I["Tidak ditemukan<br/>ITEM_NOT_FOUND"]
  style C fill:#e7f1fb,stroke:#2563eb
  style D fill:#efedff,stroke:#7c3aed
```


Hasilnya salah satu dari cocok, perlu dicek (dengan tiga kandidat), atau tidak ditemukan (ITEM_NOT_FOUND). Isi kedua jalur:

**Diagram: Fuzzy mencocokkan tulisan, embedding mencocokkan arti**

```mermaid
flowchart TB
  subgraph FZ["Fuzzy: bandingkan tulisan"]
    direction LR
    f1["Teks bersih<br/>satu nama mentah,<br/>sudah dinormalisasi<br/>angka diambil terpisah<br/>dengan regex"] --> f2["Bandingkan ke tiap<br/>nama katalog<br/>hitung berapa edit<br/>yang dibutuhkan<br/>tanpa data latih, cepat"]
    f2 --> f3["Skor 0 sampai 100<br/>token_set_ratio tidak<br/>peduli urutan kata<br/>skor 100 jika semua<br/>kata terkandung"]
    f3 --> f4["Ambil top-k<br/>mis. 3 kandidat teratas<br/>dipakai sebagai fitur,<br/>bukan keputusan"]
  end
  subgraph EM["Embedding: bandingkan arti"]
    direction LR
    e1["Encode jadi vektor<br/>teks dipecah jadi<br/>token subword<br/>hasilnya vektor tetap,<br/>mis. 384 angka"] --> e2["Cosine ke matriks katalog<br/>katalog diencode sekali<br/>per versi<br/>satu perkalian matriks,<br/>N skor sekaligus"]
    e2 --> e3["Skor 0 sampai 1<br/>makin dekat artinya,<br/>makin tinggi<br/>bisa mengenali sinonim,<br/>perlu diuji"]
    e3 --> e4["Ambil top-k<br/>mis. 3 kandidat teratas<br/>lemah membedakan<br/>angka kapasitas"]
  end
  FZ ~~~ EM
  classDef fz fill:#e7f1fb,stroke:#2563eb
  classDef em fill:#efedff,stroke:#7c3aed
  class f1,f2,f3,f4 fz
  class e1,e2,e3,e4 em
```


Fuzzy menghitung kemiripan tulisan, embedding menghitung kemiripan arti, dan keduanya saling menutup kelemahan.

**Catatan teknis**

- Fuzzy memakai rapidfuzz. `fuzz.ratio` memakai jarak Indel (sisip dan hapus), sedangkan Levenshtein klasik juga mengenal ganti huruf. Skornya dinormalisasi menjadi 0 sampai 100.
- `token_set_ratio` bernilai 100 jika semua kata di teks pendek ada di teks panjang, misalnya "tenda" terhadap "Tenda kapasitas 4" dan "Tenda kapasitas 2". Karena itu skor fuzzy dipakai sebagai fitur, bukan keputusan.
- Embedding memakai model multibahasa (sentence-transformers). Vektor dinormalisasi, sehingga cosine similarity cukup berupa perkalian titik. Katalog diencode sekali per versi, dan karena itemnya puluhan, numpy cukup tanpa database vektor.
- Angka kapasitas dan ukuran diambil dengan regex dan dicocokkan persis sebagai fitur tersendiri, karena embedding cenderung kurang membedakan "tenda 4" dan "tenda 2".
- Pemeringkat berupa regresi logistik dengan fitur skor fuzzy, cosine, kecocokan angka, tumpang tindih kata, dan rasio panjang. Labelnya dari pasangan berlabel yang disiapkan DS, dengan kandidat salah dari top-k sebagai contoh negatif.
- Ambang batas ditentukan pada data validasi, dengan sasaran utama agar cocok yang salah jarang terjadi. Lebih baik meminta pegawai mengecek daripada salah otomatis.

## Pertimbangan model pencocokan nama alat (belum diputuskan)

Tiga kandidat model dipertimbangkan untuk mencocokkan nama alat (fuzzy, model A, dan model B), dengan embedding sebagai side quest. Pencocokan lewat LLM dengan katalog di prompt ditahan dulu, menunggu keputusan apakah katalog dibuat. Belum ada yang diputuskan, dan penilaian di bawah berasal dari cara kerja tiap metode, bukan dari hasil ukur pada data toko. LLM untuk jalur cadangan ekstraksi memakai LLM dengan kuota gratis, jadi batas kuota dan perilaku saat kuota habis (LLM_UNAVAILABLE, lalu jalur manual) perlu dicek.

**Kandidat dan side quest**

| Model | Cara kerja | Kelebihan | Kekurangan | Kemudahan |
| --- | --- | --- | --- | --- |
| Fuzzy (rapidfuzz) | Menghitung kemiripan tulisan lewat jumlah edit terhadap tiap nama katalog, skor 0 sampai 100 | Tanpa data latih, cepat, hasil mudah dijelaskan, cocok jadi baseline | Tidak mengenal sinonim atau singkatan dan tidak belajar dari koreksi. token_set_ratio bisa memberi 100 ke banyak item | Paling mudah dibuat dan di-debug |
| Model A: klasifikasi terlatih | Nama dipecah jadi n-gram karakter berbobot TF-IDF, lalu regresi logistik memprediksi item katalog dari contoh berlabel | Belajar alias dari contoh, kuat pada salah ketik, bobot bisa dibaca | Himpunan tertutup: item baru perlu latih ulang, item dengan contoh sedikit lemah, butuh banyak data berlabel | Mudah dibuat, cukup mudah di-debug |
| Model B: pemeringkat berfitur | Kandidat dari fuzzy dan TF-IDF, lalu klasifier biner menilai tiap pasangan (nama mentah, kandidat) dari fitur: skor fuzzy, kemiripan TF-IDF, alias, kecocokan angka, tumpang tindih kata, dan rasio panjang | Item baru langsung dicocokkan tanpa latih ulang, menangani barang yang tidak ada di katalog, butuh data lebih sedikit | Fitur dan pembuatan pasangan harus dirancang | Sedang dibuat, cukup mudah di-debug |
| Embedding (side quest) | Model bahasa mengubah teks jadi vektor, lalu cosine similarity dihitung ke vektor katalog | Mengenali sinonim dan bahasa campuran | Lemah pada angka dan singkatan, model besar, sulit ditelusuri | Mudah dipakai, berat di-deploy dan di-debug |

**Pilihan metode/model untuk pendekatan Model B: pemeringkat berfitur**

Model B menilai tiap pasangan (nama mentah, kandidat) dari fitur angka: skor fuzzy, kemiripan TF-IDF, alias, kecocokan angka, tumpang tindih kata, dan rasio panjang. Classifier biner-nya model kecil biasa, bukan transformer. Pilihan di bawah belum diputuskan dan belum diuji pada data toko.

| Pilihan classifier | Cara kerja | Kelebihan | Kekurangan | Kemudahan |
| --- | --- | --- | --- | --- |
| Regresi logistik | Menjumlahkan fitur berbobot lalu mengubahnya jadi probabilitas cocok | Ringan, bobot tiap fitur bisa dibaca, probabilitasnya cocok dipakai sebagai ambang skor | Hanya menangkap hubungan lurus antar fitur | Paling mudah dibuat dan di-debug |
| Random forest | Banyak pohon keputusan memberi suara, hasilnya dirata-rata | Menangkap hubungan antar fitur yang tidak lurus, tahan pada data kecil | Probabilitas kurang terkalibrasi, lebih sulit dijelaskan dari satu pohon | Mudah, cukup mudah di-debug |
| Gradient boosting (LightGBM atau XGBoost) | Pohon ditambah satu per satu untuk memperbaiki kesalahan pohon sebelumnya | Biasanya paling akurat pada fitur tabel, ada penjelasan pentingnya fitur | Mudah overfit pada data sedikit, perlu menyetel parameter. XGBoost menambah ukuran dependensi besar, LightGBM lebih ringan | Sedang, perlu penyetelan |
| Cross-encoder transformer (tidak diusulkan untuk MVP) | Model transformer membaca pasangan teks sekaligus dan menilai kecocokannya | Bisa menangkap arti tanpa fitur buatan tangan | Berat, butuh banyak contoh latih, sulit dijelaskan, di luar fokus karena embedding sudah jadi side quest | Sulit dibuat dan di-deploy |

Usulan awal, belum disepakati: mulai dari regresi logistik sebagai pembanding paling sederhana, lalu coba gradient boosting atau random forest bila hasilnya kurang. Fitur dan data pasangan latih dibuat sekali dan dipakai ke semua pilihan, jadi mengganti classifier tidak mengulang pekerjaan.

**Pilihan metode/model untuk pendekatan Embedding (side quest)**

Embedding mengubah nama alat dan nama mentah jadi vektor dengan model bahasa, lalu dibandingkan dengan cosine similarity. Daftar alat di-encode sekali per versi, jadi hanya nama mentah yang di-encode tiap permintaan. Model di bawah adalah kandidat untuk bahasa Indonesia campur Inggris. Ketersediaan, ukuran, dan kualitasnya belum dicek satu per satu, jadi perlu diverifikasi di halaman model sebelum dipilih.

| Pilihan model | Cara kerja | Kelebihan | Kekurangan | Kemudahan |
| --- | --- | --- | --- | --- |
| paraphrase-multilingual-MiniLM-L12-v2 | Model kalimat multibahasa, vektor 384 angka, dijalankan lewat sentence-transformers | Ringan untuk ukuran transformer, multibahasa, sudah banyak dipakai | Dilatih untuk kemiripan kalimat, bukan nama barang pendek, jadi bisa lemah pada angka dan singkatan | Mudah dipakai, berat di-deploy (PyTorch) |
| multilingual-e5-small | Model embedding multibahasa, vektor 384 angka. Teks diberi awalan "query: " atau "passage: " sesuai petunjuk modelnya | Dirancang untuk pencarian dan pencocokan teks, ukuran kecil | Awalan teks harus benar, performanya pada nama barang Indonesia belum diuji | Mudah dipakai, berat di-deploy |
| Model embedding berbasis IndoBERT (bila ada yang cocok) | Model yang dilatih khusus pada bahasa Indonesia | Lebih paham ungkapan dan singkatan bahasa Indonesia | Perlu dicari dan diuji dulu, ukuran biasanya lebih besar, ketersediaan belum dicek | Sedang, tergantung model |
| fastText (bukan transformer) | Vektor kata dari potongan huruf, vektor kalimat dirata-rata | Jauh lebih ringan, lebih tahan salah ketik, tanpa PyTorch | Tidak memahami konteks kalimat, perlu vektor yang cocok untuk bahasa Indonesia santai | Mudah, ringan di-deploy |

Cara menjalankannya juga mempengaruhi ukuran deploy: sentence-transformers butuh PyTorch yang besar, sedangkan ONNX Runtime atau fastembed lebih ringan tetapi menambah langkah konversi atau penyetelan. Pilihan ini perlu dicocokkan dengan batas ukuran image Docker dan hosting yang dipakai. Karena side quest, urutannya setelah Model A dan Model B selesai diukur.

**Perbandingan untuk kasus tempel dari clipboard**

| Kriteria | Fuzzy | Model A | Model B |
| --- | --- | --- | --- |
| Salah ketik ("flyseet") | Kuat | Kuat | Kuat |
| Singkatan ("SB") | Lemah | Kuat jika ada contoh | Kuat lewat alias |
| Angka dan ukuran ("3x3") | Lemah | Lemah | Kuat (fitur angka) |
| Barang tidak ada di katalog | Sedang | Lemah | Kuat |
| Item katalog baru | Langsung jalan | Perlu latih ulang | Langsung jalan |
| Kecepatan saat menempel | Milidetik | Milidetik | Milidetik |
| Hasil bisa diulang dan di-debug | Ya | Ya | Ya |
| Butuh data berlabel | Tidak | Ya, banyak | Ya, sedikit |
| Kemudahan dibuat | Paling mudah | Mudah | Sedang |

**Konfigurasi yang dipertimbangkan**

1. Parser aturan membaca label, baris bernomor, jumlah, dan ukuran. Daftar alias dan regex menangani singkatan dan angka.
2. Kandidat diambil dari fuzzy dan TF-IDF cosine, lalu model B memutuskan dengan ambang tiga tingkat: cocok, perlu dicek, tidak ditemukan.
3. LLM gratis dipanggil hanya untuk bagian yang tidak terbaca aturan, bukan untuk setiap pencocokan.
4. Embedding tetap side quest, dibandingkan sebagai ablasi (dengan dan tanpa fitur embedding).

Alasannya: model B cepat, bisa diulang, melayani item baru tanpa latih ulang, dan mengenali barang yang tidak ada di katalog, sesuai kebutuhan saat pegawai menempel pesan dan draf harus langsung muncul.

**Urutan pengembangan, tiap lapis memakai lapis sebelumnya**

1. Fuzzy, sebagai baseline.
2. TF-IDF karakter dengan cosine.
3. Model A.
4. Model B, memakai skor lapis 1 dan 2 sebagai fitur.
5. Embedding sebagai side quest.

Jika waktu mepet, berhenti di lapis 3 atau 4 sudah menghasilkan dua model terlatih dan satu baseline untuk dibandingkan.

**Untuk perbandingan di README**

- Yang dibandingkan: fuzzy (baseline), model A, dan model B. Embedding diuji sebagai ablasi pada model B.
- Metrik yang sama: top-1 dan top-3 accuracy, latensi, dan biaya atau kuota per pesan.
- Data uji: pasangan nama mentah dan item katalog dari chat nyata yang dianonimkan. Data tambahan atau sintetis hanya untuk melatih.

## Fitur tambahan: AI assistant untuk pegawai

Asisten ini menjawab pertanyaan pegawai tentang data operasional dan menulis ringkasan di dashboard business analytics. LLM gratis hanya menyusun kalimat dari data yang diambil fungsi, bukan menghitung atau mengarang. Labelnya Tambahan: dikerjakan setelah fitur Full Stack dan ekstraksi chat selesai, dan masih usulan untuk dibahas bersama tim. Diagram alurnya ada di dokumen [Diagram Sistem](https://claude.ai/artifact/AabY86927s8zLuQzLmxDSd).

### Cakupan

| Kemampuan | Contoh | Status |
| --- | --- | --- |
| Tanya jawab data operasional | "rekap harian hari ini", "tenda 4 orang ready berapa" | Masuk |
| Ringkasan dashboard business analytics | Teks ringkasan tren sewa dan pendapatan di dashboard | Masuk |
| Briefing pagi dan penjelasan anomali stok | Pesanan yang perlu disiapkan hari ini, penjelasan flag dari backend | Masuk sebagai template di pipeline yang sama |
| Draf balasan WhatsApp dan saran tindak lanjut | Konfirmasi booking, saran memeriksa alat yang sering rusak | Kandidat, belum masuk |
| Mengubah data (status, stok) | Tidak ada | Tidak, asisten hanya membaca |

Deteksi anomali stok tetap berupa aturan di backend, misalnya jumlah semua kondisi tidak sama dengan total aset atau unit terlambat kembali. Asisten hanya menjelaskan hasilnya.

### Alur dan komponen

**Diagram: LLM hanya menyusun kalimat dari data yang diambil lewat fungsi read-only**

```mermaid
flowchart TD
  K["Panel admin: Kotak chat<br/>pegawai mengetik pertanyaan"]
  L["Backend (FS): Cek login dan teruskan<br/>pertanyaan ke layanan AI"]
  R["Layanan AI: Router intent dan argumen<br/>memilih fungsi, tanggal, alat"]
  G["Layanan AI: Pagar pengaman dan eksekutor<br/>hanya fungsi dalam daftar"]
  EB["Backend (FS): Endpoint baca<br/>read-only, tanpa nama dan WA"]
  DB[("Database<br/>dibaca backend saja")]
  S["Layanan AI: Penyusun jawaban<br/>LLM menyusun kalimat dari data"]
  LLM["LLM API gratis<br/>cadangan: jawaban templat"]
  TJ["Backend (FS): Teruskan jawaban<br/>ke panel admin"]
  J["Panel admin: Jawaban tampil<br/>pegawai membaca jawaban"]
  K --> L --> R
  R -- "fungsi terpilih" --> G
  G <--> EB
  EB --> DB
  G -- "data hasil fungsi" --> S
  S <--> LLM
  S --> TJ --> J
  classDef panel fill:#f6f6f4,stroke:#6b7280
  classDef be fill:#fff,stroke:#6b7280
  classDef ai fill:#e7f1fb,stroke:#2563eb,stroke-width:2px
  classDef ext fill:#fff,stroke:#6b7280,stroke-dasharray:4 3
  class K,J panel
  class L,EB,TJ be
  class R,G,S ai
  class DB,LLM ext
```

**Diagram: ringkasan dashboard business analytics**

```mermaid
flowchart LR
  F1["Fakta terhitung<br/>dari DS dan backend:<br/>total, tren, perbandingan"] --> F2["Penyusun ringkasan<br/>LLM hanya menarasikan<br/>fakta tersebut"]
  F2 --> F3["Cek angka<br/>angka di teks harus<br/>ada di fakta"]
  F3 --> F4["Panel Ringkasan<br/>tampil di dashboard,<br/>disimpan, tidak dibuat<br/>tiap dibuka"]
  style F2 fill:#e7f1fb,stroke:#2563eb,stroke-width:2px
  style F3 fill:#e7f1fb,stroke:#2563eb,stroke-width:2px
```

Versi gambar (PNG) dari diagram asisten ini ada di `images/alur-asisten-pegawai.png`.

![Alur asisten pegawai dan ringkasan dashboard](images/alur-asisten-pegawai.png)


Pertanyaan masuk lewat backend, router memilih fungsi, eksekutor mengambil data lewat endpoint baca, dan LLM hanya menyusun jawaban dari data itu. Layanan AI tidak pernah menulis ke database.

| Komponen | Tugas | Pemilik |
| --- | --- | --- |
| Router intent | Memilih fungsi dari pertanyaan. Baseline TF-IDF dengan logistic regression, pembanding embedding (side quest). Memakai ambang keyakinan, dan jika ragu meneruskan 2 sampai 3 kandidat teratas | AI |
| Ekstraksi argumen | Mengubah "hari ini" jadi tanggal dan nama alat jadi item di daftar alat, memakai pencocokan nama alat yang sama dengan ekstraksi chat | AI |
| Pagar pengaman dan eksekutor | Memanggil hanya fungsi dalam daftar dan menolak yang di luar daftar | AI |
| Penyusun jawaban | LLM gratis menyusun kalimat dari hasil fungsi, jawaban templat sebagai cadangan | AI |
| Pertanyaan contoh berlabel | Dipakai melatih dan menguji router, boleh dibantu DS | AI, bantuan DS |
| Endpoint baca | Satu endpoint GET read-only untuk tiap fungsi | Full Stack |
| Kotak chat dan panel Ringkasan | Antarmuka asisten dan teks ringkasan di panel admin | Full Stack |
| Fakta terhitung untuk ringkasan | Angka, tren, perbandingan, dan faktor dari analisis | DS |

### Pertimbangan model router dan ekstraksi argumen (belum diputuskan)

Pemilihan fungsi dan pengambilan argumen adalah dua tahap berurutan: router memilih satu fungsi dari daftar, lalu ekstraksi argumen mengisi tanggal, alat, dan jumlah untuk fungsi itu. Karena itu kandidatnya dipisah menjadi dua tabel. Belum ada yang diputuskan, dan penilaian di bawah berasal dari cara kerja tiap metode, bukan dari hasil ukur pada pertanyaan pegawai Sabana.

**Kandidat router intent (memilih fungsi)**

| Model | Cara kerja | Kelebihan | Kekurangan | Kemudahan |
| --- | --- | --- | --- | --- |
| Aturan kata kunci | Daftar kata per fungsi, mis. "stok" atau "sisa" memilih cari_stok, "anomali" memilih daftar_anomali | Tanpa data latih, cepat, mudah dijelaskan, cocok jadi baseline paling dasar | Rapuh pada variasi kalimat, singkatan, dan salah ketik. Aturan makin banyak makin sulit dirawat | Paling mudah dibuat dan di-debug |
| TF-IDF dengan logistic regression (baseline utama) | Pertanyaan diubah jadi vektor TF-IDF (kata dan n-gram karakter), lalu regresi logistik memprediksi fungsi dari contoh berlabel | Cepat, ringan, probabilitasnya bisa dipakai sebagai ambang keyakinan, bobot kata bisa dibaca | Tidak mengenal sinonim, butuh contoh berlabel tiap fungsi, fungsi baru perlu latih ulang | Mudah dibuat dan di-debug |
| TF-IDF dengan SVM linear atau Naive Bayes | Fitur sama, hanya pengklasifiknya diganti | Sering setara dengan logistic regression pada data kecil, sama ringannya | Probabilitas kurang rapi (SVM perlu kalibrasi), hasilnya jarang beda jauh dari logistic regression | Mudah, tinggal ganti pengklasifik |
| Word2vec atau fastText dengan logistic regression | Rata-rata vektor kata tiap pertanyaan dipakai sebagai fitur | Sedikit mengenal kata yang berdekatan arti. fastText lebih tahan salah ketik | Butuh vektor yang cocok untuk bahasa Indonesia santai dan istilah camping, rata-rata vektor menghilangkan urutan kata | Sedang, perlu memilih dan memuat vektor |
| Embedding kalimat (side quest) | Model bahasa mengubah pertanyaan jadi vektor, lalu logistic regression atau kemiripan ke contoh tiap fungsi | Mengenali parafrase dan bahasa campuran, butuh contoh lebih sedikit | Model besar, lebih berat di-deploy, sulit ditelusuri, belum tentu mengungguli TF-IDF pada 6 fungsi | Mudah dipakai, berat di-deploy dan di-debug |
| LLM saja (pembanding) | LLM gratis diberi daftar fungsi dan memilih satu lewat prompt atau function calling | Tanpa data latih, menangani kalimat yang tidak terduga | Terkena batas kuota, lebih lambat, bisa memilih fungsi di luar daftar (ditolak pagar pengaman), hasil tidak selalu sama | Mudah dibuat, sulit dijamin konsisten |

Semua kandidat memakai ambang keyakinan yang sama. Di bawah ambang, router meneruskan 2 sampai 3 fungsi teratas atau meminta pegawai memperjelas, dan pertanyaan di luar daftar fungsi ditolak lewat kelas "tidak dikenal" atau ambang yang sama.

**Kandidat ekstraksi argumen (mengisi tanggal, alat, dan jumlah)**

| Argumen | Metode | Kelebihan | Kekurangan | Kemudahan |
| --- | --- | --- | --- | --- |
| Tanggal dan rentang | Aturan dan regex untuk "hari ini", "kemarin", "minggu ini", "20-22", dihitung dari tanggal acuan yang dikirim backend | Hasil pasti dan bisa diuji per kasus, tanpa data latih | Setiap pola baru ditulis manual, tanggal ambigu perlu aturan jelas | Mudah dibuat dan di-debug |
| Tanggal dan rentang | Library parser tanggal, mis. dateparser dengan bahasa Indonesia, memakai aturan sebagai penjaga | Menutup banyak format tanggal tanpa menulis semuanya | Cakupan ungkapan Indonesia santai perlu diuji, bisa menebak tanggal yang salah, dependensi tambahan | Mudah dipakai, perlu dites |
| Nama alat | Pencocokan nama alat yang sama dengan ekstraksi chat: fuzzy, model A, model B | Satu komponen dipakai dua fitur, evaluasinya sekali saja | Bergantung pada daftar alat yang rapi dari master data | Mengikuti bagian pencocokan nama alat |
| Jumlah dan angka | Regex angka di dekat nama alat, mis. "tenda 2" | Sederhana dan cepat | Angka kapasitas ("kap 4") bisa tertukar dengan jumlah | Mudah, perlu aturan pemisah |
| Semua argumen lewat LLM (pembanding) | LLM mengeluarkan argumen sebagai JSON sesuai skema fungsi | Fleksibel terhadap kalimat bebas | Tanggal bisa salah dihitung, tunduk pada kuota, harus divalidasi ulang dengan aturan | Mudah dibuat, perlu validasi ketat |

Usulan awal, belum disepakati: router dimulai dari baseline TF-IDF dengan logistic regression dan aturan kata kunci sebagai pembanding paling dasar, ekstraksi argumen memakai aturan untuk tanggal dan jumlah serta pencocokan nama alat yang sama dengan ekstraksi chat, sedangkan embedding, word2vec atau fastText, dan LLM dipakai sebagai pembanding bila waktu cukup.

### Fungsi dan aturan pengaman

Daftar awal fungsi berikut masih perlu disepakati dengan Full Stack sebelum ditulis di OpenAPI. Endpoint asisten dan kontraknya ditulis setelah itu.

| Fungsi | Parameter | Hasil |
| --- | --- | --- |
| `cari_stok` | nama_alat | Jumlah Ready, Kotor, Dicuci, Rusak, dan Diperbaiki |
| `rekap_harian` | tanggal | Perlu disiapkan, jadwal ambil, jadwal kembali, unit di luar, dan terlambat |
| `cari_pesanan` | kode_resi atau status | Ringkasan pesanan tanpa nama dan nomor WhatsApp |
| `daftar_anomali` | tidak ada | Flag dari aturan backend |
| `kondisi_alat` | nama_alat | Jumlah per kondisi dan unit yang sedang di luar |
| `ringkasan_data` | periode | Fakta terhitung untuk ringkasan dashboard |

Aturan pengamannya:

- Semua fungsi hanya membaca. Layanan AI tidak menulis ke database dan tidak mengubah status.
- Hanya fungsi dalam daftar yang bisa dipanggil, dan LLM tidak menulis SQL.
- Hasil fungsi tidak memuat nama dan nomor WhatsApp pelanggan, jadi tidak ikut terkirim ke LLM pihak ketiga.
- Jika fungsi tidak mengembalikan data, asisten menjawab tidak tahu dan tidak mengarang.
- Jika LLM gagal atau kena rate limit, jawaban dibuat dari templat, dan router tetap jalan tanpa LLM.

### Ringkasan dashboard business analytics

DS menghitung faktanya (total sewa, perbandingan antar periode, tren, dan faktor seperti hari ramai), lalu AI menyusun teks ringkasan dari fakta itu.

1. DS dan backend menyiapkan fakta terhitung untuk satu periode.
2. LLM menarasikan fakta tersebut tanpa menghitung sendiri.
3. Cek otomatis memastikan setiap angka di teks ada di fakta masukan. Jika tidak, dipakai templat.
4. Ringkasan disimpan dan dibuat ulang secara terjadwal atau saat data berubah, bukan setiap dashboard dibuka, supaya aman dari rate limit.

Secara istilah ini lebih tepat disebut ringkasan otomatis. Ia lebih dekat ke explainable AI jika fakta yang dikirim juga memuat faktor yang mendorong hasil forecasting DS. Ringkasan pengeluaran menunggu sumber data pengeluaran, yang belum ada.

### Evaluasi dan urutan pengerjaan asisten

Evaluasinya dibuat terukur supaya bisa masuk tabel README dan syarat Asah AI:

- Pemilihan fungsi: akurasi fungsi dan argumen pada 50 sampai 100 pertanyaan uji berlabel, dengan confusion matrix.
- Perbandingan router pada metrik yang sama: TF-IDF dengan logistic regression, embedding (side quest), dan LLM saja.
- Konsistensi ringkasan: persentase ringkasan yang lolos cek angka.

Urutan pengerjaan:

1. Kontrak fungsi dan endpoint baca bersama Full Stack.
2. Pertanyaan contoh berlabel.
3. Router baseline dan ekstraksi argumen.
4. Pagar pengaman, eksekutor, dan penyusun jawaban.
5. Endpoint asisten di layanan AI, lalu kotak chat di panel admin (Full Stack).
6. Ringkasan dashboard, lalu template briefing dan penjelasan anomali.
7. Evaluasi dan tabel README.

Pertanyaan yang masih terbuka untuk asisten ada di bagian Keputusan untuk didiskusikan.

## Pertimbangan fitur lainnya

Fitur di bawah ini belum masuk inti atau tambahan. Ketik cepat dan ekstraksi nota lama masih dipertimbangkan, sedangkan rekomendasi alat ditahan sampai ada keputusan katalog pelanggan.

### Ketik cepat (belum diputuskan)

Pegawai mengetik satu baris singkat untuk pelanggan yang datang langsung, misalnya "tenda 4 x1, sb x3, kompor x1", dan sistem mengubahnya menjadi daftar alat di draf pesanan.

- Memakai mesin yang sama dengan ekstraksi chat, jadi tidak perlu endpoint baru. Baris diurai dengan aturan, singkatan dikenali lewat daftar alias dari pegawai, dan nama lain dicocokkan ke katalog. LLM hanya dipanggil jika aturan gagal.
- Syarat sebelum diputuskan: ukur waktu memasukkan satu pesanan berisi sepuluh alat dengan tiga cara (menulis nota, form, ketik cepat) di skenario ramai. Kalau form dengan pencarian sambil mengetik sudah cukup cepat, fitur ini tidak perlu.
- Kebutuhan: daftar alias singkatan dari pegawai, dan kesepakatan dengan Full Stack soal tempat kotak ketik cepat di panel.

### Opsi fitur: ekstraksi nota lama (admin)

Fitur ini mengubah foto nota kertas lama menjadi draf pesanan historis, untuk memigrasikan catatan lama ke sistem baru. Statusnya opsi: dikerjakan setelah ekstraksi chat, jika waktu tersisa.

**Nilai dan alasan jadi opsi**

- Nilainya: memberi data historis untuk DS (alat terlaris, durasi sewa rata-rata, hari ramai) dan titik awal jejak audit di sistem baru.
- Alasan jadi opsi: bukan bantuan yang diminta toko, dipakai terutama saat migrasi, dan hasilnya bergantung pada kualitas tulisan di nota.

**Tahapan di dalam layanan**

1. Pegawai atau tim mengunggah foto nota lewat halaman impor di panel, satu nota per foto.
2. **Preprocessing gambar:** memperbaiki rotasi dan kontras, dan membatasi ukuran file (misalnya dengan Pillow atau OpenCV).
3. **Pembacaan multimodal:** model multimodal lewat API proprietary membaca gambar menjadi data terstruktur sesuai skema.
4. **Pencocokan ke katalog:** nama alat dicocokkan dengan modul yang sama seperti ekstraksi pesanan.
5. **Validasi:** tanggal harus masuk akal dan jumlah harus bilangan bulat positif.
6. **Verifikasi manusia:** draf tampil di halaman impor, pegawai memeriksa, lalu backend menyimpannya sebagai pesanan historis yang ditandai sebagai data impor. Statusnya ditentukan Full Stack.

**Draf kontrak: POST /ai/extract-receipt**

Request

| Field | Tipe | Wajib | Keterangan |
| --- | --- | --- | --- |
| request_id | string | ya | Id pelacakan, dibuat backend |
| image | file (JPEG atau PNG) | ya | Satu nota per foto, usulan maksimal 5 MB |

Response

| Field | Tipe | Keterangan |
| --- | --- | --- |
| request_id | string | Sama dengan request |
| customer_name | string atau null | Null jika tidak terbaca |
| pickup_date | date atau null | Tanggal ambil |
| return_date | date atau null | Tanggal kembali |
| items | array | Sama dengan /ai/extract-order: raw_name, quantity, matched_item_id, matched_item_name, match_score, needs_review, candidates |
| total_amount | integer atau null | Null jika nota tidak memuat total |
| flags | array of string | Kode: NAME_MISSING, DATE_UNCLEAR, IMAGE_UNREADABLE, ITEM_NOT_FOUND, LOW_CONFIDENCE |
| catalog_version | string | Versi katalog yang dipakai |
| model_version | string | Versi konfigurasi model |

Field mengikuti isi nota toko. Apakah nota memuat harga dan total belum diketahui, jadi total_amount dibuat opsional.

**Evaluasi untuk README**

- **Yang dibandingkan:** model multimodal langsung, dan OCR lokal (misalnya Tesseract atau PaddleOCR) yang dilanjutkan LLM teks. OCR lokal kemungkinan lemah pada tulisan tangan, jadi hasilnya perlu diuji.
- **Metrik:** akurasi per kolom (nama, tanggal, jumlah), jumlah nama alat yang salah dibaca, latensi, dan biaya per nota.
- **Data uji:** sampel nota nyata yang dilabeli manual, usulan 20 sampai 30 nota.

**Risiko dan syarat**

- **Kualitas tulisan:** nota ditulis pegawai, dan kualitas tulisannya belum diketahui. Uji pada sampel dulu sebelum memutuskan migrasi besar.
- **Privasi:** nota memuat nama pelanggan, dan foto dikirim ke API pihak ketiga. Perlu izin dan keputusan anonimisasi, misalnya menutup kolom nama sebelum diunggah.
- **Beban verifikasi:** sekitar 125 sampai 150 nota per periode ramai (estimasi), jadi migrasi penuh memakan waktu pegawai. Usulan: migrasi sampel beberapa periode ramai sesuai kebutuhan DS.

### Ditahan: rekomendasi alat untuk pelanggan

Fitur ini ditahan sampai ada keputusan apakah katalog pelanggan dibuat, karena scope sisi admin (inventori dan manajemen pesanan) sudah besar. Isinya dipertahankan di bawah supaya bisa dihidupkan lagi tanpa menulis ulang. Yang ikut ditahan:

- Konfigurasi LLM dengan katalog di prompt, untuk rekomendasi dan sebagai pembanding pencocokan nama alat.
- Tabel kebutuhan alat per orang dan 20 sampai 30 skenario dengan jawaban acuan dari pegawai toko.
- Evaluasi rekomendasi: baseline aturan dan LLM dengan katalog di prompt, diukur dengan precision dan recall jenis alat, selisih jumlah, alat di luar katalog (target nol), latensi, dan biaya.
- Pembatas laju dan batas panjang masukan, karena endpoint rekomendasi bisa dipanggil publik lewat website dan memakai API LLM.

Endpoint rekomendasi menyarankan daftar alat dari katalog toko berdasarkan form rencana pendakian. Inputnya statis, bukan chat. Daftar alat selalu dipilih dari katalog, dan LLM hanya menyusun penjelasan.

**Tahapan di dalam layanan**

1. **Baseline aturan:** tabel kebutuhan per orang dan per kelompok (misalnya sleeping bag per orang, tenda dengan kapasitas cukup, kompor per sekian orang), disusun bersama pegawai toko.
2. **Konfigurasi LLM:** katalog (id, nama, kapasitas, kategori) dimasukkan ke prompt, dan keluarannya dibatasi pada id yang ada di katalog.
3. **Validasi:** id di luar katalog ditolak, dan jumlah diperiksa kewajarannya.
4. **Penjelasan dan tips** disusun LLM. Saran di luar katalog (makanan, air, jas hujan) dipisah dan diberi label saran umum.
5. Setelah respons diterima, backend mengecek stok untuk tanggal yang dipilih pelanggan.

Rekomendasi perlengkapan yang keliru bisa berdampak ke pendaki. Respons selalu memuat keterangan bahwa ini saran umum, dan website mengarahkan pelanggan ke pegawai jika ragu.

**Draf kontrak: POST /ai/recommend-gear**

Request

| Field | Tipe | Wajib | Keterangan |
| --- | --- | --- | --- |
| request_id | string | ya | Id pelacakan, dibuat backend |
| trip_type | enum | ya | tektok atau camping |
| people | integer | ya | Jumlah orang, usulan 1 sampai 20 |
| nights | integer | ya | Jumlah malam, usulan 0 sampai 7. Isi 0 untuk tektok |
| cooking | boolean | tidak | Masak sendiri atau tidak |

Response

| Field | Tipe | Keterangan |
| --- | --- | --- |
| request_id | string | Sama dengan request |
| items | array | Tiap item: item_id, name, quantity, reason (satu kalimat) |
| explanation | string | Penjelasan singkat untuk pelanggan |
| general_advice | array | Saran di luar katalog, tiap butir diberi label saran umum |
| warnings | array of string | Kode, misalnya ITEM_OUTSIDE_CATALOG_REMOVED |
| config | string | rules atau llm, untuk membandingkan konfigurasi |
| catalog_version | string | Versi katalog yang dipakai |
| model_version | string | Versi konfigurasi model |

Contoh (id katalog hanya ilustrasi):

```json
{
  "request": {"request_id": "req-002", "trip_type": "camping", "people": 2, "nights": 2, "cooking": true},
  "response": {
    "request_id": "req-002",
    "items": [
      {"item_id": "tenda-2", "name": "Tenda kapasitas 2", "quantity": 1, "reason": "Cukup untuk 2 orang"},
      {"item_id": "sleeping-bag", "name": "Sleeping bag", "quantity": 2, "reason": "Satu per orang"},
      {"item_id": "matras", "name": "Matras", "quantity": 2, "reason": "Satu per orang"},
      {"item_id": "kompor", "name": "Kompor portabel", "quantity": 1, "reason": "Masak sendiri"},
      {"item_id": "nesting", "name": "Nesting", "quantity": 1, "reason": "Untuk memasak dan makan"}
    ],
    "explanation": "Untuk 2 orang camping 2 malam, perlengkapan tidur dan masak berikut cukup sebagai dasar.",
    "general_advice": [{"label": "saran umum", "text": "Bawa air dan jas hujan sendiri"}],
    "warnings": [],
    "config": "llm",
    "catalog_version": "v1",
    "model_version": "recommend-0.1"
  }
}
```

## Penanganan error dan kegagalan

Kalau layanan AI gagal, panel admin harus tetap bisa dipakai tanpa AI. Semua error memakai satu format:

```json
{"error": {"code": "LLM_TIMEOUT", "message": "API LLM tidak merespons", "request_id": "req-001"}}
```

| Kode | HTTP | Arti | Perilaku backend |
| --- | --- | --- | --- |
| INVALID_INPUT | 422 | Masukan tidak sesuai skema | Tampilkan pesan dan minta pengguna memperbaiki |
| TEXT_TOO_LONG | 413 | Teks melebihi batas | Panel meminta teks dipotong |
| RATE_LIMITED | 429 | Terlalu banyak permintaan | Coba lagi nanti, tampilkan pesan |
| LLM_TIMEOUT | 504 | API LLM tidak merespons dalam batas waktu | Satu kali percobaan ulang, lalu jalur manual |
| LLM_UNAVAILABLE | 503 | API LLM gagal atau kuota habis | Jalur manual |
| OUTPUT_INVALID | 502 | Keluaran LLM tidak sesuai skema setelah validasi | Satu kali percobaan ulang, lalu jalur manual |

**Jalur manual (fallback)**

- **Ekstraksi pesanan:** panel menampilkan form pesanan kosong dengan teks chat tetap terlihat, dan pegawai mengisi sendiri.
- **Asisten pegawai:** jawaban dibuat dari templat jika LLM gagal, dan asisten menjawab tidak tahu jika fungsi tidak mengembalikan data. Ringkasan dashboard memakai templat jika LLM gagal atau cek angka tidak lolos.

**Pengaman lain**

- Layanan AI hanya dipanggil backend dengan kunci X-API-Key dan memakai LLM berkuota, jadi perlu pembatas laju dan batas panjang masukan.
- Teks chat yang ditempel diperlakukan sebagai data, bukan perintah. LLM tidak diberi kemampuan menjalankan aksi, dan keluarannya hanya dibaca sebagai skema.
- Nilai batas waktu dan jumlah percobaan ulang ditentukan bersama Full Stack.

## Evaluasi dan README

Tiap fitur membandingkan minimal dua model atau konfigurasi dengan metrik yang sama, dan hasilnya masuk tabel perbandingan di README beserta alasan memilih yang terbaik.

| Fitur | Yang dibandingkan | Metrik | Data uji |
| --- | --- | --- | --- |
| Pencocokan nama alat (ekstraksi) | Fuzzy (baseline), model A, dan model B. Embedding sebagai side quest (ablasi). Lihat Pertimbangan model | Top-1 dan top-3 accuracy, latensi, biaya per permintaan | Pasangan nama mentah dan item katalog dari chat dan nota, diberi label oleh DS |
| Ekstraksi chat end-to-end | Satu konfigurasi prompt dan model dengan konfigurasi lain | Akurasi per kolom (nama, tanggal ambil, tanggal kembali, jumlah), latensi, biaya | Chat nyata yang dianonimkan |
| Asisten: pemilihan fungsi | TF-IDF dengan logistic regression, embedding (side quest), dan LLM saja | Akurasi fungsi dan argumen, confusion matrix | 50 sampai 100 pertanyaan uji berlabel |
| Asisten: ringkasan dashboard | Usulan: templat (baseline) dan LLM dengan cek angka | Persentase ringkasan yang lolos cek angka | Fakta terhitung dari DS untuk beberapa periode |

Data untuk melatih boleh dilengkapi data sintetis atau hasil LLM, tetapi pengujian memakai data nyata saja, supaya angkanya tidak menipu.

**Isi README (syarat Asah)**

- [ ] Masalah yang diselesaikan model.
- [ ] Tahapan preprocessing data sebelum dipakai model.
- [ ] Sumber setiap data, dataset, API, dan library yang dipakai.
- [ ] Tabel perbandingan minimal dua model atau konfigurasi dengan metrik yang sama, dan alasan memilih yang terbaik.
- [ ] Fitur generatif yang memakai API proprietary.
- [ ] REST API untuk serving model (FastAPI atau Flask) yang bisa diakses online oleh backend.

## Ketergantungan antar path

AI belum bisa melatih atau menguji apa pun sebelum tiga hal ini ada: daftar alat terstruktur (master data produk) dari Full Stack, skema data pesanan yang disepakati bertiga, dan dataset berlabel dari DS. Ketiganya perlu dibahas paling awal.

| Dari | Ke | Yang dibutuhkan | Untuk |
| --- | --- | --- | --- |
| Full Stack | AI | Daftar alat terstruktur lewat API (id, nama, kapasitas, kategori, harga) beserta versinya | Pencocokan nama alat |
| Full Stack | AI | Pemanggilan dengan request_id dan tanggal acuan (today) di tiap permintaan | Kontrak endpoint AI |
| Full Stack | Semua | Skema data pesanan: item, jumlah, tanggal ambil dan kembali, status, kode booking | AI, DS, dan panel memakai bentuk yang sama |
| AI | Full Stack | OpenAPI spec layanan AI, alamat layanan yang sudah di-deploy, dan daftar kode error | Backend memanggil layanan AI |
| DS | AI | Dataset pasangan nama mentah dan item katalog yang berlabel, data dictionary, dan pembagian data latih dan uji | Pemeringkat terlatih dan evaluasi pencocokan |
| Full Stack | AI | Endpoint baca read-only untuk tiap fungsi asisten | Asisten pegawai (tambahan) |
| DS | AI | Fakta terhitung untuk ringkasan: angka, tren, perbandingan, dan faktor | Ringkasan dashboard (tambahan) |
| Pegawai toko, lewat tim | AI | Tabel kebutuhan alat per orang dan 20 sampai 30 skenario dengan jawaban acuan | Baseline aturan dan evaluasi rekomendasi (ditahan) |

## Keputusan untuk didiskusikan

Butir **Tim** bisa diputuskan di rapat. Butir **Toko** dan **Mentor** menunggu jawaban dari luar tim.

- [ ] **Tim: Inti AI di MVP.** Ekstraksi chat jadi inti. Asisten pegawai menjadi fitur tambahan setelah fitur Full Stack dan ekstraksi chat selesai. Rekomendasi alat dan pencocokan lewat LLM dengan katalog di prompt ditahan sampai ada keputusan katalog pelanggan. Klasifikasi jenis pesan diturunkan menjadi opsional karena pegawai sudah bisa membaca pesannya.
- [ ] **Tim: Sumber daftar alat.** Diputuskan (2026-11-16): layanan AI yang mengambil daftar alat (master data produk) dari endpoint backend dan menyimpannya per versi, bukan backend yang mengirim daftar alat di tiap permintaan. Endpoint daftar alat dan penanda versinya perlu disepakati dengan Full Stack. Rincian mekanisme dan pilihan pembaruan cache ada di dokumen Mekanisme-AI-Mengambil-Daftar-Alat-dari-Backend.md.
- [ ] **Tim: Pemilik data label.** Siapa yang memberi label pasangan nama alat dan menyusun pertanyaan contoh berlabel untuk asisten: DS atau AI.
- [ ] **Tim: Batas teknis.** Batas waktu, jumlah percobaan ulang, pembatas laju, dan batas panjang teks, ditentukan bersama Full Stack.
- [ ] **Tim: Hosting layanan AI.** Hosting gratis mana yang dipakai, siapa yang meng-deploy, dan bagaimana menangani permintaan pertama yang lambat.
- [ ] **Tim: Log masukan dan keluaran.** Disimpan atau tidak, dan bagaimana dianonimkan, karena teks chat memuat nama dan nomor kontak pelanggan.
- [ ] **Tim: Opsi ekstraksi nota lama.** Dikerjakan setelah ekstraksi chat jika waktu tersisa, atau ditunda. Usulan: opsi, dimulai dari uji pada sampel nota.
- [ ] **Tim: Pertimbangan ketik cepat.** Belum diputuskan. Putuskan setelah mengukur waktu memasukkan satu pesanan dengan nota, form, dan ketik cepat, dan setelah ada daftar alias singkatan dari pegawai.
- [ ] **Tim: Pilihan model pencocokan nama alat.** Dipertimbangkan: fuzzy (baseline), model A, dan model B, dengan embedding sebagai side quest. Pencocokan lewat LLM dengan katalog di prompt ditahan. Usulan konfigurasi: parser aturan, model B sebagai pencocok, dan LLM gratis hanya untuk bagian yang tidak terbaca. Belum diputuskan.
- [ ] **Tim: Fitur asisten pegawai.** Kontrak fungsi dan endpoint baca disepakati dengan Full Stack. Full Stack belum punya item untuk endpoint baca, kotak chat, dan panel Ringkasan, jadi perlu ditambahkan. Estimasi work item AI-20 sampai AI-30 diisi pemilik dan belum masuk hitungan kapasitas. Label tetap Tambahan atau naik jadi Wajib dibahas dengan leader.
- [ ] **Tim: Ringkasan pengeluaran.** Menunggu keputusan DS soal sumber data pengeluaran.
- [ ] **Tim: Rekomendasi alat dan LLM dengan katalog di prompt.** Ditahan sampai diputuskan apakah katalog pelanggan dibuat. Isinya tetap disimpan di bagian Ditahan.
- [ ] **Toko: Kebutuhan rekomendasi (ditahan).** Apakah pelanggan sering menanyakan "bawa apa saja" ke pegawai. Jika tidak, fitur ini lebih bernilai sebagai demo daripada kebutuhan.
- [ ] **Toko: Bantuan pegawai (ditahan, untuk rekomendasi alat).** Apakah pegawai bersedia membantu menyusun tabel kebutuhan alat per orang dan jawaban acuan untuk skenario.
- [ ] **Toko: Daftar alat.** Daftar alat, kategori, kapasitas, dan harga per hari sewa.
- [ ] **Toko: Nota lama.** Izin memotret nota dan memprosesnya lewat API pihak ketiga, apakah nota memuat harga dan total, dan berapa lama nota disimpan.
- [ ] **MENUNGGU FORMAT PESANAN WHATSAPP** untuk kemudahan ekstraksi pesanan menjadi entry booking baru.
- [ ] **Mentor: Rubrik model.** Apakah konfigurasi prompt LLM dihitung sebagai "model atau konfigurasi" yang disesuaikan dengan data DS, atau harus ada model yang dilatih sendiri. Pemeringkat pencocokan nama alat dan router asisten adalah opsi yang terlatih.
- [ ] **Mentor: Fitur asisten.** Belum dikonfirmasi apakah asisten dengan router dan fungsi diterima sebagai fitur AI tambahan.

## Di luar scope AI untuk MVP

- **Bot dan integrasi WhatsApp API pada nomor produksi:** biaya dan syaratnya belum jelas. Layanan AI hanya menerima teks, jadi kanal WhatsApp bisa dipasang belakangan tanpa mengubah intinya.
- **Chatbot di website:** input pelanggan sengaja statis (form), bukan chat.
- **Klasifikasi jenis pesan:** opsional dan diturunkan, kecuali ada kebutuhan yang jelas.
- **RAG tanya jawab katalog dan syarat sewa:** nilai tambah dari checklist, dikerjakan jika waktu tersisa.
- **Rekomendasi berbasis riwayat sewa:** menunggu nota historis yang didigitalkan.
- **Pembacaan foto nota (multimodal):** menjadi opsi fitur di sisi admin (lihat bagian Opsi fitur), bukan inti MVP.
- **Stok, hari sewa, harga, dan status pesanan:** dihitung backend, bukan AI.
- Rekomendasi alat untuk pelanggan dan pencocokan lewat LLM dengan katalog di prompt: ditahan sampai ada keputusan katalog pelanggan (lihat bagian Ditahan).
