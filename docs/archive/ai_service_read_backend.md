# Mekanisme AI Service Mengambil Daftar Alat dari Backend

> **Diperbarui 2026-11-23: bagian 1 sampai 7 digantikan untuk ekstraksi chat.** Kontrak 0.2.0 mengirim `catalog` dan `catalog_version` di tiap request `POST /v1/extract-order`, jadi layanan AI tidak menarik, tidak meng-cache, dan tidak memperbarui daftar alat. Opsi pembaruan cache A sampai D dan kode `CATALOG_UNAVAILABLE` tidak diperlukan. Identitas katalog di sisi AI adalah hash isi yang dihitung sendiri, bukan `catalog_version`. Lihat `draft_doc_for_ai.md` dan `docs/chat_extraction/experiment_sheet.md` bagian 3.4. **Bagian 8 (asisten pegawai) masih berlaku** untuk data jawaban yang harus diambil dari endpoint baca backend. Isi di bawah dibiarkan sebagai arsip.

Dokumen ini bahan diskusi dengan Full Stack (FS). Isinya cara layanan AI mengambil daftar alat (master data produk) dari backend, pilihan cara memperbarui salinannya, dan apa yang perlu diminta dari FS.

Status: usulan dari sisi AI Engineering, belum disepakati dengan FS. Dokumen induknya adalah "draft_doc_for_ai.md" perihal rencana implementasi AI. Dibuat 2026-11-16.

## 1. Ringkasan

- **Sudah diputuskan (2026-11-16):** layanan AI yang mengambil daftar alat dari endpoint backend dan menyimpannya per versi. Backend tidak mengirim seluruh daftar di tiap request.
- **Akibatnya:** AI perlu memanggil backend (arah baru), dan FS perlu menyediakan satu endpoint baca untuk daftar alat.
- **Belum diputuskan:** cara AI tahu bahwa daftar sudah berubah (bagian 5), dan detail isi endpoint (bagian 6).

## 2. Konteks singkat

Pelanggan menulis nama alat bebas di chat ("tenda kap 4", "carrier 60L"). Sistem hanya mengenal item resmi di master data toko. Layanan AI memakai daftar alat itu untuk:
1. **Pencocokan nama alat** pada ekstraksi chat: mengubah "tenda kap 4" menjadi item resmi `tenda-4`, beserta skor keyakinan.
2. **Asisten pegawai:** nama alat yang diketik pegawai dicocokkan ke item yang sama sebelum fungsi baca dipanggil.
3. **Data latih dan uji** Model A dan B (berupa snapshot dari FS atau DS, bukan dari endpoint langsung).

**Yang dicocokkan hanya nama resmi, bukan ketersediaan.** Pertanyaan yang dijawab AI adalah "barang dengan nama ini terdata di sistem atau tidak". Cek stok, hari sewa, dan harga tetap sepenuhnya urusan backend, sesudah draf pesanan dibuat. Alasannya: stok berubah terus sehingga tidak bisa disimpan per versi, dan satu sumber kebenaran untuk stok lebih aman.

## 3. Arah panggilan

```text
Sekarang : Backend (client) --HTTP--> Layanan AI (server)   POST /ai/extract-order
Tambahan : Layanan AI (client) --HTTP--> Backend (server)   GET daftar alat
```

Mekanismenya sama persis dengan backend memanggil AI, hanya arahnya dibalik. Layanan AI tetap tidak menyentuh database dan tidak menulis apa pun ke backend.

AI membutuhkan tiga komponen:

| Komponen | Arti |
| --- | --- |
| Klien HTTP | Cara AI "bertanya" ke backend: "kirim daftar alat terbaru" |
| Cache | Salinan daftar di memori AI, beserta hasil olahannya (nama ternormalisasi, matriks TF-IDF atau embedding), supaya tidak bertanya dan menghitung ulang di tiap chat |
| Aturan pembaruan | Kapan salinan dianggap usang dan AI perlu bertanya lagi (bagian 5) |

## 4. Alur

```mermaid
flowchart TD
  A["Backend kirim request<br/>teks + tanggal + versi daftar (mis. v4)"] --> B{"Cache AI ada<br/>dan versinya sama?"}
  B -- "ya" --> G
  B -- "tidak" --> C["AI memanggil endpoint<br/>daftar alat di backend"]
  C --> D{"Panggilan berhasil?"}
  D -- "ya" --> E["Simpan daftar baru<br/>dan hasil olahan (TF-IDF, embedding)"]
  E --> G["Cocokkan nama alat<br/>memakai cache"]
  D -- "tidak" --> F{"Ada cache lama?"}
  F -- "ya" --> H["Pakai cache lama<br/>tandai daftar mungkin usang"]
  H --> G
  F -- "tidak" --> I["Kembalikan error khusus<br/>(mis. CATALOG_UNAVAILABLE, nama usulan)"]
  I --> J["Backend beralih ke form manual"]
  G --> K["Respons ke backend<br/>catalog_version = versi yang dipakai"]
```

