# AgriSurya

Smart Irrigation and Solar Energy Management Decision Support System: aplikasi web pendukung
keputusan berbasis simulasi untuk penjadwalan irigasi dan pengaturan energi surya pada lahan cabai 1 hektare.
Aplikasi tidak membaca sensor, tidak memantau secara real-time, dan tidak mengendalikan pompa otomatis;
rekomendasi dijalankan secara manual oleh petani.

Empat menu (modul):
1. **Jadwal Hari Ini** (Modul A, dasbor): rekomendasi saat ini beserta alasannya (kode aturan R1-R6),
   kartu ringkasan, status empat zona, dan daftar kegiatan 24 jam ke depan.
2. **Hemat Berapa?** (Modul B): perbandingan skenario A, B, dan C selama 7 hari.
3. **Hitung Ukuran** (Modul C): kalkulator ukuran pompa, PLTS, baterai, dan tandon.
4. **Cara Kerja** (Modul D): batasan aplikasi, arti warna status, cara memeriksa tanah, dan aturan EMS.

| Berkas | Isi |
|---|---|
| `app.py` | Aplikasi web Flask: membaca dan memeriksa isian, menjalankan perhitungan, menyusun halaman |
| `grafik.py` | Grafik SVG yang disusun dengan Python |
| `templates/` | Template HTML (Jinja) tiap menu dan ikon |
| `public/static/` | CSS, JavaScript kecil untuk memperbarui hasil, huruf, ikon situs |
| `konfigurasi.py` | Parameter sistem, skenario cuaca, dan validasi terpusat |
| `komponen.py` | Model cuaca, PLTS, baterai, tandon, dan tanah (FAO-56) |
| `strategi.py` | Pengambil keputusan: jadwal tetap dan EMS berbasis aturan |
| `simulasi.py` | Mesin simulasi 15 menit dan indikator kinerja |
| `perancangan.py` | Kalkulator ukuran, penyusun jadwal, pengubah pilihan sederhana |
| `uji_program.py` | 37 uji otomatis |

## Menjalankan di komputer
```
pip install -r requirements.txt
flask --app app run
```
Buka http://127.0.0.1:5000. Uji otomatis: `python uji_program.py`.

## Menerbitkan di Vercel
Unggah semua berkas ke repositori GitHub, lalu di vercel.com pilih **Add New → Project**, impor
repositori tersebut, dan klik **Deploy**. Vercel mengenali objek Flask `app` di `app.py`, memasang
`requirements.txt`, memakai Python sesuai `.python-version`, dan menyajikan isi folder `public/`
langsung dari CDN.

## Data dan keamanan
Tidak ada basis data, akun, atau data pribadi. Semua isian divalidasi di server; pesan salah tidak
mengulang nilai yang dikirim. Teks yang ditampilkan di-escape oleh Jinja. Halaman dikirim dengan
Content-Security-Policy dan X-Content-Type-Options. Galat tak terduga hanya menampilkan pesan umum.
