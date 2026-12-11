"""Agent 2 - Recruitment Agent Worknefus AI.

LangGraph pipeline:
muat_data -> baca_syarat -> ekstrak_cv -> hitung_skor -> shortlist
"""

import io
import re
import time
from datetime import date
from typing import TypedDict, Optional, Literal

from pydantic import BaseModel, Field
from pypdf import PdfReader
from langgraph.graph import StateGraph, START, END

from llm import tanya_llm
from database import koneksi_db
from agents import assessment


# ============================================================
# KONFIGURASI DAN KAMUS SKILL
# ============================================================

LEVEL = {"SMA/SMK": 1, "D3": 2, "S1": 3, "S2": 4, "S3": 5}

BOBOT = {
    "keterampilan": 40,
    "pengalaman": 25,
    "pendidikan": 20,
    "sertifikasi": 15,
}

ALIAS_SKILL = {
    "microsoft office": [
        "microsoft office",
        "mengoperasikan microsoft office",
        "ms office",
    ],
    "ketelitian administrasi": [
        "teliti dalam administrasi",
        "ketelitian administrasi",
        "pemeriksaan kelengkapan data",
        "memeriksa kelengkapan data",
        "administrasi dokumen",
        "pengarsipan",
    ],
    "python": ["python", "python programming"],
    "sql": ["sql", "structured query language"],
    "excel": ["excel", "microsoft excel", "ms excel"],
    "word": ["word", "microsoft word"],
    "powerpoint": ["powerpoint", "power point", "microsoft powerpoint"],
    "power bi": ["power bi", "powerbi"],
    "tableau": ["tableau"],
    "javascript": ["javascript", "js"],
    "html": ["html"],
    "css": ["css"],
    "java": ["java"],
    "c++": ["c++"],
    "c#": ["c#"],
    "php": ["php"],
    "machine learning": ["machine learning", "ml"],
    "deep learning": ["deep learning"],
    "data analysis": ["data analysis", "analisis data"],
    "data cleaning": ["data cleaning", "pembersihan data", "data cleansing"],
    "data visualization": ["data visualization", "visualisasi data"],
    "communication": ["communication", "komunikasi"],
    "teamwork": ["teamwork", "kerja sama tim"],
    "leadership": ["leadership", "kepemimpinan"],
    "problem solving": ["problem solving", "pemecahan masalah"],
    "project management": ["project management", "manajemen proyek"],
    "networking": ["networking", "jaringan komputer"],
    "linux": ["linux"],
    "git": ["git", "github"],
    "accounting": ["accounting", "akuntansi"],
    "customer service": ["customer service", "layanan pelanggan"],
    "administration": ["administration", "administrasi"],
    "marketing": ["marketing", "pemasaran"],
}


def normalisasi(teks):
    """Menyamakan format teks agar lebih mudah dicocokkan."""
    return re.sub(r"\s+", " ", (teks or "").lower().strip())


# Indeks alias dibuat sekali supaya skill_canonical() cepat.
INDEKS_ALIAS_SKILL = {}

for _standar, _daftar_alias in ALIAS_SKILL.items():
    INDEKS_ALIAS_SKILL[normalisasi(_standar)] = _standar

    for _alias in _daftar_alias:
        INDEKS_ALIAS_SKILL[normalisasi(_alias)] = _standar


def cocok_teks(kata, teks):
    """Mencari kata/frasa dengan batas kata agar tidak salah cocok."""
    kata = normalisasi(kata)
    teks = normalisasi(teks)

    if not kata:
        return False

    pola = r"(?<!\w)" + re.escape(kata) + r"(?!\w)"
    return bool(re.search(pola, teks))


def skill_canonical(skill):
    """Mengubah alias skill menjadi nama standar."""
    nilai = normalisasi(skill)
    return INDEKS_ALIAS_SKILL.get(nilai, nilai)


def skill_ditemukan(skill, teks, daftar_skill=None):
    """Memeriksa skill dari teks CV dan hasil ekstraksi CV."""
    standar = skill_canonical(skill)
    semua_teks = normalisasi(teks)

    if cocok_teks(standar, semua_teks):
        return True

    alias = ALIAS_SKILL.get(standar, [standar])

    if any(cocok_teks(a, semua_teks) for a in alias):
        return True

    daftar_skill = daftar_skill or []

    return any(skill_canonical(x) == standar for x in daftar_skill)


# ============================================================
# MEMBACA CV PDF
# ============================================================

def baca_pdf(isi_bytes: bytes) -> str:
    """Mengambil teks dari PDF dan memeriksa apakah dapat dibaca."""
    try:
        reader = PdfReader(io.BytesIO(isi_bytes))

        if reader.is_encrypted:
            raise ValueError(
                "PDF terkunci. Silakan unggah PDF yang tidak diproteksi."
            )

        halaman = []

        for nomor, page in enumerate(reader.pages, start=1):
            teks = page.extract_text() or ""

            if teks.strip():
                halaman.append(f"\n--- Halaman {nomor} ---\n{teks}")

        teks = "\n".join(halaman).strip()

        if len(teks) < 30:
            raise ValueError(
                "Teks CV tidak berhasil dibaca. PDF mungkin berupa scan/gambar. "
                "Gunakan PDF berbasis teks."
            )

        return teks

    except ValueError:
        raise

    except Exception as e:
        raise ValueError(f"Gagal membaca PDF: {type(e).__name__}")


# ============================================================
# MODEL DATA EKSTRAKSI AI
# ============================================================

class InfoCV(BaseModel):
    pendidikan: Optional[Literal["SMA/SMK", "D3", "S1", "S2", "S3"]] = None
    pengalaman_tahun: Optional[float] = None
    keterampilan: list[str] = Field(default_factory=list)
    sertifikasi: list[str] = Field(default_factory=list)


class SyaratPosisi(BaseModel):
    pendidikan_min: Optional[Literal["SMA/SMK", "D3", "S1", "S2", "S3"]] = None
    pengalaman_min_tahun: Optional[float] = None
    keterampilan: list[str] = Field(default_factory=list)
    sertifikasi: list[str] = Field(default_factory=list)


