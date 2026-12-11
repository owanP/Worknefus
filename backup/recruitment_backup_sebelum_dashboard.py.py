
"""Agent 2 - Recruitment Agent Worknefus AI.
LangGraph pipeline:
muat_data -> baca_syarat -> ekstrak_cv -> hitung_skor -> shortlist
"""

import io
import re
from datetime import date
from typing import TypedDict, Optional, Literal

from pydantic import BaseModel, Field
from pypdf import PdfReader
from langgraph.graph import StateGraph, START, END

from llm import tanya_llm
from database import koneksi_db
from agents import assessment


# ============================================================
# 1. KONFIGURASI DAN KAMUS SKILL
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
    "data cleaning": [
    "data cleaning",
    "pembersihan data",
    "data cleansing",
],
    "data visualization": ["data visualization", "visualisasi data"],
    "communication": ["communication", "komunikasi"],
    "teamwork": ["teamwork", "kerja sama tim"],
    "leadership": ["leadership", "kepemimpinan"],
    "problem solving": ["problem solving", "pemecahan masalah"],
    "project management": ["project management", "manajemen proyek"],
    "word": ["word", "microsoft word"],
    "powerpoint": ["powerpoint", "power point"],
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
    s = normalisasi(skill)

    for standar, alias in ALIAS_SKILL.items():
        if s == standar or s in [normalisasi(a) for a in alias]:
            return standar

    return s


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

    return any(
        skill_canonical(x) == standar
        for x in daftar_skill
    )


# ============================================================
# 2. MEMBACA CV PDF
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
# 3. MODEL DATA EKSTRAKSI AI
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
# 4. EKSTRAKSI PENDIDIKAN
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
        nama
        for nama, pola_regex in pola
        if re.search(pola_regex, t)
    ]

    return (
        max(ditemukan, key=lambda x: LEVEL[x])
        if ditemukan
        else None
    )


