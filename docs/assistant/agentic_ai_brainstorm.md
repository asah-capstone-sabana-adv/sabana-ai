# AI Assistant untuk Pegawai dan Rancangan Layanan AI

Dibuat 2026-11-23 sebagai brainstorming, diperbarui 2026-11-29 menjadi rancangan. Penyusun: AI Engineering.

Dokumen ini menyatukan tiga hal: rancangan asisten pegawai (dipindahkan dan diperbarui dari bagian "Fitur tambahan: AI assistant untuk pegawai" di `docs/draft_doc_for_ai.md`), keputusan desain layanan AI yang berkaitan (pemakaian LLM di ekstraksi chat, gerbang LLM bersama, hosting), dan pertanyaan yang masih terbuka.

Status setiap butir:
- **Diputuskan (AI):** keputusan di sisi layanan AI, tidak mengubah kontrak dengan tim lain.
- **Usulan:** butuh kesepakatan Full Stack (FS), Data Science (DS), atau mentor.
- **Bila waktu cukup:** tidak termasuk MVP.

Angka yang belum diukur ditandai **(perkiraan)**; fakta luar yang perlu dicek ulang ditandai **(cek)**.

---

## 1. Ringkasan

- **Asisten pegawai menjawab pertanyaan data operasional** ("tenda 4 orang ready berapa", "rekap hari ini") dan menulis ringkasan dashboard. Asisten hanya membaca; tidak ada aksi tulis.
- **Bentuknya agen terbatas:** router terlatih memilih satu dari enam fungsi, data diambil lewat endpoint baca FS, dan LLM hanya menyusun kalimat dari data itu. Jika LLM gagal, jawaban dari templat.
- **Satu gerbang LLM untuk semua fitur.** Ekstraksi chat dan asisten memakai modul yang sama: ember RPM/TPM/RPD, semaphore, retry berbatas tenggat, dan pencatatan pemakaian (metering).
- **Di ekstraksi chat, LLM hanya untuk chat bebas** yang gagal dibaca parser aturan (sekitar sepertiga chat). Barang yang ragu tetap ke pegawai.
- **Tidak ada modul RAG, semantic cache, atau vector database di MVP.** Data diambil lewat fungsi baca dengan query pasti, bukan pencarian kemiripan.
- **Layanan AI tetap tanpa database.** Riwayat pertanyaan untuk melatih router ditulis backend FS ke database bersama. Metering tetap di dalam layanan AI.
- **Yang dibutuhkan dari tim:** endpoint baca untuk enam fungsi, kotak chat dan panel ringkasan (FS); fakta terhitung untuk ringkasan dan satu tabel riwayat pertanyaan (DS); konfirmasi rubrik (mentor). Rinciannya di bagian 12.

---

## 2. Bentuk: agen terbatas

Asisten di rencana awal sudah setengah agentik: router memilih fungsi, eksekutor memanggil endpoint baca, LLM menyusun jawaban.

| | Rancangan ini | Agen penuh |
| --- | --- | --- |
| Langkah | Satu pertanyaan, satu fungsi | Beberapa langkah berantai, LLM memutuskan sendiri |
| Pemilih alat | Router terlatih (TF-IDF + regresi logistik) | LLM |
| Aksi | Hanya membaca | Bisa menulis (ubah pesanan atau stok) |
| Dapat diuji | Ya (akurasi fungsi, confusion matrix) | Sulit |

Alasan tidak memakai agen penuh:
- **Kuota LLM gratis.** Satu permintaan agen bisa 4 sampai 6 panggilan LLM.
- **Batas waktu backend.** Rantai beberapa panggilan LLM akan sering mendekati batas.
- **Keamanan.** Teks dari pengguna adalah masukan tidak dipercaya (prompt injection). Alat hanya baca dan daftar putih menutup sebagian besar risiko.
- **Evaluasi.** Rantai keputusan sulit diukur; satu pemilihan fungsi mudah diukur dan masuk tabel README.

Prinsip yang dipegang:
1. Router terlatih memilih fungsi.
2. Semua fungsi hanya membaca.
3. Keluaran berupa jawaban atau draf; pegawai yang bertindak.
4. LLM hanya menyusun kalimat dari data hasil fungsi (*grounding*). Jika LLM gagal, jawaban dari templat.

---

## 3. Layanan AI secara keseluruhan

### 3.1 Peta

```mermaid
flowchart LR
  BE["Backend FS"]
  EX["Ekstraksi chat<br/>parser aturan + matcher (Model B)"]
  AS["Asisten pegawai<br/>router, argumen, policy engine,<br/>penyusun jawaban"]
  GW["Gerbang LLM<br/>ember RPM/TPM/RPD per fitur,<br/>semaphore 3, retry, metering"]
  LLM["Penyedia LLM free tier<br/>(Cloudflare Workers AI<br/>atau Gemini API)"]
  BE -- "POST /v1/extract-order" --> EX
  BE -- "endpoint asisten<br/>(kontrak belum dibuat)" --> AS
  AS -- "endpoint baca read-only" --> BE
  EX -- "hanya chat bebas" --> GW
  AS -- "menyusun kalimat" --> GW
  GW --> LLM
  classDef ai fill:#e7f1fb,stroke:#2563eb,stroke-width:2px
  classDef ext fill:#fff,stroke:#6b7280,stroke-dasharray:4 3
  class EX,AS,GW ai
  class LLM ext
```

Layanan AI dipanggil hanya oleh backend FS, tidak menyentuh database, dan tidak menyimpan keadaan antar request selain artefak model yang dimuat saat start.

Kondisi ekstraksi saat ini (sudah berjalan, tanpa LLM): parser aturan membaca chat format toko, matcher Model B memberi skor tiap baris barang, lalu keputusan otomatis (skor ≥ 0,90), review dengan tiga kandidat (≥ 0,30), atau tidak ditemukan. Di data uji, sekitar 60% baris barang otomatis, 31% review, dan 9% ditolak. **Celah terbesar adalah parsing:** chat bebas, sekitar sepertiga chat di data DS, menghasilkan daftar barang kosong.