# ============================================================
# EKSTRAKSI PENDIDIKAN
# ============================================================

def cari_pendidikan(teks):
    """Mendeteksi jenjang pendidikan tertinggi yang disebut."""
    t = normalisasi(teks)

    pola = [
        ("S3", r"\bs[-.]?3\b|doktor|doctoral|ph\.?d"),
        ("S2", r"\bs[-.]?2\b|magister|\bmaster\b"),
        ("S1", r"\bs[-.]?1\b|strata\s*1|sarjana|bachelor"),
        ("D3", r"\bd[-.]?3\b|diploma\s*(?:3|iii)|diploma"),
        ("SMA/SMK", r"\bsma\b|\bsmk\b|\bsmu\b|\bsmea\b|high school"),
    ]

    ditemukan = [
        nama for nama, pola_regex in pola if re.search(pola_regex, t)
    ]

    return max(ditemukan, key=lambda x: LEVEL[x]) if ditemukan else None


# ============================================================
# EKSTRAKSI PENGALAMAN KERJA
# ============================================================

BULAN = (
    r"januari|jan|februari|feb|maret|mar|march|april|apr|mei|may|"
    r"juni|jun|juli|jul|agustus|agu|aug|september|sep|"
    r"oktober|okt|oct|november|nov|desember|des|dec"
)

NOMOR_BULAN = {
    "jan": 1, "januari": 1,
    "feb": 2, "februari": 2,
    "mar": 3, "maret": 3, "march": 3,
    "apr": 4, "april": 4,
    "mei": 5, "may": 5,
    "jun": 6, "juni": 6,
    "jul": 7, "juli": 7,
    "agu": 8, "aug": 8, "agustus": 8,
    "sep": 9, "september": 9,
    "okt": 10, "oct": 10, "oktober": 10,
    "nov": 11, "november": 11,
    "des": 12, "dec": 12, "desember": 12,
}


def ambil_bagian(teks, judul):
    """Mengambil isi bagian CV hingga heading bagian berikutnya."""
    berhenti = (
        r"pendidikan|education|keterampilan|skills?|kemampuan|"
        r"sertifikasi|sertifikat|certifications?|organisasi|prestasi|"
        r"referensi|bahasa|profil|ringkasan|summary|contact|kontak|"
        r"pengalaman|experience"
    )

    pola = (
        rf"(?im)^[ \t]*(?:{judul})[ \t]*:?[ \t]*\r?\n"
        rf"(.*?)(?=^[ \t]*(?:{berhenti})\b|\Z)"
    )

    hasil = re.search(pola, teks, re.I | re.S)
    return hasil.group(1).strip() if hasil else ""


def hitung_pengalaman(teks):
    """
    Menghitung pengalaman kerja dari CV.

    Prioritas:
    1. Durasi eksplisit, misalnya "3 years experience".
    2. Durasi yang tertulis pada bagian Work Experience.
    3. Rentang tahun pekerjaan, misalnya 2022 - 2023.

    Bagian pendidikan tidak ikut dihitung.
    """

    bagian = ambil_bagian(
        teks,
        r"pengalaman(?:\s+kerja)?|riwayat\s+pekerjaan|"
        r"work\s+experience|professional\s+experience|experience"
    )

    kandidat_eksplisit = []
    kandidat_rentang = []

    # ---------------------------------------------------------
    # 1. Cari total pengalaman yang disebutkan secara eksplisit
    #    di seluruh CV.
    #
    # Contoh:
    # - 3 Years Experience
    # - 3 years of experience
    # - pengalaman 3 tahun
    # - memiliki pengalaman kerja selama 2 tahun
    # ---------------------------------------------------------

    pola_pengalaman_eksplisit = [
        r"(\d+(?:[.,]\d+)?)\s*\+?\s*"
        r"(?:years?|tahun|thn)\s+(?:of\s+)?"
        r"(?:work\s+)?experience",

        r"(?:work\s+experience|professional\s+experience|experience|"
        r"pengalaman(?:\s+kerja)?)"
        r"\s*(?:selama|of|:|-)?\s*"
        r"(\d+(?:[.,]\d+)?)\s*\+?\s*"
        r"(?:years?|tahun|thn)",

        r"(?:memiliki|with|lebih\s+dari)?\s*"
        r"(?:pengalaman(?:\s+kerja)?|experience)"
        r"\s*(?:selama|of|:|-)?\s*"
        r"(\d+(?:[.,]\d+)?)\s*\+?\s*"
        r"(?:years?|tahun|thn)",
    ]

    for pola in pola_pengalaman_eksplisit:
        for angka in re.findall(pola, teks, re.I):
            try:
                kandidat_eksplisit.append(
                    float(str(angka).replace(",", "."))
                )
            except (TypeError, ValueError):
                continue

    # Durasi eksplisit dalam bagian pengalaman kerja.
    for angka in re.findall(
        r"(\d+(?:[.,]\d+)?)\s*\+?\s*(?:tahun|thn|years?)",
        bagian,
        re.I
    ):
        try:
            kandidat_eksplisit.append(
                float(angka.replace(",", "."))
            )
        except ValueError:
            continue

    # Durasi dalam bulan.
    for angka in re.findall(
        r"(\d+)\s*(?:bulan|bln|months?)",
        bagian,
        re.I
    ):
        try:
            kandidat_eksplisit.append(float(angka) / 12)
        except ValueError:
            continue

    # ---------------------------------------------------------
    # 2. Hitung rentang pekerjaan di bagian Work Experience.
    #
    # Mendukung:
    # - Januari 2022 - Maret 2024
    # - 2023 - Present
    # - 2022 - 2023
    # ---------------------------------------------------------

    pola_tanggal = (
        rf"(?:(?P<bm>{BULAN})\s+)?"
        rf"(?P<ya>(?:19|20)\d{{2}})"
        rf"\s*(?:[-\u2013\u2014]|s\.?d\.?|sampai|hingga|to)\s*"
        rf"(?:(?P<be>{BULAN})\s+)?"
        rf"(?P<yb>(?:19|20)\d{{2}}|sekarang|saat ini|present|now|current)"
    )

    for hasil in re.finditer(pola_tanggal, bagian, re.I):
        tahun_awal = int(hasil.group("ya"))
        akhir = hasil.group("yb").lower()

        if akhir in (
            "sekarang",
            "saat ini",
            "present",
            "now",
            "current",
        ):
            tahun_akhir = date.today().year
            bulan_akhir = date.today().month
        else:
            tahun_akhir = int(akhir)
            bulan_akhir = NOMOR_BULAN.get(
                (hasil.group("be") or "").lower(),
                12
            )

        bulan_awal = NOMOR_BULAN.get(
            (hasil.group("bm") or "").lower(),
            1
        )

        total_bulan = (
            (tahun_akhir - tahun_awal) * 12
            + bulan_akhir
            - bulan_awal
            + 1
        )

        # Abaikan rentang tidak masuk akal.
        if 0 < total_bulan < 600:
            kandidat_rentang.append(total_bulan / 12)

    # Jika CV menyebutkan total pengalaman secara eksplisit,
    # nilai tersebut menjadi prioritas.
    if kandidat_eksplisit:
        return round(max(kandidat_eksplisit), 2)

    # Jika tidak ada total eksplisit, gunakan estimasi dari
    # rentang pekerjaan. Nilai terbesar digunakan agar periode
    # kerja yang saling bertumpuk tidak dihitung dua kali.
    if kandidat_rentang:
        return round(max(kandidat_rentang), 2)

    return 0.0

