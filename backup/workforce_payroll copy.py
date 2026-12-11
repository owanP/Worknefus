"""Agent 5 - Workforce & Payroll Agent (LangGraph + LangChain).
Dari agent5_workforce_payroll.py milik teman, disesuaikan untuk proyek ini:
- memakai database bersama (config.DB_PATH), bukan file SQLite sendiri
- tanpa Gemini/chatbot; narasi memakai templat sehingga angka selalu tepat
Alur: validasi -> simpan_karyawan -> siapkan_absensi -> hitung_jam -> hitung_gaji -> buat_ringkasan -> susun_output
"""
import calendar
import random
import re
import sqlite3
from datetime import date, datetime
from typing import List, TypedDict

from langchain_core.tools import tool
from langgraph.graph import END, START, StateGraph

from config import DB_PATH

# ---------- Aturan jam kerja, lembur, dan upah ----------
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
    return [date(tahun, bulan, h) for h in range(1, n + 1)
            if date(tahun, bulan, h).weekday() < 5 and (mulai is None or date(tahun, bulan, h) >= mulai)]


def selisih_jam(jam_masuk, jam_pulang):
    f = "%H:%M"
    return (datetime.strptime(jam_pulang, f) - datetime.strptime(jam_masuk, f)).total_seconds() / 3600


def hhmm(menit):
    return f"{menit // 60:02d}:{menit % 60:02d}"


def cari_gaji_pokok(posisi):
    return float(GAJI_POKOK_POSISI.get(posisi.strip().lower(), UMK_ACUAN))


def rp(x):
    return "Rp{:,.0f}".format(x).replace(",", ".")


# ---------- Tool LangChain ----------
@tool
def tool_simpan_karyawan(karyawan_id: str, nama: str, posisi: str, lokasi_kerja: str, tanggal_mulai: str) -> dict:
    """Simpan atau perbarui data dasar karyawan yang sudah ditempatkan, lengkap dengan gaji pokok sesuai posisi."""
    gaji = cari_gaji_pokok(posisi)
    jalankan_sql("INSERT OR REPLACE INTO karyawan VALUES (?,?,?,?,?,?)",
                 (karyawan_id, nama, posisi, lokasi_kerja, tanggal_mulai, gaji))
    return {"karyawan_id": karyawan_id, "gaji_pokok": gaji}


