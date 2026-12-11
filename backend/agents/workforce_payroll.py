"""Agent 5 - Workforce & Payroll Agent (LangGraph + LangChain).
Fitur AI Agent:
- Memakai database bersama (config.DB_PATH jika tersedia, fallback ke SQLite lokal)
- Alur LangGraph bercabang: validasi -> simpan_karyawan -> siapkan_absensi -> hitung_jam
  -> hitung_gaji -> analisis_kondisi -> [simulasi_pemulihan / langsung] -> buat_rekomendasi
  -> buat_ringkasan -> susun_output
- Menghasilkan diagnosa kehadiran, evaluasi target gaji, skenario pemulihan lembur/kehadiran
  sesuai batas PP No. 35 Tahun 2021, serta rekomendasi aksi (LLM OpenRouter opsional + fallback terstruktur)
"""

import calendar
import json
import math
import os
import random
import re
import sqlite3
from datetime import date, datetime
from typing import List, Optional, TypedDict

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_core.tools import tool
from langgraph.graph import END, START, MessagesState, StateGraph
from langgraph.prebuilt import ToolNode, tools_condition

# ---------- Konfigurasi database dan OpenRouter (sama dengan Agent Performance) ----------
try:
    import config as _cfg
    DB_PATH = getattr(_cfg, "DB_PATH", os.getenv("AGENT_DB_PATH", "workforce_payroll.db"))
    OPENROUTER_API_KEY = getattr(_cfg, "OPENROUTER_API_KEY", None) or os.getenv("OPENROUTER_API_KEY", "")
    OPENROUTER_MODEL = getattr(_cfg, "OPENROUTER_MODEL", None) or os.getenv("OPENROUTER_MODEL", "openrouter/free")
except ImportError:
    DB_PATH = os.getenv("AGENT_DB_PATH", "workforce_payroll.db")
    OPENROUTER_API_KEY = os.getenv("OPENROUTER_API_KEY", "")
    OPENROUTER_MODEL = os.getenv("OPENROUTER_MODEL", "openrouter/free")

# LLM opsional: tanpa API key, perhitungan dan rekomendasi terstruktur tetap berjalan.
# Gunakan model dan API key yang sama dengan Agent Performance.
DEFAULT_MODEL_LLM = OPENROUTER_MODEL
llm = None
if OPENROUTER_API_KEY:
    try:
        from langchain_openrouter import ChatOpenRouter
        llm = ChatOpenRouter(
            model=DEFAULT_MODEL_LLM,
            api_key=OPENROUTER_API_KEY,
            temperature=0,
            max_retries=1,
        )
    except Exception as error:
        print(f"[Payroll] OpenRouter tidak aktif: {type(error).__name__}: {error}")

# ---------- Aturan jam kerja, lembur, dan upah (PP No. 35 Tahun 2021) ----------
JAM_REGULER_PER_HARI = 8       # 5 hari kerja, 40 jam/minggu
JAM_ISTIRAHAT = 1.0
PEMBAGI_UPAH_JAM = 173         # upah sejam = 1/173 x upah sebulan
MAKS_LEMBUR_PER_HARI = 4
MAKS_LEMBUR_PER_MINGGU = 18
LEMBUR_MINIMAL = 0.5           # aturan kelompok

UMK_ACUAN = 5357982            # UMK Batam 2026 (acuan kelompok)
GAJI_POKOK_POSISI = {          # asumsi kelompok; posisi lain memakai UMK
    "data analyst": 6_000_000,
    "data scientist": 8_000_000,
    "web developer": 6_500_000,
    "staff admin": UMK_ACUAN,
}
FIELD_WAJIB_B4 = ["karyawan_id", "nama", "posisi", "lokasi_kerja", "tanggal_mulai"]


# ---------- Database ----------
def set_db_path(path: str):
    """Ubah path database SQLite secara dinamis."""
    global DB_PATH
    DB_PATH = path
    init_db()


def _conn():
    c = sqlite3.connect(DB_PATH)
    c.row_factory = sqlite3.Row
    return c


def jalankan_sql(sql, params=(), ambil=False):
    c = _conn()
    try:
        cur = c.execute(sql, params)
        rows = [dict(r) for r in cur.fetchall()] if ambil else None
        c.commit()
        return rows
    finally:
        c.close()


def init_db():
    c = _conn()
    try:
        c.executescript("""
        CREATE TABLE IF NOT EXISTS karyawan (
            karyawan_id TEXT PRIMARY KEY, nama TEXT NOT NULL, posisi TEXT NOT NULL,
            lokasi_kerja TEXT, tanggal_mulai TEXT NOT NULL, gaji_pokok REAL NOT NULL);
        CREATE TABLE IF NOT EXISTS absensi (
            id INTEGER PRIMARY KEY AUTOINCREMENT, karyawan_id TEXT NOT NULL, tanggal TEXT NOT NULL,
            jam_masuk TEXT, jam_pulang TEXT, status_kehadiran TEXT NOT NULL,
            sumber TEXT NOT NULL DEFAULT 'simulasi', UNIQUE (karyawan_id, tanggal));
        CREATE TABLE IF NOT EXISTS rekap_gaji (
            karyawan_id TEXT NOT NULL, periode TEXT NOT NULL, jam_kerja REAL, jam_reguler REAL,
            jam_lembur REAL, jumlah_hadir INTEGER, jumlah_absen INTEGER, gaji_dasar REAL,
            potongan_absen REAL, upah_lembur REAL, estimasi_gaji REAL, dibuat_pada TEXT,
            PRIMARY KEY (karyawan_id, periode));
        """)
        c.commit()
    finally:
        c.close()


# ---------- Helper ----------
def parse_periode(periode):
    d = datetime.strptime(periode, "%Y-%m")
    return d.year, d.month


def hari_kerja_bulan(tahun, bulan, mulai=None):
    n = calendar.monthrange(tahun, bulan)[1]
    return [
        date(tahun, bulan, h)
        for h in range(1, n + 1)
        if date(tahun, bulan, h).weekday() < 5 and (mulai is None or date(tahun, bulan, h) >= mulai)
    ]


def selisih_jam(jam_masuk, jam_pulang):
    f = "%H:%M"
    return (datetime.strptime(jam_pulang, f) - datetime.strptime(jam_masuk, f)).total_seconds() / 3600


def hhmm(menit):
    return f"{menit // 60:02d}:{menit % 60:02d}"


def cari_gaji_pokok(posisi):
    return float(GAJI_POKOK_POSISI.get(posisi.strip().lower(), UMK_ACUAN))


def rp(x):
    return "Rp{:,.0f}".format(x).replace(",", ".")


def _teks_llm(content) -> str:
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, list):
        bagian = []
        for b in content:
            if isinstance(b, str):
                bagian.append(b)
            elif isinstance(b, dict) and b.get("type") == "text":
                bagian.append(b.get("text", ""))
        return "".join(bagian).strip()
    return ""