# ============================================================
# EKSTRAKSI DAFTAR SKILL DAN SERTIFIKASI
# ============================================================

def ambil_daftar(teks, judul):
    """Mengambil daftar item dari bagian CV."""
    berhenti = (
        r"\n\s*(?:sertifikasi|sertifikat|certifications?|"
        r"keterampilan|skills?|kemampuan|pendidikan|pengalaman|"
        r"education|experience|organisasi|referensi|bahasa|profil)\b"
    )

    pola = (
        rf"(?:{judul})\s*[:\n]\s*"
        rf"(.+?)(?=\n\s*\n|{berhenti}|\Z)"
    )

    hasil = re.search(pola, teks, re.I | re.S)

    if not hasil:
        return []

    item = re.split(r"[;•\n]|,(?![^()]*\))", hasil.group(1)[:1500])

    kosong = ("tidak ada", "belum ada", "none", "n/a", "-")
    bersih = []

    for x in item:
        nilai = x.strip(" -*•\t\r")

        if len(nilai) > 1 and nilai.lower() not in kosong:
            bersih.append(nilai)

    return list(dict.fromkeys(bersih))[:20]


# ============================================================
# EKSTRAKSI CV MENGGUNAKAN AI + FALLBACK
# ============================================================

def ekstrak_cv(teks):
    """Ekstraksi CV menggunakan LLM dan fallback Regex."""

    # Regex menjadi sumber durasi pengalaman agar AI
    # tidak mengarang atau salah membaca tahun.
    dasar = {
        "pendidikan": cari_pendidikan(teks),
        "pengalaman_tahun": hitung_pengalaman(teks),
        "keterampilan": ambil_daftar(
            teks,
            r"skills?|keterampilan|kemampuan|technical skills|core skills"
        ),
        "sertifikasi": ambil_daftar(
            teks,
            r"sertifikasi|sertifikat|certifications?|licenses"
        ),
    }

    prompt = f"""
Kamu adalah sistem pembaca CV untuk proses rekrutmen.

Ekstrak informasi dari CV dengan aturan:
CV dapat berbahasa Indonesia atau Inggris.
Pendidikan adalah jenjang tertinggi yang benar-benar tercantum.
Pengalaman hanya dari pekerjaan, bukan sekolah atau pelatihan.
Jangan menghitung masa pendidikan sebagai pengalaman kerja.
Skill mencakup kemampuan teknis dan nonteknis yang disebutkan.
Sertifikasi hanya jika benar-benar disebutkan.
Jangan mengarang informasi.
Jika informasi tidak ditemukan, gunakan null atau daftar kosong.

Isi CV:
{teks[:12000]}
"""

    hasil = tanya_llm(InfoCV, prompt)

    if not hasil:
        return dasar

    return {
        "pendidikan": hasil.pendidikan or dasar["pendidikan"],

        # Durasi pengalaman sepenuhnya memakai hasil Regex.
        "pengalaman_tahun": dasar["pengalaman_tahun"],

        "keterampilan": hasil.keterampilan or dasar["keterampilan"],
        "sertifikasi": dasar["sertifikasi"],
    }


# ============================================================
# EKSTRAKSI SYARAT JOB ORDER (REGEX DULU, LLM CADANGAN)
# ============================================================