### 3.2 Ekstraksi chat dengan LLM

| Keputusan | Status |
| --- | --- |
| LLM hanya dipakai bila **parser aturan gagal** (chat bebas: barang kosong, nama atau tanggal tidak terbaca). LLM mengeluarkan nama, tanggal, serta daftar nama barang mentah dan jumlah; hasilnya tetap dicocokkan oleh matcher lokal. Katalog tidak dikirim ke LLM | Diputuskan (AI) |
| Barang ragu (review) **tidak** dikirim ke LLM; tetap ke pegawai dengan tiga kandidat. Sebagian besar kasus review memang ambigu ("SB", "tenda 4 orang"), sehingga LLM pun tidak bisa memastikan | Diputuskan (AI) |
| Bila kuota LLM habis (ember kosong), **langsung** kembalikan hasil parser lokal dengan penanda, tanpa menunggu LLM | Diputuskan (AI); bentuk penandanya usulan (bagian 13) |
| **Nomor telepon disamarkan** sebelum chat dikirim ke LLM; telepon diisi pegawai | Diputuskan (AI) |
| Manfaat LLM diukur dengan set kecil chat bebas berlabel, terpisah dari data uji yang sudah dipakai | Diputuskan (AI) |

Keluaran LLM divalidasi keras terhadap skema JSON; keluaran yang tidak sesuai dibuang dan draf kembali ke hasil lokal. Teks chat diperlakukan sebagai data, bukan instruksi.

### 3.3 Gerbang LLM bersama

Satu modul (rencana `app/services/llm.py`) dipakai ekstraksi dan asisten:

```
cek ember (boleh memanggil?) → panggil LLM → catat pemakaian (metering) → koreksi ember dengan pemakaian asli
```

- **Tiga ember:** RPM, TPM, dan RPD. Panggilan jalan bila ketiganya cukup. Sebelum memanggil, ember memakai perkiraan token; setelah respons, dikoreksi dengan angka `usage` dari penyedia.
- **Jatah per fitur**, supaya asisten tidak menghabiskan kuota ekstraksi. Perhitungan awal mengasumsikan asisten memakai 40% kuota **(perkiraan)**; angka akhirnya dari metering.
- **Tanpa antre.** Bila ember kosong, fitur turun ke jalur tanpa LLM (hasil lokal untuk ekstraksi, templat untuk asisten).
- **Semaphore 3** panggilan bersamaan.
- **Retry** hanya untuk galat sementara (429, 5xx, putus koneksi), menghormati `Retry-After`, dan hanya bila sisa tenggat cukup. Tenggat jalur LLM ekstraksi 15-20 detik (batas backend 25 detik); timeout per panggilan sekitar 8 detik.
- **Model cadangan berurutan** (utama gagal, lalu cadangan), bukan round robin. Nama model dan penyedia lewat variabel env.

**Metering dan rate limiting adalah pasangan.** Rate limiting menjaga sebelum panggilan ("boleh memanggil sekarang?"); metering mencatat sesudahnya ("sudah pakai berapa, fitur mana paling boros, apakah LLM membantu?"). Satu catatan per panggilan: `request_id`, fitur, model, token masuk dan keluar, latensi, jumlah retry, status, dan jalur yang melayani. **Tanpa isi chat atau jawaban.** Metering juga dipakai untuk menentukan ukuran ember dan membangun ulang hitungan RPD setelah layanan restart.

**Metering hanya untuk layanan AI**, dipakai berdampingan dengan ember di gerbang LLM, dan **tidak disimpan di database bersama**. Catatannya berupa log terstruktur di host layanan AI. Konsekuensinya: hitungan RPD hanya bisa dibangun ulang bila berkas log bertahan saat restart (disk Pi bertahan; disk Render free tier hilang saat restart atau redeploy **(cek)**). Bila hilang, ember RPD dimulai secara konservatif atau diselaraskan dengan header sisa kuota dari penyedia bila tersedia **(cek per penyedia)**.

### 3.4 Penyedia LLM

Kandidat dari perhitungan kuota skenario terburuk (2.000 token masuk dan 300 token keluar per pertanyaan, 100 pertanyaan per hari, asisten 40% kuota). Semua angka adalah estimasi; kualitas belum diuji di data Sabana.

| Penyedia | Kandidat utama | Pembanding | Hambatan kuota |
| --- | --- | --- | --- |
| Cloudflare Workers AI | `qwen3-30b-a3b-fp8`, `gemma-4-26b-a4b-it` | `llama-3.1-8b-instruct-fp8-fast` | neuron harian (10.000 per hari) |
| Gemini API free tier | Gemma 4 26B, Gemini 3.5 Flash Lite | Gemini Flash generasi atas (20 permintaan per hari, hanya pembanding kualitas) | TPM (Gemma) atau RPD (Flash Lite) |

Urutan uji: cek dukungan prompt sistem, keluaran JSON, dan cara mematikan mode thinking; siapkan 20-30 pertanyaan uji dengan data fungsi contoh; ukur token asli, latensi, kegagalan format, dan kesetiaan pada data; lalu tetapkan model utama dan cadangan.

### 3.5 Hosting

| Keputusan | Status |
| --- | --- |
| Layanan AI dipakai **untuk demo**, jadi hosting gratis cukup | Diputuskan (AI) |
| Bila di Render free tier, **cold start diterima**. Layanan dibangunkan beberapa menit sebelum demo, karena bangun dari tidur bisa melewati timeout 25 detik backend **(cek)** | Diputuskan (AI) |
| Opsi Raspberry Pi lewat Cloudflare Tunnel atau Tailscale masih dipertimbangkan; pengurusnya sisi AI | Terbuka |
| LLM tidak dijalankan di host sendiri; lewat API penyedia | Diputuskan (AI) |

Apa pun pilihannya, panel admin harus tetap bisa dipakai saat layanan AI mati: form kosong dengan pesan "AI tidak tersedia", bukan data karangan.

### 3.6 Keamanan bila di-host sendiri (Raspberry Pi)