# ---------- Tool LangChain ----------
@tool
def tool_simpan_karyawan(karyawan_id: str, nama: str, posisi: str, lokasi_kerja: str, tanggal_mulai: str) -> dict:
    """Simpan atau perbarui data dasar karyawan yang sudah ditempatkan, lengkap dengan gaji pokok sesuai posisi."""
    gaji = cari_gaji_pokok(posisi)
    jalankan_sql(
        "INSERT OR REPLACE INTO karyawan VALUES (?,?,?,?,?,?)",
        (karyawan_id, nama, posisi, lokasi_kerja, tanggal_mulai, gaji),
    )
    return {"karyawan_id": karyawan_id, "gaji_pokok": gaji}


@tool
def tool_catat_absensi(
    karyawan_id: str,
    tanggal: str,
    jam_masuk: str = "",
    jam_pulang: str = "",
    status_kehadiran: str = "hadir",
    sumber: str = "nyata"
) -> dict:
    """Catat absensi dengan validasi tanggal mulai bekerja."""

    karyawan = jalankan_sql(
        "SELECT karyawan_id, tanggal_mulai FROM karyawan "
        "WHERE karyawan_id=?",
        (karyawan_id,),
        ambil=True
    )

    if not karyawan:
        return {
            "error": f"Karyawan {karyawan_id} tidak ditemukan."
        }

    try:
        tanggal_absensi = datetime.strptime(
            tanggal, "%Y-%m-%d"
        ).date()

        tanggal_mulai = datetime.strptime(
            karyawan[0]["tanggal_mulai"], "%Y-%m-%d"
        ).date()

    except (ValueError, TypeError):
        return {
            "error": "Format tanggal harus YYYY-MM-DD."
        }

    if tanggal_absensi < tanggal_mulai:
        return {
            "error": (
                f"Absensi ditolak. Karyawan {karyawan_id} "
                f"baru mulai bekerja pada "
                f"{tanggal_mulai.strftime('%d-%m-%Y')}."
            )
        }

    status = status_kehadiran.strip().lower()

    if status not in ("hadir", "absen"):
        return {
            "error": "Status harus 'hadir' atau 'absen'."
        }

    if status == "hadir":
        try:
            if selisih_jam(jam_masuk, jam_pulang) <= 0:
                return {
                    "error": (
                        "Jam pulang harus lebih besar "
                        "dari jam masuk."
                    )
                }

        except (ValueError, TypeError):
            return {
                "error": (
                    "Jam masuk dan pulang wajib diisi "
                    "dengan format HH:MM."
                )
            }

    else:
        jam_masuk = None
        jam_pulang = None

    jalankan_sql(
        """
        INSERT OR REPLACE INTO absensi
        (
            karyawan_id,
            tanggal,
            jam_masuk,
            jam_pulang,
            status_kehadiran,
            sumber
        )
        VALUES (?,?,?,?,?,?)
        """,
        (
            karyawan_id,
            tanggal,
            jam_masuk,
            jam_pulang,
            status,
            sumber
        )
    )

    return {
        "karyawan_id": karyawan_id,
        "tanggal": tanggal,
        "status_kehadiran": status,
        "sumber": sumber
    }

@tool
def tool_isi_absensi_simulasi(karyawan_id: str, periode: str, seed: int = 42) -> dict:
    """Buat data absensi SIMULASI (berlabel 'simulasi') untuk hari kerja sebulan. Tidak menimpa data yang sudah ada."""
    k = jalankan_sql("SELECT tanggal_mulai FROM karyawan WHERE karyawan_id=?", (karyawan_id,), ambil=True)
    if not k:
        return {"error": f"karyawan_id {karyawan_id} tidak ditemukan"}
    tahun, bulan = parse_periode(periode)
    mulai = datetime.strptime(k[0]["tanggal_mulai"], "%Y-%m-%d").date()
    rng = random.Random(f"{karyawan_id}-{periode}-{seed}")
    dibuat = 0
    for tgl in hari_kerja_bulan(tahun, bulan, mulai):
        if rng.random() < 0.06:
            jalankan_sql(
                "INSERT OR IGNORE INTO absensi (karyawan_id,tanggal,status_kehadiran,sumber) VALUES (?,?,?,?)",
                (karyawan_id, tgl.isoformat(), "absen", "simulasi"),
            )
        else:
            masuk = 8 * 60 + 45 + rng.randint(0, 15)
            pulang = 18 * 60 + rng.randint(0, 10)
            if rng.random() < 0.25:
                pulang += rng.choice([60, 90, 120, 180])
            jalankan_sql(
                "INSERT OR IGNORE INTO absensi (karyawan_id,tanggal,jam_masuk,jam_pulang,status_kehadiran,sumber) "
                "VALUES (?,?,?,?,?,?)",
                (karyawan_id, tgl.isoformat(), hhmm(masuk), hhmm(pulang), "hadir", "simulasi"),
            )
        dibuat += 1
    return {"karyawan_id": karyawan_id, "periode": periode, "hari_diproses": dibuat}


@tool
def tool_hitung_jam_kerja(karyawan_id: str, periode: str) -> dict:
    """Hitung jam kerja reguler, jam lembur, jumlah hadir, dan jumlah absen seorang karyawan pada satu periode (YYYY-MM)."""
    k = jalankan_sql("SELECT * FROM karyawan WHERE karyawan_id=?", (karyawan_id,), ambil=True)
    if not k:
        return {"error": f"karyawan_id {karyawan_id} tidak ditemukan"}
    tahun, bulan = parse_periode(periode)
    mulai = datetime.strptime(k[0]["tanggal_mulai"], "%Y-%m-%d").date()
    hk_penuh = len(hari_kerja_bulan(tahun, bulan))
    efektif_list = hari_kerja_bulan(tahun, bulan, mulai)
    efektif = {d.isoformat() for d in efektif_list}
    minggu_unik = {d.isocalendar()[:2] for d in efektif_list}

    rows = jalankan_sql(
        "SELECT tanggal, jam_masuk, jam_pulang FROM absensi "
        "WHERE karyawan_id=? AND status_kehadiran='hadir' AND tanggal LIKE ? ORDER BY tanggal",
        (karyawan_id, periode + "-%"), ambil=True,
    )
    harian = []
    for r in rows:
        if r["tanggal"] not in efektif:
            continue
        durasi = 0.0
        if r["jam_masuk"] and r["jam_pulang"]:
            durasi = max(0.0, selisih_jam(r["jam_masuk"], r["jam_pulang"]) - JAM_ISTIRAHAT)
        lembur = max(0.0, durasi - JAM_REGULER_PER_HARI)
        lembur = 0.0 if lembur < LEMBUR_MINIMAL else min(lembur, MAKS_LEMBUR_PER_HARI)
        harian.append({"tanggal": r["tanggal"], "reguler": min(durasi, JAM_REGULER_PER_HARI), "lembur": lembur})

    per_minggu = {}
    for h in harian:
        kunci = date.fromisoformat(h["tanggal"]).isocalendar()[:2]
        terpakai = per_minggu.get(kunci, 0.0)
        h["lembur"] = min(h["lembur"], max(0.0, MAKS_LEMBUR_PER_MINGGU - terpakai))
        per_minggu[kunci] = terpakai + h["lembur"]

    jam_reguler = sum(h["reguler"] for h in harian)
    jam_lembur = sum(h["lembur"] for h in harian)
    return {
        "jam_reguler": round(jam_reguler, 2),
        "jam_lembur": round(jam_lembur, 2),
        "jam_kerja": round(jam_reguler + jam_lembur, 2),
        "jumlah_hadir": len(harian),
        "jumlah_absen": max(0, len(efektif) - len(harian)),
        "hari_kerja_efektif": len(efektif),
        "hari_kerja_penuh": hk_penuh,
        "kapasitas_lembur_bulan": len(minggu_unik) * MAKS_LEMBUR_PER_MINGGU,
        "lembur_per_hari": [h["lembur"] for h in harian if h["lembur"] > 0],
    }