Diagram ini menggambarkan opsi A di bagian 5 (versi di request). Opsi lain hanya mengganti kotak pertama dan kotak keputusan "versinya sama?".

Tiga situasi yang tercakup:
1. **Cache kosong** (AI baru menyala atau baru bangun dari tidur di hosting): AI mengambil daftar dulu, jadi request pertama lebih lambat.
2. **Daftar tidak berubah:** AI langsung memakai cache tanpa memanggil backend.
3. **Backend gagal dihubungi:** pakai cache lama dan beri tanda usang. Kalau cache juga kosong, AI mengembalikan error khusus dan backend beralih ke form manual.

## 5. Pilihan aturan pembaruan cache

Pertanyaannya: bagaimana AI tahu daftar sudah berubah? Hanya backend yang tahu, karena dia yang memegang database.

Analogi: backend punya daftar harga toko yang kadang direvisi, AI menyimpan fotokopinya. Pilihan di bawah adalah cara AI tahu bahwa fotokopinya sudah ketinggalan edisi.

| Opsi | Cara kerja | Payload request ekstraksi berubah? | Tambahan panggilan | Kelebihan | Kekurangan |
| --- | --- | --- | --- | --- | --- |
| A. Versi di request | Backend menyertakan versi daftar saat ini di tiap request ke AI. AI membandingkan dengan versi cache, dan hanya mengambil ulang jika beda | **Ya**, satu field baru di request | Tidak ada, kecuali saat versi berubah | Hemat, selalu terbaru, tidak ada polling | Mengubah kontrak, backend harus selalu mengisi versi |
| B. AI menanyakan versi tiap request | AI bertanya ke backend "versi sekarang berapa?" di tiap request, lalu membandingkan dengan cache | **Tidak** | Satu panggilan ringan per request | Kontrak request tidak berubah, AI mandiri | Menambah satu bolak-balik jaringan, memakai sisa batas 10 detik |
| B2. Permintaan bersyarat (ETag) | AI memanggil GET daftar alat dengan membawa versi yang dimilikinya. Jika sama, backend membalas "tidak berubah" tanpa isi (HTTP 304). Jika beda, backend mengirim daftar baru | **Tidak** | Satu panggilan per request, tapi isinya kecil kalau tidak berubah | Memakai mekanisme HTTP standar, satu endpoint untuk dua kebutuhan | Backend tetap membangun isi daftar tiap kali (murah untuk puluhan item). Perlu dicek bagaimana FS menghasilkan versinya |
| C. Berdasarkan waktu | AI mengambil ulang tiap N menit, apa pun yang terjadi | Tidak | Satu panggilan per N menit | Paling sederhana | Daftar bisa usang sampai jadwal berikutnya, dan ada panggilan yang sia-sia |
| D. Sinyal dari backend | Backend memberi tahu AI saat daftar berubah (AI menyediakan endpoint penerima sinyal) | Tidak, tapi AI punya endpoint baru | Hanya saat ada perubahan | Pembaruan cepat dan hemat | Sinyal bisa gagal (AI sedang tidur atau mati), butuh jalur baru dari backend ke AI |

Catatan penting: **hanya opsi A yang mengubah payload request ekstraksi.** Opsi B, B2, C, dan D tidak mengubahnya. Semua opsi tetap butuh endpoint GET daftar alat di backend (bagian 6).

**Usulan awal (belum disepakati):** A, atau B2 bila FS keberatan mengubah request. Opsi C bisa dipasang sebagai jaring pengaman tambahan, mis. tetap mengambil ulang jika cache lebih tua dari batas tertentu. Mana yang dipilih bergantung pada kemudahan di sisi FS.

## 6. Yang diminta dari FS

### 6.1 Endpoint baru: GET daftar alat

| Hal | Usulan |
| --- | --- |
| Method dan path | GET, path ditentukan FS (contoh: `/internal/catalog`) |
| Akses | Hanya untuk layanan AI, dilindungi `X-API-Key` yang berbeda dari login admin |
| Isi per item | id, nama, kapasitas, kategori, harga, status aktif. Alias jika ada |
| Isi tingkat atas | daftar item dan versi daftar |
| Data yang tidak boleh ada | Data pelanggan, data pesanan, stok |
| Sifat | Read-only |

