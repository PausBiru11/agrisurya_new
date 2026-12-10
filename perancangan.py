"""Kalkulator ukuran komponen, penyusun daftar kegiatan, dan pengubah pilihan
sederhana (kondisi tanah, cuaca) menjadi angka untuk model."""
import math
from dataclasses import dataclass
import numpy as np
from konfigurasi import DT_JAM, LANGKAH_PER_HARI

RHO_G = 1000 * 9.81


@dataclass
class MasukanUkuran:
    luas_ha: float = 1.0
    et0_cerah: float = 4.5          # mm/hari
    kc: float = 1.05
    efisiensi_irigasi: float = 0.90
    tinggi_angkat_m: float = 34.0
    efisiensi_pompa: float = 0.50
    debit_pompa_m3j: float = 12.0
    beban_kritis_kwh: float = 12.8  # per hari
    beban_malam_kwh: float = 6.4    # 18.00-06.00
    irradiasi: float = 4.8          # kWh/m2/hari
    pr: float = 0.80
    dod: float = 0.80
    cadangan_baterai: float = 1.25


def periksa(m: MasukanUkuran):
    salah = []
    for nama, nilai in vars(m).items():
        if not isinstance(nilai, (int, float)) or not math.isfinite(nilai):
            return [f"Nilai {nama.replace('_', ' ')} harus berupa angka."]
    if m.luas_ha <= 0:
        salah.append("Luas lahan harus lebih dari 0 ha.")
    if not 0 < m.efisiensi_irigasi <= 1:
        salah.append("Efisiensi irigasi harus di antara 0 dan 1.")
    if not 0 < m.efisiensi_pompa <= 1:
        salah.append("Efisiensi pompa harus di antara 0 dan 1.")
    if m.debit_pompa_m3j <= 0:
        salah.append("Debit pompa harus lebih dari 0.")
    if m.irradiasi <= 0 or m.pr <= 0:
        salah.append("Irradiasi dan performance ratio harus lebih dari 0.")
    if not 0 < m.dod <= 1:
        salah.append("Kedalaman pengosongan baterai harus di antara 0 dan 1.")
    return salah


def hitung_ukuran(m: MasukanUkuran):
    salah = periksa(m)
    if salah:
        raise ValueError(" ".join(salah))
    etc = m.kc * m.et0_cerah
    air_bersih = etc / 1000 * m.luas_ha * 10_000             # m3/hari
    air_kotor = air_bersih / m.efisiensi_irigasi
    e_per_m3 = RHO_G * m.tinggi_angkat_m / 3.6e6 / m.efisiensi_pompa   # kWh/m3
    daya_pompa = RHO_G * m.tinggi_angkat_m * m.debit_pompa_m3j / 3600 / m.efisiensi_pompa / 1000
    jam_pompa = air_kotor / m.debit_pompa_m3j
    e_pompa = air_kotor * e_per_m3
    e_tetes = air_kotor * 0.075                              # 0,9 kW / 12 m3/jam
    e_total = e_pompa + e_tetes + m.beban_kritis_kwh
    pv = e_total / (m.irradiasi * m.pr)
    baterai = m.beban_malam_kwh / m.dod * m.cadangan_baterai
    hasil = {
        "Kebutuhan air tanaman (mm/hari)": etc,
        "Kebutuhan air bersih (m3/hari)": air_bersih,
        "Air yang dipompa (m3/hari)": air_kotor,
        "Energi pompa per m3 (kWh/m3)": e_per_m3,
        "Daya pompa sumur (kW)": daya_pompa,
        "Lama pompa menyala (jam/hari)": jam_pompa,
        "Energi pompa sumur (kWh/hari)": e_pompa,
        "Energi pompa tetes (kWh/hari)": e_tetes,
        "Total kebutuhan energi (kWh/hari)": e_total,
        "Kapasitas PLTS disarankan (kWp)": pv,
        "Kapasitas baterai disarankan (kWh)": baterai,
        "Kapasitas tandon disarankan (m3)": air_kotor,
    }
    catatan = []
    if jam_pompa > 6:
        teks_jam = f"{jam_pompa:.1f}".replace(".", ",")
        catatan.append(f"Pompa harus menyala {teks_jam} jam/hari, lebih lama dari jam terik "
                       "(sekitar 6 jam). Pertimbangkan pompa dengan debit lebih besar.")
    if daya_pompa > 5:
        catatan.append("Daya pompa di atas 5 kW: pastikan inverter cukup besar dan gunakan VFD.")
    if pv > 15:
        catatan.append("PLTS lebih dari 15 kWp: periksa luas lahan untuk panel dan batas daya PLN.")
    return hasil, catatan


def _ke_jam(jam_float):
    j = int(jam_float) % 24
    mnt = int(round((jam_float - int(jam_float)) * 60))
    if mnt == 60:
        j, mnt = (j + 1) % 24, 0
    return f"{j:02d}.{mnt:02d}"