Cloudflare Tunnel atau Tailscale Funnel hanya mengamankan **jalur masuk**: tidak ada port terbuka di router rumah, IP rumah tersembunyi, dan koneksi dari internet memakai HTTPS. Lapisan lain tetap tanggung jawab layanan dan host (*defense in depth*). Tidak ada satu "mesin keamanan"; yang dibutuhkan adalah beberapa lapisan kecil.

| Lapisan | Yang tidak ditangani tunnel | Kondisi sekarang | Usulan |
| --- | --- | --- | --- |
| Autentikasi pemanggil | Tunnel meneruskan siapa pun yang tahu URL-nya | `X-API-Key` minimal 32 karakter, dibandingkan dengan `secrets.compare_digest` | Pertahankan; opsional lapisan kedua (service token Cloudflare Access) **(cek)**; siapkan cara rotasi kunci |
| Halaman dokumentasi API | `/docs`, `/redoc`, `/openapi.json` terbuka untuk publik | Terbuka (bawaan FastAPI) | Matikan di produksi lewat variabel env |
| Pembatasan laju dan ukuran request | Kunci yang bocor bisa dipakai menghabiskan kuota LLM (*denial of wallet*) | Batas teks 8.000 karakter; belum ada batas laju | Batas laju per menit di aplikasi atau aturan di Cloudflare; batas ukuran body |
| Rahasia (kunci API, kunci LLM) | Tunnel tidak menyimpan rahasia aplikasi | Lewat variabel env | Berkas `.env` hanya bisa dibaca pemilik, tidak masuk image atau repo |
| Kontainer | Tunnel tidak membatasi isi kontainer | Pengguna non-root | Filesystem read-only, buang capability, `no-new-privileges`, batas memori dan CPU |
| Jaringan rumah | Perangkat lain di jaringan rumah tetap bisa menjangkau Pi | Belum diatur | Port hanya untuk `127.0.0.1` atau jaringan internal Docker; Pi di jaringan tamu bila bisa |
| Host | Tunnel tidak memperbarui atau mengunci sistem operasi | Belum diatur | SSH hanya dengan kunci, firewall tolak semua koneksi masuk, pembaruan keamanan otomatis |
| Isi trafik di penyedia tunnel | Cloudflare membuka TLS di server mereka, jadi isi chat terlihat oleh Cloudflare; Tailscale Funnel membuka TLS di Pi **(cek keduanya)** | Belum diputuskan | Masuk pertimbangan memilih tunnel, karena chat memuat nama pelanggan |
| Pemantauan dan tombol darurat | Tunnel tidak memberi tahu bila ada penyalahgunaan | Log tanpa isi chat | Pantau lonjakan 401 dan pemakaian LLM; cara cepat mematikan akses (hentikan tunnel, ganti kunci) |
| Dependensi | Celah di library | Versi dikunci di `uv.lock` | Pindai dependensi dan image secara berkala |

Endpoint asisten yang akan dibuat wajib memakai pemeriksaan `X-API-Key` yang sama dengan endpoint ekstraksi.

---

## 4. Cakupan asisten

| Kemampuan | Contoh | Status |
| --- | --- | --- |
| Tanya jawab data operasional | "rekap harian hari ini", "tenda 4 orang ready berapa" | Masuk |
| Ringkasan dashboard business analytics | Teks ringkasan tren sewa dan pendapatan di dashboard | Masuk |
| Briefing pagi dan penjelasan anomali stok | Pesanan yang perlu disiapkan hari ini, penjelasan flag dari backend | Masuk sebagai templat di pipeline yang sama |
| Pertanyaan lanjutan ("kalau yang 2 orang?") | Isian yang tidak disebut diambil dari pertanyaan sebelumnya | Bila waktu cukup (bagian 8) |
| Draf balasan WhatsApp dan saran tindak lanjut | Konfirmasi booking, saran memeriksa alat yang sering rusak | Kandidat, belum masuk (bagian 15) |
| Mengubah data (status, stok) | Tidak ada | Tidak; asisten hanya membaca |

Deteksi anomali stok tetap berupa aturan di backend (mis. jumlah semua kondisi tidak sama dengan total aset, atau unit terlambat kembali). Asisten hanya menjelaskan hasilnya.

---

## 5. Alur dan komponen

**Diagram: alur satu pertanyaan**

```mermaid
%%{init: {'flowchart': {'curve': 'step', 'nodeSpacing': 40, 'rankSpacing': 50}}}%%
flowchart TD
  K["Panel admin<br/>pegawai mengetik pertanyaan"]
  L["Backend (FS)<br/>cek login, teruskan pertanyaan,<br/>tanggal hari ini, daftar alat,<br/>status terakhir (bila ada)"]
  R["Router intent<br/>pilih 1 dari 6 fungsi<br/>atau 'tidak dikenal'"]
  Q{"Keyakinan di atas ambang<br/>dan bukan 'tidak dikenal'?"}
  U["Minta pegawai memperjelas<br/>atau tampilkan 2-3 fungsi teratas"]
  A["Ekstraksi argumen<br/>tanggal (aturan), nama alat (matcher),<br/>jumlah; isian kosong dari status terakhir"]
  P["Policy engine (pagar pengaman)<br/>daftar putih fungsi dan argumen"]
  EB["Backend (FS)<br/>endpoint baca read-only"]
  DB[("Database<br/>hanya dibaca backend")]
  D{"Fungsi mengembalikan<br/>data?"}
  T["Jawab: tidak tahu<br/>tanpa mengarang"]
  F["Saring field<br/>hanya field dalam daftar putih,<br/>tanpa nama dan nomor WA"]
  S["Penyusun jawaban<br/>kalimat dari data, lalu cek angka"]
  GW["Gerbang LLM"]
  TP["Jawaban templat<br/>(LLM gagal, kuota habis,<br/>atau cek angka gagal)"]
  J["Panel admin<br/>jawaban tampil"]

  K --> L --> R --> Q
  Q -- "tidak" --> U --> J
  Q -- "ya" --> A --> P
  P <--> EB
  EB --> DB
  P --> D
  D -- "tidak" --> T --> J
  D -- "ya" --> F --> S
  S <--> GW
  S -. "cadangan" .-> TP
  S --> J
  TP --> J

  classDef panel fill:#f6f6f4,stroke:#6b7280
  classDef be fill:#fff,stroke:#6b7280
  classDef ai fill:#e7f1fb,stroke:#2563eb,stroke-width:2px
  classDef ext fill:#fff,stroke:#6b7280,stroke-dasharray:4 3
  class K,J panel
  class L,EB be
  class R,A,P,F,S,U,T,TP,GW ai
  class DB ext
```