@tool
def tool_hitung_gaji(gaji_pokok: float, hari_kerja_efektif: int, hari_kerja_penuh: int,
                     jumlah_absen: int, lembur_per_hari: List[float]) -> dict:
    """Hitung estimasi gaji bulanan: gaji dasar (prorata), potongan absen, dan upah lembur (1,5x jam pertama, 2x berikutnya)."""
    upah_jam = gaji_pokok / PEMBAGI_UPAH_JAM
    gaji_dasar = gaji_pokok * hari_kerja_efektif / hari_kerja_penuh
    potongan = gaji_pokok / hari_kerja_penuh * jumlah_absen
    upah_lembur = sum((min(j, 1.0) * 1.5 + max(0.0, j - 1.0) * 2.0) * upah_jam for j in lembur_per_hari)
    return {
        "gaji_pokok": round(gaji_pokok),
        "gaji_dasar": round(gaji_dasar),
        "potongan_absen": round(potongan),
        "upah_lembur": round(upah_lembur),
        "estimasi_gaji": round(gaji_dasar - potongan + upah_lembur),
    }


@tool
def tool_ringkasan_periode(periode: str) -> dict:
    """Ringkasan kehadiran dan penggajian seluruh karyawan pada satu periode (YYYY-MM)."""
    rows = jalankan_sql(
        "SELECT r.karyawan_id, k.nama, k.posisi, r.jam_kerja, r.jumlah_hadir, r.jumlah_absen, r.estimasi_gaji "
        "FROM rekap_gaji r JOIN karyawan k USING (karyawan_id) WHERE r.periode=?",
        (periode,), ambil=True,
    )
    return {
        "periode": periode,
        "jumlah_karyawan": len(rows),
        "total_jam_kerja": round(sum(r["jam_kerja"] for r in rows), 2),
        "total_hadir": sum(r["jumlah_hadir"] for r in rows),
        "total_absen": sum(r["jumlah_absen"] for r in rows),
        "total_estimasi_gaji": round(sum(r["estimasi_gaji"] for r in rows)),
        "per_karyawan": rows,
    }


@tool
def tool_simulasi_target_gaji(karyawan_id: str, periode: str, target_gaji: Optional[float] = None) -> dict:
    """Analisis kondisi kehadiran, selisih gaji terhadap target, serta rekomendasi jam lembur dan perbaikan absen."""
    return analisis_dan_rekomendasi(karyawan_id, periode, target_gaji)


@tool
def tool_daftar_karyawan() -> list:
    """Ambil daftar seluruh karyawan yang tersimpan di database (karyawan_id, nama, posisi, lokasi_kerja)."""
    return daftar_karyawan()


