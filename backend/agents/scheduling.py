"""Scheduling Agent (Agent 3) - milik Kelvin.
Kode diambil dari notebook Agent_Scheduling.ipynb, hanya disesuaikan agar memakai
database bersama (config.DB_PATH) dan bisa dipanggil oleh backend lewat jalankan_agent()."""
import re
import json
import sqlite3
from collections import deque
from contextlib import contextmanager
from datetime import date, datetime, timedelta
from functools import lru_cache
from typing import TypedDict, Optional, Literal

import pandas as pd
from pydantic import BaseModel, Field
from langchain_core.tools import tool
from langgraph.graph import StateGraph, START, END
from langgraph.checkpoint.memory import InMemorySaver

from config import DB_PATH, OPENROUTER_API_KEY, OPENROUTER_MODEL

PAKAI_OPENROUTER = bool(OPENROUTER_API_KEY)
HARI_DEMO = date.today()

# ---------- Pengaturan utama ----------
JAM_KERJA_MULAI = "08:00"
JAM_KERJA_SELESAI = "17:00"
HARI_KERJA = {0, 1, 2, 3, 4}       # Senin sampai Jumat
LANGKAH_BFS_MENIT = 30             # perpindahan slot per 30 menit
JUMLAH_ALTERNATIF = 3
MAKS_HARI_PENCARIAN = 10

DURASI_DEFAULT = {
    "wawancara": 60,
    "tes": 90,
    "onboarding": 120,
    "pelatihan": 180,
    "evaluasi": 60,
}

JENIS_KEGIATAN = {
    "wawancara": ["wawancara", "interview"],
    "tes": ["tes", "test", "ujian", "asesmen", "assessment"],
    "onboarding": ["onboarding", "orientasi"],
    "pelatihan": ["pelatihan", "training", "workshop"],
    "evaluasi": ["evaluasi", "review kinerja"],
}

FIELD_WAJIB = ["jenis_kegiatan", "tanggal", "jam_mulai", "peserta"]
PERTANYAAN = {
    "jenis_kegiatan": "Jenis kegiatannya apa: wawancara, tes, onboarding, pelatihan, atau evaluasi?",
    "tanggal": "Tanggal penjadwalannya kapan?",
    "jam_mulai": "Jam mulai yang diinginkan pukul berapa?",
    "peserta": "Siapa saja pesertanya?",
}

NAMA_HARI = ["Senin", "Selasa", "Rabu", "Kamis", "Jumat", "Sabtu", "Minggu"]
HARI = {"senin": 0, "selasa": 1, "rabu": 2, "kamis": 3, "jumat": 4, "jum'at": 4, "sabtu": 5, "minggu": 6}
BULAN = {
    "januari": 1, "jan": 1, "februari": 2, "feb": 2, "maret": 3, "mar": 3,
    "april": 4, "apr": 4, "mei": 5, "juni": 6, "jun": 6, "juli": 7, "jul": 7,
    "agustus": 8, "agu": 8, "agt": 8, "september": 9, "sep": 9, "sept": 9,
    "oktober": 10, "okt": 10, "november": 11, "nov": 11, "desember": 12, "des": 12,
}



class EkstraksiPermintaan(BaseModel):
    """Format informasi yang diminta dari OpenRouter."""
    jenis_kegiatan: Optional[Literal["wawancara", "tes", "onboarding", "pelatihan", "evaluasi"]] = None
    tanggal: Optional[str] = Field(default=None, description="Tanggal ISO YYYY-MM-DD; null bila tidak jelas")
    jam_mulai: Optional[str] = Field(default=None, description="Jam 24 jam HH:MM; null bila tidak jelas")
    durasi_menit: Optional[int] = None
    peserta: list[str] = Field(default_factory=list)


def ke_menit(jam):
    jam = str(jam)
    cocok = re.fullmatch(r"(\d{1,2}):(\d{2})", jam)
    if not cocok:
        raise ValueError(f"Format jam tidak valid: {jam}. Gunakan HH:MM.")
    h, m = int(cocok.group(1)), int(cocok.group(2))
    if h > 23 or m > 59:
        raise ValueError(f"Jam tidak valid: {jam}.")
    return h * 60 + m


def ke_jam(menit):
    return f"{menit // 60:02d}:{menit % 60:02d}"


def ekstrak_jenis(teks):
    teks = str(teks).lower()
    temuan = []
    for jenis, kata_kunci in JENIS_KEGIATAN.items():
        for kata in kata_kunci:
            hasil = re.search(rf"\b{re.escape(kata)}\b", teks, re.I)
            if hasil:
                temuan.append((hasil.start(), jenis))
    return min(temuan)[1] if temuan else None


def ekstrak_durasi(teks):
    teks = str(teks).lower()

    # Format: selama 1 jam 30 menit
    pola_jam_menit = r"\bselama\s+(\d+(?:[.,]\d+)?)\s*jam\s*(\d+)\s*menit\b"
    hasil = re.search(pola_jam_menit, teks, re.I)

    if hasil:
        jam = float(hasil.group(1).replace(",", "."))
        menit_tambahan = int(hasil.group(2))
        return round(jam * 60) + menit_tambahan

    # Format: selama 1 jam
    pola_jam = r"\bselama\s+(\d+(?:[.,]\d+)?)\s*jam\b"
    hasil = re.search(pola_jam, teks, re.I)

    if hasil:
        jam = float(hasil.group(1).replace(",", "."))
        menit = round(jam * 60)
        return menit if menit > 0 else None

    # Format: selama 60 menit
    pola_menit = r"\bselama\s+(\d+)\s*menit\b"
    hasil = re.search(pola_menit, teks, re.I)

    if hasil:
        menit = int(hasil.group(1))
        return menit if menit > 0 else None

    return None