### 6.2 Versi daftar alat

Versi hanya label kecil, bukan isi daftar. Pilihan: angka yang naik tiap daftar berubah, hash isi daftar, atau cap waktu perubahan terakhir. Yang penting berubah setiap kali ada item yang ditambah, diubah, atau dinonaktifkan.

### 6.3 Perubahan kontrak ekstraksi (hanya jika memilih opsi A)

Request `POST /ai/extract-order` saat ini berisi `request_id`, `text`, dan `today`. Ditambah satu field: versi daftar alat (nama usulan: `catalog_version`). Respons sudah punya `catalog_version` yang berarti versi daftar yang dipakai AI untuk hasil itu.

### 6.4 Kesepakatan lain

- Item nonaktif ikut dikirim atau tidak. Usulan: hanya item aktif.
- Siapa yang merawat alias nama alat, karena alias sangat membantu pencocokan tapi menambah scope admin.
- Batas waktu panggilan dan perilaku saat backend lambat. Seluruh alur ekstraksi dibatasi 10 detik oleh backend, termasuk panggilan AI ke backend.

## 7. Penanganan kegagalan

| Kondisi | Perilaku AI |
| --- | --- |
| Backend gagal, cache ada | Pakai cache lama, hasil ditandai "daftar mungkin usang" |
| Backend gagal, cache kosong | Kembalikan error khusus (nama usulan `CATALOG_UNAVAILABLE`), backend beralih ke form manual |
| Backend lambat | Batas waktu pendek (usulan beberapa detik), lalu diperlakukan sebagai gagal |
| AI baru bangun | Cache kosong, ambil daftar dulu. Request pertama lebih lambat |

Prinsip tetap: panel admin harus tetap bisa dipakai tanpa AI.

## 8. Asisten pegawai juga memanggil backend

Gambaran besar, belum detail. Kontrak asisten belum ada dan akan dibuat bersama FS setelah daftar fungsinya disepakati.

### 8.1 Apa yang dipakai bersama dan apa yang berbeda

| | Daftar alat | Data untuk menjawab pertanyaan |
| --- | --- | --- |
| Dipakai oleh | Ekstraksi chat dan asisten | Asisten saja |
| Untuk apa | Mencocokkan nama alat yang diketik pegawai ke item resmi | Mengambil angka dan catatan yang ditanyakan pegawai (stok, pesanan, kondisi alat) |
| Di-cache AI | Ya, per versi (bagian 5) | **Tidak**, datanya berubah terus. Cache bisa membuat jawaban stok sudah usang |
| Sumber di backend | Endpoint GET daftar alat | Satu endpoint GET read-only untuk tiap fungsi |

Sisi AI cukup membuat **satu klien baca backend** yang dipakai kedua kebutuhan itu.

### 8.2 Alur menjawab satu pertanyaan pegawai

```mermaid
flowchart TD
  A["Pegawai mengetik pertanyaan<br/>di kotak chat panel admin"] --> B["Backend cek login<br/>dan teruskan ke layanan AI"]
  B --> C["AI: router memilih fungsi<br/>dan mengambil argumen (tanggal, alat)"]
  C --> D["AI: nama alat dicocokkan<br/>ke daftar alat di cache"]
  D --> E{"Fungsi ada di<br/>daftar yang diizinkan?"}
  E -- "tidak" --> X["Tolak: di luar kemampuan asisten"]
  E -- "ya" --> F["AI memanggil endpoint baca backend<br/>untuk fungsi itu"]
  F --> G["Backend membaca database<br/>dan membalas data"]
  G --> H{"Data berhasil diambil?"}
  H -- "tidak" --> Y["Jawab: data belum bisa diambil<br/>(tidak mengarang)"]
  H -- "ya" --> I["AI: LLM menyusun kalimat<br/>dari data (cadangan: templat)"]
  I --> J["Backend meneruskan jawaban<br/>ke panel admin"]
  J --> K["Pegawai membaca jawaban"]
  style F fill:#e7f1fb,stroke:#2563eb
  style G fill:#e7f1fb,stroke:#2563eb
  style X fill:#fbebeb,stroke:#dc2626
  style Y fill:#f9eeda,stroke:#d97706
```

Dua hal yang berbeda dari ekstraksi chat: AI memanggil backend **setiap kali** ada pertanyaan (tanpa cache untuk datanya), dan LLM hanya menyusun kalimat dari data yang dikembalikan, tidak menghitung atau mengarang.

### 8.3 Fungsi dan endpoint baca

