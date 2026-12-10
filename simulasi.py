"""Simulasi per 15 menit untuk skenario A (PLN + jadwal tetap), B (PLTS + baterai +
jadwal tetap), dan C (PLTS + baterai + EMS), serta indikator kinerjanya."""
import numpy as np
from konfigurasi import DT_JAM, periksa_konfigurasi
from komponen import buat_cuaca, daya_pv, Baterai, Tandon, ZonaLahan
from strategi import KontrolTimer, KontrolCerdas


def beban_kritis(jam, pb):
    p = pb.kontroler_sensor
    p += pb.cold_storage_siang if 8 <= jam < 18 else pb.cold_storage_malam
    if 18 <= jam < 23:
        p += pb.penerangan
    return p


def sedang_padam(hari, jam, padam):
    if padam is None:
        return False
    d, mulai, selesai = padam
    return hari == d and mulai <= jam < selesai


def jalankan(skenario, cfg, cuaca=None, mulai=0, langkah=None):
    """mulai: indeks langkah awal; langkah: jumlah langkah (bawaan sampai data cuaca habis)."""
    if skenario not in ("A", "B", "C"):
        raise ValueError("Skenario harus 'A', 'B', atau 'C'.")
    periksa_konfigurasi(cfg)
    cuaca = cuaca or buat_cuaca()
    n_total = len(cuaca["jam"])
    n = (n_total - mulai) if langkah is None else langkah
    if mulai < 0 or mulai + n > n_total:
        raise ValueError("Rentang waktu simulasi melebihi data cuaca.")
    pl, pa = cfg.listrik, cfg.air
    pakai_pv = skenario in ("B", "C")
    bat = Baterai(pl) if pakai_pv else None
    tandon = Tandon(pa)
    zona = [ZonaLahan(z) for z in cfg.zona]
    kontrol = KontrolCerdas(cfg) if skenario == "C" else KontrolTimer(cfg)
    nz = len(zona)

    kolom = ["pv", "beban_kritis", "p_sumur", "p_drip", "beban_total",
             "pv_ke_beban", "cas", "buang", "pln", "terbuang_pv",
             "tak_terlayani", "soc", "tandon", "dipompa", "drainase"]
    log = {c: np.zeros(n) for c in kolom}
    log["theta"] = np.zeros((n, nz))
    log["ks"] = np.zeros((n, nz))
    log["irigasi"] = np.zeros((n, nz))
    log["alasan"] = [None] * n

    for j in range(n):
        k = mulai + j
        jam, hari = cuaca["jam"][k], cuaca["hari"][k]
        pv = daya_pv(cuaca["irradiasi"][k], pl) if pakai_pv else 0.0
        bk = beban_kritis(jam, cfg.beban)
        padam = sedang_padam(hari, jam, cfg.padam)
        akhir = min(n_total, k + int(cfg.ems.horizon_ramalan_jam / DT_JAM))
        info = {"pv_kw": pv, "beban_kritis_kw": bk, "padam": padam,
                "soc": bat.soc if bat else 0.0,
                "hujan_ramalan_mm": cuaca["hujan"][k:akhir].sum(),
                "hujan_sekarang_mm": cuaca["hujan"][k]}

        kep = kontrol.putuskan(k, jam, zona, tandon, info)
        log["alasan"][j] = kep.get("alasan", [])

        # aliran air
        dipompa = 0.0
        if kep["pompa_sumur"]:
            dipompa = tandon.tambah(pa.debit_sumur * DT_JAM)
        p_sumur = pa.pompa_sumur_kw * dipompa / (pa.debit_sumur * DT_JAM)

        irigasi = np.zeros(nz)
        if kep["zona_siram"] is not None:
            vol_ingin = pa.debit_drip * DT_JAM
            if skenario != "C":
                vol_ingin = min(vol_ingin, kontrol.antrian[0][1])
            vol = tandon.ambil(vol_ingin)
            irigasi[kep["zona_siram"]] = vol
            kontrol.catat_siram(vol)
        p_drip = pa.pompa_drip_kw * irigasi.sum() / (pa.debit_drip * DT_JAM)

        drain = 0.0
        for i, z in enumerate(zona):
            d, ks = z.langkah(cuaca["et0"][k], cuaca["hujan"][k], irigasi[i],
                              pa.efisiensi_tetes, pa.fraksi_hujan_efektif)
            drain += d
            log["theta"][j, i], log["ks"][j, i] = z.theta, ks
        log["irigasi"][j] = irigasi

        # aliran energi: PLTS -> baterai -> PLN (R7, R8)
        beban = bk + p_sumur + p_drip
        pv_ke_beban = min(pv, beban)
        sisa_pv = pv - pv_ke_beban
        kurang = beban - pv_ke_beban
        cas = bat.cas(sisa_pv) if bat else 0.0
        terbuang = sisa_pv - cas                     # kelebihan PLTS tidak dibayar PLN
        buang = 0.0
        if bat and kurang > 0:
            batas = None
            if skenario == "C" and 6 <= jam < 17 and not padam:
                batas = cfg.ems.soc_cadangan_siang
            buang = bat.buang(kurang, batas_soc=batas)
        kurang -= buang
        pln = 0.0 if padam else min(kurang, pl.daya_pln_maks)
        tak = kurang - pln

        for c, v in zip(kolom, [pv, bk, p_sumur, p_drip, beban, pv_ke_beban,
                                cas, buang, pln, terbuang, tak,
                                bat.soc if bat else np.nan, tandon.isi,
                                dipompa, drain]):
            log[c][j] = v
        assert abs(pv - (pv_ke_beban + cas + terbuang)) < 1e-9
        assert abs(beban - (pv_ke_beban + buang + pln + tak)) < 1e-9

    log["cuaca"] = {kunci: (nilai[mulai:mulai + n] if hasattr(nilai, "__len__")
                            and len(nilai) == n_total else nilai) for kunci, nilai in cuaca.items()}
    return log


