# Fixture respons backend FS

Bentuk respons disalin dari kode `sabana-web` `main` (`56fea1c`, dibaca 2026-12-05):
`formatItem` (`item.service.js`), `getOrderById` (`order.service.js`), dan `getDailyRecap`
(`operational.service.js`). Seluruh isinya data karangan.

Field sensitif (nomor WhatsApp, asal wilayah, biaya, catatan, riwayat status) sengaja disertakan
supaya tes dapat membuktikan bahwa daftar putih membuangnya.

Setelah backend FS staging bisa dipanggil dengan token asisten, bandingkan daftar field fixture
ini dengan respons asli dan catat tanggalnya di sini.