def ekstrak_syarat(kualifikasi):
    """
    Mengekstrak persyaratan pekerjaan.

    Regex dan kamus skill digunakan terlebih dahulu agar cepat.
    LLM hanya digunakan jika informasi inti tidak berhasil dibaca.
    """
    kualifikasi = kualifikasi or ""

    # 1. Ekstraksi regex.
    pendidikan = cari_pendidikan(kualifikasi)

    match_exp = re.search(
        r"(?:"
        r"pengalaman(?:\s+kerja)?\s*(?:minimal|min\.?)?\s*:?\s*|"
        r"(?:minimal|min\.?|sekurang-kurangnya)\s*"
        r"(?:pengalaman(?:\s+kerja)?\s*)?:?\s*"
        r")"
        r"(\d+(?:[.,]\d+)?)\s*"
        r"(bulan|bln|months?|tahun|thn|years?)",
        kualifikasi,
        re.I
    )

    if match_exp:
        jumlah = float(match_exp.group(1).replace(",", "."))
        satuan = match_exp.group(2).lower()

        if satuan in {"bulan", "bln", "month", "months"}:
            pengalaman = round(jumlah / 12, 2)
        else:
            pengalaman = jumlah
    else:
        pengalaman = 0.0

    skill_fallback = []

    for nama_skill, daftar_alias in ALIAS_SKILL.items():
        kandidat_alias = [nama_skill, *daftar_alias]

        if any(cocok_teks(alias, kualifikasi) for alias in kandidat_alias):
            skill_fallback.append(skill_canonical(nama_skill))

    skill_fallback = list(dict.fromkeys(skill_fallback))

    # 2. Jalur cepat: pendidikan dan skill terbaca, LLM tidak dipanggil.
    if pendidikan and skill_fallback:
        return {
            "pendidikan_min": pendidikan,
            "pengalaman_min": pengalaman,
            "keterampilan": skill_fallback,
            "sertifikasi": [],
        }

    # 3. Cadangan LLM, hanya jika parsing biasa belum cukup.
    prompt = f"""
Kamu adalah sistem ekstraksi persyaratan pekerjaan.

Ekstrak kualifikasi berikut menjadi data terstruktur.

Aturan:
pendidikan_min hanya SMA/SMK, D3, S1, S2, atau S3.
pengalaman_min_tahun adalah minimum pengalaman dalam tahun.
keterampilan hanya skill yang tertulis.
sertifikasi hanya sertifikasi yang diwajibkan.
Jangan mengarang syarat.
Jika tidak ditemukan, gunakan null atau daftar kosong.

Kualifikasi:
{kualifikasi}
"""

    hasil = tanya_llm(SyaratPosisi, prompt)

    if not hasil:
        return {
            "pendidikan_min": pendidikan,
            "pengalaman_min": pengalaman,
            "keterampilan": skill_fallback,
            "sertifikasi": [],
        }

    skill_hasil = hasil.keterampilan or skill_fallback

    return {
        "pendidikan_min": hasil.pendidikan_min or pendidikan,
        "pengalaman_min": (
            hasil.pengalaman_min_tahun
            if hasil.pengalaman_min_tahun is not None
            else pengalaman
        ),
        "keterampilan": list(dict.fromkeys(
            skill_canonical(skill) for skill in skill_hasil
        )),
        "sertifikasi": hasil.sertifikasi or [],
    }


# ============================================================
# SKOR KECOCOKAN KANDIDAT
# ============================================================

def hitung_skor_kandidat(syarat, info, teks_cv):
    """Menghitung skor kecocokan kandidat dengan job order."""
    skill_syarat = syarat["keterampilan"] or []

    cocok = [
        s for s in skill_syarat
        if skill_ditemukan(s, teks_cv, info["keterampilan"])
    ]

    # Jika tidak ada syarat skill, komponen tidak menjadi penalti.
    n_skill = len(cocok) / len(skill_syarat) if skill_syarat else 1.0

    # Pendidikan.
    min_pendidikan = syarat["pendidikan_min"]
    pendidikan = info["pendidikan"]

    if min_pendidikan and pendidikan:
        selisih = LEVEL.get(pendidikan, 0) - LEVEL.get(min_pendidikan, 0)
        n_pend = 1.0 if selisih >= 0 else (0.5 if selisih == -1 else 0.0)
    elif not min_pendidikan:
        n_pend = 1.0
    else:
        n_pend = 0.0

    # Pengalaman.
    min_exp = syarat["pengalaman_min"] or 0
    pengalaman = info["pengalaman_tahun"] or 0

    n_exp = min(pengalaman / min_exp, 1.0) if min_exp > 0 else 1.0

    # Sertifikasi hanya dinilai jika posisi mensyaratkannya.
    cert_syarat = syarat.get("sertifikasi", [])
    cert_kandidat = info.get("sertifikasi", [])

    if cert_syarat:
        jumlah_cocok = sum(
            1 for s in cert_syarat
            if any(cocok_teks(s, c) or cocok_teks(c, s) for c in cert_kandidat)
        )
        n_sert = jumlah_cocok / len(cert_syarat)
    else:
        n_sert = 1.0

    # Bobot sertifikasi tidak dipakai jika tidak diwajibkan.
    bobot_aktif = dict(BOBOT)

    if not cert_syarat:
        bobot_aktif.pop("sertifikasi")

    total_bobot = sum(bobot_aktif.values())

    skor = (
        n_skill * bobot_aktif["keterampilan"]
        + n_exp * bobot_aktif["pengalaman"]
        + n_pend * bobot_aktif["pendidikan"]
        + n_sert * bobot_aktif.get("sertifikasi", 0)
    )

    # Normalisasi agar skor tetap 0-100.
    skor = (skor / total_bobot) * 100 if total_bobot else 0

    if min_exp > 0:
        alasan = (
            f"skill cocok {len(cocok)}/{len(skill_syarat)}, "
            f"pengalaman {pengalaman:g}/{min_exp:g} tahun"
        )
    else:
        alasan = (
            f"skill cocok {len(cocok)}/{len(skill_syarat)}, "
            "pengalaman tidak diwajibkan"
        )

    return round(skor, 1), alasan


# ============================================================
# STATE LANGGRAPH
# ============================================================

class RekrutState(TypedDict, total=False):
    job_id: int
    job: dict
    kandidat: list
    syarat: dict
    hasil: list
    data: dict
    status: str
    balasan: str


# ============================================================
# NODE: MEMUAT JOB ORDER DAN KANDIDAT
# ============================================================

def kata_dasar(teks):
    return {w for w in re.findall(r"[a-z]{3,}", (teks or "").lower())}