def susun_jadwal(log, jam_mulai, nama_zona, celah_gabung=2):
    """Mengubah hasil simulasi menjadi daftar kegiatan (list of dict, urut waktu mulai).
    Kegiatan yang sama dengan jeda paling lama 30 menit (celah_gabung langkah) dijadikan satu."""
    n = len(log["pv"])
    jam = jam_mulai + np.arange(n) * DT_JAM
    aksi = []

    def blok(aktif, nama, volume):
        k = 0
        while k < n:
            if not aktif[k]:
                k += 1
                continue
            a = k
            akhir = k
            while k < n:
                if aktif[k]:
                    akhir = k
                    k += 1
                elif k + celah_gabung < n and aktif[k:k + celah_gabung + 1].any():
                    k += 1
                else:
                    break
            jam_a, jam_b = jam[a], jam[akhir] + DT_JAM
            aksi.append({"Hari": "Hari ini" if jam_a < 24 else "Besok",
                         "Mulai": _ke_jam(jam_a),
                         "Selesai": _ke_jam(jam_b) + (" besok" if jam_a < 24 <= jam_b else ""),
                         "Kegiatan": nama, "Air (m3)": round(float(volume[a:akhir + 1].sum()), 1),
                         "_urut": a})

    blok(log["p_sumur"] > 0, "Nyalakan pompa sumur (isi tandon)", log["dipompa"])
    for i, nm in enumerate(nama_zona):
        blok(log["irigasi"][:, i] > 0, f"Siram {nm} (buka katup {nm})", log["irigasi"][:, i])
    aksi.sort(key=lambda r: r["_urut"])
    for r in aksi:
        del r["_urut"]
    return aksi


# Nilai = bagian air tersedia yang sudah terpakai (deplesi relatif). Batasnya dipilih
# supaya jatuh di antara batas EMS: "Mulai kering" di antara ambang stres dan ambang
# mulai siram, "Sangat kering" di bawah batas kritis (lihat uji U19).
KONDISI_TANAH = {"Basah": 0.03, "Lembap": 0.15, "Mulai kering": 0.27,
                 "Kering": 0.40, "Sangat kering": 0.58}
CIRI_TANAH = {
    "Basah": "Lengket, air keluar saat tanah digenggam",
    "Lembap": "Menggumpal saat digenggam, telapak tangan terasa basah",
    "Mulai kering": "Masih bisa digenggam tetapi gumpalan mudah pecah",
    "Kering": "Tidak bisa digumpalkan, remah dan agak pucat",
    "Sangat kering": "Keras atau berdebu, tanaman mulai layu siang hari",
}
HUJAN_KATEGORI = {"Tidak hujan": 0.0, "Hujan ringan": 10.0, "Hujan sedang": 30.0, "Hujan lebat": 60.0}
WAKTU_HUJAN = {"Pagi (06-10)": (7.0, 9.0), "Siang (10-14)": (11.0, 13.0),
               "Sore (14-18)": (14.0, 16.0), "Malam (18-24)": (19.0, 21.0)}
# (indeks kecerahan, kategori hujan), istilah mengikuti prakiraan BMKG
CUACA_PILIHAN = {"Cerah": (1.0, "Tidak hujan"), "Cerah berawan": (0.8, "Tidak hujan"),
                 "Berawan": (0.55, "Tidak hujan"), "Mendung": (0.35, "Tidak hujan"),
                 "Hujan ringan": (0.55, "Hujan ringan"), "Hujan sedang": (0.35, "Hujan sedang"),
                 "Hujan lebat": (0.35, "Hujan lebat")}


def theta_dari_kondisi(zona_param, kondisi):
    if kondisi not in KONDISI_TANAH:
        raise ValueError(f"Kondisi tanah tidak dikenal: {kondisi}")
    p = zona_param
    return p.fc - KONDISI_TANAH[kondisi] * (p.fc - p.wp)


def hujan_dari_pilihan(kategori, waktu):
    if kategori not in HUJAN_KATEGORI or waktu not in WAKTU_HUJAN:
        raise ValueError("Pilihan hujan tidak dikenal.")
    mm = HUJAN_KATEGORI[kategori]
    if mm <= 0:
        return None
    a, b = WAKTU_HUJAN[waktu]
    return (a, b, mm)


def cuaca_dari_pilihan(pilihan, waktu="Sore (14-18)"):
    if pilihan not in CUACA_PILIHAN:
        raise ValueError(f"Pilihan cuaca tidak dikenal: {pilihan}")
    kd, kategori = CUACA_PILIHAN[pilihan]
    return kd, hujan_dari_pilihan(kategori, waktu)


def ringkas_hemat(kwh_biasa, kwh_agrisurya, tarif):
    selisih = (kwh_biasa - kwh_agrisurya) * tarif
    if selisih >= 0:
        return "Hemat dibanding cara biasa", selisih, None
    return ("Lebih mahal dari cara biasa", -selisih,
            "Lahan sedang sangat kering. AgriSurya memberi air lebih banyak daripada jadwal biasa "
            "agar tanaman cepat pulih, sehingga listriknya lebih besar.")


def cuaca_dua_hari(kd_hari_ini, hujan_hari_ini, kd_besok, hujan_besok):
    return [{"nama": "Hari ini", "kd": kd_hari_ini, "hujan": hujan_hari_ini},
            {"nama": "Besok", "kd": kd_besok, "hujan": hujan_besok}]


def indeks_jam(jam):
    if not 0 <= jam < 24:
        raise ValueError("Jam harus di antara 0 dan 24.")
    return int(round(jam / DT_JAM)) % LANGKAH_PER_HARI