def ekstrak_jam(teks):
    teks = str(teks).lower()
    pola = r"\b(?:jam|pukul|pkl)\.?\s*(\d{1,2})(?:[:.](\d{2}))?\s*(pagi|siang|sore|malam)?"
    hasil = re.search(pola, teks, re.I)
    if hasil:
        h = int(hasil.group(1))
        m = int(hasil.group(2) or 0)
        periode = (hasil.group(3) or "").lower()
    else:
        hasil = re.search(r"(?<![\d/.:-])([01]?\d|2[0-3]):([0-5]\d)(?![\d/.:-])", teks)
        if not hasil:
            return None
        h, m, periode = int(hasil.group(1)), int(hasil.group(2)), ""

    if h > 23 or m > 59:
        return None
    if periode == "siang" and 1 <= h <= 11:
        h += 12
    elif periode == "sore" and 1 <= h <= 11:
        h += 12
    elif periode == "malam" and 1 <= h <= 11:
        h += 12
    elif periode == "pagi" and h == 12:
        h = 0
    elif not periode and 1 <= h <= 6:
        return None  # jam 2 tanpa keterangan belum jelas pagi atau siang
    return ke_jam(h * 60 + m)


def ekstrak_tanggal(teks, hari_ini):
    teks = str(teks).lower().replace("’", "'")
    m = re.search(r"\b(\d{4})-(\d{2})-(\d{2})\b", teks)
    if m:
        try:
            return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        except ValueError:
            return None
    m = re.search(r"\b(\d{1,2})[/.-](\d{1,2})[/.-](\d{4})\b", teks)
    if m:
        try:
            return date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
        except ValueError:
            return None
    bulan_re = "|".join(sorted(BULAN, key=len, reverse=True))
    m = re.search(rf"\b(\d{{1,2}})\s+({bulan_re})\s*(\d{{4}})?", teks)
    if m:
        tahun = int(m.group(3)) if m.group(3) else hari_ini.year
        try:
            hasil = date(tahun, BULAN[m.group(2)], int(m.group(1)))
            if not m.group(3) and hasil < hari_ini:
                hasil = date(tahun + 1, BULAN[m.group(2)], int(m.group(1)))
            return hasil
        except ValueError:
            return None
    if "hari ini" in teks:
        return hari_ini
    if re.search(r"\bbesok\b", teks):
        return hari_ini + timedelta(days=1)
    if re.search(r"\blusa\b", teks):
        return hari_ini + timedelta(days=2)

    m = re.search(r"\b(senin|selasa|rabu|kamis|jumat|jum'at|sabtu|minggu)\s+depan\b", teks)
    if m:
        target = HARI[m.group(1)]
        senin_depan = hari_ini - timedelta(days=hari_ini.weekday()) + timedelta(days=7)
        return senin_depan + timedelta(days=target)
    m = re.search(r"\b(senin|selasa|rabu|kamis|jumat|jum'at|sabtu|minggu)\b", teks)
    if m:
        target = HARI[m.group(1)]
        return hari_ini + timedelta(days=(target - hari_ini.weekday()) % 7)
    return None


def ekstrak_peserta(teks):
    # Mengenali pola seperti "dengan Budi dan Sinta" atau "tes untuk Dina".
    stop = r"(?:pada|tanggal|tgl|jam|pukul|pkl|besok|lusa|hari|selama|pagi|siang|sore|malam|\d)"
    pola = rf"\b(?:dengan|bersama|peserta|pewawancara|untuk)\s*:?[ ]*(.+?)(?=\s+{stop}\b|[.;\n]|$)"
    m = re.search(pola, str(teks), re.I)
    if not m:
        return []
    bagian = m.group(1)
    nama = re.split(r"\s*(?:,|&|\bdan\b|\bserta\b)\s*", bagian, flags=re.I)
    return [x.strip(" .") for x in nama if x.strip(" .")]


@lru_cache(maxsize=1)
def get_openrouter_model():
    if not OPENROUTER_API_KEY:
        return None
    from langchain_openrouter import ChatOpenRouter
    return ChatOpenRouter(
        model=OPENROUTER_MODEL,
        api_key=OPENROUTER_API_KEY,
        temperature=0,
        max_retries=1,
        timeout=60_000,
    )


def ekstrak_dengan_openrouter(teks, hari_ini):
    """Meminta LLM mengekstrak field. Jika gagal, kembalikan dict kosong."""
    if not PAKAI_OPENROUTER or not teks.strip():
        return {}
    try:
        model = get_openrouter_model().with_structured_output(
            EkstraksiPermintaan,
            method="json_schema",
        )
        prompt = f"""
        Tanggal acuan: {hari_ini.isoformat()} ({NAMA_HARI[hari_ini.weekday()]}).
        Ekstrak informasi penjadwalan dari kalimat pengguna.
        Jenis kegiatan hanya boleh: wawancara, tes, onboarding, pelatihan, evaluasi.
        Ubah tanggal yang jelas menjadi YYYY-MM-DD dan jam yang jelas menjadi HH:MM.
        Jika pengguna hanya menyebut preferensi umum seperti 'jangan terlalu pagi' tanpa jam pasti,
        biarkan jam_mulai null. Jangan mengarang nama, tanggal, atau waktu.
        Jika tanggal berupa rentang umum seperti 'minggu depan' tanpa hari/tanggal spesifik,
        biarkan tanggal null dan biarkan agent meminta klarifikasi.
        Kalimat pengguna: {teks}
        """
        hasil = model.invoke(prompt)
        return hasil.model_dump() if hasattr(hasil, "model_dump") else dict(hasil)
    except Exception as e:
        print(f"OpenRouter tidak berhasil; memakai Regex/fallback ({type(e).__name__}).")
        return {}