**Diagram: komponen dan pemiliknya**

```mermaid
%%{init: {'flowchart': {'curve': 'step', 'nodeSpacing': 40, 'rankSpacing': 50}}}%%
flowchart TD
  F1["Kotak chat dan panel Ringkasan<br/>(FS)"]
  F2["Endpoint backend: teruskan pertanyaan<br/>(FS)"]
  A1["Router intent<br/>TF-IDF + regresi logistik<br/>(AI)"]
  A2["Ekstraksi argumen<br/>aturan tanggal dan jumlah,<br/>matcher nama alat (AI)"]
  A3["Policy engine dan eksekutor<br/>(AI)"]
  F3["Endpoint baca read-only,<br/>satu per fungsi (FS)"]
  A4["Penyusun jawaban<br/>LLM lewat gerbang + templat (AI)"]
  A5["Pertanyaan contoh berlabel<br/>latih dan uji router<br/>(AI, dibantu DS)"]
  D1["Fakta terhitung untuk<br/>ringkasan dashboard (DS)"]

  F1 --> F2 --> A1 --> A2 --> A3
  A3 <--> F3
  A3 --> A4 --> F2
  A5 -.-> A1
  D1 -.-> F3

  classDef fs fill:#fff,stroke:#6b7280
  classDef ai fill:#e7f1fb,stroke:#2563eb,stroke-width:2px
  classDef ds fill:#fdf3e3,stroke:#b45309
  class F1,F2,F3 fs
  class A1,A2,A3,A4,A5 ai
  class D1 ds
```

| Komponen | Tugas | Pemilik |
| --- | --- | --- |
| Router intent | Memilih fungsi dari pertanyaan, atau menolak lewat kelas "tidak dikenal" dan ambang keyakinan. Jika ragu, meneruskan 2-3 fungsi teratas | AI |
| Ekstraksi argumen | Mengubah "hari ini" jadi tanggal, nama alat jadi item di daftar alat (matcher yang sama dengan ekstraksi chat), dan mengambil jumlah | AI |
| Policy engine dan eksekutor | Memanggil hanya fungsi dalam daftar, memvalidasi argumen, menyaring field hasil | AI |
| Penyusun jawaban | Menyusun kalimat dari hasil fungsi lewat gerbang LLM, mengecek angka, templat sebagai cadangan | AI |
| Pertanyaan contoh berlabel | Melatih dan menguji router, termasuk contoh di luar daftar fungsi | AI, dibantu DS |
| Endpoint baca | Satu endpoint GET read-only per fungsi | FS |
| Kotak chat dan panel Ringkasan | Antarmuka asisten dan teks ringkasan di panel admin | FS |
| Fakta terhitung untuk ringkasan | Angka, tren, perbandingan, dan faktor dari analisis | DS |

**Catatan soal RAG.** Rancangan ini sudah memuat inti RAG (Retrieval-Augmented Generation) tanpa modul RAG terpisah: endpoint baca adalah *retrieval*, dan LLM yang hanya menyusun kalimat dari data itu adalah *generation* yang berpijak pada data. Retrieval di sini berupa query pasti ke database lewat fungsi (*tool use*), bukan pencarian kemiripan atas dokumen, karena jawaban seperti jumlah stok harus angka pasti. RAG dokumen (embedding dan vector database) baru diperlukan bila asisten harus menjawab dari teks panjang seperti SOP atau aturan sewa; teks pendek cukup ditaruh di prompt sistem.

---

## 6. Router intent dan ekstraksi argumen

Dua tahap berurutan: router memilih satu fungsi, lalu ekstraksi argumen mengisi tanggal, alat, dan jumlah. Penilaian di bawah berasal dari cara kerja tiap metode, belum dari hasil ukur pada pertanyaan pegawai Sabana.

**Kandidat router intent**

| Model | Cara kerja | Kelebihan | Kekurangan |
| --- | --- | --- | --- |
| Aturan kata kunci (baseline paling dasar) | Daftar kata per fungsi, mis. "stok" atau "sisa" memilih `cari_stok` | Tanpa data latih, cepat, mudah dijelaskan | Rapuh pada variasi kalimat, singkatan, dan salah ketik |
| **TF-IDF + regresi logistik (baseline utama)** | Pertanyaan jadi vektor TF-IDF (kata dan n-gram karakter), regresi logistik memprediksi fungsi | Cepat, ringan, probabilitasnya bisa dipakai sebagai ambang, bobot kata bisa dibaca | Tidak mengenal sinonim, butuh contoh berlabel per fungsi |
| TF-IDF + SVM linear atau Naive Bayes | Fitur sama, pengklasifikasi diganti | Sering setara pada data kecil | Probabilitas SVM perlu kalibrasi |
| fastText atau word2vec + regresi logistik | Rata-rata vektor kata sebagai fitur | Sedikit mengenal kata yang dekat artinya; fastText tahan salah ketik | Butuh vektor yang cocok untuk bahasa santai dan istilah camping |
| Embedding kalimat (side quest) | Model bahasa mengubah pertanyaan jadi vektor | Mengenali parafrase, butuh contoh lebih sedikit | Berat di-deploy, belum tentu unggul pada 6 fungsi |
| LLM saja (pembanding) | LLM diberi daftar fungsi dan memilih satu | Tanpa data latih | Memakai kuota, lebih lambat, hasil tidak selalu sama |

