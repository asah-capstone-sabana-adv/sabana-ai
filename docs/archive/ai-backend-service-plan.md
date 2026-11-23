# Rencana: Desain Endpoint dan Respons Backend untuk Layanan AI

> **Diperbarui 2026-11-23: digantikan untuk ekstraksi chat.** Endpoint `GET /internal/items` dan keputusan cache di dokumen ini tidak diperlukan, karena kontrak 0.2.0 mengirim `catalog` dan `catalog_version` di request ekstraksi. Dokumen ini hanya relevan jika asisten pegawai nanti memilih menarik daftar alat dari backend (pertanyaan terbuka di `draft_doc_for_ai.md`). Isi di bawah dibiarkan sebagai arsip.

Dokumen parkir. Isinya cukup lengkap untuk dilempar ke sesi RnD atau brainstorm tanpa konteks lain, selain `Handoff-Konteks-Fase-Development-AI.md`. Semua isi di sini **usulan, belum diputuskan**, kecuali yang tertulis di bagian 2.

Dibuat: 2026-11-17. Status: ditunda, belum dibahas dengan FS.

## 1. Tujuan

Menentukan bentuk endpoint backend (milik FS) yang dibaca layanan AI untuk mengambil **daftar alat** (master data produk), beserta bentuk respons dan penanda versinya. Layanan AI memakainya untuk pencocokan nama alat dan menyimpannya di cache.

FS sudah menyatakan akan **mengikuti usulan dari AI Engineering**, jadi kitalah yang merancang. Karena itu usulan harus kecil dan mudah dibuat FS dari tabel yang sudah ada.

## 2. Yang sudah diputuskan

- Layanan AI mengambil daftar alat dari endpoint backend dan menyimpannya per versi. Backend tidak mengirim daftar di tiap request.
- Layanan AI hanya **membaca**. Tidak pernah menulis ke database.
- Pencocokan hanya melihat nama resmi alat, bukan stok.
- Jika daftar tidak bisa diambil dan cache kosong, layanan AI mengembalikan error khusus (usulan `CATALOG_UNAVAILABLE`), dan backend beralih ke form manual.
- FS mengikuti usulan AI untuk bentuk endpoint dan respons.

Rincian mekanisme (klien HTTP, cache, aturan pembaruan) ada di `Mekanisme-AI-Mengambil-Daftar-Alat-dari-Backend.md`.

## 3. Keputusan yang harus diambil

| # | Keputusan | Opsi | Catatan |
| --- | --- | --- | --- |
| 1 | Isi tiap item | Minimal: `id`, `name`. Tambahan: `category`, ukuran atau kapasitas | Stok **tidak** diminta. Tambahan hanya jika FS bisa menyediakannya mudah |
| 2 | Item yang ikut | Hanya yang aktif, atau semua dengan penanda `active` | Perlu satu aturan, supaya alat nonaktif tidak jadi kandidat |
| 3 | Ukuran dan kapasitas | Bagian dari nama item (`Tenda kapasitas 4`), atau field terpisah | Keputusan tertunda yang mempengaruhi respons, label (`attribute`), dan pencocokan |
| 4 | Penanda versi | Angka versi, hash isi, atau waktu ubah terakhir | Harus berubah setiap daftar berubah |
| 5 | Cara cek perubahan | Lihat bagian 5 (opsi cache A sampai D) | Pilih yang paling murah bagi FS |
| 6 | Otentikasi AI ke backend | `X-API-Key` terpisah, atau cara lain | Arahnya terbalik dari yang sudah ada (backend memanggil AI) |
| 7 | Paginasi | Tidak perlu jika daftar kecil (perlu dicek ukurannya) | Daftar alat toko kecil, kemungkinan satu halaman cukup |
| 8 | Alias (SB = sleeping bag) | Disimpan di sisi AI, bukan diminta dari FS | Alias hampir pasti tidak ada di database FS. Usulan: file atau tabel kecil milik AI |

