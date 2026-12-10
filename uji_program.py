"""Uji otomatis AgriSurya (model, EMS, jadwal, validasi, dan halaman web).  Jalankan: python uji_program.py"""
import os
from konfigurasi import Konfigurasi, CUACA_KERING, CUACA_HUJAN, ParamListrik, ParamAir
from komponen import buat_cuaca, Baterai, Tandon, ZonaLahan
from simulasi import jalankan
from perancangan import (MasukanUkuran, hitung_ukuran, susun_jadwal, cuaca_dua_hari, indeks_jam,
                         theta_dari_kondisi, ringkas_hemat, cuaca_dari_pilihan)

hasil = []


def uji(nama, kondisi):
    hasil.append((nama, "LULUS" if kondisi else "GAGAL"))


def menimbulkan_error(fungsi):
    try:
        fungsi()
    except ValueError:
        return True
    return False


def ke_menit(teks_jam, besok=False):
    j, m = teks_jam[:5].split(".")
    return int(j) * 60 + int(m) + (1440 if besok else 0)


# Model komponen
b = Baterai(ParamListrik(baterai_kwh=10, soc_awal=0.5))
for _ in range(100):
    b.cas(50)
uji("U1 Baterai tidak melebihi 100% walau dicas terus", b.soc <= 1.0 + 1e-9)
for _ in range(100):
    b.buang(50)
uji("U2 Baterai tidak turun di bawah SOC minimum 20%", b.soc >= 0.20 - 1e-9)

t = Tandon(ParamAir(tandon_m3=50, tandon_awal=45))
masuk, keluar = t.tambah(20), t.ambil(80)
uji("U3 Tandon tidak meluap atau bernilai negatif", masuk == 5 and keluar == 50 and t.isi == 0)

cfg = Konfigurasi()
z = ZonaLahan(cfg.zona[0])
for _ in range(500):
    z.langkah(0.3, 0, 0, 0.9, 0.7)
bawah = z.theta >= z.p.wp - 1e-9
for _ in range(50):
    z.langkah(0.0, 5, 10, 0.9, 0.7)
uji("U4 Kadar air tetap di antara titik layu dan kapasitas lapang", bawah and z.theta <= z.p.fc + 1e-9)

# Simulasi dan EMS (keseimbangan energi juga diperiksa assert di dalam jalankan)
cu = buat_cuaca(CUACA_KERING)
for s in "ABC":
    log = jalankan(s, cfg, cu)
    neraca = cfg.air.tandon_awal + log["dipompa"].sum() - log["irigasi"].sum() - log["tandon"][-1]
    uji(f"U5-{s} Neraca energi dan air skenario {s} seimbang", abs(neraca) < 1e-6)

log = jalankan("A", cfg, cu)
uji("U6 Jadwal tetap memberi 48 m3 pada hari tanpa hujan", abs(log["irigasi"][:96].sum() - 48.0) < 1e-6)

log_h = jalankan("C", cfg, buat_cuaca(CUACA_HUJAN))
uji("U7 EMS tidak menyiram pada hari hujan lebat (Hari 4)", log_h["irigasi"][3 * 96:4 * 96].sum() == 0)

log_c = jalankan("C", cfg, cu)
d, m, s_ = cfg.padam
idx = [k for k in range(len(log_c["pv"])) if cu["hari"][k] == d and m <= cu["jam"][k] < s_]
uji("U8 Saat PLN padam pompa tidak menguras baterai", log_c["p_sumur"][idx].sum() == 0)

# hujan 12 mm pukul 14-16 (kasus yang dulu membuat EMS menyiram saat hujan)
c2 = Konfigurasi()
c2.padam = None
for zz, th in zip(c2.zona, [27.0, 25.5, 29.0, 17.0]):
    zz.theta_awal = th / 100
c2.air.tandon_awal, c2.listrik.soc_awal = 20, 0.6
cu2 = buat_cuaca(cuaca_dua_hari(1.0, (14.0, 16.0, 12.0), 0.8, None))
lg = jalankan("C", c2, cu2, mulai=indeks_jam(6), langkah=96)
siram_saat_hujan = (lg["irigasi"].sum(axis=1) * (lg["cuaca"]["hujan"] > 0)).sum()
uji("U9 EMS tidak menyiram ketika hujan sedang turun", siram_saat_hujan == 0)
uji("U10 Tanaman tidak stres saat penyiraman ditunda menunggu hujan", lg["ks"].min() >= 1.0 - 1e-9)