def parse_request(data, hari_ini=None):
    """Fungsi 1-3: menerima input, mengenali kegiatan, dan menyusun field penjadwalan."""
    hari_ini = hari_ini or date.today()
    if isinstance(hari_ini, str):
        hari_ini = date.fromisoformat(hari_ini)
    data = data or {}
    teks = str(data.get("teks") or data.get("pesan") or data.get("permintaan") or "")

    # Mendukung beberapa nama field yang mungkin dikirim agent lain.
    raw_jenis = data.get("jenis_kegiatan", data.get("activity_type"))
    raw_tanggal = data.get("tanggal", data.get("date"))
    raw_jam = data.get("jam_mulai", data.get("start_time"))
    raw_durasi = data.get("durasi_menit", data.get("duration_minutes"))
    raw_peserta = data.get("peserta", data.get("participants", []))

    jenis = ekstrak_jenis(str(raw_jenis)) if raw_jenis else ekstrak_jenis(teks)
    tanggal = None
    if raw_tanggal:
        if isinstance(raw_tanggal, date):
            tanggal = raw_tanggal
        else:
            tanggal = ekstrak_tanggal(str(raw_tanggal), hari_ini)
    else:
        tanggal = ekstrak_tanggal(teks, hari_ini)

    jam = None
    if raw_jam:
        try:
            jam = ke_jam(ke_menit(str(raw_jam)))
        except ValueError:
            jam = None
    else:
        jam = ekstrak_jam(teks)

    durasi = raw_durasi
    if durasi is None:
        durasi = ekstrak_durasi(teks)
    try:
        durasi = int(durasi) if durasi is not None else None
        if durasi is not None and durasi <= 0:
            durasi = None
    except (TypeError, ValueError):
        durasi = None

    if isinstance(raw_peserta, str):
        peserta = [x.strip() for x in raw_peserta.split(",") if x.strip()]
    else:
        peserta = list(raw_peserta or [])
    if not peserta:
        peserta = ekstrak_peserta(teks)

    hasil = {
        "job_id": data.get("job_id"),
        "kandidat_id": data.get("kandidat_id", data.get("candidate_id")),
        "jenis_kegiatan": jenis,
        "tanggal": tanggal.isoformat() if tanggal else None,
        "jam_mulai": jam,
        "durasi_menit": durasi,
        "peserta": peserta,
    }

    # OpenRouter hanya dipanggil jika ada field wajib yang belum terdeteksi.
    kurang_awal = [f for f in FIELD_WAJIB if not hasil.get(f)]
    if kurang_awal and teks and PAKAI_OPENROUTER:
        usulan = ekstrak_dengan_openrouter(teks, hari_ini)
        for field in kurang_awal:
            nilai = usulan.get(field)
            if nilai not in (None, "", []):
                if field == "tanggal":
                    d = ekstrak_tanggal(str(nilai), hari_ini)
                    hasil[field] = d.isoformat() if d else None
                elif field == "jam_mulai":
                    try:
                        hasil[field] = ke_jam(ke_menit(str(nilai)))
                    except ValueError:
                        pass
                elif field == "jenis_kegiatan":
                    hasil[field] = ekstrak_jenis(str(nilai))
                elif field == "peserta":
                    hasil[field] = list(nilai) if isinstance(nilai, list) else []
        if hasil.get("durasi_menit") is None and usulan.get("durasi_menit"):
            try:
                hasil["durasi_menit"] = int(usulan["durasi_menit"])
            except (TypeError, ValueError):
                pass

    if hasil["durasi_menit"] is None and hasil["jenis_kegiatan"]:
        hasil["durasi_menit"] = DURASI_DEFAULT[hasil["jenis_kegiatan"]]

    kurang = [f for f in FIELD_WAJIB if not hasil.get(f)]
    if hasil["tanggal"]:
        if date.fromisoformat(hasil["tanggal"]) < hari_ini:
            kurang = list(dict.fromkeys(kurang + ["tanggal"]))
            pesan_tanggal = "Tanggal yang diminta sudah lewat. Mohon masukkan tanggal lain."
        else:
            pesan_tanggal = ""
    else:
        pesan_tanggal = ""

    pertanyaan = [PERTANYAAN[f] for f in kurang]
    status = "perlu_informasi" if kurang else "siap_dicek"
    pesan = pesan_tanggal or ("Informasi belum lengkap. " + " ".join(pertanyaan) if kurang else "Informasi permintaan sudah lengkap.")
    return {**hasil, "status": status, "pesan": pesan, "field_kurang": kurang, "pertanyaan": pertanyaan}


def lengkapi_permintaan(sebelumnya, jawaban, hari_ini=None):
    """Menggabungkan jawaban lanjutan dengan informasi yang sudah dikumpulkan."""
    hari_ini = hari_ini or date.today()
    data_lama = {k: sebelumnya.get(k) for k in [
        "job_id", "kandidat_id", "jenis_kegiatan", "tanggal", "jam_mulai", "durasi_menit", "peserta"
    ]}
    baru = parse_request({"teks": str(jawaban)}, hari_ini)
    for field in sebelumnya.get("field_kurang", []):
        if baru.get(field) not in (None, "", []):
            data_lama[field] = baru[field]

    # Jika jawaban hanya berupa nama dan peserta masih kurang, perlakukan sebagai daftar peserta.
    if "peserta" in sebelumnya.get("field_kurang", []) and not data_lama.get("peserta"):
        nama = re.split(r"\s*(?:,|&|\bdan\b|\bserta\b)\s*", str(jawaban), flags=re.I)
        data_lama["peserta"] = [x.strip(" .") for x in nama if x.strip(" .")]
    return parse_request(data_lama, hari_ini)