Setiap fungsi di daftar asisten dipetakan ke satu endpoint baca di backend. Daftar fungsi di draf saat ini (masih usulan):

| Fungsi | Pertanyaan contoh | Endpoint baca di backend |
| --- | --- | --- |
| `cari_stok` | "Sisa tenda 4 untuk tanggal 20-22?" | Satu endpoint GET |
| `rekap_harian` | "Rekap pesanan hari ini" | Satu endpoint GET |
| `cari_pesanan` | "Pesanan atas nama ... yang belum diambil" | Satu endpoint GET |
| `daftar_anomali` | "Ada anomali stok?" | Satu endpoint GET (deteksi anomali tetap aturan di backend) |
| `kondisi_alat` | "Alat apa yang sering rusak?" | Satu endpoint GET |
| `ringkasan_data` | "Ringkas penyewaan minggu ini" | Satu endpoint GET, memakai fakta terhitung DS atau backend |

Nama endpoint, parameter, dan bentuk respons ditentukan bersama FS.

### 8.4 Aturan untuk semua panggilan asisten ke backend

- **Hanya baca.** Asisten tidak mengubah data (status, stok). Semua endpoint GET.
- **Hanya fungsi dalam daftar.** Pagar pengaman di AI menolak panggilan di luar daftar fungsi.
- **Data seminimal mungkin.** Respons tidak membawa nama pelanggan atau nomor WhatsApp. Kalau pertanyaan memang butuh identitas, perlu dibahas dulu apakah boleh.
- **Batas jumlah data.** Endpoint membatasi jumlah baris dan rentang tanggal supaya respons tidak membengkak dan tidak melewati batas waktu.
- **Gagal berarti terus terang.** Jika backend gagal atau lambat, asisten menjawab bahwa data belum bisa diambil. Jika LLM yang gagal, jawaban memakai templat dari data yang sudah ada.
- **Tanpa cache untuk data.** Tiap pertanyaan memanggil backend lagi.

### 8.5 Yang perlu disepakati dengan FS (khusus asisten)

- Daftar fungsi final dan endpoint baca untuk tiap fungsi.
- Siapa yang menjadi pemanggil di mata backend: AI memakai kunci layanan (`X-API-Key`) saja karena backend sudah memeriksa login pegawai sebelum meneruskan, atau backend ikut meneruskan identitas pegawai. Usulan awal: kunci layanan saja, karena akses asisten sama untuk semua pegawai.
- Apakah satu pertanyaan boleh memanggil lebih dari satu fungsi, atau satu fungsi per pertanyaan untuk MVP. Usulan awal: satu fungsi per pertanyaan.
- Batas jumlah baris dan rentang tanggal per endpoint.
- Request asisten ikut membawa versi daftar alat bila opsi A (versi di request) dipilih.

## 9. Keamanan

- Kredensial baru untuk arah AI ke backend, disimpan di `.env` AI, tidak pernah di-commit.
- Endpoint hanya mengembalikan data produk. Tidak ada nama pelanggan atau nomor WhatsApp.
- Layanan AI tidak menulis ke backend dan tidak menyentuh database.

## 10. Pertanyaan untuk FS

- [ ] Backend setuju menyediakan endpoint GET daftar alat? Path dan isi per item?
- [ ] Opsi pembaruan mana yang paling mudah untuk FS: A (versi di request), B atau B2 (AI menanyakan versi), C (waktu), atau D (sinyal)?
- [ ] Versi daftar berupa apa (angka, hash, atau cap waktu) dan bisa dihitung dengan murah?
- [ ] Item nonaktif ikut dikirim atau tidak?
- [ ] Alias nama alat disimpan di mana dan siapa yang merawat?
- [ ] Kredensial untuk panggilan AI ke backend: nama header dan cara pengelolaannya?
- [ ] Perkiraan jumlah item di master data (puluhan, ratusan)?
- [ ] Asisten pegawai: daftar fungsi dan endpoint baca, pemanggil di mata backend (kunci layanan atau identitas pegawai), serta batas jumlah baris (bagian 8.5)?

## 11. Langkah berikutnya

1. Diskusi dengan FS untuk memilih opsi pembaruan dan mengisi pertanyaan di bagian 10.
2. Setelah disepakati, perbarui kontrak API (endpoint daftar alat dan, jika perlu, field di request ekstraksi).
3. AI membuat klien baca backend dengan sumber daftar alat tiruan (file contoh) lewat pengaturan, supaya pengembangan tidak menunggu endpoint FS selesai.
4. Perbarui dokumen "Draf Implementasi AI di MVP" sesuai hasil diskusi.