# ---------- Engine Analisis & Rekomendasi AI Agent ----------
def hitung_kebutuhan_lembur(selisih_rupiah: float, gaji_pokok: float) -> dict:
    """Hitung kebutuhan jam lembur tambahan berdasarkan tarif PP 35/2021 (1,5x jam ke-1, 2x jam berikutnya)."""
    if selisih_rupiah <= 0 or gaji_pokok <= 0:
        return {"jam_lembur_dibutuhkan": 0.0, "estimasi_hari_lembur": 0}
    upah_jam = gaji_pokok / PEMBAGI_UPAH_JAM
    upah_per_hari_2jam = 3.5 * upah_jam
    if selisih_rupiah <= 1.5 * upah_jam:
        jam = max(LEMBUR_MINIMAL, round(selisih_rupiah / (1.5 * upah_jam), 1))
        return {"jam_lembur_dibutuhkan": jam, "estimasi_hari_lembur": 1}

    hari_penuh = int(selisih_rupiah // upah_per_hari_2jam)
    sisa_rp = selisih_rupiah - (hari_penuh * upah_per_hari_2jam)
    if sisa_rp <= 0:
        jam_sisa = 0.0
    elif sisa_rp <= 1.5 * upah_jam:
        jam_sisa = max(LEMBUR_MINIMAL, round(sisa_rp / (1.5 * upah_jam), 1))
    else:
        jam_sisa = round(1.0 + (sisa_rp - 1.5 * upah_jam) / (2.0 * upah_jam), 1)
    total_jam = round(hari_penuh * 2.0 + jam_sisa, 1)
    total_hari = hari_penuh + (1 if jam_sisa > 0 else 0)
    return {"jam_lembur_dibutuhkan": total_jam, "estimasi_hari_lembur": total_hari}


def _analisis_kondisi_internal(jam: dict, gaji: dict, target_gaji: Optional[float] = None) -> dict:
    efektif = jam["hari_kerja_efektif"]
    hadir = jam["jumlah_hadir"]
    absen = jam["jumlah_absen"]
    persen_hadir = round((hadir / efektif * 100), 1) if efektif > 0 else 0.0

    target = round(float(target_gaji)) if (target_gaji is not None and float(target_gaji) > 0) else round(gaji["gaji_dasar"])
    selisih = round(target - gaji["estimasi_gaji"])  # >0 berarti masih kurang dari target
    potongan_per_hari = round(gaji["gaji_pokok"] / jam["hari_kerja_penuh"]) if jam["hari_kerja_penuh"] > 0 else 0
    sisa_kuota_lembur = round(max(0.0, jam.get("kapasitas_lembur_bulan", 72) - jam["jam_lembur"]), 1)

    if absen >= 4 or (efektif > 0 and persen_hadir < 80):
        status_kehadiran = "Kritis"
    elif absen >= 1 or selisih > 0 or (efektif > 0 and persen_hadir < 95):
        status_kehadiran = "Perlu Perhatian"
    else:
        status_kehadiran = "Optimal"

    return {
        "status_kehadiran": status_kehadiran,
        "persentase_hadir": persen_hadir,
        "target_gaji": target,
        "selisih_target": selisih,
        "potongan_per_hari": potongan_per_hari,
        "sisa_kuota_lembur_bulan": sisa_kuota_lembur,
    }


def _hitung_skenario_pemulihan(jam: dict, gaji: dict, analisis: dict) -> dict:
    selisih = analisis["selisih_target"]
    absen = jam["jumlah_absen"]
    pot_hari = analisis["potongan_per_hari"]
    kebutuhan_lembur = hitung_kebutuhan_lembur(max(0, selisih), gaji["gaji_pokok"])
    jam_butuh = kebutuhan_lembur["jam_lembur_dibutuhkan"]
    hari_lembur = kebutuhan_lembur["estimasi_hari_lembur"]

    hari_absen_hemat = 0
    if absen > 0 and pot_hari > 0 and selisih > 0:
        hari_absen_hemat = min(absen, math.ceil(selisih / pot_hari))

    sisa_hari_efektif = max(0, jam["hari_kerja_efektif"] - jam["jumlah_hadir"] - absen)
    # Cek apakah secara hukum ketenagakerjaan (PP 35/2021) target realistis dikejar lewat lembur
    layak_lembur = jam_butuh == 0 or (
        jam_butuh <= analisis["sisa_kuota_lembur_bulan"]
        and hari_lembur <= max(jam["hari_kerja_efektif"], 1)
    )
    return {
        "jam_lembur_dibutuhkan": jam_butuh,
        "estimasi_hari_lembur": hari_lembur,
        "hari_absen_perlu_dikurangi": hari_absen_hemat,
        "layak_kejar_lembur": layak_lembur,
        "sisa_hari_kerja": sisa_hari_efektif,
    }


def _susun_rekomendasi(karyawan_id: str, nama: str, posisi: str, periode: str,
                       jam: dict, gaji: dict, analisis: dict, skenario: dict) -> dict:
    absen = jam["jumlah_absen"]
    persen = analisis["persentase_hadir"]
    target = analisis["target_gaji"]
    estimasi = gaji["estimasi_gaji"]
    selisih = analisis["selisih_target"]
    pot_absen = gaji["potongan_absen"]
    pot_hari = analisis["potongan_per_hari"]
    jam_butuh = skenario.get("jam_lembur_dibutuhkan", 0.0)
    hari_lembur = skenario.get("estimasi_hari_lembur", 0)
    hemat_absen = skenario.get("hari_absen_perlu_dikurangi", 0)
    layak_lembur = skenario.get("layak_kejar_lembur", True)

    # 1) Diagnosa terstruktur (angka pasti)
    if selisih > 0:
        diagnosa = (
            f"Kehadiran {persen}% ({absen} hari absen, potongan {rp(pot_absen)}). "
            f"Estimasi gaji {rp(estimasi)} masih kurang {rp(selisih)} dari target {rp(target)}."
        )
    elif absen > 0:
        diagnosa = (
            f"Kehadiran {persen}% ({absen} hari absen memotong gaji {rp(pot_absen)}), "
            f"namun target {rp(target)} tetap terpenuhi berkat upah lembur {rp(gaji['upah_lembur'])}."
        )
    else:
        diagnosa = (
            f"Kehadiran sangat baik ({persen}%, tanpa absen) dan estimasi gaji {rp(estimasi)} "
            f"telah memenuhi target {rp(target)}."
        )

    # 2) Rekomendasi aksi berbasis kondisi
    rekomendasi = []
    if selisih > 0:
        if absen > 0 and pot_hari > 0:
            rekomendasi.append(
                f"Perbaiki kehadiran: setiap 1 hari absen memotong gaji {rp(pot_hari)}. "
                f"Dengan menghindari {hemat_absen} hari absen pada periode berikutnya (atau mengajukan "
                f"izin/cuti resmi yang ditanggung perusahaan bila memenuhi syarat), kekurangan gaji dapat langsung tertutup."
            )
        if layak_lembur and jam_butuh > 0:
            rekomendasi.append(
                f"Kejar target lewat lembur terukur: untuk menutup kekurangan {rp(selisih)} pada periode berjalan, "
                f"diperlukan sekitar {jam_butuh} jam lembur tambahan (pola ±2 jam/hari selama {hari_lembur} hari kerja), "
                f"yang masih aman di bawah batas PP No. 35/2021 (maks {MAKS_LEMBUR_PER_HARI} jam/hari & {MAKS_LEMBUR_PER_MINGGU} jam/minggu)."
            )
        elif jam_butuh > 0:
            rekomendasi.append(
                f"Kekurangan {rp(selisih)} setara ±{jam_butuh} jam lembur—terlalu berat dan berisiko melewati "
                f"batas lembur PP No. 35/2021 (sisa kuota bulan ini {analisis['sisa_kuota_lembur_bulan']} jam). "
                f"Fokus utama sebaiknya menekan angka ketidakhadiran daripada memaksakan lembur."
            )
    elif absen > 0:
        rekomendasi.append(
            f"Tekan absen agar penghasilan tidak tergerus: meski target tercapai, {absen} hari absen tetap mengurangi "
            f"potensi gaji sebesar {rp(pot_absen)} ({rp(pot_hari)}/hari). Jika hadir penuh, estimasi gaji naik menjadi {rp(estimasi + pot_absen)}."
        )
        rekomendasi.append(
            f"Jaga ritme lembur tetap sehat: total lembur saat ini {jam['jam_lembur']} jam "
            f"(sisa kuota aman bulan ini {analisis['sisa_kuota_lembur_bulan']} jam sesuai PP No. 35/2021)."
        )
    else:
        rekomendasi.append(
            f"Pertahankan kedisiplinan hadir 100% ({jam['jumlah_hadir']}/{jam['hari_kerja_efektif']} hari) "
            f"agar tidak terkena potongan {rp(pot_hari)}/hari dan menjaga skor kinerja tetap baik."
        )
        if jam["jam_lembur"] > 0:
            rekomendasi.append(
                f"Efisiensi waktu kerja sudah baik: lembur tercatat {jam['jam_lembur']} jam "
                f"dengan tambahan upah {rp(gaji['upah_lembur'])}."
            )

    if absen >= 3:
        rekomendasi.append(
            f"Peringatan evaluasi kinerja: {absen} hari absen berpotensi menurunkan skor disiplin pada "
            f"Performance & Redeployment Agent; segera koordinasikan kendala kehadiran dengan supervisor."
        )

    ringkasan_templat = f"{diagnosa} Saran utama: {rekomendasi[0]}"
    mode_ai = "analisis_terstruktur"
    ringkasan_saran = ringkasan_templat

    if llm is not None:
        try:
            fakta = {
                "nama": nama, "posisi": posisi, "periode": periode,
                "status_kehadiran": analisis["status_kehadiran"],
                "persentase_hadir": persen, "jumlah_hadir": jam["jumlah_hadir"],
                "jumlah_absen": absen, "estimasi_gaji": rp(estimasi),
                "target_gaji": rp(target), "selisih_target": rp(max(0, selisih)),
                "potongan_absen": rp(pot_absen), "jam_lembur_saat_ini": jam["jam_lembur"],
                "jam_lembur_dibutuhkan": jam_butuh, "estimasi_hari_lembur": hari_lembur,
                "layak_kejar_lembur": layak_lembur, "saran_dasar": rekomendasi,
            }
            prompt = (
                "Kamu AI Workforce & Payroll Advisor. Tulis saran singkat (2-3 kalimat bahasa Indonesia yang ramah, "
                "tegas, dan actionable) berdasarkan fakta berikut agar karyawan tahu apa yang harus dilakukan terkait "
                "kehadiran dan target gajinya. JANGAN mengubah angka apa pun dan JANGAN mengarang aturan baru.\n"
                + json.dumps(fakta, ensure_ascii=False)
            )
            teks = _teks_llm(llm.invoke(prompt).content)
            if teks:
                ringkasan_saran = teks
                mode_ai = "llm_openrouter"
        except Exception:
            pass

    return {
        "status_kehadiran": analisis["status_kehadiran"],
        "persentase_hadir": persen,
        "target_gaji": target,
        "selisih_target": selisih,
        "jam_lembur_dibutuhkan": jam_butuh,
        "estimasi_hari_lembur": hari_lembur,
        "hari_absen_perlu_dikurangi": hemat_absen,
        "sisa_kuota_lembur_bulan": analisis["sisa_kuota_lembur_bulan"],
        "layak_kejar_lembur": layak_lembur,
        "diagnosa": diagnosa,
        "rekomendasi": rekomendasi,
        "ringkasan_saran": ringkasan_saran,
        "mode_ai": mode_ai,
    }


def analisis_dan_rekomendasi(karyawan_id: str, periode: str, target_gaji: Optional[float] = None) -> dict:
    """Fungsi publik untuk website: analisis lengkap + rekomendasi pencapaian target gaji karyawan."""
    k = jalankan_sql("SELECT * FROM karyawan WHERE karyawan_id=?", (karyawan_id,), ambil=True)
    if not k:
        return {"status": "gagal", "pesan": f"karyawan_id {karyawan_id} tidak ditemukan"}
    jam = tool_hitung_jam_kerja.invoke({"karyawan_id": karyawan_id, "periode": periode})
    if "error" in jam:
        return {"status": "gagal", "pesan": jam["error"]}
    if jam["hari_kerja_efektif"] == 0:
        return {
            "status": "gagal",
            "pesan": (
                "Belum ada data periode kerja untuk dianalisis."
            )
        }
    if jam["hari_kerja_efektif"] == 0:
        return {
            "status": "gagal",
            "pesan": (
                "Belum ada periode kerja yang dapat dihitung. "
                "Periksa tanggal mulai bekerja dan periode payroll."
            )
        }
    gaji = tool_hitung_gaji.invoke({
        "gaji_pokok": k[0]["gaji_pokok"],
        "hari_kerja_efektif": jam["hari_kerja_efektif"],
        "hari_kerja_penuh": jam["hari_kerja_penuh"],
        "jumlah_absen": jam["jumlah_absen"],
        "lembur_per_hari": jam["lembur_per_hari"],
    })
    analisis = _analisis_kondisi_internal(jam, gaji, target_gaji)
    skenario = _hitung_skenario_pemulihan(jam, gaji, analisis)
    rek = _susun_rekomendasi(
        karyawan_id, k[0]["nama"], k[0]["posisi"], periode, jam, gaji, analisis, skenario
    )
    return {"status": "sukses", "karyawan_id": karyawan_id, "periode": periode, "analisis_agent": rek}


# ---------- Fungsi backend ----------
def simpan_rekap(karyawan_id, periode, jam, gaji):
    jalankan_sql(
        "INSERT OR REPLACE INTO rekap_gaji VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            karyawan_id, periode, jam["jam_kerja"], jam["jam_reguler"], jam["jam_lembur"],
            jam["jumlah_hadir"], jam["jumlah_absen"], gaji["gaji_dasar"], gaji["potongan_absen"],
            gaji["upah_lembur"], gaji["estimasi_gaji"], datetime.now().isoformat(timespec="seconds"),
        ),
    )


