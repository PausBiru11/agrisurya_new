"""Parameter sistem AgriSurya dan skenario cuaca bawaan."""
from dataclasses import dataclass, field

DT_JAM = 0.25                        # langkah simulasi 15 menit
LANGKAH_PER_HARI = int(24 / DT_JAM)
IRRADIASI_CERAH = 5.8                # kWh/m2/hari

# kd = indeks kecerahan (1 = cerah penuh), hujan = (jam mulai, jam selesai, mm)
CUACA_KERING = [
    {"nama": "Hari 1", "kd": 1.00, "hujan": None},
    {"nama": "Hari 2", "kd": 0.95, "hujan": None},
    {"nama": "Hari 3", "kd": 0.90, "hujan": None},
    {"nama": "Hari 4", "kd": 0.40, "hujan": (14.0, 16.0, 6.0)},
    {"nama": "Hari 5", "kd": 0.55, "hujan": None},
    {"nama": "Hari 6", "kd": 0.95, "hujan": None},
    {"nama": "Hari 7", "kd": 1.00, "hujan": None},
]
CUACA_HUJAN = [
    {"nama": "Hari 1", "kd": 1.00, "hujan": None},
    {"nama": "Hari 2", "kd": 0.95, "hujan": None},
    {"nama": "Hari 3", "kd": 0.45, "hujan": (6.0, 8.0, 4.0)},
    {"nama": "Hari 4", "kd": 0.35, "hujan": (13.0, 16.0, 18.0)},
    {"nama": "Hari 5", "kd": 0.85, "hujan": None},
    {"nama": "Hari 6", "kd": 1.00, "hujan": None},
    {"nama": "Hari 7", "kd": 0.70, "hujan": (15.0, 17.0, 8.0)},
]
PRESET_CUACA = {"Minggu akhir kemarau": CUACA_KERING,
                "Minggu awal musim hujan": CUACA_HUJAN}


@dataclass
class ParamListrik:
    pv_kwp: float = 6.0
    performance_ratio: float = 0.80
    baterai_kwh: float = 10.0
    soc_min: float = 0.20             # DoD 80%
    soc_awal: float = 0.50
    efisiensi_cas: float = 0.95
    efisiensi_buang: float = 0.95
    daya_baterai_maks: float = 5.0    # kW
    daya_pln_maks: float = 7.0        # kW, sambungan 7,7 kVA
    tarif_pln: float = 1444.70        # Rp/kWh
    faktor_emisi: float = 0.682       # kg CO2/kWh


@dataclass
class ParamAir:
    pompa_sumur_kw: float = 2.2
    debit_sumur: float = 12.0         # m3/jam
    pompa_drip_kw: float = 0.9
    debit_drip: float = 12.0          # m3/jam, satu zona sekaligus
    tandon_m3: float = 50.0
    tandon_awal: float = 30.0
    efisiensi_tetes: float = 0.90
    fraksi_hujan_efektif: float = 0.70


@dataclass
class ParamZona:
    nama: str
    luas_m2: float
    kc: float
    fc: float            # kapasitas lapang (m3/m3)
    wp: float            # titik layu permanen (m3/m3)
    theta_awal: float
    zr: float = 0.40     # kedalaman akar (m)
    p: float = 0.30      # fraksi deplesi cabai (FAO-56)

    @property
    def theta_ambang(self):
        return self.fc - self.p * (self.fc - self.wp)

    @property
    def theta_target(self):
        # tidak diisi sampai penuh supaya masih ada ruang untuk hujan
        return self.fc - 0.02

    @property
    def theta_mulai(self):
        return self.theta_ambang + 0.008

    @property
    def theta_kritis(self):
        return self.theta_ambang - 0.03