**Kelas "tidak dikenal"** menjadi bahan eksplorasi: bandingkan ambang pada probabilitas tertinggi, kelas eksplisit dengan contoh latih sendiri (salam, pertanyaan di luar toko, perintah mengubah data, upaya prompt injection), dan gabungan keduanya. Hasilnya juga menjadi aturan penolakan di policy engine (bagian 7).

**Ekstraksi argumen**

| Argumen | Metode | Catatan |
| --- | --- | --- |
| Tanggal dan rentang | Aturan dan regex ("hari ini", "kemarin", "minggu ini", "20-22") dihitung dari tanggal acuan backend; library parser tanggal sebagai pembanding | Hasil pasti dan bisa diuji per kasus |
| Nama alat | **Matcher yang sama dengan ekstraksi chat** (Model B) | Satu komponen dipakai dua fitur. Matcher ini sendiri pola dua tahap: kandidat fuzzy (retrieve) lalu pemeringkat terlatih (rerank) |
| Jumlah | Regex angka di dekat nama alat | Angka kapasitas ("kap 4") perlu dipisahkan dari jumlah |
| Semua lewat LLM (pembanding) | LLM mengeluarkan argumen sebagai JSON | Tanggal bisa salah dihitung, memakai kuota, harus divalidasi ulang |

Usulan: router dimulai dari TF-IDF + regresi logistik dengan aturan kata kunci sebagai pembanding paling dasar; argumen memakai aturan untuk tanggal dan jumlah serta matcher Model B untuk nama alat. Embedding, fastText, dan LLM dipakai sebagai pembanding bila waktu cukup.

---

## 7. Fungsi dan policy engine

Daftar fungsi awal (usulan, perlu disepakati dengan FS sebelum ditulis di OpenAPI):

| Fungsi | Parameter | Hasil |
| --- | --- | --- |
| `cari_stok` | nama_alat | Jumlah Ready, Kotor, Dicuci, Rusak, dan Diperbaiki |
| `rekap_harian` | tanggal | Perlu disiapkan, jadwal ambil, jadwal kembali, unit di luar, dan terlambat |
| `cari_pesanan` | kode_resi atau status | Ringkasan pesanan tanpa nama dan nomor WhatsApp |
| `daftar_anomali` | tidak ada | Flag dari aturan backend |
| `kondisi_alat` | nama_alat | Jumlah per kondisi dan unit yang sedang di luar |
| `ringkasan_data` | periode | Fakta terhitung untuk ringkasan dashboard |

**Policy engine** adalah perluasan "pagar pengaman" di rancangan awal: aturan eksplisit tentang apa yang *boleh*, terpisah dari router yang memilih fungsi.

| Aturan | Status |
| --- | --- |
| Hanya fungsi dalam daftar yang bisa dipanggil; LLM tidak menulis SQL dan tidak memilih fungsi | Diputuskan (AI) |
| Semua fungsi hanya membaca; layanan AI tidak menulis ke database | Diputuskan (AI) |
| Argumen divalidasi sebelum memanggil endpoint (tanggal wajar, alat ada di daftar) | Diputuskan (AI) |
| **Daftar putih field per fungsi:** sebelum dikirim ke LLM, hasil endpoint disaring hanya ke field yang diperlukan (mis. `cari_stok` hanya jumlah per kondisi). Menghemat token dan menjadi pengaman data pribadi kedua setelah endpoint FS | Diputuskan (AI) |
| Pertanyaan "tidak dikenal" atau di luar daftar ditolak dengan pesan yang jelas | Diputuskan (AI); metodenya dieksplorasi (bagian 6) |
| Jika fungsi tidak mengembalikan data, asisten menjawab tidak tahu | Diputuskan (AI) |
| Aturan per peran (mis. pemilik toko vs pegawai) | Menunggu kolom peran di tabel `pegawai` |
| Batas laju per pegawai | Dibahas setelah MVP |

Penyaringan field dilakukan di sisi AI supaya tidak bergantung pada bentuk respons endpoint FS. Bila endpoint FS sudah ramping, penyaringan tetap berlaku sebagai pengaman. Layanan AI **tidak** membaca database langsung, karena itu menambah kredensial database di layanan AI dan mengikatnya ke skema.

---

## 8. Konteks percakapan

Kebutuhan nyata konteks adalah pertanyaan lanjutan: "tenda 4 orang ready berapa?", lalu "kalau yang 2 orang?", lalu "besok?".

- **MVP: satu giliran.** Setiap pertanyaan berdiri sendiri.
- **Bila waktu cukup: slot carry-over satu giliran.** Yang diingat hanya status terstruktur terakhir (fungsi dan argumen), bukan riwayat teks. FS menyimpan status itu di sesi panel dan mengirimnya bersama pertanyaan berikutnya; argumen yang tidak disebut diambil dari status itu. Layanan AI tetap stateless. Ini mengubah kontrak (field status di request dan respons).
- **Tidak perlu sliding window.** LLM tidak pernah menerima riwayat percakapan, hanya pertanyaan sekarang dan data hasil fungsi, jadi prompt sudah pendek sejak awal.

---

## 9. Penyusun jawaban dan penghematan token

- LLM hanya menarasikan data hasil fungsi yang sudah disaring. Setiap angka di jawaban harus ada di data; bila tidak, dipakai templat.
- Jika LLM gagal, kena rate limit, atau kuota asisten habis, jawaban dibuat dari templat. Router dan fungsi tetap jalan tanpa LLM.
- **Tidak memakai semantic cache.** Router dan ekstraksi argumen sudah mengubah kalimat yang berbeda menjadi pasangan (fungsi, argumen) yang sama, dan jawaban lama bisa basi karena stok berubah setiap ada pesanan.
- **Tidak memakai vector database.** Router enam fungsi cukup disimpan sebagai satu file model; contoh embedding (bila side quest dicoba) cukup sebagai array di memori.
- Penghematan yang dipertimbangkan: fungsi sederhana (`cari_stok`, `kondisi_alat`) dijawab templat tanpa LLM, dan cache persis dengan kunci (fungsi, argumen, hash data) bila metering menunjukkan banyak pertanyaan berulang (bagian 13).

### 9.1 Bentuk respons (rencana awal, mobile-first)