def label_sumber_absensi(karyawan_id, periode):
    rows = jalankan_sql(
        "SELECT DISTINCT sumber FROM absensi WHERE karyawan_id=? AND tanggal LIKE ?",
        (karyawan_id, periode + "-%"), ambil=True,
    )
    s = {r["sumber"] for r in rows}
    return "campuran" if len(s) > 1 else (s.pop() if s else "tidak ada")


def daftar_karyawan():
    return jalankan_sql(
        "SELECT karyawan_id, nama, posisi, lokasi_kerja, tanggal_mulai, gaji_pokok "
        "FROM karyawan ORDER BY karyawan_id", ambil=True,
    )


def ambil_rekap(periode):
    return jalankan_sql(
        "SELECT k.karyawan_id, k.nama, k.posisi, r.jumlah_hadir, r.jumlah_absen, r.jam_lembur, "
        "r.jam_kerja, r.estimasi_gaji FROM rekap_gaji r JOIN karyawan k USING (karyawan_id) "
        "WHERE r.periode=? ORDER BY k.karyawan_id", (periode,), ambil=True,
    )


def proses_ulang_gaji(karyawan_id, periode):
    """Hitung ulang jam kerja dan estimasi gaji lalu perbarui tabel rekap_gaji."""
    k = jalankan_sql("SELECT gaji_pokok FROM karyawan WHERE karyawan_id=?", (karyawan_id,), ambil=True)
    if not k:
        return {"status": "gagal", "pesan": f"karyawan_id {karyawan_id} tidak ditemukan"}
    jam = tool_hitung_jam_kerja.invoke({"karyawan_id": karyawan_id, "periode": periode})
    if "error" in jam:
        return {"status": "gagal", "pesan": jam["error"]}
    gaji = tool_hitung_gaji.invoke({
        "gaji_pokok": k[0]["gaji_pokok"],
        "hari_kerja_efektif": jam["hari_kerja_efektif"],
        "hari_kerja_penuh": jam["hari_kerja_penuh"],
        "jumlah_absen": jam["jumlah_absen"],
        "lembur_per_hari": jam["lembur_per_hari"],
    })
    simpan_rekap(karyawan_id, periode, jam, gaji)
    return {"status": "sukses"}


