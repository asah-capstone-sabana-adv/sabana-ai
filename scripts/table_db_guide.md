# Kamus Data Teknis

Digenerate dari `information_schema` pada 2026-11-20 21:26 SE Asia Standard Time. 10 tabel, 66 kolom, 7 foreign key.

Dokumen ini murni cermin teknis database live `sabana_db`. Catatan: `riwayat_status.id_pesanan` memiliki index `fk_riwayat_pesanan` namun tanpa foreign key constraint pada DDL.

## `kategori`

Baris: 8

| Kolom | Tipe | Null | Default | Kunci | Extra |
|---|---|---|---|---|---|
| `id_kategori` | int | NO | - | PRI | auto_increment |
| `nama_kategori` | varchar(50) | NO | - | UNI | - |
| `keterangan` | text | YES | - | - | - |

## `alat`

Baris: 48

| Kolom | Tipe | Null | Default | Kunci | Extra |
|---|---|---|---|---|---|
| `id_alat` | varchar(20) | NO | - | PRI | - |
| `id_kategori` | int | NO | - | - | - |
| `nama_alat` | varchar(100) | NO | - | - | - |
| `kapasitas_unit` | varchar(30) | YES | - | - | - |
| `harga_per_hari` | decimal(10,2) | NO | - | - | - |
| `harga_3hari` | decimal(10,2) | YES | - | - | - |
| `total_stok` | int | NO | - | - | - |
| `stok_tersedia` | int | YES | - | - | VIRTUAL GENERATED |
| `stok_kotor` | int | NO | 0 | - | - |
| `stok_dicuci` | int | NO | 0 | - | - |
| `stok_rusak` | int | NO | 0 | - | - |
| `stok_diperbaiki` | int | NO | 0 | - | - |
| `is_active` | tinyint(1) | NO | 1 | - | - |
| `created_at` | timestamp | NO | CURRENT_TIMESTAMP | - | - |
| `updated_at` | timestamp | NO | CURRENT_TIMESTAMP | - | DEFAULT_GENERATED on update CURRENT_TIMESTAMP |

## `pelanggan`

Baris: 400

| Kolom | Tipe | Null | Default | Kunci | Extra |
|---|---|---|---|---|---|
| `id_pelanggan` | varchar(20) | NO | - | PRI | - |
| `nama_pelanggan` | varchar(100) | NO | - | - | - |
| `no_whatsapp` | varchar(20) | NO | - | - | - |
| `asal_wilayah` | enum('JOGJA','LUAR_JOGJA') | NO | JOGJA | - | - |

## `pesanan`

Baris: 2598

| Kolom | Tipe | Null | Default | Kunci | Extra |
|---|---|---|---|---|---|
| `id_pesanan` | varchar(30) | NO | - | PRI | - |
| `id_pelanggan` | varchar(20) | NO | - | - | - |
| `sumber_pesanan` | enum('KATALOG_ONLINE','CHAT_AI','OFFLINE_WALKIN') | NO | - | - | - |
| `tanggal_booking` | datetime | NO | CURRENT_TIMESTAMP | - | - |
| `tanggal_ambil` | date | NO | - | - | - |
| `tanggal_kembali` | date | NO | - | - | - |
| `total_biaya` | decimal(12,2) | NO | 0.00 | - | - |
| `metode_bayar` | enum('TUNAI','QRIS','TRANSFER') | NO | TUNAI | - | - |
| `status_sewa` | enum('DIAJUKAN','DISIAPKAN','DIAMBIL','DIKEMBALIKAN','BATAL') | NO | DIAJUKAN | - | - |
| `catatan` | text | YES | - | - | - |

## `item_pesanan`

Baris: 6190

| Kolom | Tipe | Null | Default | Kunci | Extra |
|---|---|---|---|---|---|
| `id_item` | int | NO | - | PRI | auto_increment |
| `id_pesanan` | varchar(30) | NO | - | MUL | - |
| `id_alat` | varchar(20) | NO | - | - | - |
| `jumlah_sewa` | int | NO | - | - | - |
| `ukuran` | varchar(20) | NO | ALL | - | - |
| `subtotal` | decimal(12,2) | NO | 0.00 | - | - |
| `jumlah_kotor` | int | NO | 0 | - | - |
| `jumlah_rusak` | int | NO | 0 | - | - |
| `catatan` | varchar(150) | YES | - | - | - |

## `jaminan`

Baris: 2462

| Kolom | Tipe | Null | Default | Kunci | Extra |
|---|---|---|---|---|---|
| `id_jaminan` | int | NO | - | PRI | auto_increment |
| `id_pesanan` | varchar(30) | NO | - | UNI | - |
| `jenis_identitas` | enum('KTP','SIM','KTM','KARTU_PELAJAR') | NO | - | - | - |
| `status_titip` | enum('DITAHAN','DIKEMBALIKAN') | NO | DITAHAN | - | - |
| `catatan_verifikasi` | varchar(150) | YES | - | - | - |

## `pengeluaran`

Baris: 580

| Kolom | Tipe | Null | Default | Kunci | Extra |
|---|---|---|---|---|---|
| `id_pengeluaran` | int | NO | - | PRI | auto_increment |
| `tanggal` | date | NO | - | - | - |
| `jenis` | enum('LAUNDRY','PERBAIKAN','PEMBELIAN_ALAT','OPERASIONAL','LAINNYA') | NO | - | - | - |
| `id_alat` | varchar(20) | YES | - | - | - |
| `nominal` | decimal(12,2) | NO | - | - | - |
| `keterangan` | varchar(150) | YES | - | - | - |

## `rekap_harian_stok`

Baris: 50448

| Kolom | Tipe | Null | Default | Kunci | Extra |
|---|---|---|---|---|---|
| `tanggal` | date | NO | - | PRI | - |
| `id_alat` | varchar(20) | NO | - | PRI | - |
| `total_disewa` | int | NO | 0 | - | - |
| `sisa_stok` | int | NO | 0 | - | - |

## `pegawai`

Baris: 6

| Kolom | Tipe | Null | Default | Kunci | Extra |
|---|---|---|---|---|---|
| `id_pegawai` | int | NO | - | PRI | auto_increment |
| `email` | varchar(100) | NO | - | UNI | - |
| `nama` | varchar(50) | NO | '' | - | - |
| `password_hash` | varchar(255) | NO | - | - | - |

## `riwayat_status`

Baris: 1

| Kolom | Tipe | Null | Default | Kunci | Extra |
|---|---|---|---|---|---|
| `id_riwayat` | int | NO | - | PRI | auto_increment |
| `id_pesanan` | varchar(30) | NO | - | MUL | - |
| `status` | varchar(20) | NO | - | - | - |
| `changed_at` | datetime | NO | CURRENT_TIMESTAMP | - | - |
| `changed_by` | varchar(50) | YES | pegawai1 | - | - |
| `note` | varchar(255) | YES | - | - | - |