# ============================================================
# 5. EKSTRAKSI PENGALAMAN KERJA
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
    Menghitung pengalaman dari bagian pengalaman kerja.

    Durasi eksplisit seperti 4 bulan atau 1 tahun dihitung.
    Rentang tanggal hanya dihitung jika mencantumkan bulan.
    Rentang tahun saja (misalnya 2022-2025) diabaikan
    untuk mencegah tahun pendidikan terbaca sebagai pengalaman.
    """

    bagian = ambil_bagian(
        teks,
        r"pengalaman(?:\s+kerja)?|riwayat\s+pekerjaan|"
        r"work\s+experience|professional\s+experience|experience"
    )

    sumber = bagian or ""
    kandidat = []

    # --------------------------------------------------------
    # Durasi eksplisit, contoh: 2 tahun, 6 months, 4 bulan.
    # --------------------------------------------------------

    for angka in re.findall(
        r"(\d+(?:[.,]\d+)?)\s*\+?\s*(?:tahun|thn|years?)",
        sumber,
        re.I
    ):
        kandidat.append(float(angka.replace(",", ".")))

    for angka in re.findall(
        r"(\d+)\s*(?:bulan|bln|months?)",
        sumber,
        re.I
    ):
        kandidat.append(float(angka) / 12)

    # --------------------------------------------------------
    # Rentang tanggal.
    # Contoh: Januari 2022 - Maret 2024.
    # Rentang 2022 - 2025 tanpa bulan tidak dihitung.
    # --------------------------------------------------------

    pola_tanggal = (
        rf"(?:(?P<bm>{BULAN})\s+)?"
        rf"(?P<ya>(?:19|20)\d{{2}})"
        rf"\s*(?:[-\u2013\u2014]|s\.?d\.?|sampai|hingga|to)\s*"
        rf"(?:(?P<be>{BULAN})\s+)?"
        rf"(?P<yb>(?:19|20)\d{{2}}|sekarang|saat ini|present|now|current)"
    )

    for hasil in re.finditer(pola_tanggal, sumber, re.I):

        # Abaikan rentang yang hanya berisi tahun.
        if not hasil.group("bm") and not hasil.group("be"):
            continue

        tahun_awal = int(hasil.group("ya"))

        akhir = hasil.group("yb").lower()

        tahun_akhir = (
            date.today().year
            if akhir in ("sekarang", "saat ini", "present", "now", "current")
            else int(akhir)
        )

        bulan_awal = NOMOR_BULAN.get(
            (hasil.group("bm") or "").lower(), 1
        )

        bulan_akhir = NOMOR_BULAN.get(
            (hasil.group("be") or "").lower(), 12
        )

        total_bulan = (
            (tahun_akhir - tahun_awal) * 12
            + bulan_akhir - bulan_awal + 1
        )

        if 0 < total_bulan < 600:
            kandidat.append(total_bulan / 12)

    # Ambil durasi terbesar untuk menghindari menjumlahkan
    # pengalaman kerja yang waktunya bertumpang tindih.
    return round(max(kandidat), 2) if kandidat else 0.0


# ============================================================
# 6. EKSTRAKSI DAFTAR SKILL DAN SERTIFIKASI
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

    item = re.split(
        r"[;•\n]|,(?![^()]*\))",
        hasil.group(1)[:1500]
    )

    kosong = ("tidak ada", "belum ada", "none", "n/a", "-")
    bersih = []

    for x in item:
        nilai = x.strip(" -*•\t\r")

        if len(nilai) > 1 and nilai.lower() not in kosong:
            bersih.append(nilai)

    return list(dict.fromkeys(bersih))[:20]


# ============================================================
# 7. EKSTRAKSI CV MENGGUNAKAN AI + FALLBACK
# ============================================================

def ekstrak_cv(teks):
    """Ekstraksi CV menggunakan LLM dan fallback Regex."""

    # Regex digunakan sebagai sumber durasi pengalaman
    # agar AI tidak mengarang atau salah membaca tahun.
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
- CV dapat berbahasa Indonesia atau Inggris.
- Pendidikan adalah jenjang tertinggi yang benar-benar tercantum.
- Pengalaman hanya dari pekerjaan, bukan sekolah atau pelatihan.
- Jangan menghitung masa pendidikan sebagai pengalaman kerja.
- Skill mencakup kemampuan teknis dan nonteknis yang disebutkan.
- Sertifikasi hanya jika benar-benar disebutkan.
- Jangan mengarang informasi.
- Jika informasi tidak ditemukan, gunakan null atau daftar kosong.

Isi CV:
{teks[:12000]}
"""

    hasil = tanya_llm(InfoCV, prompt)

    if not hasil:
        return dasar

    return {
        "pendidikan": hasil.pendidikan or dasar["pendidikan"],

        # Durasi pengalaman sepenuhnya menggunakan hasil Regex.
        # AI tidak digunakan untuk menentukan angka pengalaman.
        "pengalaman_tahun": dasar["pengalaman_tahun"],

        "keterampilan": hasil.keterampilan or dasar["keterampilan"],
        "sertifikasi": hasil.sertifikasi or dasar["sertifikasi"],
    }


# ============================================================
# 8. EKSTRAKSI SYARAT JOB ORDER
# ============================================================