def bangun_output_b5(karyawan_id, periode, target_gaji: Optional[float] = None):
    rows = jalankan_sql(
        "SELECT k.nama, k.posisi, r.* FROM rekap_gaji r JOIN karyawan k USING (karyawan_id) "
        "WHERE r.karyawan_id=? AND r.periode=?", (karyawan_id, periode), ambil=True,
    )
    if not rows:
        return {"status": "gagal", "pesan": f"Rekap {karyawan_id} periode {periode} tidak ditemukan."}
    r = rows[0]
    analisis_res = analisis_dan_rekomendasi(karyawan_id, periode, target_gaji)
    analisis_agent = analisis_res.get("analisis_agent", {})
    ringkasan = tool_ringkasan_periode.invoke({"periode": periode})
    return {
        "status": "sukses",
        "pesan": f"Rekap periode {periode} diperbarui.",
        "karyawan_id": karyawan_id,
        "posisi": r["posisi"],
        "periode": periode,
        "jam_kerja": r["jam_kerja"],
        "jumlah_hadir": r["jumlah_hadir"],
        "jumlah_absen": r["jumlah_absen"],
        "analisis_agent": analisis_agent,
        "ringkasan_gaji": {
            "jam_reguler": r["jam_reguler"],
            "jam_lembur": r["jam_lembur"],
            "gaji_dasar": r["gaji_dasar"],
            "potongan_absen": r["potongan_absen"],
            "upah_lembur": r["upah_lembur"],
            "estimasi_gaji": r["estimasi_gaji"],
            "sumber_absensi": label_sumber_absensi(karyawan_id, periode),
            "narasi": buat_narasi(ringkasan),
        },
    }


def catat_absensi_dan_rekap(
    karyawan_id,
    tanggal,
    jam_masuk="",
    jam_pulang="",
    status_kehadiran="hadir",
    sumber="nyata",
    target_gaji: Optional[float] = None
):
    """Catat absensi, validasi, lalu hitung ulang payroll."""

    try:
        tanggal_valid = datetime.strptime(
            tanggal, "%Y-%m-%d"
        ).date()

    except (ValueError, TypeError):
        return {
            "status": "gagal",
            "pesan": "Format tanggal harus YYYY-MM-DD."
        }

    periode = tanggal_valid.strftime("%Y-%m")

    # Validasi dan catat absensi terlebih dahulu.
    res = tool_catat_absensi.invoke({
        "karyawan_id": karyawan_id,
        "tanggal": tanggal,
        "jam_masuk": jam_masuk,
        "jam_pulang": jam_pulang,
        "status_kehadiran": status_kehadiran,
        "sumber": sumber
    })

    if "error" in res:
        return {
            "status": "gagal",
            "pesan": res["error"]
        }

    # Setelah absensi valid, periksa data periode.
    ada = jalankan_sql(
        """
        SELECT COUNT(*) AS n
        FROM absensi
        WHERE karyawan_id=?
        AND tanggal LIKE ?
        """,
        (karyawan_id, periode + "-%"),
        ambil=True
    )[0]["n"]

    # Simulasi tetap dipertahankan untuk kebutuhan demo.
    if ada == 1:
        simulasi = tool_isi_absensi_simulasi.invoke({
            "karyawan_id": karyawan_id,
            "periode": periode
        })

        if "error" in simulasi:
            return {
                "status": "gagal",
                "pesan": simulasi["error"]
            }

    rekap = proses_ulang_gaji(karyawan_id, periode)

    if rekap["status"] != "sukses":
        return rekap

    b5 = bangun_output_b5(
        karyawan_id,
        periode,
        target_gaji
    )

    if b5.get("status") != "sukses":
        return b5

    b5["pesan"] = (
        f"Absensi {karyawan_id} tanggal {tanggal} "
        f"dicatat dan gaji periode {periode} diperbarui."
    )

    return b5

def buat_narasi(r):
    return (
        f"Periode {r['periode']}: {r['jumlah_karyawan']} karyawan tercatat, total {r['total_jam_kerja']} jam kerja, "
        f"{r['total_hadir']} hari hadir, {r['total_absen']} hari absen, total estimasi gaji {rp(r['total_estimasi_gaji'])}."
    )


def teks_output(h):
    """Ubah output B.5 + analisis & rekomendasi AI Agent menjadi teks terformat untuk frontend."""
    if h.get("status") != "sukses":
        return h.get("pesan", "Gagal diproses.")
    g = h["ringkasan_gaji"]
    a = h.get("analisis_agent", {})
    persen_txt = f" ({a['persentase_hadir']}%)" if "persentase_hadir" in a else ""
    baris = [
        h["pesan"], "",
        f"Karyawan **{h['karyawan_id']}** ({h['posisi']}), periode {h['periode']}",
        f"- Hadir {h['jumlah_hadir']} hari{persen_txt}, absen {h['jumlah_absen']} hari",
        f"- Jam kerja {h['jam_kerja']} jam (reguler {g['jam_reguler']}, lembur {g['jam_lembur']})",
        f"- Gaji dasar {rp(g['gaji_dasar'])}, potongan absen {rp(g['potongan_absen'])}, upah lembur {rp(g['upah_lembur'])}",
        f"- **Estimasi gaji {rp(g['estimasi_gaji'])}**",
        f"- Sumber absensi: {g['sumber_absensi']}",
    ]
    if a:
        baris += [
            "",
            f"**Analisis & Rekomendasi AI Agent** (Status: {a.get('status_kehadiran', '-')}, Target Gaji: {rp(a.get('target_gaji', g['gaji_dasar']))})",
            f"- Diagnosa: {a.get('diagnosa', '-')}",
            f"- Saran Agent: {a.get('ringkasan_saran', '-')}",
        ]
        for idx, saran in enumerate(a.get("rekomendasi", []), 1):
            baris.append(f"  {idx}. {saran}")
    if g.get("narasi"):
        baris += ["", f"**Ringkasan Periode:** {g['narasi']}"]
    return "\n".join(baris)


# ---------- LangGraph Agentic Workflow (format B.4 -> B.5 + Analisis & Rekomendasi) ----------
class State(TypedDict, total=False):
    input: dict
    periode: str
    target_gaji: Optional[float]
    gaji_pokok: float
    jam: dict
    gaji: dict
    analisis: dict
    skenario_pemulihan: dict
    rekomendasi: dict
    ringkasan: dict
    output: dict
    error: str


def node_validasi(state: State):
    data = state["input"]
    if not isinstance(data, dict):
        return {"error": "Input harus berupa dictionary (JSON)."}
    kurang = [f for f in FIELD_WAJIB_B4 if not str(data.get(f, "")).strip()]
    if kurang:
        return {"error": "Field wajib belum diisi: " + ", ".join(kurang)}
    tgl = str(data["tanggal_mulai"]).strip()
    try:
        datetime.strptime(tgl, "%Y-%m-%d")
    except ValueError:
        return {"error": "Format tanggal_mulai harus YYYY-MM-DD."}
    periode = str(data.get("periode") or tgl[:7]).strip()
    try:
        parse_periode(periode)
    except ValueError:
        return {"error": "Format periode harus YYYY-MM."}
    if periode < tgl[:7]:
        return {"error": "Periode tidak boleh lebih awal dari bulan tanggal mulai."}

    target_gaji = None
    if data.get("target_gaji") not in (None, ""):
        try:
            target_gaji = float(data["target_gaji"])
            if target_gaji <= 0:
                return {"error": "target_gaji harus lebih besar dari 0."}
        except (TypeError, ValueError):
            return {"error": "target_gaji harus berupa angka."}
    return {"periode": periode, "target_gaji": target_gaji}