Seluruh operasional toko berjalan di HP pegawai, jadi jawaban harus terbaca dalam satu layar. Pola yang dipakai: **jawaban dulu, detail belakangan** (*progressive disclosure*). Respons dipecah menjadi teks pendek yang ditulis LLM atau templat, dan data terstruktur yang ditampilkan FS apa adanya, **tidak ditulis ulang oleh LLM**.

Sketsa (usulan, perlu disepakati dengan FS):

```json
{
  "status": "answered",
  "answer": "Tenda 4 orang: 5 unit ready.",
  "data": {
    "function": "cari_stok",
    "as_of": "2026-11-30T09:15:00Z",
    "rows": [
      {"label": "Ready", "value": 5},
      {"label": "Kotor", "value": 2},
      {"label": "Dicuci", "value": 1}
    ],
    "total_rows": 3,
    "truncated": false
  },
  "options": [
    {"label": "Kalau besok?", "question": "stok tenda 4 orang besok"}
  ],
  "meta": {"answered_by": "template", "router_confidence": 0.93, "model": null}
}
```

| Field | Isi | Catatan |
| --- | --- | --- |
| `status` | `answered`, `clarify`, `rejected`, atau `error` | FS memilih tampilan dari field ini, bukan dari isi teks |
| `answer` | 1-2 kalimat | Batas token keluaran LLM kecil; detail tidak masuk ke teks |
| `data` | hasil fungsi yang sudah disaring, `null` bila tidak ada | Satu bentuk umum (`rows` berisi label dan nilai) supaya FS cukup membuat satu komponen, bukan enam |
| `data.as_of` | waktu data diambil | Stok berubah cepat; pegawai tahu jawaban berlaku per jam berapa |
| `options` | pilihan yang bisa diketuk | Dipakai untuk memperjelas (`clarify`) dan saran pertanyaan lanjutan; satu jempol, tanpa mengetik |
| `meta.answered_by` | `llm` atau `template` | Untuk metering dan riwayat pertanyaan, tidak ditampilkan |

Keuntungan: token keluaran LLM turun (hanya satu-dua kalimat), detail tidak mungkin salah angka karena berasal dari data, cek angka cukup memeriksa kalimat pendek, dan jawaban tetap utuh walau LLM mati karena teks bisa dibuat templat. Biayanya: FS perlu satu komponen kartu data dan tombol pilihan.

**Kasus tepi dan respons yang diharapkan**

| Kasus | Contoh | `status` | Respons |
| --- | --- | --- | --- |
| Normal | "tenda 4 orang ready berapa" | `answered` | Teks pendek + kartu data |
| Hasil kosong yang sah | "pesanan hari ini" saat tidak ada pesanan | `answered` | "Tidak ada pesanan untuk hari ini." Hasil kosong adalah jawaban, **bukan** "tidak tahu" |
| Hasil terlalu banyak | rekap dengan 30 pesanan | `answered` | Ringkasan angka + 5 baris teratas, `truncated: true`, tautan ke halaman Pesanan. Tidak ada pagination di chat |
| Fungsi ragu | "tenda gimana?" (stok atau kondisi?) | `clarify` | "Maksudnya yang mana?" + 2-3 pilihan fungsi |
| Nama alat ragu | "tenda" cocok ke beberapa item | `clarify` | Pilihan alat dari kandidat matcher (top-3) |
| Nama alat tidak ditemukan | "stok hammock" | `clarify` atau `rejected` | "Alat 'hammock' tidak ada di daftar" + kandidat terdekat bila ada |
| Argumen wajib kosong | "stoknya berapa?" tanpa nama alat | `clarify` | Minta nama alat. Tanggal kosong boleh default hari ini |
| Di luar daftar fungsi | "cuaca besok gimana" | `rejected` | Penolakan singkat + contoh pertanyaan yang bisa dijawab |
| Permintaan menulis data | "ubah status pesanan X jadi selesai" | `rejected` | "Asisten hanya membaca data" + arahan ke menu yang sesuai |
| Permintaan data pribadi | "nomor WA Rani berapa" | `rejected` | Ditolak oleh policy engine; endpoint juga tidak memuatnya |
| Dua pertanyaan sekaligus | "stok tenda dan rekap hari ini" | `answered` | MVP: jawab fungsi dengan keyakinan tertinggi, lalu tawarkan yang lain lewat `options` |
| Endpoint FS gagal atau lambat | timeout endpoint baca | `error` | "Data belum bisa diambil, coba lagi." Tidak mengarang |
| LLM gagal, kuota habis, atau cek angka gagal | | `answered` | Teks dari templat; pegawai tidak melihat perbedaan selain gaya kalimat |
| Rentang tanggal tidak wajar | "rekap 2020 sampai sekarang" | `clarify` | Batasi rentang (mis. maksimal 31 hari) dan minta diperkecil |
| Pertanyaan terlalu panjang | lebih dari batas karakter | `rejected` | Ditolak di validasi (mis. 500 karakter) |

Bentuk akhir field dan batasnya (jumlah baris sebelum dipotong, batas karakter, rentang tanggal) ditetapkan bersama FS saat kontrak asisten dibuat.

---

## 10. Ringkasan dashboard business analytics

DS menghitung faktanya (total sewa, perbandingan antar periode, tren, dan faktor seperti hari ramai), lalu AI menyusun teks ringkasan dari fakta itu.

```mermaid
%%{init: {'flowchart': {'curve': 'step', 'nodeSpacing': 40, 'rankSpacing': 50}}}%%
flowchart LR
  F1["Fakta terhitung<br/>DS dan backend:<br/>total, tren, perbandingan"] --> F2["Penyusun ringkasan<br/>LLM hanya menarasikan<br/>(lewat gerbang LLM)"]
  F2 --> F3{"Cek angka:<br/>semua angka ada<br/>di fakta?"}
  F3 -- "ya" --> F4["Disimpan,<br/>tampil di panel Ringkasan"]
  F3 -- "tidak" --> F5["Pakai templat"] --> F4
  classDef ai fill:#e7f1fb,stroke:#2563eb,stroke-width:2px
  class F2,F3 ai
```

