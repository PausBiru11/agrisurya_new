"""AgriSurya: sistem pendukung keputusan irigasi dan energi surya (versi web Flask).
Jalankan di komputer:  flask --app app run   lalu buka http://127.0.0.1:5000"""
import csv
import io
import logging
import math
import os
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from urllib.parse import urlencode

import numpy as np
from flask import Flask, Response, render_template, request
from werkzeug.exceptions import HTTPException

import grafik
from konfigurasi import Konfigurasi, PRESET_CUACA, DT_JAM, LANGKAH_PER_HARI
from komponen import buat_cuaca
from simulasi import jalankan, kinerja
from perancangan import (MasukanUkuran, hitung_ukuran, susun_jadwal, cuaca_dua_hari, indeks_jam,
                         KONDISI_TANAH, CIRI_TANAH, WAKTU_HUJAN, CUACA_PILIHAN,
                         theta_dari_kondisi, cuaca_dari_pilihan, ringkas_hemat)

app = Flask(__name__, static_folder="public/static", static_url_path="/static")
LOG = logging.getLogger("agrisurya")

HUTAN, SURYA, AIR, AIR_TUA, MERAH, ABU = "#174B35", "#E8A33D", "#DCEEF3", "#2B7A94", "#C0392B", "#9AA39C"
WARNA = {"A": ABU, "B": SURYA, "C": HUTAN}
WARNA_ZONA = [HUTAN, AIR_TUA, "#7FA650", SURYA]
NAMA = {"A": "A: Cara biasa", "B": "B: PLTS tanpa EMS", "C": "C: AgriSurya"}
MENU = {"jadwal": ("Jadwal Hari Ini", "A", "Dasbor dan penjadwalan irigasi"),
        "hemat": ("Hemat Berapa?", "B", "Manajemen energi dan simulasi"),
        "ukuran": ("Hitung Ukuran", "C", "Perancangan dan optimasi ukuran sistem"),
        "cara": ("Cara Kerja", "D", "Panduan sistem dan pusat edukasi")}
ISI_TANDON = {"0": "Kosong", "25": "¼", "50": "½", "75": "¾", "100": "Penuh"}
MUSIM = {"kemarau": ("Musim kemarau", "Minggu akhir kemarau"), "hujan": ("Musim hujan", "Minggu awal musim hujan"),
         "atur": ("Atur sendiri", None)}
PILIHAN_BATERAI, PILIHAN_TANDON = [0, 5, 10, 15, 20, 30], [20, 35, 50, 75, 100]
BAWAAN_TANAH = ["Lembap", "Mulai kering", "Basah", "Mulai kering"]


def rupiah(x):
    return "Rp" + f"{x:,.0f}".replace(",", ".")


def angka(x, d=1):
    return f"{x:,.{d}f}".replace(",", "_").replace(".", ",").replace("_", ".")


app.jinja_env.filters.update(rupiah=rupiah, angka=angka)


def jam_sekarang():
    # AGRISURYA_JAM dipakai saat pengujian agar hasil tidak bergantung jam
    if os.environ.get("AGRISURYA_JAM"):
        return int(os.environ["AGRISURYA_JAM"])
    return (datetime.now(timezone.utc) + timedelta(hours=7)).hour


class Isian:
    """Membaca isian dari alamat halaman dan memeriksanya di server.
    Pesan salah hanya menyebut nama isian dan batasnya, tidak mengulang nilai yang dikirim."""

    def __init__(self, args):
        self.args, self.salah = args, []

    def angka(self, kunci, bawaan, lo, hi, label):
        teks = self.args.get(kunci, "").strip()
        if not teks:
            return bawaan
        try:
            v = float(teks.replace(",", "."))
        except ValueError:
            v = math.nan
        if not math.isfinite(v) or not lo <= v <= hi:
            self.salah.append(f"{label} harus berupa angka antara {angka(lo, 2)} dan {angka(hi, 2)}.")
            return bawaan
        return v

    def pilih(self, kunci, pilihan, bawaan, label):
        v = self.args.get(kunci, bawaan)
        if v not in pilihan:
            self.salah.append(f"Pilihan {label} tidak dikenal.")
            return bawaan
        return v

    def centang(self, kunci, bawaan):
        nilai = self.args.getlist(kunci)
        return nilai[-1] == "1" if nilai else bawaan

    def daftar(self, kunci, pilihan, bawaan):
        if "u" not in self.args:
            return bawaan
        return [p for p in pilihan if str(p) in self.args.getlist(kunci)]