# Validasi masukan dan kalkulator
uji("U11 Masukan cuaca tidak sah (kecerahan 1,5) ditolak",
    menimbulkan_error(lambda: buat_cuaca([{"nama": "X", "kd": 1.5, "hujan": None}])))
uji("U12 Jam hujan tidak sah (mulai > selesai) ditolak",
    menimbulkan_error(lambda: buat_cuaca([{"nama": "X", "kd": 0.5, "hujan": (16, 14, 5)}])))
h, _ = hitung_ukuran(MasukanUkuran())
uji("U13 Kalkulator: air 52,5 m3/hari dan pompa 2,22 kW sesuai hitungan manual",
    abs(h["Air yang dipompa (m3/hari)"] - 52.5) < 0.01 and abs(h["Daya pompa sumur (kW)"] - 2.22) < 0.01)
uji("U14 Kalkulator menolak luas lahan 0 ha", menimbulkan_error(lambda: hitung_ukuran(MasukanUkuran(luas_ha=0))))

# Daftar kegiatan
jadwal = susun_jadwal(lg, 6, [zz.nama for zz in c2.zona])
siram = sum(r["Air (m3)"] for r in jadwal if r["Kegiatan"].startswith("Siram"))
uji("U15 Jadwal tersusun berurutan dan volumenya cocok",
    len(jadwal) > 0 and abs(siram - lg["irigasi"].sum()) < 0.1)

c3 = Konfigurasi()
c3.padam = None
lg13 = jalankan("C", c3, buat_cuaca(cuaca_dua_hari(1.0, None, 0.8, None)), mulai=indeks_jam(13), langkah=96)
j13 = susun_jadwal(lg13, 13, [zz.nama for zz in c3.zona])
uji("U16 Kegiatan esok hari diberi label 'Besok'",
    all(r["Hari"] == "Besok" for r in j13 if int(r["Mulai"].replace(".", "")) < 1300)
    and any(r["Hari"] == "Besok" for r in j13))
uji("U17 Kegiatan yang melewati tengah malam ditandai 'besok'",
    all(("besok" in r["Selesai"]) == (r["Hari"] == "Hari ini" and r["Selesai"][:5] < r["Mulai"]) for r in j13))
pompa = [r for r in j13 if r["Kegiatan"].startswith("Nyalakan pompa")]
jeda = [ke_menit(pompa[i + 1]["Mulai"], pompa[i + 1]["Hari"] == "Besok")
        - ke_menit(pompa[i]["Selesai"], pompa[i]["Hari"] == "Besok" or "besok" in pompa[i]["Selesai"])
        for i in range(len(pompa) - 1)]
uji("U18 Jadwal pompa dengan jeda <= 30 menit digabung", len(pompa) > 0 and min(jeda, default=99) > 30)

# Masukan sederhana
urut_ok = all(theta_dari_kondisi(z, "Sangat kering") < z.theta_kritis < theta_dari_kondisi(z, "Kering")
              < z.theta_ambang < theta_dari_kondisi(z, "Mulai kering") < z.theta_mulai
              < theta_dari_kondisi(z, "Lembap") for z in (c3.zona[0], c3.zona[3]))
uji("U19 Pilihan kondisi tanah sesuai batas EMS (lempung dan pasir)", urut_ok)
uji("U20 Pilihan cuaca: 'Cerah' tanpa hujan, 'Hujan lebat' 60 mm sore dan langit mendung",
    cuaca_dari_pilihan("Cerah") == (1.0, None)
    and cuaca_dari_pilihan("Hujan lebat", "Sore (14-18)") == (0.35, (14.0, 16.0, 60.0)))
lab, nilai, cat = ringkas_hemat(10, 20, 1000)
uji("U21 Biaya lebih besar tidak ditulis sebagai 'hemat'", lab.startswith("Lebih mahal") and nilai == 10000 and cat)

# Validasi terpusat dan alasan keputusan
nan = float("nan")
uji("U22 Data cuaca berisi NaN ditolak",
    menimbulkan_error(lambda: buat_cuaca([{"nama": "Hari 1", "kd": nan, "hujan": None}])))