def node_gagal(state: State):
    return {"output": {"status": "gagal", "pesan": state["error"]}}


def node_simpan_karyawan(state: State):
    d = state["input"]
    hasil = tool_simpan_karyawan.invoke({k: str(d[k]).strip() for k in FIELD_WAJIB_B4})
    return {"gaji_pokok": hasil["gaji_pokok"]}


def node_siapkan_absensi(state: State):
    kid, periode = str(state["input"]["karyawan_id"]).strip(), state["periode"]
    n = jalankan_sql(
        "SELECT COUNT(*) AS n FROM absensi WHERE karyawan_id=? AND tanggal LIKE ?",
        (kid, periode + "-%"), ambil=True,
    )[0]["n"]
    if n == 0:
        tool_isi_absensi_simulasi.invoke({"karyawan_id": kid, "periode": periode})
    return {}


def node_hitung_jam(state: State):
    hasil = tool_hitung_jam_kerja.invoke({
        "karyawan_id": str(state["input"]["karyawan_id"]).strip(),
        "periode": state["periode"],
    })
    if "error" in hasil:
        raise ValueError(hasil["error"])
    if hasil["hari_kerja_efektif"] == 0:
        raise ValueError(
            "Belum ada periode kerja yang dapat dihitung."
        )
    return {"jam": hasil}


def node_hitung_gaji(state: State):
    jam = state["jam"]
    gaji = tool_hitung_gaji.invoke({
        "gaji_pokok": state["gaji_pokok"],
        "hari_kerja_efektif": jam["hari_kerja_efektif"],
        "hari_kerja_penuh": jam["hari_kerja_penuh"],
        "jumlah_absen": jam["jumlah_absen"],
        "lembur_per_hari": jam["lembur_per_hari"],
    })
    simpan_rekap(str(state["input"]["karyawan_id"]).strip(), state["periode"], jam, gaji)
    return {"gaji": gaji}


def node_analisis_kondisi(state: State):
    analisis = _analisis_kondisi_internal(state["jam"], state["gaji"], state.get("target_gaji"))
    return {"analisis": analisis}


def router_setelah_analisis(state: State):
    a = state["analisis"]
    if a["selisih_target"] > 0 or state["jam"]["jumlah_absen"] > 0 or a["persentase_hadir"] < 95:
        return "butuh_pemulihan"
    return "optimal"


def node_simulasi_pemulihan(state: State):
    skenario = _hitung_skenario_pemulihan(state["jam"], state["gaji"], state["analisis"])
    return {"skenario_pemulihan": skenario}


def node_buat_rekomendasi(state: State):
    d = state["input"]
    skenario = state.get("skenario_pemulihan", {
        "jam_lembur_dibutuhkan": 0.0,
        "estimasi_hari_lembur": 0,
        "hari_absen_perlu_dikurangi": 0,
        "layak_kejar_lembur": True,
        "sisa_hari_kerja": 0,
    })
    rek = _susun_rekomendasi(
        str(d["karyawan_id"]).strip(),
        str(d["nama"]).strip(),
        str(d["posisi"]).strip(),
        state["periode"],
        state["jam"],
        state["gaji"],
        state["analisis"],
        skenario,
    )
    return {"rekomendasi": rek}


def node_buat_ringkasan(state: State):
    r = tool_ringkasan_periode.invoke({"periode": state["periode"]})
    r["narasi"] = buat_narasi(r)
    return {"ringkasan": r}


def node_susun_output(state: State):
    d, jam, gaji = state["input"], state["jam"], state["gaji"]
    kid = str(d["karyawan_id"]).strip()
    sumber = label_sumber_absensi(kid, state["periode"])
    catatan = " Absensi memakai data simulasi." if "simulasi" in sumber else ""
    return {"output": {
        "status": "sukses",
        "pesan": f"Data karyawan dan rekap periode {state['periode']} berhasil diproses." + catatan,
        "karyawan_id": kid,
        "posisi": str(d["posisi"]).strip(),
        "periode": state["periode"],
        "jam_kerja": jam["jam_kerja"],
        "jumlah_hadir": jam["jumlah_hadir"],
        "jumlah_absen": jam["jumlah_absen"],
        "analisis_agent": state["rekomendasi"],
        "ringkasan_gaji": {
            "jam_reguler": jam["jam_reguler"],
            "jam_lembur": jam["jam_lembur"],
            **gaji,
            "sumber_absensi": sumber,
            "narasi": state["ringkasan"]["narasi"],
        },
    }}


def bangun_graph():
    g = StateGraph(State)
    for nama, fn in [
        ("validasi", node_validasi),
        ("gagal", node_gagal),
        ("simpan_karyawan", node_simpan_karyawan),
        ("siapkan_absensi", node_siapkan_absensi),
        ("hitung_jam", node_hitung_jam),
        ("hitung_gaji", node_hitung_gaji),
        ("analisis_kondisi", node_analisis_kondisi),
        ("simulasi_pemulihan", node_simulasi_pemulihan),
        ("buat_rekomendasi", node_buat_rekomendasi),
        ("buat_ringkasan", node_buat_ringkasan),
        ("susun_output", node_susun_output),
    ]:
        g.add_node(nama, fn)

    g.add_edge(START, "validasi")
    g.add_conditional_edges(
        "validasi",
        lambda s: "gagal" if s.get("error") else "lanjut",
        {"lanjut": "simpan_karyawan", "gagal": "gagal"},
    )
    for a, b in [
        ("simpan_karyawan", "siapkan_absensi"),
        ("siapkan_absensi", "hitung_jam"),
        ("hitung_jam", "hitung_gaji"),
        ("hitung_gaji", "analisis_kondisi"),
    ]:
        g.add_edge(a, b)

    g.add_conditional_edges(
        "analisis_kondisi",
        router_setelah_analisis,
        {"butuh_pemulihan": "simulasi_pemulihan", "optimal": "buat_rekomendasi"},
    )
    g.add_edge("simulasi_pemulihan", "buat_rekomendasi")
    g.add_edge("buat_rekomendasi", "buat_ringkasan")
    g.add_edge("buat_ringkasan", "susun_output")
    g.add_edge("susun_output", END)
    g.add_edge("gagal", END)
    return g.compile()


_app = bangun_graph()