1. DS dan backend menyiapkan fakta terhitung untuk satu periode.
2. LLM menarasikan fakta tersebut tanpa menghitung sendiri.
3. Cek otomatis memastikan setiap angka di teks ada di fakta masukan. Jika tidak, dipakai templat.
4. Ringkasan disimpan dan dibuat ulang secara terjadwal atau saat data berubah, bukan setiap dashboard dibuka. Ini sekaligus cache alami yang menghemat kuota.

Secara istilah ini lebih tepat disebut ringkasan otomatis; lebih dekat ke explainable AI bila fakta yang dikirim memuat faktor yang mendorong hasil forecasting DS. Fakta ini memuat angka pendapatan toko, jadi termasuk data yang keluar ke penyedia LLM (bagian 13). Ringkasan pengeluaran menunggu sumber data pengeluaran.

---

## 11. Data, penyimpanan, dan retensi

| Data | Disimpan di mana | Status |
| --- | --- | --- |
| Cache, vektor, konteks percakapan | Tidak disimpan | Diputuskan (AI) |
| Status terakhir untuk slot carry-over | Sesi panel di FS | Bila waktu cukup |
| **Riwayat pertanyaan asisten** (pertanyaan, fungsi terpilih, keyakinan, argumen, jalur jawaban, umpan balik benar atau salah) untuk melatih dan menguji router | Tabel di database bersama, ditulis backend FS | Usulan; skema menyusul setelah kontrak asisten |
| Metering pemakaian LLM | Log terstruktur di host layanan AI; tidak di database bersama | Diputuskan (AI) |
| Riwayat hasil ekstraksi (`riwayat_ekstraksi_ai`, sudah ada di skema FS) | Database bersama | Ada; retensi terbuka |

**Retensi.** Riwayat hasil ekstraksi menyimpan hasil layanan AI per chat dan dikelola FS. Riwayat pertanyaan asisten sifatnya mirip (teks bebas dari pegawai, kadang menyebut pelanggan), jadi diusulkan memakai **satu kebijakan retensi untuk keduanya**. Berapa lama disimpan, apakah dianonimkan bertingkat, siapa yang boleh membaca, dan apakah data riil boleh dipakai untuk evaluasi model diputuskan bersama FS dan DS (bagian 13).

---

## 12. Evaluasi, urutan pengerjaan, dan kebutuhan dari tim

**Evaluasi** (masuk tabel README dan syarat Asah):

| Yang diukur | Metrik | Data |
| --- | --- | --- |
| Pemilihan fungsi | Akurasi fungsi dan argumen, confusion matrix; TF-IDF + regresi logistik vs aturan kata kunci vs embedding vs LLM saja | 50-100 pertanyaan uji berlabel |
| Penolakan pertanyaan di luar daftar | Recall penolakan dan persentase pertanyaan sah yang ikut tertolak | Bagian dari set uji di atas |
| Penyusun jawaban | Kesetiaan pada data (tidak mengarang angka), persentase lolos cek angka, kegagalan format, latensi, token per pertanyaan | 20-30 pertanyaan dengan data fungsi contoh, per kandidat model |
| Ringkasan dashboard | Persentase ringkasan yang lolos cek angka; templat vs LLM | Fakta terhitung DS untuk beberapa periode |
| LLM di ekstraksi chat | Akurasi per kolom pada chat bebas, dengan dan tanpa LLM | Set kecil chat bebas berlabel, terpisah dari data uji yang sudah dipakai |
| Biaya | Panggilan LLM dan token per permintaan, per fitur | Metering |

Data uji dipisah dari data latih sejak awal. Riwayat pertanyaan pegawai (bagian 11) menambah contoh latih, bukan data uji.

**Urutan pengerjaan**

1. Kontrak fungsi dan endpoint baca bersama FS.
2. Pertanyaan contoh berlabel, termasuk pertanyaan di luar daftar.
3. Router baseline dan ekstraksi argumen.
4. Gerbang LLM bersama (ember, retry, metering), dipakai juga untuk LLM di ekstraksi chat.
5. Policy engine, eksekutor, dan penyusun jawaban; uji kandidat model (bagian 3.4).
6. Endpoint asisten di layanan AI, lalu kotak chat di panel admin (FS).
7. Ringkasan dashboard, lalu templat briefing dan penjelasan anomali.
8. Evaluasi dan tabel README.
9. Bila waktu cukup: slot carry-over.

**Kebutuhan dari tim**

| Dari | Yang dibutuhkan | Untuk |
| --- | --- | --- |
| FS | Endpoint baca read-only untuk enam fungsi, tanpa nama dan nomor WA pelanggan | Eksekutor asisten |
| FS | Endpoint backend yang meneruskan pertanyaan, tanggal hari ini, dan daftar alat ke layanan AI; kotak chat dan panel Ringkasan | Antarmuka asisten |
| FS | Menulis riwayat pertanyaan asisten ke database | Data latih router |
| FS | Ekstraksi chat: menampilkan penanda bila LLM dilewati, tanpa data karangan saat AI mati | Integrasi ekstraksi |
| DS | Fakta terhitung untuk ringkasan dashboard | Ringkasan dashboard |
| DS | Satu tabel riwayat pertanyaan asisten. Belum perlu dibuat sekarang; skema menyusul setelah kontrak asisten | Penyimpanan |
| Mentor | Konfirmasi bahwa asisten berrouter diterima sebagai fitur AI tambahan | Rubrik |

---

## 13. Pertanyaan terbuka