c22 = Konfigurasi()
c22.air.tandon_awal = c22.air.tandon_m3 + 10
uji("U23 Isi awal tandon melebihi kapasitas ditolak", menimbulkan_error(lambda: jalankan("C", c22)))
c23 = Konfigurasi()
c23.zona[0].theta_awal = 0.9
uji("U24 Kadar air awal di luar rentang tanah ditolak", menimbulkan_error(lambda: jalankan("C", c23)))
uji("U25 Kalkulator ukuran menolak masukan bukan angka",
    menimbulkan_error(lambda: hitung_ukuran(MasukanUkuran(luas_ha=nan))))
lg25 = jalankan("C", Konfigurasi(), buat_cuaca(CUACA_KERING))
kode = {a.split(":")[0] for daftar in lg25["alasan"] if daftar for a in daftar if a[:1] == "R"}
uji("U26 Setiap keputusan EMS menyimpan alasan berkode aturan (R1-R6)",
    len(lg25["alasan"]) == len(lg25["pv"]) and {"R2", "R3", "R4"} <= kode
    and kode <= {"R1", "R2", "R3", "R4", "R5", "R6"})

# Antarmuka web (Flask)
os.environ["AGRISURYA_JAM"] = "6"
from app import app  # noqa: E402

klien = app.test_client()


def buka(alamat):
    r = klien.get(alamat)
    return r.status_code, r.get_data(as_text=True), r.headers


kode_status, isi, _ = buka("/")
uji("A1 Keempat menu terbuka tanpa galat",
    kode_status == 200 and all(buka(f"/?menu={m}")[0] == 200 for m in ("jadwal", "hemat", "ukuran", "cara")))
uji("A2 Jadwal Hari Ini langsung memberi rekomendasi beserta alasannya",
    "Sekarang:" in isi and 'class="as-kode">R3' in isi and "MODE SIMULASI" in isi)
_, isi, _ = buka("/?z1=Sangat+kering&z2=Sangat+kering&z3=Sangat+kering&z4=Sangat+kering")
uji("A3 Lahan sangat kering: status kritis dan tidak ditulis 'hemat' bila lebih boros",
    "Hemat dibanding" not in isi and "Lebih mahal" in isi and "as-status kritis" in isi)
_, isi, _ = buka("/?c0=Hujan+lebat&w0=Sore+%2814-18%29")
uji("A4 Hujan lebat hari ini: penyiraman dikurangi", "siraman dikurangi" in isi)
_, isi, _ = buka("/?alat=1&t1=27&t2=26&t3=29&t4=17")
kode_status45, isi45, _ = buka("/?alat=1&t1=45")
uji("A5 Mode alat ukur berjalan dan angka di luar rentang ditolak",
    "Sekarang:" in isi and "Isian belum benar" in isi45 and "Sekarang:" not in isi45)
_, isi, _ = buka("/?menu=hemat&musim=hujan")
uji("A6 Hemat Berapa: musim hujan sesuai studi kasus (Rp6.895)", "Rp6.895" in isi)
_, isi, _ = buka("/?menu=ukuran&u=1&st=50")
uji("A7 Hitung Ukuran: pilihan kosong memberi peringatan, bukan galat", "Pilih minimal" in isi)
_, isi, _ = buka("/?menu=hemat&pv=nan&tarif=%3Cscript%3E")
uji("A8 Isian bukan angka ditolak tanpa mengulang nilai yang dikirim",
    "Kapasitas PLTS harus berupa angka" in isi and "<script>" not in isi and 'value="nan"' not in isi)
_, csv_jadwal, kepala = buka("/unduh/jadwal.csv")
uji("A9 Unduh CSV berfungsi dan kepala keamanan terpasang",
    csv_jadwal.startswith("Hari,Mulai,Selesai,Kegiatan") and "default-src 'self'" in kepala["Content-Security-Policy"]
    and kepala["X-Content-Type-Options"] == "nosniff")

for nama, status in hasil:
    print(f"{status:6s} {nama}")
lulus = sum(s == "LULUS" for _, s in hasil)
print(f"\n{lulus} dari {len(hasil)} uji lulus")