def baca_sistem(isian):
    return {"pv": isian.angka("pv", 6.0, 0, 30, "Kapasitas PLTS"),
            "bat": isian.angka("bat", 10.0, 0, 50, "Kapasitas baterai"),
            "tdn": isian.angka("tdn", 50.0, 10, 200, "Kapasitas tandon"),
            "tarif": isian.angka("tarif", 1444.70, 500, 5000, "Tarif PLN")}


def buat_cfg(pv, bat, tdn, tarif, padam=True):
    cfg = Konfigurasi()
    cfg.listrik.pv_kwp, cfg.listrik.baterai_kwh, cfg.listrik.tarif_pln = pv, bat, tarif
    cfg.air.tandon_m3 = tdn
    cfg.air.tandon_awal = min(30.0, 0.6 * tdn)
    cfg.padam = (4, 18.0, 22.0) if padam else None
    return cfg


def status_zona(z, theta):
    if theta < z.theta_ambang:
        return "kritis"
    if theta < z.theta_mulai:
        return "perhatian"
    return "normal"


@lru_cache(maxsize=32)
def simulasi_mingguan(param, cuaca):
    cfg = buat_cfg(*param)
    cu = buat_cuaca([{"nama": n, "kd": kd, "hujan": h} for n, kd, h in cuaca])
    log = {s: jalankan(s, cfg, cu) for s in "ABC"}
    return log, {s: kinerja(log[s], cfg) for s in "ABC"}


@lru_cache(maxsize=16)
def sensitivitas(pv, tarif, daftar_baterai, daftar_tandon):
    cu = buat_cuaca(PRESET_CUACA["Minggu akhir kemarau"])
    mat = {s: np.zeros((len(daftar_baterai), len(daftar_tandon))) for s in "BC"}
    for s in "BC":
        for i, b in enumerate(daftar_baterai):
            for j, t in enumerate(daftar_tandon):
                cfg = buat_cfg(pv, b, t, tarif, True)
                mat[s][i, j] = kinerja(jalankan(s, cfg, cu), cfg)["Energi dari PLN (kWh)"]
    return mat


def label_jam(jam_mulai, n):
    teks = []
    for k in range(n):
        j = jam_mulai + k * DT_JAM
        teks.append(f"{int(j) % 24:02d}.{int(round((j % 1) * 60)):02d}" if k % 4 == 0 else "")
    return teks