@tool
def tool_catat_absensi(karyawan_id: str, tanggal: str, jam_masuk: str = "", jam_pulang: str = "",
                       status_kehadiran: str = "hadir", sumber: str = "nyata") -> dict:
    """Catat absensi harian (check-in/check-out). Format tanggal YYYY-MM-DD, jam HH:MM."""
    if not jalankan_sql("SELECT karyawan_id FROM karyawan WHERE karyawan_id=?", (karyawan_id,), ambil=True):
        return {"error": f"karyawan_id {karyawan_id} tidak ditemukan"}
    try:
        datetime.strptime(tanggal, "%Y-%m-%d")
    except ValueError:
        return {"error": "Format tanggal harus YYYY-MM-DD."}
    status = status_kehadiran.strip().lower()
    if status not in ("hadir", "absen"):
        return {"error": "status_kehadiran harus 'hadir' atau 'absen'."}
    if status == "hadir":
        try:
            if selisih_jam(jam_masuk, jam_pulang) <= 0:
                return {"error": "jam_pulang harus lebih besar dari jam_masuk."}
        except ValueError:
            return {"error": "Jam masuk dan jam pulang wajib diisi (format HH:MM) untuk status hadir."}
    else:
        jam_masuk, jam_pulang = None, None
    jalankan_sql("INSERT OR REPLACE INTO absensi (karyawan_id,tanggal,jam_masuk,jam_pulang,status_kehadiran,sumber) "
                 "VALUES (?,?,?,?,?,?)", (karyawan_id, tanggal, jam_masuk, jam_pulang, status, sumber))
    return {"karyawan_id": karyawan_id, "tanggal": tanggal, "status_kehadiran": status, "sumber": sumber}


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
            jalankan_sql("INSERT OR IGNORE INTO absensi (karyawan_id,tanggal,status_kehadiran,sumber) VALUES (?,?,?,?)",
                         (karyawan_id, tgl.isoformat(), "absen", "simulasi"))
        else:
            masuk = 8 * 60 + 45 + rng.randint(0, 15)
            pulang = 18 * 60 + rng.randint(0, 10)
            if rng.random() < 0.25:
                pulang += rng.choice([60, 90, 120, 180])
            jalankan_sql("INSERT OR IGNORE INTO absensi (karyawan_id,tanggal,jam_masuk,jam_pulang,status_kehadiran,sumber) "
                         "VALUES (?,?,?,?,?,?)", (karyawan_id, tgl.isoformat(), hhmm(masuk), hhmm(pulang), "hadir", "simulasi"))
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
    efektif = {d.isoformat() for d in hari_kerja_bulan(tahun, bulan, mulai)}
    rows = jalankan_sql("SELECT tanggal, jam_masuk, jam_pulang FROM absensi "
                        "WHERE karyawan_id=? AND status_kehadiran='hadir' AND tanggal LIKE ? ORDER BY tanggal",
                        (karyawan_id, periode + "-%"), ambil=True)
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
    for h in harian:                                   # batas lembur per minggu
        kunci = date.fromisoformat(h["tanggal"]).isocalendar()[:2]
        terpakai = per_minggu.get(kunci, 0.0)
        h["lembur"] = min(h["lembur"], max(0.0, MAKS_LEMBUR_PER_MINGGU - terpakai))
        per_minggu[kunci] = terpakai + h["lembur"]
    jam_reguler = sum(h["reguler"] for h in harian)
    jam_lembur = sum(h["lembur"] for h in harian)
    return {"jam_reguler": round(jam_reguler, 2), "jam_lembur": round(jam_lembur, 2),
            "jam_kerja": round(jam_reguler + jam_lembur, 2), "jumlah_hadir": len(harian),
            "jumlah_absen": max(0, len(efektif) - len(harian)), "hari_kerja_efektif": len(efektif),
            "hari_kerja_penuh": hk_penuh, "lembur_per_hari": [h["lembur"] for h in harian if h["lembur"] > 0]}


@tool
def tool_hitung_gaji(gaji_pokok: float, hari_kerja_efektif: int, hari_kerja_penuh: int,
                     jumlah_absen: int, lembur_per_hari: List[float]) -> dict:
    """Hitung estimasi gaji bulanan: gaji dasar (prorata), potongan absen, dan upah lembur (1,5x jam pertama, 2x berikutnya)."""
    upah_jam = gaji_pokok / PEMBAGI_UPAH_JAM
    gaji_dasar = gaji_pokok * hari_kerja_efektif / hari_kerja_penuh
    potongan = gaji_pokok / hari_kerja_penuh * jumlah_absen
    upah_lembur = sum((min(j, 1.0) * 1.5 + max(0.0, j - 1.0) * 2.0) * upah_jam for j in lembur_per_hari)
    return {"gaji_pokok": round(gaji_pokok), "gaji_dasar": round(gaji_dasar), "potongan_absen": round(potongan),
            "upah_lembur": round(upah_lembur), "estimasi_gaji": round(gaji_dasar - potongan + upah_lembur)}