def node_muat_data(state: RekrutState):
    """Mengambil job order dan kandidat yang memiliki CV."""
    with koneksi_db() as conn:
        job = conn.execute(
            "SELECT * FROM job_orders WHERE id=?",
            (state["job_id"],)
        ).fetchone()

        if not job:
            return {
                "status": "tidak_ditemukan",
                "balasan": f"Job order JOB-{state['job_id']} tidak ditemukan.",
            }

        job = dict(job)

        semua = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM candidates "
                "WHERE cv_text IS NOT NULL AND cv_text<>''"
            )
        ]

    # Kandidat relevan: job_id sama atau bidang minat terkait posisi.
    kata_posisi = kata_dasar(job["posisi"])

    kandidat = [
        k for k in semua
        if k["job_id"] == job["id"]
        or (kata_dasar(k["bidang_minat"]) & kata_posisi)
    ]

    if not kandidat:
        return {
            "job": job,
            "status": "belum_ada_cv",
            "balasan": (
                f"Belum ada kandidat dengan CV untuk JOB-{job['id']} "
                f"({job['posisi']}). Kandidat perlu mendaftar dan "
                "mengunggah CV PDF terlebih dahulu."
            ),
        }

    return {"job": job, "kandidat": kandidat, "status": "siap"}


def rute_setelah_muat(state: RekrutState):
    return "lanjut" if state.get("status") == "siap" else "selesai"


# ============================================================
# NODE: MEMBACA SYARAT POSISI
# ============================================================

def node_baca_syarat(state: RekrutState):
    syarat = ekstrak_syarat(state["job"].get("kualifikasi") or "")
    return {"syarat": syarat}


# ============================================================
# NODE: EKSTRAKSI CV KANDIDAT (PAKAI CACHE DATABASE)
# ============================================================

def info_dari_database(kandidat):
    """
    Menggunakan hasil ekstraksi CV yang sudah tersimpan saat CV diunggah.
    Mengembalikan None jika hasil ekstraksi inti belum tersedia.
    """

    def ke_daftar(nilai):
        return [
            item.strip()
            for item in (nilai or "").split(",")
            if item.strip()
        ]

    pendidikan = kandidat.get("pendidikan")
    keterampilan = ke_daftar(kandidat.get("keterampilan"))

    # Pendidikan dan keterampilan diperlukan untuk scoring.
    if not pendidikan or not keterampilan:
        return None

    return {
        "pendidikan": pendidikan,
        "pengalaman_tahun": float(kandidat.get("pengalaman_tahun") or 0),
        "keterampilan": keterampilan,
        "sertifikasi": ke_daftar(kandidat.get("sertifikasi")),
    }


def node_ekstrak_cv(state: RekrutState):
    hasil = []

    for kandidat in state["kandidat"]:
        info = info_dari_database(kandidat)

        if info is None:
            info = ekstrak_cv(kandidat["cv_text"])

        hasil.append({**kandidat, "info": info})

    return {"hasil": hasil}


# ============================================================
# NODE: MENGHITUNG SKOR
# ============================================================

def node_hitung_skor(state: RekrutState):
    hasil = []

    for kandidat in state["hasil"]:
        skor, alasan = hitung_skor_kandidat(
            state["syarat"],
            kandidat["info"],
            kandidat["cv_text"]
        )

        hasil.append({**kandidat, "skor": skor, "alasan": alasan})

    return {"hasil": hasil}


# ============================================================
# DATA DASHBOARD: RINCIAN SKOR, ALASAN, STATUS
# ============================================================

def rincian_skor_kandidat(syarat, info, teks_cv):
    """
    Menghasilkan rincian skor kandidat untuk dashboard frontend.

    Tidak mengubah formula skor utama, hanya memecah skor menjadi
    komponen keterampilan, pengalaman, pendidikan, dan sertifikasi.
    """
    skill_syarat = syarat.get("keterampilan") or []
    skill_kandidat = info.get("keterampilan") or []

    skill_cocok = [
        s for s in skill_syarat
        if skill_ditemukan(s, teks_cv, skill_kandidat)
    ]
    skill_belum_cocok = [s for s in skill_syarat if s not in skill_cocok]

    rasio_skill = len(skill_cocok) / len(skill_syarat) if skill_syarat else 1.0

    # Pengalaman.
    pengalaman_kandidat = float(info.get("pengalaman_tahun") or 0)
    pengalaman_minimum = float(syarat.get("pengalaman_min") or 0)

    rasio_pengalaman = (
        min(pengalaman_kandidat / pengalaman_minimum, 1.0)
        if pengalaman_minimum > 0 else 1.0
    )

    # Pendidikan.
    pendidikan_kandidat = info.get("pendidikan")
    pendidikan_minimum = syarat.get("pendidikan_min")

    if pendidikan_minimum and pendidikan_kandidat:
        selisih = (
            LEVEL.get(pendidikan_kandidat, 0)
            - LEVEL.get(pendidikan_minimum, 0)
        )
        rasio_pendidikan = 1.0 if selisih >= 0 else (0.5 if selisih == -1 else 0.0)
    elif not pendidikan_minimum:
        rasio_pendidikan = 1.0
    else:
        rasio_pendidikan = 0.0

    # Sertifikasi.
    sertifikasi_syarat = syarat.get("sertifikasi") or []
    sertifikasi_kandidat = info.get("sertifikasi") or []

    sertifikasi_cocok = [
        s for s in sertifikasi_syarat
        if any(
            cocok_teks(s, c) or cocok_teks(c, s)
            for c in sertifikasi_kandidat
        )
    ]
    sertifikasi_belum_cocok = [
        s for s in sertifikasi_syarat if s not in sertifikasi_cocok
    ]

    rasio_sertifikasi = (
        len(sertifikasi_cocok) / len(sertifikasi_syarat)
        if sertifikasi_syarat else 1.0
    )

    # Bobot aktif: sertifikasi tidak dipakai jika tidak diwajibkan.
    bobot_aktif = dict(BOBOT)

    if not sertifikasi_syarat:
        bobot_aktif.pop("sertifikasi", None)

    total_bobot = sum(bobot_aktif.values())

    def maksimum(nama):
        if not total_bobot:
            return 0
        return round(bobot_aktif.get(nama, 0) / total_bobot * 100, 1)

    def nilai(rasio, nama):
        if not total_bobot:
            return 0.0
        return round(rasio * bobot_aktif.get(nama, 0) / total_bobot * 100, 1)

    komponen = {
        "keterampilan": {
            "label": "Keterampilan",
            "nilai": nilai(rasio_skill, "keterampilan"),
            "maksimum": maksimum("keterampilan"),
            "bobot_asli": BOBOT["keterampilan"],
        },
        "pengalaman": {
            "label": "Pengalaman",
            "nilai": nilai(rasio_pengalaman, "pengalaman"),
            "maksimum": maksimum("pengalaman"),
            "bobot_asli": BOBOT["pengalaman"],
        },
        "pendidikan": {
            "label": "Pendidikan",
            "nilai": nilai(rasio_pendidikan, "pendidikan"),
            "maksimum": maksimum("pendidikan"),
            "bobot_asli": BOBOT["pendidikan"],
        },
    }

    if sertifikasi_syarat:
        komponen["sertifikasi"] = {
            "label": "Sertifikasi",
            "nilai": nilai(rasio_sertifikasi, "sertifikasi"),
            "maksimum": maksimum("sertifikasi"),
            "bobot_asli": BOBOT["sertifikasi"],
        }

    return {
        "komponen": komponen,
        "skill_cocok": skill_cocok,
        "skill_belum_cocok": skill_belum_cocok,
        "sertifikasi_cocok": sertifikasi_cocok,
        "sertifikasi_belum_cocok": sertifikasi_belum_cocok,
        "pengalaman_kandidat": pengalaman_kandidat,
        "pengalaman_minimum": pengalaman_minimum,
        "pendidikan_kandidat": pendidikan_kandidat,
        "pendidikan_minimum": pendidikan_minimum,
    }