# Menu 1: Jadwal Hari Ini (Modul A)
def data_jadwal(isian, sistem):
    cfg = buat_cfg(sistem["pv"], sistem["bat"], sistem["tdn"], sistem["tarif"], padam=False)
    alat = isian.centang("alat", False)
    zona = []
    for i, z in enumerate(cfg.zona):
        pilihan = isian.pilih(f"z{i + 1}", KONDISI_TANAH, BAWAAN_TANAH[i], f"kondisi {z.nama}")
        persen = round(theta_dari_kondisi(z, pilihan) * 100, 1)
        if alat:
            persen = isian.angka(f"t{i + 1}", persen, round(z.wp * 100, 1), round(z.fc * 100, 1),
                                 f"Kadar air {z.nama} (%)")
        zona.append({"z": z, "pilihan": pilihan, "persen": persen, "theta": persen / 100,
                     "label": z.nama + (" (pasir)" if z.fc < 0.25 else "")})
    cuaca = []
    for k, (hari, awal) in enumerate((("hari ini", "Cerah"), ("besok", "Cerah berawan"))):
        pil = isian.pilih(f"c{k}", CUACA_PILIHAN, awal, f"cuaca {hari}")
        waktu = isian.pilih(f"w{k}", WAKTU_HUJAN, "Sore (14-18)", f"waktu hujan {hari}")
        cuaca.append({"hari": hari, "pilihan": pil, "waktu": waktu, "nilai": cuaca_dari_pilihan(pil, waktu)})
    isi = isian.pilih("isi", ISI_TANDON, "50", "isi tandon")
    soc = int(isian.angka("soc", 60, 20, 100, "Isi baterai (%)"))
    jam_now = int(isian.angka("jam", jam_sekarang(), 0, 23, "Jam mulai jadwal"))
    data = {"zona": zona, "cuaca": cuaca, "alat": alat, "isi": isi, "soc": soc, "jam": jam_now}
    if isian.salah:
        return data

    for d in zona:
        d["z"].theta_awal = d["theta"]
    cfg.air.tandon_awal = int(isi) / 100 * sistem["tdn"]
    cfg.listrik.soc_awal = soc / 100
    (kd0, h0), (kd1, h1) = cuaca[0]["nilai"], cuaca[1]["nilai"]
    cu = buat_cuaca(cuaca_dua_hari(kd0, h0, kd1, h1))
    mulai = indeks_jam(jam_now)
    log = jalankan("C", cfg, cu, mulai=mulai, langkah=LANGKAH_PER_HARI)
    log_a = jalankan("A", cfg, cu, mulai=mulai, langkah=LANGKAH_PER_HARI)
    nama_zona = [z.nama for z in cfg.zona]
    jadwal = susun_jadwal(log, jam_now, nama_zona)
    pln, pln_a = float(log["pln"].sum() * DT_JAM), float(log_a["pln"].sum() * DT_JAM)

    sekarang = []
    zon = np.nonzero(log["irigasi"][0])[0]
    if len(zon):
        sekarang.append(f"siram {cfg.zona[zon[0]].nama}")
    if log["p_sumur"][0] > 0:
        sekarang.append("nyalakan pompa sumur")
    alasan = []
    for a in log["alasan"][0] or []:
        kode, _, teks = a.partition(": ")
        alasan.append((kode, teks) if kode.startswith("R") and teks else ("", a))
    berikut = next((r for r in jadwal if r["Mulai"] != f"{jam_now:02d}.00"), None)
    hemat_air = 0.0
    if h0 or h1:
        tanpa_hujan = jalankan("C", cfg, buat_cuaca(cuaca_dua_hari(kd0, None, kd1, None)),
                               mulai=mulai, langkah=LANGKAH_PER_HARI)
        hemat_air = float(tanpa_hujan["irigasi"].sum() - log["irigasi"].sum())

    jadwal_zona = {}
    for r in jadwal:
        for n in nama_zona:
            if r["Kegiatan"].startswith(f"Siram {n} ") and n not in jadwal_zona:
                jadwal_zona[n] = r["Mulai"] + (" besok" if r["Hari"] == "Besok" else "")
    for d in zona:
        z = d["z"]
        rentang = z.fc - z.wp
        d.update(status=status_zona(z, d["theta"]), posisi=100 * (d["theta"] - z.wp) / rentang,
                 ambang=100 * (z.theta_ambang - z.wp) / rentang, siram=jadwal_zona.get(z.nama),
                 tanah="pasir" if z.fc < 0.25 else "lempung")
    status = [d["status"] for d in zona]
    label_hemat, nilai_hemat, catatan = ringkas_hemat(pln_a, pln, sistem["tarif"])

    lab = label_jam(jam_now, LANGKAH_PER_HARI)
    g_daya = grafik.garis(lab, [
        {"nama": "Produksi surya (kW)", "nilai": log["pv"], "warna": SURYA, "jenis": "area"},
        {"nama": "Daya pompa (kW)", "nilai": log["p_sumur"] + log["p_drip"], "warna": HUTAN, "jenis": "batang"},
        {"nama": "Ambil dari PLN (kW)", "nilai": log["pln"], "warna": MERAH, "putus": True}],
        "Daya (kW)", "Pukul", judul="Daya listrik per 15 menit")
    g_tanah = grafik.garis(lab, [{"nama": z.nama, "nilai": log["theta"][:, i] * 100, "warna": WARNA_ZONA[i]}
                                 for i, z in enumerate(cfg.zona)], "Kadar air (%)", "Pukul",
                           [(cfg.zona[0].theta_ambang * 100, "batas stres (lempung)", MERAH),
                            (cfg.zona[3].theta_ambang * 100, "batas stres (pasir)", SURYA)],
                           judul="Kadar air tanah per zona")
    data.update(hitung=True, sekarang=sekarang, alasan=alasan, berikut=berikut, jadwal=jadwal,
                hemat_air=hemat_air, pln=pln, air=float(log["irigasi"].sum()), label_hemat=label_hemat,
                nilai_hemat=nilai_hemat, catatan=catatan, perlu=sum(s != "normal" for s in status),
                terburuk="kritis" if "kritis" in status else ("perhatian" if "perhatian" in status else "normal"),
                kritis=[d["z"].nama for d in zona if d["status"] == "kritis"],
                pv_kwh=float(log["pv"].sum() * DT_JAM), soc_akhir=float(log["soc"][-1]) * 100,
                tandon_awal=cfg.air.tandon_awal, tandon_akhir=float(log["tandon"][-1]),
                g_daya=g_daya, g_tanah=g_tanah)
    return data