**Untuk sisi AI**
- [ ] Penyedia dan model utama serta cadangan, setelah uji putaran pertama (bagian 3.4).
- [ ] Data yang keluar ke penyedia LLM: telepon disamarkan, tetapi nama pelanggan di chat bebas tetap terkirim. Cukup, atau nama juga disamarkan? Cek kebijakan pemakaian prompt di tier gratis tiap penyedia **(cek)**.
- [ ] Hosting: Render (cold start diterima) atau Raspberry Pi; bila Pi, Cloudflare Tunnel atau Tailscale.
- [ ] Bila Pi: lapisan keamanan mana yang wajib sebelum demo (bagian 3.6), lapisan autentikasi kedua atau cukup `X-API-Key`, dan batas laju di aplikasi atau di Cloudflare.
- [ ] Fungsi sederhana dijawab templat tanpa LLM, atau semua lewat LLM? Putuskan setelah membandingkan keduanya.
- [ ] Metode kelas "tidak dikenal" (ambang, kelas eksplisit, atau gabungan).
- [ ] Format dan lokasi berkas log metering, serta cara memulai ember RPD bila log hilang saat restart.

**Untuk disepakati dengan FS**
- [ ] Daftar fungsi dan bentuk endpoint baca (bagian 7).
- [ ] Batas waktu endpoint asisten (ekstraksi memakai 25 detik; asisten belum ditetapkan).
- [ ] Sumber daftar alat untuk asisten: dikirim di setiap pertanyaan seperti ekstraksi (usulan), atau endpoint baca terpisah.
- [ ] Penanda di respons ekstraksi bila LLM dilewati karena kuota habis (warning baru atau lewat `meta.model`), serta format `meta.model` untuk jalur LLM. Keduanya perubahan kontrak.
- [ ] Bentuk field status untuk slot carry-over (bila dikerjakan).
- [ ] Bentuk respons asisten (bagian 9.1): `status`, `answer`, `data`, `options`; satu komponen kartu data umum di FS; batas baris, karakter, dan rentang tanggal.
- [ ] Gaya bahasa jawaban (santai sopan atau formal) dan tombol umpan balik benar atau salah di setiap jawaban (sumber data latih router).
- [ ] Retensi `riwayat_ekstraksi_ai` dan riwayat pertanyaan asisten: berapa lama, hapus atau anonimkan bertingkat, siapa yang boleh membaca riwayat semua pegawai.

**Untuk disepakati dengan DS**
- [ ] Skema tabel riwayat pertanyaan asisten.
- [ ] Apakah data riil (chat dan pertanyaan pegawai) boleh dipakai sebagai data evaluasi model, dan alurnya (disamarkan, dengan izin, terpisah dari tabel riwayat).
- [ ] Apakah fakta ringkasan dashboard (angka pendapatan) boleh dikirim ke penyedia LLM.

**Untuk mentor**
- [ ] Apakah asisten dengan router dan fungsi diterima sebagai fitur AI tambahan.

---

## 14. Daftar keputusan

| Tanggal | Keputusan | Status |
| --- | --- | --- |
| 2026-11-28 | Urutan kerja AI: MVP asisten dulu, lalu model pencocokan v3 setelah eksplorasi TF-IDF dan kamus alias selesai | Diputuskan (AI) |
| 2026-11-29 | LLM di ekstraksi chat hanya untuk chat bebas yang gagal diparse; review tetap ke pegawai | Diputuskan (AI) |
| 2026-11-29 | Kuota habis: ekstraksi langsung memakai hasil lokal tanpa menunggu | Diputuskan (AI) |
| 2026-11-29 | Nomor telepon disamarkan sebelum chat dikirim ke LLM; telepon diisi pegawai | Diputuskan (AI) |
| 2026-11-29 | Kandidat penyedia: Cloudflare Workers AI dan Gemini API free tier | Diputuskan (AI); model final menunggu uji |
| 2026-11-29 | Satu gerbang LLM untuk ekstraksi dan asisten, dengan jatah per fitur dan metering | Diputuskan (AI) |
| 2026-11-29 | Hosting gratis, hanya untuk demo; cold start diterima bila di Render | Diputuskan (AI) |
| 2026-11-29 | Tanpa modul RAG, semantic cache, atau vector database di MVP | Diputuskan (AI) |
| 2026-11-29 | Aturan pengaman dijadikan policy engine, termasuk daftar putih field per fungsi | Diputuskan (AI) |
| 2026-11-29 | Konteks: satu giliran di MVP; slot carry-over bila waktu cukup; tanpa sliding window | Diputuskan (AI) |
| 2026-11-29 | Riwayat pertanyaan asisten disimpan untuk melatih router, ditulis backend FS | Usulan |
| 2026-11-30 | Respons asisten mobile-first: teks pendek + data terstruktur + pilihan yang bisa diketuk, dengan status `answered`/`clarify`/`rejected`/`error` | Usulan (rencana awal) |
| 2026-11-30 | Metering hanya untuk layanan AI (berdampingan dengan ember gerbang LLM), disimpan sebagai log, tidak di database bersama | Diputuskan (AI) |
| 2026-11-29 | Kelas "tidak dikenal" menjadi bahan eksplorasi dan aturan penolakan | Diputuskan (AI) |
| 2026-11-29 | Batas laju per pegawai dibahas setelah MVP | Diputuskan (AI) |

---

## 15. Kandidat alur lanjutan (setelah MVP)

Alur berantai yang bisa dibangun di atas fungsi yang sama, tetap hanya membaca dan keluarannya draf:

| Kandidat | Langkah | Alat baca yang dibutuhkan | Catatan |
| --- | --- | --- | --- |
| Alternatif saat barang tidak tersedia | cek stok, cari pengganti serupa, tampilkan kandidat | stok per tanggal, katalog | Memanfaatkan matcher; paling sempit dan paling bernilai. Cocok untuk barang `not_found` atau nonaktif di ekstraksi |
| Draf balasan WhatsApp | draf pesanan, cek stok, susun balasan | stok per tanggal | Teks pelanggan masuk ke LLM; perlu pengaman prompt injection |
| Briefing pagi dan penjelasan anomali | rekap harian, daftar anomali, ringkas | rekap harian, anomali | Sudah masuk sebagai templat di MVP |
| Saran tindak lanjut stok | baca kondisi alat, usul tugas | kondisi alat | Hanya usul, tidak mengubah status |

Syarat mulai: MVP asisten berjalan dan terevaluasi, endpoint baca yang dibutuhkan tersedia, dan kuota LLM masih cukup menurut metering.