def zona_default():
    return [
        ParamZona("Zona 1", 2500, kc=1.05, fc=0.30, wp=0.14, theta_awal=0.270),
        ParamZona("Zona 2", 2500, kc=0.85, fc=0.30, wp=0.14, theta_awal=0.260),
        ParamZona("Zona 3", 2500, kc=1.05, fc=0.30, wp=0.14, theta_awal=0.290),
        ParamZona("Zona 4", 2500, kc=1.05, fc=0.20, wp=0.08, theta_awal=0.180),
    ]


@dataclass
class ParamBeban:
    # beban kritis (kW)
    kontroler_sensor: float = 0.06
    cold_storage_siang: float = 0.50
    cold_storage_malam: float = 0.35
    penerangan: float = 0.30          # 18.00-23.00


@dataclass
class ParamEMS:
    jam_siram_mulai: float = 6.0
    jam_siram_selesai: float = 17.0
    horizon_ramalan_jam: float = 12.0
    soc_cadangan_siang: float = 0.40
    porsi_baterai_pompa: float = 0.30
    tandon_darurat: float = 8.0


@dataclass
class ParamTimer:
    jam_sesi: tuple = (6.0, 15.0)
    volume_per_zona: float = 6.0
    pelampung_on: float = 0.40


@dataclass
class Konfigurasi:
    listrik: ParamListrik = field(default_factory=ParamListrik)
    air: ParamAir = field(default_factory=ParamAir)
    zona: list = field(default_factory=zona_default)
    beban: ParamBeban = field(default_factory=ParamBeban)
    ems: ParamEMS = field(default_factory=ParamEMS)
    timer: ParamTimer = field(default_factory=ParamTimer)
    padam: tuple = (4, 18.0, 22.0)    # (hari ke-, jam mulai, jam selesai) atau None


def _angka(nilai, nama, bawah=None, atas=None, boleh_nol=True):
    if not isinstance(nilai, (int, float)) or nilai != nilai or nilai in (float("inf"), float("-inf")):
        raise ValueError(f"{nama} harus berupa angka.")
    if bawah is not None and (nilai < bawah if boleh_nol else nilai <= bawah):
        raise ValueError(f"{nama} terlalu kecil.")
    if atas is not None and nilai > atas:
        raise ValueError(f"{nama} terlalu besar.")


def periksa_konfigurasi(cfg):
    """Validasi terpusat sebelum simulasi; pesan tidak memuat nilai masukan."""
    pl, pa = cfg.listrik, cfg.air
    _angka(pl.pv_kwp, "Kapasitas PLTS", 0, 100)
    _angka(pl.baterai_kwh, "Kapasitas baterai", 0, 200)
    _angka(pl.soc_min, "Batas SOC minimum", 0, 0.9)
    _angka(pl.soc_awal, "SOC awal", 0, 1)
    _angka(pl.performance_ratio, "Performance ratio", 0, 1, boleh_nol=False)
    _angka(pl.tarif_pln, "Tarif PLN", 0, 10_000)
    _angka(pa.tandon_m3, "Kapasitas tandon", 1, 1000)
    _angka(pa.tandon_awal, "Isi awal tandon", 0, pa.tandon_m3)
    _angka(pa.debit_sumur, "Debit pompa sumur", 0, 200, boleh_nol=False)
    _angka(pa.pompa_sumur_kw, "Daya pompa sumur", 0, 50, boleh_nol=False)
    if not cfg.zona:
        raise ValueError("Minimal harus ada satu zona lahan.")
    for z in cfg.zona:
        _angka(z.luas_m2, f"Luas {z.nama}", 0, 1_000_000, boleh_nol=False)
        if not 0 < z.wp < z.fc < 0.6:
            raise ValueError(f"{z.nama}: titik layu harus di bawah kapasitas lapang.")
        _angka(z.theta_awal, f"Kadar air awal {z.nama}", 0, z.fc)
    if cfg.padam is not None:
        hari, mulai, selesai = cfg.padam
        if not 0 <= mulai < selesai <= 24:
            raise ValueError("Jam pemadaman PLN harus 0-24 dan jam mulai < jam selesai.")