# Menu 2: Hemat Berapa? (Modul B)
def data_hemat(isian, sistem):
    musim = isian.pilih("musim", MUSIM, "kemarau", "cuaca seminggu")
    padam = isian.centang("padam", True)
    contoh = PRESET_CUACA["Minggu akhir kemarau"]
    hari = []
    for i, c in enumerate(contoh, 1):
        h = c["hujan"] or (14.0, 16.0, 0.0)
        hari.append({"nama": c["nama"], "i": i,
                     "kd": isian.angka(f"d{i}k", c["kd"], 0, 1, f"Kecerahan hari {i}"),
                     "mm": isian.angka(f"d{i}h", h[2], 0, 500, f"Hujan hari {i} (mm)"),
                     "mulai": isian.angka(f"d{i}m", h[0], 0, 23.75, f"Jam mulai hujan hari {i}"),
                     "selesai": isian.angka(f"d{i}s", h[1], 0.25, 24, f"Jam selesai hujan hari {i}")})
    data = {"musim": musim, "padam": padam, "hari": hari}
    if isian.salah:
        return data
    if musim == "atur":
        cuaca = tuple((d["nama"], d["kd"], (d["mulai"], d["selesai"], d["mm"]) if d["mm"] > 0 else None)
                      for d in hari)
    else:
        cuaca = tuple((c["nama"], c["kd"], c["hujan"]) for c in PRESET_CUACA[MUSIM[musim][1]])
    param = (sistem["pv"], sistem["bat"], sistem["tdn"], sistem["tarif"], padam)
    try:
        logm, hasil = simulasi_mingguan(param, cuaca)
    except ValueError as e:
        isian.salah.append(f"Data cuaca belum benar: {e}")
        return data

    a, c = hasil["A"], hasil["C"]
    label = {"Energi dari PLN (kWh)": "Listrik dari PLN (kWh)", "Biaya listrik (Rp)": "Tagihan listrik (Rp)",
             "Emisi CO2 (kg)": "Emisi CO₂ (kg)", "PLTS terbuang (kWh)": "Listrik surya terbuang (kWh)",
             "Pemanfaatan PLTS (%)": "Listrik surya terpakai (%)", "Air irigasi (m3)": "Air untuk tanaman (m³)",
             "Air terbuang/perkolasi (m3)": "Air meresap terbuang (m³)",
             "Kekurangan ET akibat stres (%)": "Tanaman kekurangan air (%)",
             "Energi tak terlayani (kWh)": "Listrik padam tak terlayani (kWh)"}
    tabel = [[lab] + [rupiah(hasil[s][k]) if "Rp" in lab else angka(hasil[s][k]) for s in "ABC"]
             for k, lab in label.items()]
    tabel.append(["Isi baterai akhir minggu (%)", "–"] + [angka(logm[s]["soc"][-1] * 100, 0) for s in "BC"])
    tabel.append(["Isi tandon akhir minggu (m³)"] + [angka(logm[s]["tandon"][-1], 0) for s in "ABC"])
    mentah = [[lab] + [round(float(hasil[s][k]), 2) for s in "ABC"] for k, lab in label.items()]
    mentah.append(["Isi baterai akhir minggu (%)", ""] + [round(float(logm[s]["soc"][-1]) * 100, 1) for s in "BC"])
    mentah.append(["Isi tandon akhir minggu (m³)"] + [round(float(logm[s]["tandon"][-1]), 1) for s in "ABC"])
    n_hari = len(cuaca)
    g_pln = grafik.batang_kelompok(
        [f"H{d + 1}" for d in range(n_hari)],
        [{"nama": NAMA[s], "warna": WARNA[s],
          "nilai": [float(logm[s]["pln"][d * 96:(d + 1) * 96].sum() * DT_JAM) for d in range(n_hari)]}
         for s in "ABC"], "Energi (kWh)", "Hari ke-", judul="Listrik dari PLN per hari")
    lab_hari = [f"Hari {k // 96 + 1}" if k % 96 == 0 else "" for k in range(len(logm["A"]["pv"]))]
    g_bat = grafik.garis(lab_hari, [{"nama": NAMA[s], "nilai": logm[s]["soc"] * 100, "warna": WARNA[s]}
                                    for s in "BC"], "Isi baterai (%)", judul="Isi baterai")
    g_tdn = grafik.garis(lab_hari, [{"nama": NAMA[s], "nilai": logm[s]["tandon"], "warna": WARNA[s],
                                     "putus": s == "A"} for s in "ABC"], "Isi tandon (m³)", judul="Isi tandon")
    g_tnh = grafik.garis(lab_hari, [{"nama": z.nama, "nilai": logm["C"]["theta"][:, i] * 100,
                                     "warna": WARNA_ZONA[i]} for i, z in enumerate(Konfigurasi().zona)],
                         "Kadar air (%)", judul="Kadar air tanah dengan AgriSurya")
    persen = 100 * (1 - c["Biaya listrik (Rp)"] / max(a["Biaya listrik (Rp)"], 1e-9))
    data.update(hitung=True, a=a, c=c, persen=persen, tabel=tabel, mentah=mentah, g_pln=g_pln, g_bat=g_bat, g_tdn=g_tdn,
                g_tnh=g_tnh, aman_air=c["Kekurangan ET akibat stres (%)"] < 0.5)
    return data


