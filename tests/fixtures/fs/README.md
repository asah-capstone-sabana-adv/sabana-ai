# Fixture respons backend FS

Bentuk respons disalin dari kode `sabana-web` `main` (`56fea1c`, dibaca 2026-12-05):
`formatItem` (`item.service.js`), `getOrderById` (`order.service.js`), dan `getDailyRecap`
(`operational.service.js`). Seluruh isinya data karangan.

Field sensitif (nomor WhatsApp, asal wilayah, biaya, catatan, riwayat status) sengaja disertakan
supaya tes dapat membuktikan bahwa daftar putih membuangnya.

Dibandingkan dengan backend FS yang ter-deploy pada 2026-12-05 lewat `scripts/fs_check.py`
(login pegawai): nama field sama untuk alat, detail pesanan, barang, jaminan, dan rekap. Detail
pesanan asli juga memuat `created_at` dan `updated_at`, sudah ditambahkan ke fixture.
