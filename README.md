# sabana-ai

Layanan AI untuk Sabana Adventure: mengubah chat WhatsApp menjadi draf booking
dan menjadi asisten untuk pegawai. Layanan ini hanya dipanggil oleh backend
dan tidak menulis ke database.

## Masalah yang diselesaikan
(Isi: masalahnya, siapa penggunanya, dan hasil yang diharapkan.)

## Cara menjalankan

Dengan Docker:

    cp .env.example .env
    docker build -t sabana-ai .
    docker run --env-file .env -p 8001:8001 sabana-ai

Tanpa Docker:

    python -m venv .venv
    source .venv/bin/activate
    pip install -r requirements.txt
    uvicorn app.main:app --port 8001 --reload

## Konfigurasi

| Variabel | Fungsi |
| --- | --- |
| AI_API_KEY | Kunci yang harus dikirim backend lewat header X-API-Key |
| LLM_API_KEY | Kunci API LLM gratis |

## Endpoint
Daftar lengkap ada di sabana-docs/contracts/openapi.yaml.
Pemeriksaan kesehatan: GET /health

## Preprocessing dan sumber data
(Isi.)

## Library yang dipakai
(Isi.)

## Tabel perbandingan model

| Model atau konfigurasi | Metrik | Hasil | Catatan |
| --- | --- | --- | --- |
|  |  |  |  |

## Serving
(Isi: URL deploy dan cara memanggilnya.)

## Pengujian

    pytest

## Pemilik
(Isi nama.)