def ekstrak_syarat(kualifikasi):
    """Mengekstrak syarat pendidikan, pengalaman, skill, dan sertifikasi."""
    kualifikasi = kualifikasi or ""

    prompt = f"""
Ekstrak kualifikasi pekerjaan berikut menjadi data terstruktur.

Aturan:
- pendidikan_min: SMA/SMK, D3, S1, S2, atau S3.
- pengalaman_min_tahun: minimum pengalaman kerja dalam tahun.
- keterampilan: skill yang secara jelas diminta.
- sertifikasi: sertifikasi yang secara jelas diwajibkan.
- Jangan mengarang syarat.
- Jika tidak ada, gunakan null atau list kosong.

Kualifikasi:
{kualifikasi}
"""

    hasil = tanya_llm(SyaratPosisi, prompt)

    # Fallback pendidikan dan pengalaman dari Regex.
    pendidikan = cari_pendidikan(kualifikasi)

    match_exp = re.search(
        r"(?:pengalaman(?:\s+kerja)?\s*(?:minimal|min\.?)?\s*:?\s*|"
        r"(?:minimal|min\.?|sekurang-kurangnya)\s*"
        r"(?:pengalaman(?:\s+kerja)?\s*)?:?\s*)"
        r"(\d+(?:[.,]\d+)?)\s*"
        r"(bulan|bln|months?|tahun|thn|years?)",
        kualifikasi,
        re.I
    )

    if match_exp:
        jumlah = float(match_exp.group(1).replace(",", "."))
        satuan = match_exp.group(2).lower()

        if satuan in ["bulan", "bln", "month", "months"]:
            pengalaman = round(jumlah / 12, 2)
        else:
            pengalaman = jumlah
    else:
        pengalaman = 0.0

    # Fallback skill: cari skill yang dikenal dalam kamus.
    skill_fallback = [
        nama
        for nama, alias in ALIAS_SKILL.items()
        if any(cocok_teks(a, kualifikasi) for a in alias)
    ]

    if not hasil:
        return {
            "pendidikan_min": pendidikan,
            "pengalaman_min": pengalaman,
            "keterampilan": skill_fallback,
            "sertifikasi": [],
        }

    skills = hasil.keterampilan or skill_fallback

    return {
        "pendidikan_min": hasil.pendidikan_min or pendidikan,
        "pengalaman_min": (
            hasil.pengalaman_min_tahun
            if hasil.pengalaman_min_tahun is not None
            else pengalaman
        ),
        "keterampilan": list(dict.fromkeys(
            skill_canonical(s) for s in skills
        )),
        "sertifikasi": hasil.sertifikasi or [],
    }

# ============================================================
# 9. SKOR KECocokan KANDIDAT
# ============================================================

def hitung_skor_kandidat(syarat, info, teks_cv):
    """Menghitung skor kecocokan kandidat dengan job order."""
    skill_syarat = syarat["keterampilan"] or []

    cocok = [
        s
        for s in skill_syarat
        if skill_ditemukan(s, teks_cv, info["keterampilan"])
    ]

    # Skill: jika tidak ada syarat skill, komponen tidak menjadi penalti.
    n_skill = (
        len(cocok) / len(skill_syarat)
        if skill_syarat
        else 1.0
    )

    # Pendidikan.
    min_pendidikan = syarat["pendidikan_min"]
    pendidikan = info["pendidikan"]

    if min_pendidikan and pendidikan:
        selisih = LEVEL[pendidikan] - LEVEL[min_pendidikan]

        n_pend = (
            1.0 if selisih >= 0
            else (0.5 if selisih == -1 else 0.0)
        )

    elif not min_pendidikan:
        n_pend = 1.0

    else:
        n_pend = 0.0

    # Pengalaman.
    min_exp = syarat["pengalaman_min"] or 0
    pengalaman = info["pengalaman_tahun"] or 0

    n_exp = (
        min(pengalaman / min_exp, 1.0)
        if min_exp > 0
        else 1.0
    )

    # Sertifikasi hanya dinilai jika posisi mensyaratkannya.
    cert_syarat = syarat.get("sertifikasi", [])
    cert_kandidat = info.get("sertifikasi", [])

    if cert_syarat:
        jumlah_cocok = sum(
            1
            for s in cert_syarat
            if any(
                cocok_teks(s, c) or cocok_teks(c, s)
                for c in cert_kandidat
            )
        )

        n_sert = jumlah_cocok / len(cert_syarat)

    else:
        n_sert = 1.0

    # Bobot sertifikasi tidak digunakan jika tidak diwajibkan.
    bobot_aktif = dict(BOBOT)

    if not cert_syarat:
        bobot_aktif.pop("sertifikasi")

    total_bobot = sum(bobot_aktif.values())

    skor = (
        n_skill * bobot_aktif["keterampilan"]
        + n_exp * bobot_aktif["pengalaman"]
        + n_pend * bobot_aktif["pendidikan"]
        + (n_sert * bobot_aktif.get("sertifikasi", 0))
    )

    # Normalisasi agar skor tetap 0-100.
    skor = (skor / total_bobot) * 100 if total_bobot else 0

    alasan = (
        f"skill cocok {len(cocok)}/{len(skill_syarat)}, "
        f"pengalaman {pengalaman:g}/{min_exp:g} tahun"
        if min_exp > 0
        else f"skill cocok {len(cocok)}/{len(skill_syarat)}, "
             "pengalaman tidak diwajibkan"
    )

    return round(skor, 1), alasan