@tool
def tool_ringkasan_periode(periode: str) -> dict:
    """Ringkasan kehadiran dan penggajian seluruh karyawan pada satu periode (YYYY-MM)."""
    rows = jalankan_sql("SELECT r.karyawan_id, k.nama, k.posisi, r.jam_kerja, r.jumlah_hadir, r.jumlah_absen, r.estimasi_gaji "
                        "FROM rekap_gaji r JOIN karyawan k USING (karyawan_id) WHERE r.periode=?", (periode,), ambil=True)
    return {"periode": periode, "jumlah_karyawan": len(rows),
            "total_jam_kerja": round(sum(r["jam_kerja"] for r in rows), 2),
            "total_hadir": sum(r["jumlah_hadir"] for r in rows), "total_absen": sum(r["jumlah_absen"] for r in rows),
            "total_estimasi_gaji": round(sum(r["estimasi_gaji"] for r in rows)), "per_karyawan": rows}


# ---------- Fungsi backend ----------
def simpan_rekap(karyawan_id, periode, jam, gaji):
    jalankan_sql("INSERT OR REPLACE INTO rekap_gaji VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                 (karyawan_id, periode, jam["jam_kerja"], jam["jam_reguler"], jam["jam_lembur"], jam["jumlah_hadir"],
                  jam["jumlah_absen"], gaji["gaji_dasar"], gaji["potongan_absen"], gaji["upah_lembur"],
                  gaji["estimasi_gaji"], datetime.now().isoformat(timespec="seconds")))


def label_sumber_absensi(karyawan_id, periode):
    rows = jalankan_sql("SELECT DISTINCT sumber FROM absensi WHERE karyawan_id=? AND tanggal LIKE ?",
                        (karyawan_id, periode + "-%"), ambil=True)
    s = {r["sumber"] for r in rows}
    return "campuran" if len(s) > 1 else (s.pop() if s else "tidak ada")


def daftar_karyawan():
    return jalankan_sql("SELECT karyawan_id, nama, posisi, lokasi_kerja, tanggal_mulai, gaji_pokok "
                        "FROM karyawan ORDER BY karyawan_id", ambil=True)


def ambil_rekap(periode):
    return jalankan_sql("SELECT k.karyawan_id, k.nama, k.posisi, r.jumlah_hadir, r.jumlah_absen, r.jam_lembur, "
                        "r.jam_kerja, r.estimasi_gaji FROM rekap_gaji r JOIN karyawan k USING (karyawan_id) "
                        "WHERE r.periode=? ORDER BY k.karyawan_id", (periode,), ambil=True)


def proses_ulang_gaji(karyawan_id, periode):
    """Hitung ulang jam kerja dan estimasi gaji lalu perbarui tabel rekap_gaji."""
    k = jalankan_sql("SELECT gaji_pokok FROM karyawan WHERE karyawan_id=?", (karyawan_id,), ambil=True)
    if not k:
        return {"status": "gagal", "pesan": f"karyawan_id {karyawan_id} tidak ditemukan"}
    jam = tool_hitung_jam_kerja.invoke({"karyawan_id": karyawan_id, "periode": periode})
    if "error" in jam:
        return {"status": "gagal", "pesan": jam["error"]}
    gaji = tool_hitung_gaji.invoke({"gaji_pokok": k[0]["gaji_pokok"], "hari_kerja_efektif": jam["hari_kerja_efektif"],
                                    "hari_kerja_penuh": jam["hari_kerja_penuh"], "jumlah_absen": jam["jumlah_absen"],
                                    "lembur_per_hari": jam["lembur_per_hari"]})
    simpan_rekap(karyawan_id, periode, jam, gaji)
    return {"status": "sukses"}