## 4. Usulan awal bentuk endpoint (draf)

Nama dan path hanya contoh, bisa disesuaikan dengan gaya API FS.

```text
GET /internal/items
Header: X-API-Key: <kunci untuk layanan AI>
```

Respons:

```json
{
  "version": "v12",
  "items": [
    {"id": "tenda-4", "name": "Tenda kapasitas 4", "category": "tenda", "active": true},
    {"id": "sleeping-bag", "name": "Sleeping bag", "category": "tidur", "active": true},
    {"id": "flysheet-3x3", "name": "Flysheet 3x3", "category": "tenda", "active": true}
  ]
}
```

Catatan:
- Nama field `id` dan `name` bisa disamakan dengan yang dipakai FS. Di sisi AI dipetakan ke `matched_item_id` dan `matched_item_name` pada kontrak ekstraksi.
- Tidak ada field stok, harga, atau data pelanggan.
- Endpoint ini hanya untuk layanan AI (bukan publik).

Untuk **asisten pegawai**, ada endpoint baca lain (stok, rekap, pesanan, dan sebagainya). Itu kontrak fungsi terpisah dengan FS dan **tidak dibahas di dokumen ini**.

## 5. Kaitan dengan opsi pembaruan cache

| Opsi | Cara kerja | Yang dibutuhkan dari FS |
| --- | --- | --- |
| A | Versi dikirim di request ekstraksi (`catalog_version`) | Backend harus mengetahui versi dan menyertakannya. **Mengubah payload ekstraksi** |
| B | AI menanyakan versi ke backend di tiap request | Endpoint ringan khusus versi, atau field `version` saja |
| B2 | GET bersyarat (ETag dan 304) | FS mendukung ETag atau `If-None-Match` |
| C | Berdasarkan waktu (mis. segarkan tiap N menit) | Tidak ada tambahan |
| D | Backend memberi sinyal saat daftar berubah | Backend memanggil AI saat ada perubahan. Pekerjaan terbanyak di FS |

Opsi yang paling murah bagi FS adalah C, lalu B atau B2. A mengubah kontrak ekstraksi dan D paling berat. Pilihan akhir bergantung pada seberapa sering daftar alat berubah dan seberapa segar daftar harus tertera.

## 6. Pertanyaan untuk FS

1. Dari tabel mana daftar alat diambil, dan field apa saja yang sudah ada (nama, kategori, ukuran, status aktif)?
2. Seberapa sering daftar alat berubah, dan siapa yang mengubahnya (admin saja)?
3. Apakah tabel punya kolom waktu ubah atau versi, atau perlu dibuat?
4. Apakah ukuran atau kapasitas disimpan di nama, atau kolom terpisah?
5. Berapa kira-kira jumlah item?
6. Apakah FS lebih mudah menyediakan versi (angka atau hash) atau ETag?
7. Bagaimana kunci API untuk panggilan dari layanan AI akan dikelola?

## 7. Langkah berikutnya (setelah dilanjutkan)

1. Putuskan butir 1 sampai 8 di bagian 3 (butir 3 dan 5 yang paling menentukan).
2. Tuliskan usulan final sebagai bagian di dokumen mekanisme, lengkap dengan contoh respons.
3. Kirim ke FS dan kumpulkan jawaban bagian 6.
4. Tulis klien backend dan cache di `sabana-ai` mengikuti kontrak final, dengan server tiruan untuk pengujian.
5. Perbarui catatan kontrak di draf implementasi (butir 1 dan 9: `catalog_version` dan `CATALOG_UNAVAILABLE`).

## 8. Cara melanjutkan di sesi lain

Lampirkan dokumen ini, `Handoff-Konteks-Fase-Development-AI.md`, dan `Mekanisme-AI-Mengambil-Daftar-Alat-dari-Backend.md`. Sebutkan butir mana di bagian 3 yang mau dibahas. Jangan mengubah dokumen sebelum diminta.