# ============================================================
# 10. STATE LANGGRAPH
# ============================================================

class RekrutState(TypedDict, total=False):
    job_id: int
    job: dict
    kandidat: list
    syarat: dict
    hasil: list
    status: str
    balasan: str


# ============================================================
# 11. NODE: MEMUAT JOB ORDER DAN KANDIDAT
# ============================================================

def kata_dasar(teks):
    return {
        w
        for w in re.findall(r"[a-z]{3,}", (teks or "").lower())
    }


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
        k
        for k in semua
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

    return {
        "job": job,
        "kandidat": kandidat,
        "status": "siap"
    }


def rute_setelah_muat(state: RekrutState):
    return "lanjut" if state.get("status") == "siap" else "selesai"


# ============================================================
# 12. NODE: MEMBACA SYARAT POSISI
# ============================================================

def node_baca_syarat(state: RekrutState):
    syarat = ekstrak_syarat(
        state["job"].get("kualifikasi") or ""
    )

    return {"syarat": syarat}


# ============================================================
# 13. NODE: EKSTRAKSI CV KANDIDAT
# ============================================================

def node_ekstrak_cv(state: RekrutState):
    hasil = []

    for kandidat in state["kandidat"]:
        info = ekstrak_cv(kandidat["cv_text"])
        hasil.append({**kandidat, "info": info})

    return {"hasil": hasil}


# ============================================================
# 14. NODE: MENGHITUNG SKOR
# ============================================================

def node_hitung_skor(state: RekrutState):
    hasil = []

    for kandidat in state["hasil"]:
        skor, alasan = hitung_skor_kandidat(
            state["syarat"],
            kandidat["info"],
            kandidat["cv_text"]
        )

        hasil.append({
            **kandidat,
            "skor": skor,
            "alasan": alasan,
        })

    return {"hasil": hasil}


# ============================================================
# 15. NODE: RANKING DAN SHORTLIST
# ============================================================