def bangun_output_b5(karyawan_id, periode):
    rows = jalankan_sql("SELECT k.posisi, r.* FROM rekap_gaji r JOIN karyawan k USING (karyawan_id) "
                        "WHERE r.karyawan_id=? AND r.periode=?", (karyawan_id, periode), ambil=True)
    if not rows:
        return {"status": "gagal", "pesan": f"Rekap {karyawan_id} periode {periode} tidak ditemukan."}
    r = rows[0]
    return {"status": "sukses", "pesan": f"Rekap periode {periode} diperbarui.", "karyawan_id": karyawan_id,
            "posisi": r["posisi"], "periode": periode, "jam_kerja": r["jam_kerja"],
            "jumlah_hadir": r["jumlah_hadir"], "jumlah_absen": r["jumlah_absen"],
            "ringkasan_gaji": {"jam_reguler": r["jam_reguler"], "jam_lembur": r["jam_lembur"],
                               "gaji_dasar": r["gaji_dasar"], "potongan_absen": r["potongan_absen"],
                               "upah_lembur": r["upah_lembur"], "estimasi_gaji": r["estimasi_gaji"],
                               "sumber_absensi": label_sumber_absensi(karyawan_id, periode)}}


def catat_absensi_dan_rekap(karyawan_id, tanggal, jam_masuk="", jam_pulang="", status_kehadiran="hadir", sumber="nyata"):
    """Catat absensi harian lalu otomatis hitung ulang rekap gaji bulan itu."""
    periode = tanggal[:7]
    try:
        parse_periode(periode)
    except ValueError:
        return {"status": "gagal", "pesan": "Format tanggal harus YYYY-MM-DD."}
    ada = jalankan_sql("SELECT COUNT(*) AS n FROM absensi WHERE karyawan_id=? AND tanggal LIKE ?",
                       (karyawan_id, periode + "-%"), ambil=True)[0]["n"]
    if ada == 0:    # bulan belum punya data: isi simulasi dulu agar hitungan absen tidak timpang
        tool_isi_absensi_simulasi.invoke({"karyawan_id": karyawan_id, "periode": periode})
    res = tool_catat_absensi.invoke({"karyawan_id": karyawan_id, "tanggal": tanggal, "jam_masuk": jam_masuk,
                                     "jam_pulang": jam_pulang, "status_kehadiran": status_kehadiran, "sumber": sumber})
    if "error" in res:
        return {"status": "gagal", "pesan": res["error"]}
    rekap = proses_ulang_gaji(karyawan_id, periode)
    if rekap["status"] != "sukses":
        return rekap
    b5 = bangun_output_b5(karyawan_id, periode)
    b5["pesan"] = f"Absensi {karyawan_id} tanggal {tanggal} dicatat dan gaji periode {periode} diperbarui."
    return b5


def buat_narasi(r):
    return (f"Periode {r['periode']}: {r['jumlah_karyawan']} karyawan tercatat, total {r['total_jam_kerja']} jam kerja, "
            f"{r['total_hadir']} hari hadir, {r['total_absen']} hari absen, total estimasi gaji {rp(r['total_estimasi_gaji'])}.")


def teks_output(h):
    """Ubah output B.5 menjadi teks untuk ditampilkan di frontend."""
    if h.get("status") != "sukses":
        return h.get("pesan", "Gagal diproses.")
    g = h["ringkasan_gaji"]
    baris = [h["pesan"], "",
             f"Karyawan **{h['karyawan_id']}** ({h['posisi']}), periode {h['periode']}",
             f"- Hadir {h['jumlah_hadir']} hari, absen {h['jumlah_absen']} hari",
             f"- Jam kerja {h['jam_kerja']} jam (reguler {g['jam_reguler']}, lembur {g['jam_lembur']})",
             f"- Gaji dasar {rp(g['gaji_dasar'])}, potongan absen {rp(g['potongan_absen'])}, upah lembur {rp(g['upah_lembur'])}",
             f"- **Estimasi gaji {rp(g['estimasi_gaji'])}**",
             f"- Sumber absensi: {g['sumber_absensi']}"]
    if g.get("narasi"):
        baris += ["", g["narasi"]]
    return "\n".join(baris)


# ---------- LangGraph (format B.4 -> B.5) ----------
class State(TypedDict, total=False):
    input: dict
    periode: str
    gaji_pokok: float
    jam: dict
    gaji: dict
    ringkasan: dict
    output: dict
    error: str