def buat_alasan_rekomendasi(kandidat, syarat, rincian):
    """
    Membuat alasan yang mudah dipahami pengguna.
    Berasal dari data yang dihitung sistem, bukan karangan LLM.
    """
    alasan = []

    pendidikan = rincian.get("pendidikan_kandidat") or "tidak teridentifikasi"
    pendidikan_min = rincian.get("pendidikan_minimum")

    if pendidikan_min:
        if LEVEL.get(pendidikan, 0) >= LEVEL.get(pendidikan_min, 0):
            alasan.append(
                f"Pendidikan {pendidikan} memenuhi minimum {pendidikan_min}."
            )
        else:
            alasan.append(
                f"Pendidikan {pendidikan} belum memenuhi minimum {pendidikan_min}."
            )
    else:
        alasan.append(f"Pendidikan kandidat teridentifikasi sebagai {pendidikan}.")

    pengalaman = rincian.get("pengalaman_kandidat", 0)
    minimum = rincian.get("pengalaman_minimum", 0)

    if minimum > 0:
        if pengalaman >= minimum:
            alasan.append(
                f"Pengalaman {pengalaman:g} tahun memenuhi minimum {minimum:g} tahun."
            )
        else:
            alasan.append(
                f"Pengalaman {pengalaman:g} tahun belum memenuhi minimum {minimum:g} tahun."
            )
    else:
        alasan.append(
            f"Pengalaman teridentifikasi {pengalaman:g} tahun dan posisi "
            "tidak menetapkan minimum pengalaman."
        )

    total_skill = len(syarat.get("keterampilan") or [])
    total_cocok = len(rincian.get("skill_cocok") or [])

    if total_skill > 0:
        alasan.append(
            f"{total_cocok} dari {total_skill} keterampilan yang dibutuhkan "
            "ditemukan pada CV."
        )
    else:
        alasan.append("Job order tidak menetapkan keterampilan khusus.")

    return alasan


def status_rekomendasi_kandidat(kandidat, lolos_shortlist, belum_memenuhi):
    """Menentukan status kandidat untuk kebutuhan dashboard."""
    if kandidat["id"] in lolos_shortlist:
        return "shortlisted"

    if kandidat["id"] in belum_memenuhi:
        return "minimum_not_met"

    return "not_shortlisted"


# ============================================================
# NODE: RANKING DAN SHORTLIST
# ============================================================