def node_shortlist(state: RekrutState):
    """Mengurutkan kandidat berdasarkan skor dan kelayakan syarat minimum."""

    job = state["job"]
    syarat = state["syarat"]

    # Urutkan seluruh kandidat berdasarkan skor tertinggi.
    urut = sorted(
        state["hasil"],
        key=lambda x: x["skor"],
        reverse=True
    )

    min_pendidikan = syarat.get("pendidikan_min")
    min_exp = float(syarat.get("pengalaman_min") or 0)

    kandidat_memenuhi = []
    kandidat_belum_memenuhi = []

    # Periksa persyaratan pendidikan dan pengalaman.
    for k in urut:
        pendidikan = k["info"].get("pendidikan")
        pengalaman = float(
            k["info"].get("pengalaman_tahun") or 0
        )

        alasan_tidak_memenuhi = []

        if min_pendidikan:
            level_min = LEVEL.get(min_pendidikan, -1)
            level_kandidat = LEVEL.get(pendidikan, -1)

            if level_kandidat < level_min:
                alasan_tidak_memenuhi.append(
                    f"pendidikan {pendidikan or 'tidak diketahui'} "
                    f"(minimal {min_pendidikan})"
                )

        if pengalaman < min_exp:
            alasan_tidak_memenuhi.append(
                f"pengalaman {pengalaman:g} tahun "
                f"(minimal {min_exp:g} tahun)"
            )

        if alasan_tidak_memenuhi:
            k["alasan_kelayakan"] = "; ".join(
                alasan_tidak_memenuhi
            )
            kandidat_belum_memenuhi.append(k)
        else:
            kandidat_memenuhi.append(k)

    # Tentukan jumlah kandidat shortlist dari kandidat yang memenuhi syarat.
    jumlah_dibutuhkan = int(job["jumlah"] or 1)

    ukuran = min(
        len(kandidat_memenuhi),
        max(3, jumlah_dibutuhkan * 2)
    )

    lolos = kandidat_memenuhi[:ukuran]

    id_shortlist = {k["id"] for k in lolos}
    id_belum_memenuhi = {
        k["id"] for k in kandidat_belum_memenuhi
    }

    # Simpan status kandidat ke database.
    with koneksi_db() as conn:
        for k in urut:
            if k["id"] in id_shortlist:
                status_kandidat = "shortlist"
            elif k["id"] in id_belum_memenuhi:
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
                    k["info"]["pendidikan"],
                    k["info"]["pengalaman_tahun"],
                    ", ".join(k["info"]["keterampilan"]),
                    ", ".join(k["info"]["sertifikasi"]),
                    k["skor"],
                    job["id"],
                    status_kandidat,
                    k["id"],
                )
            )

        conn.execute(
            "UPDATE job_orders SET status='shortlist_siap' WHERE id=?",
            (job["id"],)
        )

        # Hanya kandidat yang memenuhi syarat dikirim ke Assessment Agent.
        assessment.kirim_shortlist(job, lolos)

    # Susun hasil shortlist.
    baris = [
        (
            f"{i}. **{k['nama']}** (K-{k['id']}) - "
            f"skor **{k['skor']}** | "
            f"{k['info']['pendidikan'] or 'pendidikan tidak diketahui'}, "
            f"{(k['info']['pengalaman_tahun'] or 0):g} tahun | "
            f"{k['alasan']}"
        )
        for i, k in enumerate(lolos, 1)
    ]

    nama_teratas = lolos[0]["nama"] if lolos else ""

    balasan = (
        f"Shortlist **JOB-{job['id']}** ({job['posisi']}, "
        f"butuh {job['jumlah']} orang):\n"
        + (
            "\n".join(baris)
            if baris
            else "Belum ada kandidat yang memenuhi persyaratan minimum."
        )
        + f"\n\nKandidat memenuhi syarat: {len(kandidat_memenuhi)}"
        + f"\nKandidat belum memenuhi syarat: {len(kandidat_belum_memenuhi)}"
        + f"\nKandidat dalam shortlist: {len(lolos)}"
        + "\n\nSkor 0-100 menggunakan kriteria: "
        "keterampilan 40%, pengalaman 25%, pendidikan 20%, "
        "sertifikasi 15% (sertifikasi hanya dinilai jika diwajibkan)."
    )

    if kandidat_belum_memenuhi:
        balasan += "\n\n**Kandidat belum memenuhi persyaratan minimum:**"

        for k in kandidat_belum_memenuhi:
            balasan += (
                f"\n- **{k['nama']}** (K-{k['id']}): "
                f"{k['alasan_kelayakan']} | skor {k['skor']}"
            )

    if len(lolos) < jumlah_dibutuhkan:
        balasan += (
            f"\n\nKebutuhan belum terpenuhi. Perusahaan membutuhkan "
            f"{jumlah_dibutuhkan} orang, tetapi baru tersedia "
            f"{len(lolos)} kandidat yang memenuhi syarat."
        )

    if nama_teratas:
        balasan += (
            f"\n\nUntuk melanjutkan, kamu dapat menjadwalkan "
            f"wawancara dengan {nama_teratas} melalui Scheduling Agent."
        )

    return {
        "status": "selesai",
        "balasan": balasan,
        "hasil": lolos,
    }

# ============================================================
# 16. MEMBANGUN LANGGRAPH
# ============================================================

def bangun_graph():
    g = StateGraph(RekrutState)

    g.add_node("muat_data", node_muat_data)
    g.add_node("baca_syarat", node_baca_syarat)
    g.add_node("ekstrak_cv", node_ekstrak_cv)
    g.add_node("hitung_skor", node_hitung_skor)
    g.add_node("shortlist", node_shortlist)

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
# 17. FUNGSI YANG DIPANGGIL MAIN.PY
# ============================================================

def proses_rekrutmen(job_id: int) -> dict:
    """Menjalankan alur rekrutmen untuk satu job order."""
    hasil = _app.invoke({"job_id": int(job_id)})

    return {
        "balasan": hasil.get("balasan", "Proses rekrutmen selesai."),
        "status": hasil.get("status", "selesai"),
    }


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
