# Mapillary GPX Downloader

Aplikasi satu halaman (HTML + JavaScript, tanpa build) untuk mengunduh jejak GPS dari Mapillary.

## Tiga cara mengambil data
- **Username**: memakai pencarian API Mapillary. Data yang baru diunggah bisa belum muncul karena belum terindeks.
- **ID / link capture**: tempel link foto (`pKey=...`), ID foto, atau ID urutan. Aplikasi mencari urutannya dan mengambil semua fotonya. Tidak memakai pencarian, jadi cocok untuk data baru.
- **Area**: isi batas area atau tahan Shift lalu seret di peta. Area dipindai per kotak 0,01 derajat (maks. 400 kotak).

## Keluaran
GPX gabungan, ZIP berisi GPX per rekaman, GeoJSON (garis per rekaman), CSV titik.

## Cara pakai
1. Buka `index.html` di browser.
2. Tempel token klien Mapillary (dashboard developers). Token hanya disimpan di memori halaman.
3. Pilih tab, klik **Ambil data**, pilih rekaman, lalu unduh.

## Status pengujian
Logika diuji dengan data tiruan (parsing, penggabungan, filter, ekspor GPX/GeoJSON/CSV/ZIP).
Belum diuji ke API Mapillary sungguhan. Hal yang perlu dicek: apakah browser boleh memanggil
graph.mapillary.com langsung (CORS), dan apakah endpoint `image_ids` bisa dipakai untuk data yang belum terindeks.
