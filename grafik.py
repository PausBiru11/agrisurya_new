"""Grafik SVG yang disusun langsung dengan Python, tanpa pustaka JavaScript."""
import math
from html import escape

LEBAR, TINGGI = 680, 300
KIRI, KANAN, ATAS, BAWAH = 58, 16, 14, 78


def _skala_bagus(lo, hi, n=5):
    """Batas sumbu dan jarak garis bantu yang 'bulat' (1, 2, 2,5, 5 x 10^k)."""
    if hi - lo < 1e-9:
        hi = lo + 1
    kasar = (hi - lo) / n
    pangkat = 10 ** math.floor(math.log10(kasar))
    langkah = min((m * pangkat for m in (1, 2, 2.5, 5, 10) if m * pangkat >= kasar), default=10 * pangkat)
    awal = math.floor(lo / langkah) * langkah
    akhir = math.ceil(hi / langkah) * langkah
    titik, v = [], awal
    while v <= akhir + langkah * 1e-6:
        titik.append(round(v, 10))
        v += langkah
    return awal, akhir, titik


def _angka(x):
    if abs(x - round(x)) < 1e-9:
        return f"{int(round(x)):,}".replace(",", ".")
    return f"{x:.1f}".replace(".", ",")


def _kerangka(judul_y, judul_x, y0, y1, ticks, label_x, ruang):
    w, h = LEBAR - KIRI - KANAN, TINGGI - ATAS - BAWAH
    ky = lambda v: ATAS + h - (v - y0) / (y1 - y0) * h
    s = []
    for t in ticks:
        y = ky(t)
        s.append(f'<line x1="{KIRI}" x2="{LEBAR - KANAN}" y1="{y:.1f}" y2="{y:.1f}" stroke="#E3E8DF"/>')
        s.append(f'<text x="{KIRI - 6}" y="{y + 4:.1f}" text-anchor="end" class="g-sumbu">{_angka(t)}</text>')
    s.append(f'<line x1="{KIRI}" x2="{LEBAR - KANAN}" y1="{ATAS + h}" y2="{ATAS + h}" stroke="#9AA39C"/>')
    terisi = [i for i, lab in enumerate(label_x) if lab]
    tampil = set(terisi[::max(1, math.ceil(len(terisi) / ruang))])
    lebar_slot = w / len(label_x)
    for i, lab in enumerate(label_x):
        if i in tampil:
            x = KIRI + (i + 0.5) * lebar_slot
            s.append(f'<text x="{x:.1f}" y="{ATAS + h + 16}" text-anchor="middle" class="g-sumbu">{escape(lab)}</text>')
    s.append(f'<text transform="translate(14 {ATAS + h / 2}) rotate(-90)" text-anchor="middle" '
             f'class="g-judul">{escape(judul_y)}</text>')
    if judul_x:
        s.append(f'<text x="{KIRI + w / 2}" y="{ATAS + h + 34}" text-anchor="middle" class="g-judul">'
                 f'{escape(judul_x)}</text>')
    return s, ky, lebar_slot


def _legenda(seri):
    s, x = [], KIRI
    y = TINGGI - 14
    for d in seri:
        if d.get("jenis") == "batang":
            s.append(f'<rect x="{x}" y="{y - 8}" width="12" height="10" rx="2" fill="{d["warna"]}"/>')
        else:
            putus = ' stroke-dasharray="5 3"' if d.get("putus") else ""
            s.append(f'<line x1="{x}" x2="{x + 16}" y1="{y - 3}" y2="{y - 3}" stroke="{d["warna"]}" '
                     f'stroke-width="2.5"{putus}/>')
        s.append(f'<text x="{x + 21}" y="{y + 1}" class="g-legenda">{escape(d["nama"])}</text>')
        x += 30 + 6.6 * len(d["nama"])
    return s


def _bungkus(isi, judul):
    return (f'<svg viewBox="0 0 {LEBAR} {TINGGI}" class="grafik" role="img" aria-label="{escape(judul)}">'
            f'<title>{escape(judul)}</title>{"".join(isi)}</svg>')