# Database, data uji, impor CSV, penyimpanan, dan daftar jadwal.
@contextmanager
def koneksi_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def siapkan_database():
    with koneksi_db() as conn:
        conn.executescript("""
        CREATE TABLE IF NOT EXISTS jadwal (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            job_id TEXT,
            kandidat_id TEXT,
            jenis_kegiatan TEXT NOT NULL,
            tanggal TEXT NOT NULL,
            jam_mulai TEXT NOT NULL,
            jam_selesai TEXT NOT NULL,
            durasi_menit INTEGER NOT NULL,
            status TEXT NOT NULL DEFAULT 'disetujui'
        );
        CREATE TABLE IF NOT EXISTS peserta_jadwal (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            jadwal_id INTEGER NOT NULL,
            nama TEXT NOT NULL,
            FOREIGN KEY(jadwal_id) REFERENCES jadwal(id)
        );
        CREATE TABLE IF NOT EXISTS blok_sibuk (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            nama TEXT NOT NULL,
            tanggal TEXT NOT NULL,
            jam_mulai TEXT NOT NULL,
            jam_selesai TEXT NOT NULL,
            keterangan TEXT DEFAULT '',
            sumber TEXT DEFAULT 'data_uji'
        );
        CREATE INDEX IF NOT EXISTS idx_jadwal_tanggal ON jadwal(tanggal);
        CREATE INDEX IF NOT EXISTS idx_blok_tanggal ON blok_sibuk(tanggal);
        """)


def siapkan_data_uji(hari_ini=None):
    """Menyiapkan dua blok sibuk untuk demo. Data ini khusus pengujian, bukan jadwal perusahaan."""
    siapkan_database()
    hari_ini = hari_ini or date.today()
    besok = (hari_ini + timedelta(days=1)).isoformat()
    lusa = (hari_ini + timedelta(days=2)).isoformat()
    with koneksi_db() as conn:
        conn.execute("DELETE FROM blok_sibuk WHERE sumber='data_uji'")
        conn.executemany(
            "INSERT INTO blok_sibuk(nama,tanggal,jam_mulai,jam_selesai,keterangan,sumber) VALUES(?,?,?,?,?,?)",
            [
                ("Bu Rina", besok, "09:00", "12:00", "Rapat internal (data uji)", "data_uji"),
                ("Pak Dedi", besok, "13:00", "15:00", "Kegiatan lain (data uji)", "data_uji"),
                ("Bu Rina", lusa, "13:00", "17:00", "Pelatihan (data uji)", "data_uji"),
            ],
        )
    print("Data uji ketersediaan dimasukkan.")


def muat_ketersediaan_csv(path):
    """Impor CSV dengan kolom: nama,tanggal,jam_mulai,jam_selesai,keterangan."""
    siapkan_database()
    df = pd.read_csv(path)
    wajib = {"nama", "tanggal", "jam_mulai", "jam_selesai"}
    if not wajib.issubset(df.columns):
        raise ValueError(f"CSV harus memiliki kolom: {sorted(wajib)}")
    with koneksi_db() as conn:
        for _, row in df.iterrows():
            # Validasi format tanggal dan jam sebelum disimpan.
            date.fromisoformat(str(row["tanggal"]))
            ke_menit(str(row["jam_mulai"]))
            ke_menit(str(row["jam_selesai"]))
            conn.execute(
                "INSERT INTO blok_sibuk(nama,tanggal,jam_mulai,jam_selesai,keterangan,sumber) VALUES(?,?,?,?,?,?)",
                (str(row["nama"]), str(row["tanggal"]), str(row["jam_mulai"]), str(row["jam_selesai"]),
                 str(row.get("keterangan", "")), "csv"),
            )
    print(f"{len(df)} baris ketersediaan dimuat dari {path}.")



def simpan_ke_database(permintaan):
    tgl = date.fromisoformat(permintaan["tanggal"])
    mulai = ke_menit(permintaan["jam_mulai"])
    durasi = int(permintaan["durasi_menit"])
    peserta = permintaan.get("peserta", [])

    # Periksa ulang tepat sebelum menyimpan.
    alasan = periksa_slot(tgl, ke_jam(mulai), durasi, peserta)
    if alasan:
        raise ValueError("Jadwal tidak dapat disimpan: " + "; ".join(alasan))

    selesai = mulai + durasi
    with koneksi_db() as conn:
        cur = conn.execute(
            """INSERT INTO jadwal(job_id,kandidat_id,jenis_kegiatan,tanggal,jam_mulai,jam_selesai,durasi_menit,status)
               VALUES(?,?,?,?,?,?,?,'disetujui')""",
            (permintaan.get("job_id"), permintaan.get("kandidat_id"), permintaan["jenis_kegiatan"],
             tgl.isoformat(), ke_jam(mulai), ke_jam(selesai), durasi),
        )
        jadwal_id = cur.lastrowid
        conn.executemany(
            "INSERT INTO peserta_jadwal(jadwal_id,nama) VALUES(?,?)",
            [(jadwal_id, nama) for nama in peserta],
        )
    return jadwal_id