def kinerja(log, cfg):
    pl = cfg.listrik
    e = lambda x: float(np.nansum(x) * DT_JAM)          # kW -> kWh
    pv, pln = e(log["pv"]), e(log["pln"])
    pakai_pv = e(log["pv_ke_beban"]) + e(log["cas"])
    beban = e(log["beban_total"])
    et0 = log["cuaca"]["et0"]
    et_pot = et_hilang = simpan = 0.0
    for i, z in enumerate(cfg.zona):
        mm_ke_m3 = z.luas_m2 / 1000.0
        et_pot += float((z.kc * et0).sum()) * mm_ke_m3
        et_hilang += float(((1 - log["ks"][:, i]) * z.kc * et0).sum()) * mm_ke_m3
        simpan += (log["theta"][-1, i] - z.theta_awal) * z.zr * z.luas_m2
    return {
        "Energi beban (kWh)": beban,
        "Produksi PLTS (kWh)": pv,
        "PLTS terbuang (kWh)": e(log["terbuang_pv"]),
        "Energi dari PLN (kWh)": pln,
        "Biaya listrik (Rp)": pln * pl.tarif_pln,
        "Emisi CO2 (kg)": pln * pl.faktor_emisi,
        "Pemanfaatan PLTS (%)": 100 * pakai_pv / pv if pv > 0 else 0.0,
        "Kemandirian energi (%)": 100 * (1 - pln / beban) if beban > 0 else 0.0,
        "Air dipompa (m3)": float(log["dipompa"].sum()),
        "Air irigasi (m3)": float(log["irigasi"].sum()),
        "Air terbuang/perkolasi (m3)": float(log["drainase"].sum()),
        "Perubahan simpanan air tanah (m3)": float(simpan),
        "Kekurangan ET akibat stres (%)": 100 * et_hilang / et_pot,
        "Energi tak terlayani (kWh)": e(log["tak_terlayani"]),
        "Energi pompa (kWh)": e(log["p_sumur"]) + e(log["p_drip"]),
        "Pompa sumur saat ada matahari (%)":
            100 * e(log["p_sumur"] * (log["cuaca"]["irradiasi"] > 0.05))
            / max(e(log["p_sumur"]), 1e-9),
    }