def garis(label_x, seri, judul_y, judul_x=None, garis_bantu=(), judul="Grafik", ruang_label=8):
    """seri: list dict {nama, nilai, warna, jenis: 'garis'|'area'|'batang', putus}.
    garis_bantu: list (nilai_y, teks, warna) yang digambar putus-putus mendatar."""
    semua = [v for d in seri for v in d["nilai"]] + [g[0] for g in garis_bantu]
    lo = min(0.0, min(semua)) if any(d.get("jenis") in ("area", "batang") for d in seri) else min(semua)
    y0, y1, ticks = _skala_bagus(lo, max(semua))
    s, ky, slot = _kerangka(judul_y, judul_x, y0, y1, ticks, label_x, ruang_label)
    n = len(label_x)
    for d in seri:
        xs = [KIRI + (i + 0.5) * slot for i in range(n)]
        if d.get("jenis") == "batang":
            for i, v in enumerate(d["nilai"]):
                if v > 0:
                    s.append(f'<rect x="{xs[i] - slot * 0.4:.1f}" y="{ky(v):.1f}" width="{slot * 0.8:.1f}" '
                             f'height="{ky(y0) - ky(v):.1f}" fill="{d["warna"]}" opacity="0.85"/>')
            continue
        titik = " ".join(f"{x:.1f},{ky(v):.1f}" for x, v in zip(xs, d["nilai"]))
        if d.get("jenis") == "area":
            s.append(f'<polygon points="{xs[0]:.1f},{ky(y0):.1f} {titik} {xs[-1]:.1f},{ky(y0):.1f}" '
                     f'fill="{d["warna"]}" opacity="0.22"/>')
        putus = ' stroke-dasharray="5 3"' if d.get("putus") else ""
        s.append(f'<polyline points="{titik}" fill="none" stroke="{d["warna"]}" stroke-width="2"{putus}/>')
    for nilai, teks, warna in garis_bantu:
        y = ky(nilai)
        s.append(f'<line x1="{KIRI}" x2="{LEBAR - KANAN}" y1="{y:.1f}" y2="{y:.1f}" stroke="{warna}" '
                 f'stroke-dasharray="3 3"/>')
        s.append(f'<text x="{LEBAR - KANAN - 4}" y="{y - 4:.1f}" text-anchor="end" class="g-catatan" '
                 f'fill="{warna}">{escape(teks)}</text>')
    return _bungkus(s + _legenda(seri), judul)


def batang_kelompok(kategori, seri, judul_y, judul_x=None, judul="Grafik"):
    """Batang berdampingan per kategori; setiap batang punya keterangan nilai saat disentuh."""
    y0, y1, ticks = _skala_bagus(0.0, max(v for d in seri for v in d["nilai"]))
    s, ky, slot = _kerangka(judul_y, judul_x, y0, y1, ticks, kategori, 12)
    lebar = slot * 0.8 / len(seri)
    for j, d in enumerate(seri):
        for i, v in enumerate(d["nilai"]):
            x = KIRI + i * slot + slot * 0.1 + j * lebar
            s.append(f'<rect x="{x:.1f}" y="{ky(v):.1f}" width="{lebar - 1.5:.1f}" height="{ky(y0) - ky(v):.1f}" '
                     f'rx="3" fill="{d["warna"]}"><title>{escape(d["nama"])}, {escape(kategori[i])}: '
                     f'{_angka(v)} {escape(judul_y)}</title></rect>')
    return _bungkus(s + _legenda([dict(d, jenis="batang") for d in seri]), judul)


def peta_panas(z, label_x, label_y, judul_x, judul_y, vmax, judul="Peta"):
    """Petak warna terang (sedikit) ke gelap (banyak), angka ditulis di tiap petak."""
    w, h = LEBAR - 110 - KANAN, TINGGI - ATAS - 56
    bw, bh = w / len(label_x), h / len(label_y)
    warna = [(255, 248, 234), (243, 207, 142), (217, 130, 43), (140, 59, 30)]

    def campur(t):
        t = max(0.0, min(1.0, t)) * (len(warna) - 1)
        i = min(int(t), len(warna) - 2)
        a, b, f = warna[i], warna[i + 1], t - i
        return "#%02x%02x%02x" % tuple(round(a[k] + (b[k] - a[k]) * f) for k in range(3))

    s = []
    for r, baris in enumerate(z):
        y = ATAS + (len(label_y) - 1 - r) * bh
        for c, v in enumerate(baris):
            x = 110 + c * bw
            t = v / vmax if vmax else 0
            teks = "#ffffff" if t > 0.55 else "#1B2A21"
            s.append(f'<rect x="{x + 1.5:.1f}" y="{y + 1.5:.1f}" width="{bw - 3:.1f}" height="{bh - 3:.1f}" rx="4" '
                     f'fill="{campur(t)}"><title>{escape(label_y[r])}, {escape(label_x[c])}: {_angka(v)} kWh'
                     f'</title></rect>')
            s.append(f'<text x="{x + bw / 2:.1f}" y="{y + bh / 2 + 4:.1f}" text-anchor="middle" '
                     f'class="g-nilai" fill="{teks}">{_angka(v)}</text>')
        s.append(f'<text x="104" y="{y + bh / 2 + 4:.1f}" text-anchor="end" class="g-sumbu">'
                 f'{escape(label_y[r])}</text>')
    for c, lab in enumerate(label_x):
        s.append(f'<text x="{110 + (c + 0.5) * bw:.1f}" y="{ATAS + h + 16}" text-anchor="middle" '
                 f'class="g-sumbu">{escape(lab)}</text>')
    s.append(f'<text x="{110 + w / 2}" y="{ATAS + h + 36}" text-anchor="middle" class="g-judul">'
             f'{escape(judul_x)}</text>')
    s.append(f'<text transform="translate(14 {ATAS + h / 2}) rotate(-90)" text-anchor="middle" '
             f'class="g-judul">{escape(judul_y)}</text>')
    return _bungkus(s, judul)