def daftar_jadwal(tanggal="", nama=""):
    siapkan_database()
    sql = """SELECT j.*, GROUP_CONCAT(p.nama, ', ') AS peserta
             FROM jadwal j LEFT JOIN peserta_jadwal p ON p.jadwal_id=j.id
             WHERE j.status='disetujui'"""
    params = []
    if tanggal:
        sql += " AND j.tanggal=?"
        params.append(tanggal)
    if nama:
        sql += " AND EXISTS (SELECT 1 FROM peserta_jadwal p2 WHERE p2.jadwal_id=j.id AND LOWER(p2.nama)=LOWER(?))"
        params.append(nama)
    sql += " GROUP BY j.id ORDER BY j.tanggal,j.jam_mulai"
    with koneksi_db() as conn:
        rows = conn.execute(sql, params).fetchall()
    return [dict(row) for row in rows]


def reset_database_demo():
    """Hanya untuk database demo lokal: hapus jadwal dan blok data_uji. Jangan jalankan pada DB bersama/produksi."""
    siapkan_database()
    with koneksi_db() as conn:
        conn.execute("DELETE FROM peserta_jadwal")
        conn.execute("DELETE FROM jadwal")
        conn.execute("DELETE FROM blok_sibuk WHERE sumber='data_uji'")


# Expert System: pemeriksaan aturan dan konflik.
def tumpang_tindih(mulai1, selesai1, mulai2, selesai2):
    return mulai1 < selesai2 and selesai1 > mulai2


def cari_konflik(tanggal, mulai, selesai, peserta):
    nama_set = {str(n).strip().lower() for n in peserta}
    konflik = []
    with koneksi_db() as conn:
        # Konflik dengan jadwal yang sudah disetujui.
        rows = conn.execute(
            """SELECT j.jenis_kegiatan, j.jam_mulai, j.jam_selesai, p.nama
               FROM jadwal j JOIN peserta_jadwal p ON p.jadwal_id=j.id
               WHERE j.tanggal=? AND j.status='disetujui'""",
            (tanggal.isoformat(),),
        ).fetchall()
        for row in rows:
            if row["nama"].lower() in nama_set and tumpang_tindih(
                mulai, selesai, ke_menit(row["jam_mulai"]), ke_menit(row["jam_selesai"])
            ):
                konflik.append(f"{row['nama']} sudah memiliki {row['jenis_kegiatan']} {row['jam_mulai']}-{row['jam_selesai']}")

        # Konflik dengan blok sibuk dari data uji atau CSV.
        rows = conn.execute(
            "SELECT nama,jam_mulai,jam_selesai,keterangan FROM blok_sibuk WHERE tanggal=?",
            (tanggal.isoformat(),),
        ).fetchall()
        for row in rows:
            if row["nama"].lower() in nama_set and tumpang_tindih(
                mulai, selesai, ke_menit(row["jam_mulai"]), ke_menit(row["jam_selesai"])
            ):
                tambahan = f" ({row['keterangan']})" if row["keterangan"] else ""
                konflik.append(f"{row['nama']} tidak tersedia {row['jam_mulai']}-{row['jam_selesai']}{tambahan}")
    return konflik


def periksa_slot(tanggal, jam_mulai, durasi_menit, peserta, hari_ini=None):
    """Expert System: mengembalikan daftar alasan penolakan; list kosong berarti tersedia."""
    hari_ini = hari_ini or date.today()
    tgl = date.fromisoformat(tanggal) if isinstance(tanggal, str) else tanggal
    mulai = ke_menit(jam_mulai)
    selesai = mulai + int(durasi_menit)
    alasan = []
    if tgl < hari_ini:
        alasan.append("Tanggal sudah lewat")
    if tgl.weekday() not in HARI_KERJA:
        alasan.append(f"{NAMA_HARI[tgl.weekday()]} bukan hari kerja")
    if mulai < ke_menit(JAM_KERJA_MULAI) or selesai > ke_menit(JAM_KERJA_SELESAI):
        alasan.append(f"Di luar jam kerja {JAM_KERJA_MULAI}-{JAM_KERJA_SELESAI}")
    if not peserta:
        alasan.append("Peserta belum ditentukan")
    alasan.extend(cari_konflik(tgl, mulai, selesai, peserta))
    return alasan

