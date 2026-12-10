"""Model cuaca, PLTS, baterai, tandon, dan neraca air tanah."""
import math
import numpy as np
from konfigurasi import DT_JAM, LANGKAH_PER_HARI, CUACA_KERING, IRRADIASI_CERAH


def periksa_cuaca(cuaca_harian):
    if not cuaca_harian:
        raise ValueError("Data cuaca kosong: isi minimal satu hari.")
    for c in cuaca_harian:
        if not math.isfinite(c["kd"]) or not 0.0 <= c["kd"] <= 1.0:
            raise ValueError(f"{c['nama']}: indeks kecerahan harus antara 0 dan 1.")
        if c["hujan"]:
            mulai, selesai, total = c["hujan"]
            if not all(math.isfinite(v) for v in (mulai, selesai, total)):
                raise ValueError(f"{c['nama']}: data hujan harus berupa angka.")
            if not 0 <= total <= 500:
                raise ValueError(f"{c['nama']}: curah hujan harus 0-500 mm.")
            if not 0 <= mulai < selesai <= 24:
                raise ValueError(f"{c['nama']}: jam hujan harus 0-24 dan jam mulai < jam selesai.")


def buat_cuaca(cuaca_harian=CUACA_KERING, seed=7):
    """Irradiasi (kW/m2), hujan dan ET0 (mm per langkah) untuk setiap 15 menit."""
    periksa_cuaca(cuaca_harian)
    n = len(cuaca_harian) * LANGKAH_PER_HARI
    rng = np.random.default_rng(seed)
    jam = np.arange(n) * DT_JAM % 24
    hari = np.arange(n) // LANGKAH_PER_HARI
    g_puncak = IRRADIASI_CERAH * math.pi / (2 * 12)
    irr = np.zeros(n)
    hujan = np.zeros(n)
    et0 = np.zeros(n)

    for d, c in enumerate(cuaca_harian):
        idx = np.where(hari == d)[0]
        h = jam[idx] + DT_JAM / 2
        bentuk = np.clip(np.sin(math.pi * (h - 6) / 12), 0, None)
        # pada hari berawan irradiasi naik-turun karena awan lewat
        awan = 1.0 if c["kd"] >= 0.95 else np.clip(
            rng.normal(1.0, 0.35 * (1 - c["kd"]), len(idx)), 0.2, 1.6)
        g = g_puncak * c["kd"] * bentuk * awan
        g *= (IRRADIASI_CERAH * c["kd"]) / max(g.sum() * DT_JAM, 1e-9)
        irr[idx] = g

        if c["hujan"]:
            mulai, selesai, total = c["hujan"]
            m = (h >= mulai) & (h < selesai)
            if m.sum() > 0:
                hujan[idx[m]] = total / m.sum()

        et0_harian = 2.2 + 2.3 * c["kd"]
        siang = bentuk / bentuk.sum()
        et0[idx] = et0_harian * (0.9 * siang + 0.1 / len(idx))

    return {"jam": jam, "hari": hari, "irradiasi": irr, "harian": cuaca_harian,
            "hujan": hujan, "et0": et0}


def daya_pv(irradiasi_kw_m2, p):
    return p.pv_kwp * irradiasi_kw_m2 * p.performance_ratio


class Baterai:
    def __init__(self, p):
        self.kap = p.baterai_kwh
        self.e_min = p.soc_min * p.baterai_kwh
        self.energi = p.soc_awal * p.baterai_kwh
        self.eta_c = p.efisiensi_cas
        self.eta_d = p.efisiensi_buang
        self.p_maks = p.daya_baterai_maks

    @property
    def soc(self):
        return self.energi / self.kap if self.kap > 0 else 0.0

    def cas(self, daya_tersedia):
        if self.kap <= 0:
            return 0.0
        ruang = (self.kap - self.energi) / (self.eta_c * DT_JAM)
        p = max(0.0, min(daya_tersedia, self.p_maks, ruang))
        self.energi += p * self.eta_c * DT_JAM
        return p

    def buang(self, daya_diminta, batas_soc=None):
        if self.kap <= 0:
            return 0.0
        e_bawah = self.e_min if batas_soc is None else max(self.e_min, batas_soc * self.kap)
        isi = max(0.0, (self.energi - e_bawah) * self.eta_d / DT_JAM)
        p = max(0.0, min(daya_diminta, self.p_maks, isi))
        self.energi -= p / self.eta_d * DT_JAM
        return p


class Tandon:
    def __init__(self, p):
        self.kap = p.tandon_m3
        self.isi = min(p.tandon_awal, p.tandon_m3)

    @property
    def persen(self):
        return self.isi / self.kap

    def tambah(self, volume):
        masuk = min(volume, self.kap - self.isi)
        self.isi += masuk
        return masuk

    def ambil(self, volume):
        keluar = min(volume, self.isi)
        self.isi -= keluar
        return keluar


class ZonaLahan:
    def __init__(self, pz):
        self.p = pz
        self.theta = pz.theta_awal

    def kedalaman_air_mm(self, theta):
        return theta * self.p.zr * 1000.0

    def defisit_mm(self):
        return max(0.0, (self.p.theta_target - self.theta) * self.p.zr * 1000.0)

    def langkah(self, et0_mm, hujan_mm, irigasi_m3, eta_tetes, fraksi_hujan):
        """Neraca air satu langkah (FAO-56). Hasil: (air terbuang m3, Ks)."""
        p = self.p
        taw = (p.fc - p.wp) * p.zr * 1000.0
        raw = p.p * taw
        dr = (p.fc - self.theta) * p.zr * 1000.0
        ks = 1.0 if dr <= raw else max(0.0, (taw - dr) / (taw - raw))

        etc = ks * p.kc * et0_mm
        irigasi_mm = irigasi_m3 * eta_tetes / p.luas_m2 * 1000.0
        masuk_mm = hujan_mm * fraksi_hujan + irigasi_mm
        air_mm = self.kedalaman_air_mm(self.theta) + masuk_mm - etc

        batas_atas = self.kedalaman_air_mm(p.fc)
        lebih_mm = max(0.0, air_mm - batas_atas)       # meresap ke bawah zona akar
        air_mm = min(max(air_mm, self.kedalaman_air_mm(p.wp)), batas_atas)
        self.theta = air_mm / (p.zr * 1000.0)
        return lebih_mm / 1000.0 * p.luas_m2, ks