# Menu 3: Hitung Ukuran (Modul C)
def data_ukuran(isian, sistem):
    d = MasukanUkuran()
    m = MasukanUkuran(isian.angka("luas", d.luas_ha, 0.1, 20, "Luas lahan (ha)"),
                      isian.angka("et0", d.et0_cerah, 1, 10, "ET0 hari cerah"),
                      isian.angka("kc", d.kc, 0.3, 1.5, "Koefisien tanaman Kc"),
                      isian.angka("efi", d.efisiensi_irigasi, 0.3, 1, "Efisiensi irigasi"),
                      isian.angka("h", d.tinggi_angkat_m, 5, 150, "Tinggi angkat pompa (m)"),
                      isian.angka("efp", d.efisiensi_pompa, 0.2, 0.9, "Efisiensi pompa"),
                      isian.angka("q", d.debit_pompa_m3j, 1, 100, "Debit pompa (m³/jam)"),
                      isian.angka("bk", d.beban_kritis_kwh, 0, 200, "Beban listrik penting"),
                      isian.angka("bm", d.beban_malam_kwh, 0, 100, "Beban malam"),
                      isian.angka("irr", d.irradiasi, 2, 7, "Irradiasi rata-rata"))
    sb = isian.daftar("sb", PILIHAN_BATERAI, [0, 5, 10, 15, 20])
    st = isian.daftar("st", PILIHAN_TANDON, [20, 35, 50, 75])
    data = {"m": m, "sb": sb, "st": st}
    if isian.salah:
        return data
    hasil_u, catatan = hitung_ukuran(m)
    data.update(hitung=True, hasil=hasil_u, catatan=catatan)
    if sb and st:
        mat = sensitivitas(sistem["pv"], sistem["tarif"], tuple(sb), tuple(st))
        vmax = max(mat["B"].max(), mat["C"].max())
        data["peta"] = [(NAMA[s], grafik.peta_panas(mat[s].tolist(), [f"{t} m³" for t in st],
                                                     [f"{b} kWh" for b in sb], "Kapasitas tandon",
                                                     "Kapasitas baterai", vmax, judul=NAMA[s])) for s in "BC"]
    return data