def node_shortlist(state: RekrutState):
    """
    Mengurutkan kandidat, menentukan shortlist, menyimpan hasil ke
    database, meneruskan shortlist ke Assessment, dan menyiapkan data
    terstruktur untuk dashboard frontend.
    """
    job = state["job"]
    syarat = state["syarat"]

    # Urutkan semua kandidat berdasarkan skor tertinggi.
    urut = sorted(state["hasil"], key=lambda k: k["skor"], reverse=True)

    min_pendidikan = syarat.get("pendidikan_min")
    min_pengalaman = float(syarat.get("pengalaman_min") or 0)

    kandidat_memenuhi = []
    kandidat_belum_memenuhi = []

    # Cek persyaratan minimum.
    for kandidat in urut:
        pendidikan = kandidat["info"].get("pendidikan")
        pengalaman = float(kandidat["info"].get("pengalaman_tahun") or 0)

        alasan_tidak_memenuhi = []

        if min_pendidikan:
            if LEVEL.get(pendidikan, -1) < LEVEL.get(min_pendidikan, -1):
                alasan_tidak_memenuhi.append(
                    f"pendidikan {pendidikan or 'tidak diketahui'} "
                    f"(minimal {min_pendidikan})"
                )

        if pengalaman < min_pengalaman:
            alasan_tidak_memenuhi.append(
                f"pengalaman {pengalaman:g} tahun "
                f"(minimal {min_pengalaman:g} tahun)"
            )

        if alasan_tidak_memenuhi:
            kandidat["alasan_kelayakan"] = "; ".join(alasan_tidak_memenuhi)
            kandidat_belum_memenuhi.append(kandidat)
        else:
            kandidat["alasan_kelayakan"] = "Memenuhi persyaratan minimum."
            kandidat_memenuhi.append(kandidat)

    # Shortlist dapat berisi hingga dua kali kebutuhan tenaga kerja
    # (minimal 3) sebagai kandidat cadangan untuk tahap Assessment
    # dan wawancara.
    jumlah_dibutuhkan = int(job["jumlah"] or 1)

    ukuran_shortlist = min(
        len(kandidat_memenuhi),
        max(3, jumlah_dibutuhkan * 2)
    )

    shortlist = kandidat_memenuhi[:ukuran_shortlist]

    id_shortlist = {k["id"] for k in shortlist}
    id_belum_memenuhi = {k["id"] for k in kandidat_belum_memenuhi}

    # Simpan status ke database.
    with koneksi_db() as conn:
        for kandidat in urut:
            if kandidat["id"] in id_shortlist:
                status_kandidat = "shortlist"
            elif kandidat["id"] in id_belum_memenuhi:
                status_kandidat = "belum_memenuhi_syarat"
            else:
                status_kandidat = "tidak_lolos"

            conn.execute(
                """
                UPDATE candidates
                SET pendidikan=?, pengalaman_tahun=?, keterampilan=?,
                    sertifikasi=?, skor=?, job_id=?, status=?
                WHERE id=?
                """,
                (
                    kandidat["info"]["pendidikan"],
                    kandidat["info"]["pengalaman_tahun"],
                    ", ".join(kandidat["info"]["keterampilan"]),
                    ", ".join(kandidat["info"]["sertifikasi"]),
                    kandidat["skor"],
                    job["id"],
                    status_kandidat,
                    kandidat["id"],
                )
            )

        conn.execute(
            "UPDATE job_orders SET status='shortlist_siap' WHERE id=?",
            (job["id"],)
        )

    # Kirim shortlist ke Assessment (di luar transaksi database ini).
    # Jika gagal, Recruitment tetap selesai dan kegagalan dicatat.
    handoff_assessment = {
        "target": "Assessment & Training Agent",
        "status": "not_sent",
        "jumlah_kandidat": len(shortlist),
        "message": "Tidak ada kandidat yang perlu diteruskan.",
    }

    if shortlist:
        mulai_handoff = time.perf_counter()

        try:
            assessment.kirim_shortlist(job, shortlist)

            handoff_assessment = {
                "target": "Assessment & Training Agent",
                "status": "sent",
                "jumlah_kandidat": len(shortlist),
                "message": (
                    f"{len(shortlist)} kandidat berhasil diteruskan ke "
                    "Assessment & Training Agent."
                ),
            }

        except Exception as error:
            handoff_assessment = {
                "target": "Assessment & Training Agent",
                "status": "failed",
                "jumlah_kandidat": len(shortlist),
                "message": (
                    "Shortlist selesai, tetapi handoff ke "
                    "Assessment & Training Agent gagal."
                ),
                "error": f"{type(error).__name__}: {error}",
            }

        print(
            f"[Recruitment] handoff Assessment: "
            f"{time.perf_counter() - mulai_handoff:.2f} detik"
        )

    # Data terstruktur untuk frontend.
    # Kandidat yang memenuhi syarat ditampilkan lebih dulu.
    urut_tampil = kandidat_memenuhi + kandidat_belum_memenuhi

    kandidat_dashboard = []

    for ranking, kandidat in enumerate(urut_tampil, start=1):
        rincian = rincian_skor_kandidat(
            syarat,
            kandidat["info"],
            kandidat["cv_text"]
        )

        kandidat_dashboard.append({
            "ranking": ranking,
            "candidate_id": f"K-{kandidat['id']}",
            "candidate_database_id": kandidat["id"],
            "nama": kandidat["nama"],
            "bidang_minat": kandidat.get("bidang_minat") or "-",
            "skor_total": kandidat["skor"],
            "status": status_rekomendasi_kandidat(
                kandidat, id_shortlist, id_belum_memenuhi
            ),
            "pendidikan": (
                kandidat["info"].get("pendidikan") or "Tidak teridentifikasi"
            ),
            "pengalaman_tahun": float(
                kandidat["info"].get("pengalaman_tahun") or 0
            ),
            "keterampilan_cv": kandidat["info"].get("keterampilan") or [],
            "sertifikasi_cv": kandidat["info"].get("sertifikasi") or [],
            "skill_cocok": rincian["skill_cocok"],
            "skill_belum_cocok": rincian["skill_belum_cocok"],
            "sertifikasi_cocok": rincian["sertifikasi_cocok"],
            "sertifikasi_belum_cocok": rincian["sertifikasi_belum_cocok"],
            "komponen_skor": rincian["komponen"],
            "alasan": buat_alasan_rekomendasi(kandidat, syarat, rincian),
            "alasan_kelayakan": kandidat.get(
                "alasan_kelayakan", "Belum dianalisis."
            ),
        })

    dashboard = {
        "type": "recruitment_result",
        "job": {
            "job_id": f"JOB-{job['id']}",
            "job_database_id": job["id"],
            "nama_perusahaan": job.get("nama_perusahaan") or "-",
            "posisi": job.get("posisi") or "-",
            "jumlah_dibutuhkan": jumlah_dibutuhkan,
            "lokasi": job.get("lokasi") or "-",
            "kualifikasi_asli": job.get("kualifikasi") or "-",
        },
        "requirements": {
            "pendidikan_minimum": (
                syarat.get("pendidikan_min") or "Tidak ditentukan"
            ),
            "pengalaman_minimum_tahun": float(
                syarat.get("pengalaman_min") or 0
            ),
            "keterampilan": syarat.get("keterampilan") or [],
            "sertifikasi": syarat.get("sertifikasi") or [],
        },
        "summary": {
            "total_cv_dianalisis": len(urut),
            "memenuhi_syarat": len(kandidat_memenuhi),
            "belum_memenuhi_syarat": len(kandidat_belum_memenuhi),
            "masuk_shortlist": len(shortlist),
            "kebutuhan_tenaga_kerja": jumlah_dibutuhkan,
            "kebutuhan_terpenuhi": len(shortlist) >= jumlah_dibutuhkan,
            "skor_tertinggi": shortlist[0]["skor"] if shortlist else 0,
        },
        "scoring_method": {
            "keterampilan": 40,
            "pengalaman": 25,
            "pendidikan": 20,
            "sertifikasi": 15,
            "catatan": (
                "Bobot sertifikasi hanya digunakan ketika sertifikasi "
                "diwajibkan pada job order. Skor dinormalisasi menjadi "
                "0 sampai 100."
            ),
        },
        "candidates": kandidat_dashboard,
        "handoff": handoff_assessment,
        "workflow": [
            {"step": 1, "label": "Job order dibaca", "status": "completed"},
            {"step": 2, "label": "CV kandidat diekstrak", "status": "completed"},
            {"step": 3, "label": "Kecocokan dihitung", "status": "completed"},
            {"step": 4, "label": "Kandidat diurutkan", "status": "completed"},
            {"step": 5, "label": "Shortlist dibuat", "status": "completed"},
            {
                "step": 6,
                "label": "Diteruskan ke Assessment",
                "status": (
                    "completed"
                    if handoff_assessment["status"] == "sent"
                    else "attention"
                ),
            },
        ],
    }

    # Balasan chatbot dibuat singkat; detail ada di tab Recruitment.
    if shortlist:
        teratas = shortlist[0]

        balasan = (
            f"Recruitment Agent telah menganalisis {len(urut)} CV untuk "
            f"**JOB-{job['id']} - {job['posisi']}**.\n\n"
            f"Sebanyak **{len(shortlist)} kandidat** masuk shortlist. "
            f"Kandidat dengan skor tertinggi adalah **{teratas['nama']}** "
            f"dengan skor **{teratas['skor']}/100**.\n\n"
            "Buka tab **Recruitment** untuk melihat ranking, komponen skor, "
            "keterampilan yang cocok, alasan rekomendasi, dan status handoff "
            "ke Assessment & Training Agent."
        )
    else:
        balasan = (
            f"Recruitment Agent telah menganalisis {len(urut)} CV untuk "
            f"**JOB-{job['id']} - {job['posisi']}**, tetapi belum ada "
            "kandidat yang memenuhi persyaratan minimum.\n\n"
            "Buka tab **Recruitment** untuk melihat hasil analisis dan "
            "alasan setiap kandidat."
        )

    return {
        "status": "selesai",
        "balasan": balasan,
        "hasil": shortlist,
        "data": dashboard,
    }


