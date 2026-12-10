"""Pengambil keputusan: jadwal tetap (KontrolTimer) dan EMS (KontrolCerdas)."""
from konfigurasi import DT_JAM


class KontrolTimer:
    def __init__(self, cfg):
        self.cfg = cfg
        self.antrian = []            # [indeks zona, sisa volume m3]
        self.pompa_nyala = False

    def putuskan(self, k, jam, zona, tandon, info):
        t = self.cfg.timer
        # sesi dilewati hanya jika pada jam itu sedang hujan
        for js in t.jam_sesi:
            if abs(jam - js) < 1e-9 and info["hujan_sekarang_mm"] == 0:
                self.antrian += [[i, t.volume_per_zona] for i in range(len(zona))]
        zona_siram = None
        if self.antrian and tandon.isi > 0:
            zona_siram = self.antrian[0][0]

        # saklar pelampung
        if tandon.persen < t.pelampung_on:
            self.pompa_nyala = True
        elif tandon.persen >= 0.999:
            self.pompa_nyala = False
        alasan = ["Jadwal tetap 06.00 dan 15.00"] if zona_siram is not None else []
        if self.pompa_nyala:
            alasan.append("Saklar pelampung: tandon di bawah 40%")
        return {"pompa_sumur": self.pompa_nyala, "zona_siram": zona_siram, "alasan": alasan}

    def catat_siram(self, volume):
        if self.antrian:
            self.antrian[0][1] -= volume
            if self.antrian[0][1] <= 1e-6:
                self.antrian.pop(0)


class KontrolCerdas:
    def __init__(self, cfg):
        self.cfg = cfg
        self.zona_aktif = None
        self.target_aktif = None

    def _periksa_zona(self, z, jam, hujan_ramalan_mm, hujan_sekarang):
        """Hasil: (perlu disiram?, kode aturan, alasan singkat)."""
        e = self.cfg.ems
        nama = z.p.nama
        if z.theta >= z.p.theta_mulai:
            return False, None, None
        if z.theta < z.p.theta_kritis:
            return True, "R1", f"{nama} di bawah batas kritis, disiram segera"
        if hujan_sekarang > 0:
            return False, "R2", f"{nama} ditunda karena hujan sedang turun"
        if z.theta >= z.p.theta_ambang + 0.004 and hujan_ramalan_mm >= 0.5 * z.defisit_mm():
            return False, "R2", (f"{nama} ditunda karena hujan efektif ±{hujan_ramalan_mm:.0f} mm "
                                 "diperkirakan turun dalam 12 jam")
        if e.jam_siram_mulai <= jam < e.jam_siram_selesai:
            return True, "R3", f"{nama} mulai kering dan masih dalam jam siram 06.00-17.00"
        return False, "R3", f"{nama} mulai kering, menunggu jam siram pukul 06.00"

    def _pilih_zona(self, jam, zona, hujan_ramalan_mm, hujan_sekarang):
        calon, alasan = [], []
        for i, z in enumerate(zona):
            perlu, kode, teks = self._periksa_zona(z, jam, hujan_ramalan_mm, hujan_sekarang)
            if perlu:
                calon.append((i, kode, teks))
            elif kode:
                alasan.append(f"{kode}: {teks}")
        if not calon:
            return None, alasan

        def relatif(c):
            p = zona[c[0]].p
            return (zona[c[0]].theta - p.wp) / (p.fc - p.wp)
        i, kode, teks = min(calon, key=relatif)
        return i, [f"{kode}: {teks}"] + alasan

    @staticmethod
    def _target(z, hujan_ramalan_mm):
        kurangi = hujan_ramalan_mm / (z.p.zr * 1000.0)
        return max(z.p.theta_mulai + 0.005, z.p.theta_target - kurangi)

    def putuskan(self, k, jam, zona, tandon, info):
        e, a = self.cfg.ems, self.cfg.air
        hujan_ramalan = info["hujan_ramalan_mm"] * a.fraksi_hujan_efektif
        hujan_kini = info["hujan_sekarang_mm"]

        alasan = []
        if self.zona_aktif is not None:
            z = zona[self.zona_aktif]
            if (z.theta >= self.target_aktif or tandon.isi <= 0
                    or (hujan_kini > 0 and z.theta >= z.p.theta_kritis)):
                self.zona_aktif = None
            else:
                alasan.append(f"Lanjut menyiram {z.p.nama} sampai kadar air target")
        if self.zona_aktif is None:
            self.zona_aktif, alasan = self._pilih_zona(jam, zona, hujan_ramalan, hujan_kini)
            if self.zona_aktif is not None:
                self.target_aktif = self._target(zona[self.zona_aktif], hujan_ramalan)
        zona_siram = self.zona_aktif if tandon.isi > 0 else None
        if self.zona_aktif is not None and zona_siram is None:
            alasan.append("Tandon kosong, penyiraman menunggu air dipompa")

        p_drip = a.pompa_drip_kw if zona_siram is not None else 0.0
        surplus = info["pv_kw"] - info["beban_kritis_kw"] - p_drip
        muat = tandon.isi <= tandon.kap - a.debit_sumur * DT_JAM
        cukup_surya = surplus >= (1 - e.porsi_baterai_pompa) * a.pompa_sumur_kw          # R4
        baterai_boleh = surplus >= a.pompa_sumur_kw or info["soc"] > e.soc_cadangan_siang + 0.05
        ada_kebutuhan = zona_siram is not None or any(z.theta < z.p.theta_mulai for z in zona)
        darurat = tandon.isi < e.tandon_darurat and ada_kebutuhan                        # R5
        pompa = muat and ((cukup_surya and baterai_boleh) or darurat)
        if pompa and cukup_surya and baterai_boleh:
            alasan.append(f"R4: surplus surya {max(surplus, 0):.1f} kW cukup untuk pompa sumur")
        elif pompa:
            alasan.append(f"R5: tandon tinggal {tandon.isi:.0f} m³, pompa sumur darurat")
        if info["padam"] and surplus < a.pompa_sumur_kw:                                  # R6
            if pompa:
                alasan.append("R6: PLN padam dan surya kurang, pompa sumur dimatikan")
            pompa = False
        return {"pompa_sumur": pompa, "zona_siram": zona_siram, "alasan": alasan}

    def catat_siram(self, volume):
        pass
