# Brainstorm: Fitur AI Agentik untuk Aplikasi Sewa Alat Hiking

Dibuat: 2026-11-23. Status: **diparkir untuk brainstorming**, belum diputuskan. Dikerjakan setelah ekstraksi chat selesai dan terevaluasi. Dokumen LLM (`LLM_exploration.md`) berada di catatan pribadi dan tidak disertakan di repo.

## 1. Pertanyaan awal

Apakah menambah fitur AI agentik masuk akal untuk aplikasi ini, sebagai fitur tambahan setelah ekstraksi chat?

Jawaban sementara: **masuk akal sebagai agen terbatas**, bukan agen bebas, dan sebagai perluasan asisten pegawai yang sudah direncanakan (bagian "Fitur tambahan: AI assistant untuk pegawai" di `docs/draft_doc_for_ai.md`).

## 2. Posisi terhadap rencana yang sudah ada

Asisten pegawai di rencana sudah setengah agentik: router memilih fungsi, eksekutor memanggil endpoint baca, LLM menyusun jawaban.

| | Rencana sekarang | Agen penuh |
| --- | --- | --- |
| Langkah | Satu pertanyaan, satu fungsi | Beberapa langkah berantai, LLM memutuskan sendiri |
| Pemilih alat | Router terlatih (TF-IDF + regresi logistik) | LLM |
| Aksi | Hanya membaca | Bisa menulis (ubah pesanan atau stok) |
| Dapat diuji | Ya (akurasi fungsi, confusion matrix) | Sulit |

## 3. Pertimbangan

**Mendukung**
- Ada masalah nyata yang butuh lebih dari satu langkah. Contoh: pelanggan minta tenda untuk tanggal tertentu, lalu ekstraksi, lalu cek stok, lalu barang tidak tersedia atau nonaktif (seperti `TND-01`), lalu cari pengganti yang mirip dan tersedia, lalu susun draf balasan WhatsApp.
- Bahan sebagian sudah ada: ekstraksi, pencocokan nama, katalog.

**Menentang**
- **Kuota LLM gratis.** Tiap langkah agen satu panggilan LLM, satu permintaan bisa 4 sampai 6 panggilan.
- **Batas 25 detik** dari backend. Rantai beberapa panggilan LLM akan sering mendekatinya.
- **Keamanan.** Teks chat pelanggan adalah masukan tidak dipercaya (prompt injection). Pertahanan: alat hanya baca, daftar putih, tidak menulis ke database, chat diperlakukan sebagai data.
- **Evaluasi.** Menilai rantai keputusan jauh lebih sulit daripada satu pencocokan. Tanpa angka, tidak ada bahan untuk README.
- **Ketergantungan FS.** Tiap alat butuh endpoint baca. FS belum punya item untuk itu.
- **Rubrik.** Belum ada konfirmasi mentor apakah asisten berrouter diterima sebagai fitur AI tambahan.

## 4. Bentuk yang disarankan: agen terbatas

Alur tetap dengan beberapa langkah, LLM hanya menulis bahasa:
1. **Router terlatih** memilih alur (tetap bisa dibandingkan: TF-IDF, embedding, LLM saja).
2. **Rantai pendek tetap**, maksimal tiga panggilan alat, semuanya hanya baca.
3. **Keluaran berupa draf**, bukan aksi. Pegawai yang menyimpan atau mengirim.
4. **LLM hanya menyusun kalimat** dari data hasil alat. Jika LLM gagal, jawaban dari templat.

## 5. Kandidat alur

| Kandidat | Langkah | Alat baca yang dibutuhkan | Catatan |
| --- | --- | --- | --- |
| Alternatif saat barang tidak tersedia | cek stok, cari pengganti serupa, tampilkan kandidat | stok per tanggal, katalog | Memanfaatkan matcher yang sudah ada. Paling sempit dan paling bernilai |
| Draf balasan WhatsApp | draf pesanan, cek stok, susun balasan | stok per tanggal | Sudah tercantum sebagai kandidat di dokumen utama |
| Briefing pagi dan penjelasan anomali | rekap harian, daftar anomali, ringkas | rekap harian, anomali | Sudah masuk sebagai templat di pipeline asisten |
| Saran tindak lanjut stok | baca kondisi alat (kotor, dicuci, rusak), usul tugas | kondisi alat | Hanya usul, tidak mengubah status |

## 6. Rekomendasi sementara

- Layak sebagai perluasan asisten, bukan fitur terpisah.
- **Syarat mulai:** (a) ekstraksi selesai dan terevaluasi, (b) endpoint baca FS tersedia, (c) mentor mengonfirmasi asisten diterima.
- **Jangan korbankan inti.** Perbandingan model pencocokan nama adalah syarat Asah yang pasti. Fitur agentik adalah bonus.
- **Tidak ada aksi tulis.** Agen tidak mengubah database, status, atau stok.

## 7. Pertanyaan terbuka (untuk brainstorming)

- [ ] Motifnya apa: nilai tambah untuk penilaian dan portofolio, atau kebutuhan toko yang nyata? Jika toko, tanyakan ke pegawai pekerjaan berantai apa yang paling memakan waktu (cek stok untuk tanggal tertentu, cari pengganti, balas pelanggan).
- [ ] Berapa waktu tersisa setelah ekstraksi selesai? Apakah satu alur sempit sudah cukup?
- [ ] Alur mana yang dipilih pertama (lihat bagian 5)?
- [ ] Bagaimana alur diuji secara terukur (mis. akurasi pemilihan alur, persentase jawaban yang memuat angka dari alat saja, jumlah panggilan LLM per permintaan)?
- [ ] Endpoint baca apa yang perlu diminta ke FS untuk alur terpilih?
- [ ] Bagaimana batas kuota LLM dihitung dan apa perilaku saat habis (jawaban templat)?

## 8. Catatan brainstorming (diisi bebas)

-