# ============================================================
# MEMBANGUN LANGGRAPH
# ============================================================

def ukur(nama, fungsi):
    """Mengukur waktu setiap node, termasuk jika node mengalami error."""

    def bungkus(state):
        mulai = time.perf_counter()

        try:
            return fungsi(state)
        finally:
            print(
                f"[Recruitment] {nama}: "
                f"{time.perf_counter() - mulai:.2f} detik"
            )

    return bungkus


def bangun_graph():
    g = StateGraph(RekrutState)

    g.add_node("muat_data", ukur("muat_data", node_muat_data))
    g.add_node("baca_syarat", ukur("baca_syarat", node_baca_syarat))
    g.add_node("ekstrak_cv", ukur("ekstrak_cv", node_ekstrak_cv))
    g.add_node("hitung_skor", ukur("hitung_skor", node_hitung_skor))
    g.add_node("shortlist", ukur("shortlist", node_shortlist))

    g.add_edge(START, "muat_data")

    g.add_conditional_edges(
        "muat_data",
        rute_setelah_muat,
        {"lanjut": "baca_syarat", "selesai": END}
    )

    g.add_edge("baca_syarat", "ekstrak_cv")
    g.add_edge("ekstrak_cv", "hitung_skor")
    g.add_edge("hitung_skor", "shortlist")
    g.add_edge("shortlist", END)

    return g.compile()


_app = bangun_graph()


# ============================================================
# FUNGSI YANG DIPANGGIL main.py
# ============================================================

def proses_rekrutmen(job_id: int) -> dict:
    mulai = time.perf_counter()

    hasil = _app.invoke({"job_id": int(job_id)})

    durasi = round(time.perf_counter() - mulai, 2)

    print(f"[Recruitment] TOTAL: {durasi:.2f} detik")

    respons = {
        "agent": "Recruitment Agent",
        "balasan": hasil.get("balasan", "Proses rekrutmen selesai."),
        "status": hasil.get("status", "selesai"),
        "processing_time_seconds": durasi,
    }

    # Data dashboard hanya ada jika proses berhasil sampai shortlist.
    data = hasil.get("data")

    if data is not None:
        data["processing_time_seconds"] = durasi
        respons["data"] = data

    if hasil.get("hasil") is not None:
        respons["hasil"] = hasil["hasil"]

    return respons


def simpan_cv_kandidat(kandidat_id: int, isi_pdf: bytes) -> dict:
    """Membaca CV PDF, mengekstrak data, lalu menyimpan ke database."""
    teks = baca_pdf(isi_pdf)
    info = ekstrak_cv(teks)

    with koneksi_db() as conn:
        kandidat = conn.execute(
            "SELECT nama FROM candidates WHERE id=?",
            (kandidat_id,)
        ).fetchone()

        if not kandidat:
            raise ValueError(f"Kandidat K-{kandidat_id} tidak ditemukan.")

        conn.execute(
            """
            UPDATE candidates
            SET cv_text=?, pendidikan=?, pengalaman_tahun=?,
                keterampilan=?, sertifikasi=?
            WHERE id=?
            """,
            (
                teks,
                info["pendidikan"],
                info["pengalaman_tahun"],
                ", ".join(info["keterampilan"]),
                ", ".join(info["sertifikasi"]),
                kandidat_id,
            )
        )

    balasan = (
        f"CV **{kandidat['nama']}** (K-{kandidat_id}) berhasil dibaca:\n"
        f"- Pendidikan: {info['pendidikan'] or 'tidak terbaca'}\n"
        f"- Pengalaman: {info['pengalaman_tahun']:g} tahun\n"
        f"- Keterampilan: "
        f"{', '.join(info['keterampilan']) or 'tidak terbaca'}\n"
        f"- Sertifikasi: "
        f"{', '.join(info['sertifikasi']) or 'tidak ada'}"
    )

    return {"balasan": balasan, "status": "cv_diterima"}