def jalankan(input: dict) -> dict:
    """Fungsi utama Workforce & Payroll Agent: input B.4 -> output B.5 + analisis & rekomendasi."""
    try:
        init_db()
        return _app.invoke({"input": input})["output"]
    except Exception as e:
        return {"status": "gagal", "pesan": f"Kesalahan internal: {e}"}


# ---------- Fitur Tanya-Jawab / Konsultasi Agent (untuk tampilan web) ----------
_TOOLS_CHAT = [
    tool_simulasi_target_gaji,
    tool_ringkasan_periode,
    tool_hitung_jam_kerja,
    tool_daftar_karyawan,
]
_SISTEM_CHAT = SystemMessage(content=(
    "Kamu AI Workforce & Payroll Advisor. Jawab dalam bahasa Indonesia yang jelas dan solutif. "
    "Selalu gunakan tool untuk mengambil data gaji, kehadiran, dan simulasi target gaji. "
    "Jangan mengarang angka. Jika ditanya cara memenuhi target gaji, jelaskan langkah konkret "
    "tentang perbaikan kehadiran dan kebutuhan jam lembur sesuai batas PP No. 35 Tahun 2021."
))
_chat_app_cache = None


def _get_chat_app():
    global _chat_app_cache
    if llm is None:
        return None
    if _chat_app_cache is not None:
        return _chat_app_cache
    try:
        llm_tools = llm.bind_tools(_TOOLS_CHAT)

        def node_llm(state: MessagesState):
            return {"messages": [llm_tools.invoke([_SISTEM_CHAT] + state["messages"])]}

        gc = StateGraph(MessagesState)
        gc.add_node("llm", node_llm)
        gc.add_node("tools", ToolNode(_TOOLS_CHAT))
        gc.add_edge(START, "llm")
        gc.add_conditional_edges("llm", tools_condition)
        gc.add_edge("tools", "llm")
        _chat_app_cache = gc.compile()
        return _chat_app_cache
    except Exception:
        return None


def _periode_terbaru_db() -> str:
    rows = jalankan_sql("SELECT DISTINCT periode FROM rekap_gaji ORDER BY periode DESC LIMIT 1", ambil=True)
    return rows[0]["periode"] if rows else date.today().strftime("%Y-%m")


def _cari_karyawan_dari_teks(teks: str) -> Optional[str]:
    q = teks.lower()
    for k in daftar_karyawan():
        if re.search(r"\b" + re.escape(k["karyawan_id"].lower()) + r"\b", q) or k["nama"].lower() in q:
            return k["karyawan_id"]
    return None


def tanya_agent(pertanyaan: str, karyawan_id: Optional[str] = None,
                periode: Optional[str] = None, target_gaji: Optional[float] = None,
                pakai_llm: bool = True) -> str:
    """Konsultasi interaktif dengan AI Agent Payroll (otomatis fallback ke analisis terstruktur)."""
    m_per = re.search(r"20\d{2}-\d{2}", pertanyaan)
    per = periode or (m_per.group(0) if m_per else _periode_terbaru_db())
    kid = karyawan_id or _cari_karyawan_dari_teks(pertanyaan)

    if pakai_llm:
        chat_app = _get_chat_app()
        if chat_app is not None:
            try:
                konteks = f"[Konteks: karyawan_id={kid}, periode={per}, target_gaji={target_gaji}] " if kid else ""
                res = chat_app.invoke(
                    {"messages": [HumanMessage(konteks + pertanyaan)]},
                    config={"recursion_limit": 8},
                )
                teks = _teks_llm(res["messages"][-1].content)
                if teks:
                    return teks
            except Exception:
                pass

    if kid:
        hasil = analisis_dan_rekomendasi(kid, per, target_gaji)
        if hasil.get("status") != "sukses":
            return hasil.get("pesan", "Data tidak ditemukan.")
        a = hasil["analisis_agent"]
        saran_list = "\n".join(f"{i}. {s}" for i, s in enumerate(a["rekomendasi"], 1))
        return f"**Diagnosa {kid} ({per}):** {a['diagnosa']}\n**Rekomendasi Agent:**\n{saran_list}"

    r = tool_ringkasan_periode.invoke({"periode": per})
    if not r["per_karyawan"]:
        return f"Belum ada rekap untuk periode {per}."
    return buat_narasi(r)


# ==============================================================================
# PENGUJIAN MANDIRI (HANYA JALAN JIKA FILE DIEKSEKUSI LANGSUNG DI TERMINAL)
# ==============================================================================
if __name__ == "__main__":
    TEST_DB = "test_workforce_payroll_agent.db"
    if os.path.exists(TEST_DB):
        os.remove(TEST_DB)
    set_db_path(TEST_DB)

    print("=== UJI 1: Jalankan normal (dengan simulasi & target gaji) ===")
    out1 = jalankan({
        "karyawan_id": "K001",
        "nama": "Kandidat Uji 1",
        "posisi": "Data Analyst",
        "lokasi_kerja": "Batam",
        "tanggal_mulai": "2026-12-01",
    })
    assert out1["status"] == "sukses"
    print(teks_output(out1))

    print("\n=== UJI 2: Simulasi karyawan banyak tidak hadir (kasus konsul dosen) ===")
    # Tambah karyawan K002 lalu catat 5 hari absen dan tanpa lembur
    out2 = jalankan({
        "karyawan_id": "K002",
        "nama": "Kandidat Uji 2",
        "posisi": "Data Analyst",
        "lokasi_kerja": "Batam",
        "tanggal_mulai": "2026-12-01",
    })
    jalankan_sql("DELETE FROM absensi WHERE karyawan_id='K002'")
    hk = hari_kerja_bulan(2026, 12)
    for idx, tgl in enumerate(hk):
        if idx < 5:
            tool_catat_absensi.invoke({
                "karyawan_id": "K002", "tanggal": tgl.isoformat(),
                "status_kehadiran": "absen", "sumber": "nyata",
            })
        else:
            tool_catat_absensi.invoke({
                "karyawan_id": "K002", "tanggal": tgl.isoformat(),
                "jam_masuk": "09:00", "jam_pulang": "18:00",
                "status_kehadiran": "hadir", "sumber": "nyata",
            })
    proses_ulang_gaji("K002", "2026-12")
    out2_ulang = bangun_output_b5("K002", "2026-12")
    assert out2_ulang["analisis_agent"]["status_kehadiran"] == "Kritis"
    assert out2_ulang["analisis_agent"]["jam_lembur_dibutuhkan"] > 0
    print(teks_output(out2_ulang))

    print("\n=== UJI 3: Tanya AI Agent untuk target gaji ===")
    print(tanya_agent("Apa yang harus dilakukan K002 supaya gajinya memenuhi target?", karyawan_id="K002", periode="2026-12"))

    # Uji input gagal tetap rapi
    assert jalankan({"karyawan_id": "X001"})["status"] == "gagal"
    print("\nSemua pengujian workforce_payroll.py lolos.")