# BFS: mencari slot alternatif yang berdekatan secara kronologis.
def cari_alternatif_bfs(
    tanggal,
    jam_mulai,
    durasi_menit,
    peserta,
    hari_ini=None,
    jumlah=JUMLAH_ALTERNATIF,
    maks_hari=MAKS_HARI_PENCARIAN
):
    """
    Mencari alternatif jadwal dengan Breadth-First Search (BFS).

    BFS tetap digunakan untuk mengeksplorasi slot kerja terdekat.
    Setelah slot valid ditemukan, hasil diurutkan berdasarkan
    jarak waktu terhadap permintaan awal agar rekomendasi yang
    paling dekat ditampilkan terlebih dahulu.
    """

    hari_ini = hari_ini or date.today()

    tanggal_awal = (
        date.fromisoformat(tanggal)
        if isinstance(tanggal, str)
        else tanggal
    )

    waktu_awal = (
        datetime.combine(
            tanggal_awal,
            datetime.min.time()
        )
        + timedelta(
            minutes=ke_menit(jam_mulai)
        )
    )

    batas_akhir = (
        tanggal_awal
        + timedelta(days=maks_hari)
    )

    # --------------------------------------------------------
    # 1. BENTUK DAFTAR SLOT KERJA
    # --------------------------------------------------------

    slot = []

    tgl = tanggal_awal

    while tgl <= batas_akhir:

        if tgl.weekday() in HARI_KERJA:

            mulai_hari = ke_menit(
                JAM_KERJA_MULAI
            )

            akhir_mulai = (
                ke_menit(
                    JAM_KERJA_SELESAI
                )
                - int(durasi_menit)
            )

            for menit in range(
                mulai_hari,
                akhir_mulai + 1,
                LANGKAH_BFS_MENIT
            ):
                slot.append(
                    (tgl, menit)
                )

        tgl += timedelta(days=1)

    if not slot:
        return []

    # --------------------------------------------------------
    # 2. CARI SLOT TERDEKAT DENGAN PERMINTAAN
    # --------------------------------------------------------

    indeks_awal = min(
        range(len(slot)),
        key=lambda i: abs(
            (
                datetime.combine(
                    slot[i][0],
                    datetime.min.time()
                )
                + timedelta(
                    minutes=slot[i][1]
                )
                - waktu_awal
            ).total_seconds()
        ),
    )

    # --------------------------------------------------------
    # 3. INISIALISASI BFS
    # --------------------------------------------------------

    antre = deque([
        indeks_awal
    ])

    dikunjungi = {
        indeks_awal
    }

    alternatif = []

    # --------------------------------------------------------
    # 4. BREADTH-FIRST SEARCH
    # --------------------------------------------------------

    while (
        antre
        and len(alternatif) < jumlah
    ):

        indeks = antre.popleft()

        tgl_slot, menit_slot = (
            slot[indeks]
        )

        # Slot awal adalah slot yang diminta.
        # Tidak dimasukkan sebagai alternatif.
        if indeks != indeks_awal:

            alasan = periksa_slot(
                tgl_slot,
                ke_jam(menit_slot),
                durasi_menit,
                peserta,
                hari_ini
            )

            # Slot valid.
            if not alasan:

                alternatif.append({
                    "tanggal":
                        tgl_slot.isoformat(),

                    "jam_mulai":
                        ke_jam(
                            menit_slot
                        ),

                    "jam_selesai":
                        ke_jam(
                            menit_slot
                            + int(
                                durasi_menit
                            )
                        ),

                    "durasi_menit":
                        int(
                            durasi_menit
                        ),

                    "peserta":
                        list(peserta),
                })

        # ----------------------------------------------------
        # BFS:
        # masukkan tetangga kiri dan kanan.
        # ----------------------------------------------------

        for tetangga in (
            indeks - 1,
            indeks + 1
        ):

            if (
                0 <= tetangga < len(slot)
                and
                tetangga not in dikunjungi
            ):

                dikunjungi.add(
                    tetangga
                )

                antre.append(
                    tetangga
                )

    # --------------------------------------------------------
    # 5. RANKING HASIL BFS
    #
    # BFS sudah selesai mencari kandidat slot.
    # Sekarang hanya urutan PRESENTASI yang diperbaiki.
    # --------------------------------------------------------

    def jarak_dari_permohonan(item):

        tanggal_alt = (
            date.fromisoformat(
                item["tanggal"]
            )
        )

        waktu_alt = (
            datetime.combine(
                tanggal_alt,
                datetime.min.time()
            )
            + timedelta(
                minutes=ke_menit(
                    item["jam_mulai"]
                )
            )
        )

        return abs(
            (
                waktu_alt
                - waktu_awal
            ).total_seconds()
        )

    alternatif.sort(
        key=jarak_dari_permohonan
    )

    # --------------------------------------------------------
    # PENTING:
    # return berada di luar WHILE BFS.
    # --------------------------------------------------------

    return alternatif

@tool
def baca_permintaan_tool(data: dict, hari_ini: str = "") -> dict:
    """Menerima permintaan dan mengekstrak jenis kegiatan, tanggal, jam, durasi, serta peserta."""
    acuan = date.fromisoformat(hari_ini) if hari_ini else date.today()
    return parse_request(data, acuan)


@tool
def lengkapi_permintaan_tool(sebelumnya: dict, jawaban: str, hari_ini: str = "") -> dict:
    """Melengkapi informasi permintaan yang belum tersedia berdasarkan jawaban pengguna."""
    acuan = date.fromisoformat(hari_ini) if hari_ini else date.today()
    return lengkapi_permintaan(sebelumnya, jawaban, acuan)


@tool
def periksa_jadwal_tool(tanggal: str, jam_mulai: str, durasi_menit: int, peserta: list[str]) -> dict:
    """Memeriksa hari kerja, jam kerja, dan benturan peserta."""
    alasan = periksa_slot(tanggal, jam_mulai, durasi_menit, peserta)
    return {"tersedia": not alasan, "konflik": alasan}


@tool
def cari_alternatif_tool(tanggal: str, jam_mulai: str, durasi_menit: int, peserta: list[str], hari_ini: str = "") -> list:
    """Mencari hingga tiga alternatif slot kosong menggunakan BFS."""
    acuan = date.fromisoformat(hari_ini) if hari_ini else date.today()
    return cari_alternatif_bfs(tanggal, jam_mulai, durasi_menit, peserta, acuan)


@tool
def simpan_jadwal_tool(permintaan: dict) -> dict:
    """Menyimpan proposal jadwal setelah persetujuan pengguna dan pengecekan ulang."""
    return {"jadwal_id": simpan_ke_database(permintaan)}


@tool
def lihat_jadwal_tool(tanggal: str = "", nama: str = "") -> list:
    """Menampilkan jadwal yang telah disetujui; dapat difilter berdasarkan tanggal atau peserta."""
    return daftar_jadwal(tanggal, nama)