def susun(menu):
    isian = Isian(request.args)
    sistem = baca_sistem(isian)
    data = {"jadwal": data_jadwal, "hemat": data_hemat, "ukuran": data_ukuran}.get(menu, lambda i, s: {})(isian, sistem)
    kunci_sistem = {k: request.args[k] for k in ("pv", "bat", "tdn", "tarif") if k in request.args}
    return isian, sistem, data, kunci_sistem


@app.route("/")
def halaman():
    menu = request.args.get("menu", "jadwal")
    if menu not in MENU:
        menu = "jadwal"
    isian, sistem, data, kunci_sistem = susun(menu)
    tautan = {k: "?" + urlencode(dict(kunci_sistem, menu=k)) for k in MENU}
    html = render_template("halaman.html", menu=menu, MENU=MENU, tautan=tautan, sistem=sistem, d=data,
                           salah=isian.salah, KONDISI_TANAH=KONDISI_TANAH, CIRI_TANAH=CIRI_TANAH,
                           CUACA_PILIHAN=CUACA_PILIHAN, WAKTU_HUJAN=WAKTU_HUJAN, ISI_TANDON=ISI_TANDON,
                           MUSIM=MUSIM, PILIHAN_BATERAI=PILIHAN_BATERAI, PILIHAN_TANDON=PILIHAN_TANDON,
                           NAMA=NAMA, query=request.query_string.decode())
    resp = Response(html, mimetype="text/html")
    # menu tanpa jam boleh disimpan sebentar di CDN; menu jadwal bergantung jam sekarang
    resp.headers["Cache-Control"] = ("public, max-age=0, s-maxage=60" if menu == "jadwal"
                                     else "public, max-age=0, s-maxage=86400")
    return resp


def kirim_csv(nama, kolom, baris):
    buf = io.StringIO()
    tulis = csv.writer(buf)
    tulis.writerow(kolom)
    tulis.writerows(baris)
    return Response(buf.getvalue(), mimetype="text/csv",
                    headers={"Content-Disposition": f"attachment; filename={nama}"})


@app.route("/unduh/jadwal.csv")
def unduh_jadwal():
    isian, _, data, _ = susun("jadwal")
    if isian.salah:
        return Response("Isian belum benar.", status=400, mimetype="text/plain")
    kolom = ["Hari", "Mulai", "Selesai", "Kegiatan", "Air (m3)"]
    return kirim_csv("jadwal_agrisurya.csv", kolom, [[r[k] for k in kolom] for r in data["jadwal"]])


@app.route("/unduh/hasil.csv")
def unduh_hasil():
    isian, _, data, _ = susun("hemat")
    if isian.salah:
        return Response("Isian belum benar.", status=400, mimetype="text/plain")
    return kirim_csv("hasil_simulasi.csv", ["Indikator", NAMA["A"], NAMA["B"], NAMA["C"]], data["mentah"])


@app.after_request
def kepala_keamanan(resp):
    resp.headers["Content-Security-Policy"] = (
        "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; script-src 'self'; "
        "font-src 'self'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'")
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["Referrer-Policy"] = "no-referrer"
    return resp


@app.errorhandler(Exception)
def galat(e):
    """Galat tak terduga: pengguna melihat pesan umum, rincian hanya masuk log server."""
    if isinstance(e, HTTPException):
        return Response(e.name, status=e.code, mimetype="text/plain")
    LOG.error("Permintaan gagal (%s)", type(e).__name__, exc_info=True)
    return Response(render_template("galat.html"), status=500, mimetype="text/html")