def node_validasi(state: State):
    data = state["input"]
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
    return {"periode": periode}


def node_gagal(state: State):
    return {"output": {"status": "gagal", "pesan": state["error"]}}


def node_simpan_karyawan(state: State):
    d = state["input"]
    hasil = tool_simpan_karyawan.invoke({k: str(d[k]).strip() for k in FIELD_WAJIB_B4})
    return {"gaji_pokok": hasil["gaji_pokok"]}


def node_siapkan_absensi(state: State):
    kid, periode = str(state["input"]["karyawan_id"]).strip(), state["periode"]
    n = jalankan_sql("SELECT COUNT(*) AS n FROM absensi WHERE karyawan_id=? AND tanggal LIKE ?",
                     (kid, periode + "-%"), ambil=True)[0]["n"]
    if n == 0:
        tool_isi_absensi_simulasi.invoke({"karyawan_id": kid, "periode": periode})
    return {}


def node_hitung_jam(state: State):
    hasil = tool_hitung_jam_kerja.invoke({"karyawan_id": str(state["input"]["karyawan_id"]).strip(),
                                          "periode": state["periode"]})
    if "error" in hasil:
        raise ValueError(hasil["error"])
    return {"jam": hasil}


def node_hitung_gaji(state: State):
    jam = state["jam"]
    gaji = tool_hitung_gaji.invoke({"gaji_pokok": state["gaji_pokok"], "hari_kerja_efektif": jam["hari_kerja_efektif"],
                                    "hari_kerja_penuh": jam["hari_kerja_penuh"], "jumlah_absen": jam["jumlah_absen"],
                                    "lembur_per_hari": jam["lembur_per_hari"]})
    simpan_rekap(str(state["input"]["karyawan_id"]).strip(), state["periode"], jam, gaji)
    return {"gaji": gaji}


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
        "status": "sukses", "pesan": f"Data karyawan dan rekap periode {state['periode']} berhasil diproses." + catatan,
        "karyawan_id": kid, "posisi": str(d["posisi"]).strip(), "periode": state["periode"],
        "jam_kerja": jam["jam_kerja"], "jumlah_hadir": jam["jumlah_hadir"], "jumlah_absen": jam["jumlah_absen"],
        "ringkasan_gaji": {"jam_reguler": jam["jam_reguler"], "jam_lembur": jam["jam_lembur"], **gaji,
                           "sumber_absensi": sumber, "narasi": state["ringkasan"]["narasi"]}}}


def bangun_graph():
    g = StateGraph(State)
    for nama, fn in [("validasi", node_validasi), ("gagal", node_gagal), ("simpan_karyawan", node_simpan_karyawan),
                     ("siapkan_absensi", node_siapkan_absensi), ("hitung_jam", node_hitung_jam),
                     ("hitung_gaji", node_hitung_gaji), ("buat_ringkasan", node_buat_ringkasan),
                     ("susun_output", node_susun_output)]:
        g.add_node(nama, fn)
    g.add_edge(START, "validasi")
    g.add_conditional_edges("validasi", lambda s: "gagal" if s.get("error") else "lanjut",
                            {"lanjut": "simpan_karyawan", "gagal": "gagal"})
    for a, b in [("simpan_karyawan", "siapkan_absensi"), ("siapkan_absensi", "hitung_jam"), ("hitung_jam", "hitung_gaji"),
                 ("hitung_gaji", "buat_ringkasan"), ("buat_ringkasan", "susun_output"),
                 ("susun_output", END), ("gagal", END)]:
        g.add_edge(a, b)
    return g.compile()


_app = bangun_graph()


def jalankan(input: dict) -> dict:
    """Fungsi utama Workforce & Payroll Agent: input B.4 -> output B.5."""
    try:
        init_db()
        return _app.invoke({"input": input})["output"]
    except Exception as e:
        return {"status": "gagal", "pesan": f"Kesalahan internal: {e}"}