TOOLS_SCHEDULING = [
    baca_permintaan_tool,
    lengkapi_permintaan_tool,
    periksa_jadwal_tool,
    cari_alternatif_tool,
    simpan_jadwal_tool,
    lihat_jadwal_tool,
]

class SchedulingState(TypedDict, total=False):
    pesan: str
    hari_ini: str
    tambahan: dict
    hasil: dict


_FIELD_DATA = ["job_id", "kandidat_id", "jenis_kegiatan", "tanggal", "jam_mulai", "durasi_menit", "peserta"]
_ORDINAL = {"1": 0, "pertama": 0, "satu": 0, "2": 1, "kedua": 1, "dua": 1, "3": 2, "ketiga": 2, "tiga": 2}


def ambil_data_permintaan(hasil):
    return {k: hasil.get(k) for k in _FIELD_DATA}


def pilih_alternatif(teks, hasil):
    m = re.fullmatch(
        r"\s*(?:pilih|ambil|opsi|alternatif|nomor|no\.?|yang)?\s*(?:nomor\s*|no\.?\s*)?(1|2|3|pertama|kedua|ketiga|satu|dua|tiga)\s*(?:saja|aja)?[.!]?\s*",
        teks.lower(),
    )
    alternatif = hasil.get("alternatif_waktu") or []
    if not m:
        return None
    posisi = _ORDINAL[m.group(1)]
    return alternatif[posisi] if posisi < len(alternatif) else None


def pesan_setuju(teks):
    return teks.strip().lower() in {"setuju", "ya", "iya", "oke", "ok", "simpan", "konfirmasi", "ya setuju"}


def pesan_batal(teks):
    t = teks.strip().lower()
    if t in {"tidak", "jangan", "cancel", "stop"}:
        return True
    return bool(re.search(
        r"\b(batal|batalkan|tidak jadi|gak jadi|ga jadi|nggak jadi|tidak usah|gak usah|ga usah|"
        r"jangan (?:disimpan|dijadwalkan|dilanjut\w*|diteruskan))\b", t))


def node_proses_input(state: SchedulingState):
    pesan = state.get("pesan", "")
    hari_ini = state.get("hari_ini") or date.today().isoformat()
    sebelumnya = state.get("hasil") or {}

    # Pembatalan dapat dilakukan pada setiap tahap percakapan aktif.
    if sebelumnya.get("status") in {"bentrok", "menunggu_persetujuan", "perlu_informasi"} and pesan_batal(pesan):
        return {"hasil": {
            **sebelumnya,
            "status": "dibatalkan",
            "alternatif_waktu": [],
            "pesan": "Permintaan jadwal dibatalkan dan tidak disimpan.",
        }}

    # 1) Pengguna menyetujui proposal yang sudah dibuat.
    if sebelumnya.get("status") == "menunggu_persetujuan":
        if pesan_setuju(pesan):
            return {"hasil": {**sebelumnya, "status": "akan_disimpan", "pesan": "Persetujuan diterima. Jadwal sedang disimpan."}}
        return {"hasil": {**sebelumnya, "pesan": "Jadwal belum disimpan. Balas 'setuju' untuk menyimpan atau 'batal' untuk membatalkan."}}

    # 2) Pengguna memilih salah satu alternatif yang sebelumnya ditawarkan.
    if sebelumnya.get("status") == "bentrok":
        dipilih = pilih_alternatif(pesan, sebelumnya)
        if dipilih:
            data = ambil_data_permintaan(sebelumnya)
            data["tanggal"] = dipilih["tanggal"]
            data["jam_mulai"] = dipilih["jam_mulai"]
            hasil = baca_permintaan_tool.invoke({"data": data, "hari_ini": hari_ini})
            return {"hasil": hasil}

    # 3) Pengguna menjawab pertanyaan karena informasi sebelumnya kurang.
    if sebelumnya.get("status") == "perlu_informasi":
        hasil = lengkapi_permintaan_tool.invoke({
            "sebelumnya": sebelumnya,
            "jawaban": pesan,
            "hari_ini": hari_ini,
        })
        return {"hasil": hasil}

    # 4) Permintaan baru dari pengguna atau agent lain.
    data = {"teks": pesan, **(state.get("tambahan") or {})}
    hasil = baca_permintaan_tool.invoke({"data": data, "hari_ini": hari_ini})
    return {"hasil": hasil}


def node_periksa_jadwal(state: SchedulingState):
    h = state["hasil"]
    hasil_cek = periksa_jadwal_tool.invoke({
        "tanggal": h["tanggal"],
        "jam_mulai": h["jam_mulai"],
        "durasi_menit": h["durasi_menit"],
        "peserta": h["peserta"],
    })
    if hasil_cek["tersedia"]:
        pesan = (
            f"Slot tersedia untuk {h['jenis_kegiatan']} pada {h['tanggal']} pukul {h['jam_mulai']}. "
            "Balas 'setuju' untuk menyimpan jadwal atau 'batal' untuk membatalkan."
        )
        return {"hasil": {**h, "status": "menunggu_persetujuan", "status_jadwal": "bebas",
                           "konflik": [], "alternatif_waktu": [], "jadwal_id": None, "pesan": pesan}}
    return {"hasil": {**h, "status": "bentrok", "status_jadwal": "bentrok",
                       "konflik": hasil_cek["konflik"], "alternatif_waktu": [], "jadwal_id": None}}


def node_cari_alternatif(state: SchedulingState):
    h = state["hasil"]
    durasi_asli = int(h["durasi_menit"])
    peserta_asli = list(h.get("peserta") or [])
    alternatif_raw = cari_alternatif_tool.invoke({
        "tanggal": h["tanggal"],
        "jam_mulai": h["jam_mulai"],
        "durasi_menit": durasi_asli,
        "peserta": peserta_asli,
        "hari_ini": state.get("hari_ini", date.today().isoformat()),
    })
    # Normalisasi keluaran BFS agar durasi dan peserta selalu berasal dari permintaan awal,
    # bukan dari nilai alternatif yang mungkin tidak konsisten.
    alternatif = []
    for a in alternatif_raw:
        tanggal_alt = a.get("tanggal")
        jam_alt = a.get("jam_mulai")
        if not tanggal_alt or not jam_alt:
            continue
        mulai_alt = ke_menit(jam_alt)
        selesai_alt = mulai_alt + durasi_asli
        if (mulai_alt < ke_menit(JAM_KERJA_MULAI)
                or selesai_alt > ke_menit(JAM_KERJA_SELESAI)
                or date.fromisoformat(tanggal_alt).weekday() not in HARI_KERJA):
            continue
        if periksa_slot(tanggal_alt, jam_alt, durasi_asli, peserta_asli,
                       date.fromisoformat(state.get("hari_ini", date.today().isoformat()))):
            continue
        alternatif.append({
            "tanggal": tanggal_alt,
            "jam_mulai": jam_alt,
            "jam_selesai": ke_jam( selesai_alt ),
            "durasi_menit": durasi_asli,
            "peserta": peserta_asli.copy(),
        })
        if len(alternatif) >= JUMLAH_ALTERNATIF:
            break
    daftar = "; ".join(f"{i}. {a['tanggal']} {a['jam_mulai']}" for i, a in enumerate(alternatif, 1))
    pesan = "Jadwal bentrok: " + "; ".join(h["konflik"]) + "."
    pesan += f" Alternatif: {daftar}. Balas 'pilih 1', 'pilih 2', atau 'pilih 3' untuk memilih." if alternatif else " Tidak ditemukan alternatif dalam rentang pencarian."
    return {"hasil": {**h, "status": "bentrok", "status_jadwal": "bentrok",
                       "alternatif_waktu": alternatif, "pesan": pesan}}


def node_simpan_jadwal(state: SchedulingState):
    h = state["hasil"]

    # Pengaman: jadwal hanya boleh disimpan setelah pengguna menyetujui.
    if h.get("status") != "akan_disimpan":
        return {"hasil": {
            **h,
            "status": "gagal_simpan",
            "pesan": "Jadwal tidak disimpan karena belum ada persetujuan pengguna."
        }}
    try:
        hasil_simpan = simpan_jadwal_tool.invoke({"permintaan": h})
        pesan = f"Jadwal {h['jenis_kegiatan']} berhasil disimpan pada {h['tanggal']} pukul {h['jam_mulai']}."
        return {"hasil": {**h, "status": "tersimpan", "status_jadwal": "bebas",
                           "jadwal_id": hasil_simpan["jadwal_id"], "pesan": pesan}}
    except Exception as e:
        return {"hasil": {**h, "status": "gagal_simpan", "pesan": f"Jadwal belum tersimpan: {e}"}}


def rute_setelah_input(state: SchedulingState):
    status = state["hasil"]["status"]
    if status == "siap_dicek":
        return "cek"
    if status == "akan_disimpan":
        return "simpan"
    return "selesai"


def rute_setelah_cek(state: SchedulingState):
    return "alternatif" if state["hasil"].get("status") == "bentrok" else "selesai"


builder = StateGraph(SchedulingState)
builder.add_node("proses_input", node_proses_input)
builder.add_node("cek_jadwal", node_periksa_jadwal)
builder.add_node("cari_alternatif", node_cari_alternatif)
builder.add_node("simpan_jadwal", node_simpan_jadwal)
builder.add_edge(START, "proses_input")
builder.add_conditional_edges("proses_input", rute_setelah_input, {
    "cek": "cek_jadwal", "simpan": "simpan_jadwal", "selesai": END
})
builder.add_conditional_edges("cek_jadwal", rute_setelah_cek, {
    "alternatif": "cari_alternatif", "selesai": END
})
builder.add_edge("cari_alternatif", END)
builder.add_edge("simpan_jadwal", END)

checkpointer = InMemorySaver()
app = builder.compile(checkpointer=checkpointer)


def jalankan_agent(pesan, thread_id="pengguna-1", hari_ini=None, tambahan=None):
    """Antarmuka utama yang nantinya dapat dipanggil oleh backend."""
    hari_ini = hari_ini or date.today()
    if isinstance(hari_ini, date):
        hari_ini = hari_ini.isoformat()
    hasil_state = app.invoke(
        {"pesan": pesan, "hari_ini": hari_ini, "tambahan": tambahan or {}},
        config={"configurable": {"thread_id": str(thread_id)}},
    )
    return hasil_state["hasil"]


def jadwalkan_kandidat_recruitment(data_recruitment, kandidat, teks, pewawancara=None, hari_ini=None):
    """Menerima satu kandidat dari Recruitment; persetujuan dilakukan sebelum kandidat berikutnya dijadwalkan."""
    pewawancara = pewawancara or []
    pesan = f"{teks} dengan {kandidat['nama']}"
    if pewawancara:
        pesan += " dan " + " dan ".join(pewawancara)
    return jalankan_agent(
        pesan,
        thread_id=f"{data_recruitment.get('job_id','JOB')}-{kandidat['kandidat_id']}",
        hari_ini=hari_ini,
        tambahan={"job_id": data_recruitment.get("job_id"), "kandidat_id": kandidat["kandidat_id"]},
    )