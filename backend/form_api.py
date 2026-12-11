"""API untuk tampilan form. Memakai fungsi agent yang sudah ada."""
import uuid
from fastapi import APIRouter
from pydantic import BaseModel, Field
from langgraph.graph import StateGraph, START, END
from agents import customer_support as cs, scheduling, assessment, workforce_payroll as wp, performance as pf
from database import koneksi_db
from agents.router import SESI

router = APIRouter(prefix="/api/form")

# Graph form Customer Support: cek kelengkapan -> simpan (node yang sama dengan agent)
g = StateGraph(cs.CSState)
g.add_node("cek", cs.node_cek)
g.add_node("simpan", cs.node_simpan)
g.add_edge(START, "cek")
g.add_conditional_edges("cek", cs.rute_setelah_cek, {"simpan": "simpan", "selesai": END})
g.add_edge("simpan", END)
graph_form = g.compile()


class CSIn(BaseModel):
    jenis_pengguna: str
    data: dict
    session_id: str = ""


@router.post("/customer-support")
def form_cs(body: CSIn):
    jenis = body.jenis_pengguna
    if jenis not in cs.WAJIB:
        return {"status": "error", "balasan": "Jenis pengguna tidak dikenal."}
    data = {k: str(body.data.get(k, "")).strip() for k in cs.WAJIB[jenis]}
    salah = [k.replace("_", " ") for k, v in data.items() if not v]
    if salah:
        return {"status": "error", "balasan": "Lengkapi: " + ", ".join(salah)}
    data["kontak"] = cs.cari_kontak(data["kontak"])
    if not data["kontak"]:
        return {"status": "error", "balasan": "Kontak harus berupa email atau nomor HP yang valid."}
    for k, v in data.items():
        if k != "jumlah" and cs.periksa_jawaban(k, v) == "tolak":
            contoh = " (sertakan PT/CV/UD, dll.)" if k == "nama_perusahaan" else ""
            return {"status": "error", "balasan": f"Isian {k.replace('_', ' ')} tidak sesuai{contoh}."}
    if jenis == "perusahaan" and not (data["jumlah"].isdecimal() and 1 <= int(data["jumlah"]) <= 1000):
        return {"status": "error", "balasan": "Jumlah harus angka 1-1000."}
    # Pencari kerja tidak langsung disimpan: dikonfirmasi dulu di chat.
    if jenis == "pencari_kerja":
        return cs.terima_formulir(f"{body.session_id}-cs", data, b"")
    h = graph_form.invoke({"jenis_pengguna": jenis, "data": data})
    kode = f"JOB-{h['record_id']}" if jenis == "perusahaan" else f"K-{h['record_id']}"
    if body.session_id:
        sesi = SESI.setdefault(body.session_id, {})
        sesi["job_id" if jenis == "perusahaan" else "kandidat_id"] = h["record_id"]
    return {"status": h["status"], "record_id": h["record_id"],
            "balasan": f"Data tersimpan sebagai **{kode}** dan diteruskan ke **Recruitment Agent**."}


# ---------- Scheduling Agent ----------

def _data_jadwal(h, handoff=None):
    """
    Data terstruktur hasil Scheduling untuk dashboard frontend.
    Hanya memakai field yang memang dihasilkan Scheduling Agent.
    """
    durasi = h.get("durasi_menit")
    mulai = h.get("jam_mulai")
    selesai = None

    if mulai and durasi:
        try:
            selesai = scheduling.ke_jam(
                scheduling.ke_menit(mulai) + int(durasi)
            )
        except (TypeError, ValueError):
            selesai = None

    return {
        "type": "scheduling_result",
        "status": h.get("status"),
        "status_jadwal": h.get("status_jadwal"),
        "jenis_kegiatan": h.get("jenis_kegiatan"),
        "tanggal": h.get("tanggal"),
        "jam_mulai": mulai,
        "jam_selesai": selesai,
        "durasi_menit": durasi,
        "peserta": list(h.get("peserta") or []),
        "konflik": list(h.get("konflik") or []),
        "alternatif": list(h.get("alternatif_waktu") or []),
        "field_kurang": list(h.get("field_kurang") or []),
        "pertanyaan": list(h.get("pertanyaan") or []),
        "jadwal_id": h.get("jadwal_id"),
        "pesan": h.get("pesan"),
        "aturan": {
            "jam_kerja": f"{scheduling.JAM_KERJA_MULAI} - {scheduling.JAM_KERJA_SELESAI}",
            "hari_kerja": "Senin - Jumat",
            "metode_alternatif": "Breadth-First Search (BFS)",
            "langkah_menit": scheduling.LANGKAH_BFS_MENIT,
            "jumlah_alternatif": scheduling.JUMLAH_ALTERNATIF,
            "maks_hari_pencarian": scheduling.MAKS_HARI_PENCARIAN,
        },
        "handoff": handoff,
    }


class JadwalIn(BaseModel):
    jenis_kegiatan: str
    tanggal: str
    jam_mulai: str
    durasi_menit: int | None = Field(None, gt=0)
    peserta: str


@router.post("/jadwal")
def form_jadwal(body: JadwalIn):
    tid = "form-" + uuid.uuid4().hex[:8]
    data = body.model_dump()
    data["peserta"] = [n.strip() for n in body.peserta.split(",") if n.strip()]
    h = scheduling.jalankan_agent("jadwalkan", thread_id=tid, tambahan=data)
    return {"thread_id": tid, "status": h["status"], "balasan": h["pesan"],
            "alternatif": h.get("alternatif_waktu") or [],
            "data": _data_jadwal(h)}


class BalasIn(BaseModel):
    thread_id: str
    pesan: str


@router.post("/jadwal/balas")
def balas_jadwal(body: BalasIn):
    h = scheduling.jalankan_agent(body.pesan, thread_id=body.thread_id)

    handoff = None
    balasan = h["pesan"]

    if h["status"] == "tersimpan":
        # Status handoff yang sebenarnya, bukan hanya "dipanggil".
        handoff = assessment.kirim_jadwal_tes(h)

        if handoff["status"] == "sent":
            balasan += "\n\nJadwal tes juga sudah diteruskan ke **Assessment & Training Agent**."
        elif handoff["status"] in {"failed", "skipped"}:
            balasan += "\n\n" + handoff["message"]

    return {"thread_id": body.thread_id, "status": h["status"], "balasan": balasan,
            "alternatif": h.get("alternatif_waktu") or [],
            "data": _data_jadwal(h, handoff)}


# ---------- Assessment & Training Agent ----------

class AssessIn(BaseModel):
    session_id: str
    pesan: str


@router.post("/assessment")
def form_assessment(body: AssessIn):
    return assessment.jawab_assessment(body.session_id, body.pesan)


# ---------- Workforce & Payroll Agent ----------
wp.init_db()

NAMA_PAYROLL = "Workforce & Payroll Agent"


def _info_karyawan(karyawan_id):
    """Data dasar karyawan dari tabel karyawan (B.4 yang sudah tersimpan)."""
    baris = wp.jalankan_sql(
        "SELECT karyawan_id, nama, posisi, lokasi_kerja, tanggal_mulai, "
        "gaji_pokok FROM karyawan WHERE karyawan_id=?",
        (karyawan_id,), ambil=True)

    return baris[0] if baris else {}


def _absensi_harian(karyawan_id, periode):
    """Catatan absensi satu periode, lengkap dengan sumber datanya."""
    return wp.jalankan_sql(
        "SELECT tanggal, jam_masuk, jam_pulang, status_kehadiran, sumber "
        "FROM absensi WHERE karyawan_id=? AND tanggal LIKE ? "
        "ORDER BY tanggal",
        (karyawan_id, periode + "-%"), ambil=True)


def _aturan_payroll():
    """Aturan jam kerja dan upah yang benar-benar dipakai Payroll Agent."""
    return {
        "jam_reguler_per_hari": wp.JAM_REGULER_PER_HARI,
        "jam_istirahat": wp.JAM_ISTIRAHAT,
        "pembagi_upah_jam": wp.PEMBAGI_UPAH_JAM,
        "maks_lembur_per_hari": wp.MAKS_LEMBUR_PER_HARI,
        "maks_lembur_per_minggu": wp.MAKS_LEMBUR_PER_MINGGU,
        "lembur_minimal": wp.LEMBUR_MINIMAL,
        "umk_acuan": wp.UMK_ACUAN,
    }


def _workflow_payroll(aksi, sumber):
    """Langkah proses sesuai alur LangGraph Payroll Agent."""
    ada_simulasi = sumber in {"simulasi", "campuran"}

    if aksi == "penempatan":
        return [
            {"step": 1, "label": "Data karyawan divalidasi",
             "status": "completed"},
            {"step": 2, "label": "Karyawan disimpan",
             "status": "completed"},
            {"step": 3,
             "label": ("Absensi disiapkan (simulasi)" if ada_simulasi
                       else "Absensi disiapkan"),
             "status": "attention" if ada_simulasi else "completed"},
            {"step": 4, "label": "Jam kerja dihitung",
             "status": "completed"},
            {"step": 5, "label": "Gaji dihitung", "status": "completed"},
            {"step": 6, "label": "Ringkasan dibuat",
             "status": "completed"},
        ]

    return [
        {"step": 1, "label": "Absensi dicatat", "status": "completed"},
        {"step": 2,
         "label": ("Absensi bulan ini disiapkan (simulasi)" if ada_simulasi
                   else "Absensi bulan ini diperiksa"),
         "status": "attention" if ada_simulasi else "completed"},
        {"step": 3, "label": "Jam kerja dihitung ulang",
         "status": "completed"},
        {"step": 4, "label": "Gaji dihitung ulang", "status": "completed"},
        {"step": 5, "label": "Rekap periode diperbarui",
         "status": "completed"},
    ]


def _data_payroll(h, aksi, dicatat=None):
    """
    Data terstruktur hasil Payroll untuk dashboard frontend.
    Hanya memakai angka yang dihasilkan Payroll Agent (output B.5)
    dan data yang tersimpan di database.
    """
    if h.get("status") != "sukses":
        return None

    kid = h["karyawan_id"]
    periode = h["periode"]
    g = h["ringkasan_gaji"]

    k = _info_karyawan(kid)
    harian = _absensi_harian(kid, periode)

    tahun, bulan = wp.parse_periode(periode)
    hari_penuh = len(wp.hari_kerja_bulan(tahun, bulan))
    hadir = int(h["jumlah_hadir"])
    absen = int(h["jumlah_absen"])
    hari_efektif = hadir + absen

    jumlah_per_sumber = {}

    for baris in harian:
        jumlah_per_sumber[baris["sumber"]] = (
            jumlah_per_sumber.get(baris["sumber"], 0) + 1
        )

    gaji_pokok = float(k.get("gaji_pokok") or g.get("gaji_pokok") or 0)

    sumber = g.get("sumber_absensi", "tidak ada")

    handoff = {
        "target": "Performance & Redeployment Agent",
        "status": "ready",
        "message": (
            f"{k.get('nama', kid)} ({kid}) tersimpan di data karyawan dan "
            "sudah dapat dipilih pada form Performance & Redeployment."
        ),
    }

    catatan = (
        "Estimasi gaji dihitung dari aturan kelompok dan bukan slip gaji "
        "resmi."
    )

    return {
        "type": "payroll_result",
        "aksi": aksi,
        "pesan": h.get("pesan"),
        "periode": periode,
        "karyawan": {
            "karyawan_id": kid,
            "nama": k.get("nama", kid),
            "posisi": k.get("posisi") or h.get("posisi"),
            "lokasi_kerja": k.get("lokasi_kerja") or "-",
            "tanggal_mulai": k.get("tanggal_mulai"),
        },
        "kehadiran": {
            "hadir": hadir,
            "absen": absen,
            "hari_kerja_efektif": hari_efektif,
            "hari_kerja_penuh": hari_penuh,
            "persen_hadir": (
                round(100 * hadir / hari_efektif, 1) if hari_efektif else 0
            ),
        },
        "jam": {
            "kerja": h["jam_kerja"],
            "reguler": g["jam_reguler"],
            "lembur": g["jam_lembur"],
        },
        "gaji": {
            "gaji_pokok": gaji_pokok,
            "gaji_dasar": g["gaji_dasar"],
            "potongan_absen": g["potongan_absen"],
            "upah_lembur": g["upah_lembur"],
            "estimasi": g["estimasi_gaji"],
            "upah_per_jam": round(gaji_pokok / wp.PEMBAGI_UPAH_JAM),
            "potongan_per_hari": (
                round(gaji_pokok / hari_penuh) if hari_penuh else 0
            ),
        },
        "sumber_absensi": sumber,
        "jumlah_per_sumber": jumlah_per_sumber,
        "absensi_harian": harian,
        "dicatat": dicatat,
        "narasi": g.get("narasi"),
        "aturan": _aturan_payroll(),
        "workflow": _workflow_payroll(aksi, sumber),
        "handoff": handoff,
        "catatan": catatan,
    }


def _balasan_payroll(h, data):
    """Balasan chat/form dibuat singkat; rincian ada di tab Payroll."""
    if data is None:
        return wp.teks_output(h)

    k = data["karyawan"]
    g = data["gaji"]
    keh = data["kehadiran"]

    if data["aksi"] == "penempatan":
        awal = (
            f"**{k['nama']}** ({k['karyawan_id']}) berhasil ditempatkan "
            f"sebagai **{k['posisi']}** di {k['lokasi_kerja']}."
        )
    else:
        awal = (
            f"Absensi **{k['nama']}** ({k['karyawan_id']}) dicatat dan "
            "rekap gaji diperbarui."
        )

    teks = (
        f"{awal}\n\nEstimasi gaji periode **{data['periode']}**: "
        f"**{wp.rp(g['estimasi'])}** "
        f"(hadir {keh['hadir']} hari, absen {keh['absen']} hari)."
    )

    if data["sumber_absensi"] in {"simulasi", "campuran"}:
        teks += (
            "\n\nCatatan: absensi memakai **data simulasi** untuk "
            "keperluan demo."
        )

    teks += (
        "\n\nBuka tab **Workforce & Payroll** untuk rincian gaji, "
        "kehadiran, dan sumber data."
    )

    return teks


def _hasil_payroll(h, aksi, dicatat=None):
    data = _data_payroll(h, aksi, dicatat)

    hasil = {
        "status": "sukses" if h.get("status") == "sukses" else "error",
        "balasan": _balasan_payroll(h, data),
    }

    if data is not None:
        hasil["data"] = data

    return hasil


def _data_rekap(periode):
    """Data terstruktur rekap seluruh karyawan pada satu periode."""
    baris = wp.ambil_rekap(periode)

    if not baris:
        return None

    ring = wp.tool_ringkasan_periode.invoke({"periode": periode})

    karyawan = [
        {**r, "sumber_absensi": wp.label_sumber_absensi(
            r["karyawan_id"], periode)}
        for r in baris
    ]

    return {
        "type": "payroll_recap",
        "periode": periode,
        "ringkasan": {
            "jumlah_karyawan": ring["jumlah_karyawan"],
            "total_jam_kerja": ring["total_jam_kerja"],
            "total_hadir": ring["total_hadir"],
            "total_absen": ring["total_absen"],
            "total_estimasi_gaji": ring["total_estimasi_gaji"],
        },
        "karyawan": karyawan,
        "ada_simulasi": any(
            r["sumber_absensi"] in {"simulasi", "campuran"}
            for r in karyawan
        ),
        "narasi": wp.buat_narasi(ring),
        "aturan": _aturan_payroll(),
        "catatan": (
            "Estimasi gaji dihitung dari aturan kelompok dan bukan slip "
            "gaji resmi."
        ),
    }


@router.get("/payroll/karyawan")
def payroll_karyawan():
    return wp.daftar_karyawan()


class PenempatanIn(BaseModel):
    kandidat_id: int
    job_id: int
    tanggal_mulai: str
    periode: str = ""


@router.post("/payroll/tempatkan")
def payroll_tempatkan(body: PenempatanIn):
    with koneksi_db() as conn:
        k = conn.execute("SELECT nama FROM candidates WHERE id=?", (body.kandidat_id,)).fetchone()
        j = conn.execute("SELECT posisi, lokasi FROM job_orders WHERE id=?", (body.job_id,)).fetchone()
        k, j = (dict(k) if k else None), (dict(j) if j else None)
    if not k or not j:
        return {"status": "error", "balasan": "Kandidat atau job order tidak ditemukan."}

    h = wp.jalankan({
        "karyawan_id": f"K-{body.kandidat_id}", "nama": k["nama"], "posisi": j["posisi"],
        "lokasi_kerja": j["lokasi"], "tanggal_mulai": body.tanggal_mulai, "periode": body.periode})

    return _hasil_payroll(h, "penempatan")


class AbsensiIn(BaseModel):
    karyawan_id: str
    tanggal: str
    status_kehadiran: str = "hadir"
    jam_masuk: str = ""
    jam_pulang: str = ""


@router.post("/payroll/absensi")
def payroll_absensi(body: AbsensiIn):
    h = wp.catat_absensi_dan_rekap(
        body.karyawan_id, body.tanggal, body.jam_masuk, body.jam_pulang,
        body.status_kehadiran, "nyata")

    return _hasil_payroll(h, "absensi", {
        "tanggal": body.tanggal,
        "status": body.status_kehadiran,
        "jam_masuk": body.jam_masuk or None,
        "jam_pulang": body.jam_pulang or None,
    })


class RekapIn(BaseModel):
    periode: str


@router.post("/payroll/rekap")
def payroll_rekap(body: RekapIn):
    try:
        wp.parse_periode(body.periode)
    except ValueError:
        return {"status": "error", "balasan": "Format periode harus YYYY-MM."}

    data = _data_rekap(body.periode)

    if data is None:
        return {"status": "error", "balasan": f"Belum ada rekap untuk periode {body.periode}."}

    teks = (
        f"{data['narasi']}\n\nBuka tab **Workforce & Payroll** untuk "
        "rincian per karyawan."
    )

    if data["ada_simulasi"]:
        teks += (
            "\n\nCatatan: sebagian absensi memakai **data simulasi** "
            "untuk keperluan demo."
        )

    return {"status": "sukses", "balasan": teks, "data": data}


# ---------- Performance & Redeployment Agent ----------
# ---------- Performance & Redeployment Agent ----------
# BLOK PENGGANTI: hapus bagian lama dari baris
#   "# ---------- Performance & Redeployment Agent ----------"
# sampai AKHIR file form_api.py, lalu tempel seluruh isi file ini.
import contextlib
import json
import time

pf.init_db()


def _ai_dimatikan():
    """
    Menjalankan Performance dengan LLM Assessment dimatikan sementara.

    Saat meneruskan kompetensi lemah, Performance memanggil
    a4.recommend(...) untuk setiap kompetensi. Tanpa saklar ini,
    setiap panggilan bisa menunggu LLM (puluhan detik). Saklar yang
    dipakai sama dengan penilaian tes di assessment.py
    (ASSESSMENT_PAKAI_AI=1 untuk menyalakan AI kembali).
    """
    atur = getattr(assessment, "_atur_ai", None)

    return atur() if atur else contextlib.nullcontext()


def _aturan_performance():
    """Aturan penilaian yang benar-benar dipakai Performance Agent."""
    return {
        "indikator": [
            {"kunci": kunci, "label": label, "bobot": bobot}
            for kunci, (label, bobot) in pf.INDIKATOR.items()
        ],
        "batas_baik": pf.BATAS_BAIK,
        "batas_cukup": pf.BATAS_CUKUP,
        "batas_aspek_lemah": pf.BATAS_ASPEK_LEMAH,
        "batas_kritis": pf.BATAS_INDIKATOR_KRITIS,
        "min_aspek_lemah": pf.MIN_ASPEK_LEMAH_REDEPLOY,
    }


def _status_indikator(nilai):
    """Tingkat kondisi satu indikator berdasarkan ambang Agent 6."""
    if nilai < pf.BATAS_INDIKATOR_KRITIS:
        return "kritis"

    if nilai < pf.BATAS_ASPEK_LEMAH:
        return "lemah"

    if nilai < pf.BATAS_BAIK:
        return "cukup"

    return "baik"


def _tabel_indikator(indikator):
    """Nilai, bobot, dan kontribusi tiap indikator terhadap skor total."""
    total_bobot = sum(bobot for _, bobot in pf.INDIKATOR.values())
    tabel = []

    for kunci, (label, bobot) in pf.INDIKATOR.items():
        try:
            nilai = float(indikator.get(kunci))
        except (TypeError, ValueError):
            nilai = 0.0

        tabel.append({
            "kunci": kunci,
            "label": label,
            "nilai": nilai,
            "bobot": bobot,
            "kontribusi": round(nilai * bobot / total_bobot, 2),
            "status": _status_indikator(nilai),
        })

    return tabel


def _aturan_penempatan(skor, aspek_lemah):
    """
    Tiga aturan penempatan ulang beserta status terpenuhi atau tidaknya.
    Logikanya sama dengan tool_cek_penempatan pada Agent 6.
    """
    kritis = [
        a["aspek"] for a in aspek_lemah
        if a["nilai"] < pf.BATAS_INDIKATOR_KRITIS
    ]

    return [
        {
            "kode": "skor_rendah",
            "teks": f"Skor kinerja di bawah {pf.BATAS_CUKUP}",
            "terpenuhi": skor < pf.BATAS_CUKUP,
            "detail": f"Skor kinerja {skor:g}",
        },
        {
            "kode": "indikator_kritis",
            "teks": f"Ada indikator di bawah {pf.BATAS_INDIKATOR_KRITIS}",
            "terpenuhi": bool(kritis),
            "detail": ", ".join(kritis) if kritis else "Tidak ada",
        },
        {
            "kode": "banyak_aspek_lemah",
            "teks": (
                f"Minimal {pf.MIN_ASPEK_LEMAH_REDEPLOY} aspek di bawah "
                f"{pf.BATAS_ASPEK_LEMAH}"
            ),
            "terpenuhi": len(aspek_lemah) >= pf.MIN_ASPEK_LEMAH_REDEPLOY,
            "detail": f"{len(aspek_lemah)} aspek di bawah {pf.BATAS_ASPEK_LEMAH}",
        },
    ]


def _handoff_assessment(a):
    """Status pengiriman kompetensi lemah ke Assessment & Training."""
    status = a.get("status")
    diterima = list(a.get("diterima") or [])
    tidak_dikenali = list(a.get("tidak_dikenali") or [])

    if status == "diteruskan":
        pesan = (
            f"{len(diterima)} kompetensi diteruskan ke Assessment & "
            "Training Agent dan menghasilkan rekomendasi pelatihan."
        )

        if tidak_dikenali:
            pesan += (
                f" {len(tidak_dikenali)} lainnya tidak dikenali Assessment."
            )

        hasil = "sent"

    elif status == "tidak_perlu":
        pesan = (
            "Tidak ada kompetensi lemah, jadi tidak ada yang perlu "
            "diteruskan."
        )
        hasil = "not_applicable"

    else:
        pesan = (
            pf.STATUS_ASSESSMENT.get(status)
            or "Belum diteruskan ke Assessment & Training."
        )
        hasil = "failed"

    return {
        "target": "Assessment & Training Agent",
        "status": hasil,
        "status_asli": status,
        "message": pesan,
        "diterima": diterima,
        "tidak_dikenali": tidak_dikenali,
        "rekomendasi": list(a.get("rekomendasi") or []),
        "detail": [],
    }


def _workflow_performance(perlu, handoff):
    """Langkah proses sesuai alur LangGraph Performance Agent."""
    if handoff["status"] == "sent":
        status_handoff = "completed"
    elif handoff["status"] == "not_applicable":
        status_handoff = "waiting"
    else:
        status_handoff = "attention"

    return [
        {"step": 1, "label": "Input divalidasi", "status": "completed"},
        {"step": 2, "label": "Skor berbobot dihitung", "status": "completed"},
        {"step": 3, "label": "Kategori ditentukan", "status": "completed"},
        {"step": 4, "label": "Aspek lemah dicari", "status": "completed"},
        {
            "step": 5,
            "label": "Penempatan ulang dicek",
            "status": "attention" if perlu else "completed",
        },
        {
            "step": 6,
            "label": (
                "Diteruskan ke Assessment"
                if handoff["status"] != "not_applicable"
                else "Assessment (tidak perlu)"
            ),
            "status": status_handoff,
        },
        {"step": 7, "label": "Laporan disimpan", "status": "completed"},
    ]


def _data_performance(h, indikator, kompetensi_input):
    """
    Data terstruktur evaluasi kinerja untuk dashboard frontend.
    Semua angka berasal dari output Performance Agent; kontribusi tiap
    indikator dihitung dari bobot yang sama dengan agent.
    """
    if h.get("status") != "sukses":
        return None

    skor = float(h["skor_kinerja"])
    lemah = list(h.get("aspek_perlu_diperbaiki") or [])
    penempatan = h.get("penempatan_ulang") or {}
    handoff = _handoff_assessment(h.get("diteruskan_ke_assessment") or {})
    perlu = bool(penempatan.get("perlu"))

    return {
        "type": "performance_result",
        "pesan": h.get("pesan"),
        "periode": h["periode"],
        "karyawan": {
            "karyawan_id": h["karyawan_id"],
            "nama": h["nama"],
            "posisi": h["posisi"],
        },
        "skor": skor,
        "kategori": h["kategori"],
        "indikator": _tabel_indikator(indikator),
        "aspek_lemah": lemah,
        "kompetensi_input": list(kompetensi_input or []),
        "penempatan": {
            "perlu": perlu,
            "alasan": list(penempatan.get("alasan") or []),
            "aturan": _aturan_penempatan(skor, lemah),
        },
        "assessment": handoff,
        "aturan": _aturan_performance(),
        "workflow": _workflow_performance(perlu, handoff),
        "catatan": (
            "Hasil ini hanya indikasi untuk ditinjau manusia, bukan "
            "keputusan final. Sistem menandai kebutuhan penempatan ulang "
            "tetapi tidak memilih posisi baru."
        ),
    }


def _balasan_performance(h, data):
    """Balasan chat/form dibuat singkat; rincian ada di tab Performance."""
    if data is None:
        return pf.teks_output(h)

    k = data["karyawan"]
    teks = (
        f"Evaluasi kinerja **{k['nama']}** ({k['karyawan_id']}) periode "
        f"**{data['periode']}** selesai: skor **{data['skor']:g}** "
        f"(kategori **{data['kategori']}**)."
    )

    jumlah_lemah = len(data["aspek_lemah"])

    teks += (
        f"\n\n{jumlah_lemah} aspek berada di bawah "
        f"{pf.BATAS_ASPEK_LEMAH}."
        if jumlah_lemah
        else "\n\nTidak ada aspek di bawah ambang."
    )

    if data["penempatan"]["perlu"]:
        teks += (
            "\n\n**Ditandai perlu penempatan ulang** sebagai indikasi untuk "
            "ditinjau. Sistem tidak memilih posisi baru."
        )
    else:
        teks += "\n\nTidak perlu penempatan ulang."

    a = data["assessment"]

    if a["status"] == "sent":
        teks += (
            f"\n\n{len(a['diterima'])} kompetensi diteruskan ke "
            "**Assessment & Training Agent**."
        )
    elif a["status"] == "failed":
        teks += f"\n\n{a['message']}"

    teks += (
        "\n\nBuka tab **Performance** untuk rincian indikator, alasan, "
        "dan status handoff."
    )

    return teks


def _data_laporan(periode):
    """Data terstruktur laporan seluruh evaluasi pada satu periode."""
    rows = wp.jalankan_sql(
        "SELECT * FROM evaluasi_kinerja WHERE periode=? ORDER BY skor DESC",
        (periode,), ambil=True)

    if not rows:
        return None

    jumlah = {"baik": 0, "cukup": 0, "perlu ditingkatkan": 0}
    karyawan = []

    for r in rows:
        try:
            ind = json.loads(r["indikator"] or "{}")
        except ValueError:
            ind = {}

        jumlah[r["kategori"]] = jumlah.get(r["kategori"], 0) + 1

        karyawan.append({
            "karyawan_id": r["karyawan_id"],
            "nama": r["nama"],
            "posisi": r["posisi"],
            "skor": float(r["skor"]),
            "kategori": r["kategori"],
            "indikator": _tabel_indikator(ind),
            "aspek_lemah": [
                x for x in (r["aspek_lemah"] or "").split(", ") if x
            ],
            "perlu_penempatan_ulang": bool(r["perlu_penempatan_ulang"]),
            "alasan": [
                x for x in (r["alasan_penempatan"] or "").split("; ") if x
            ],
            "status_assessment": r["status_assessment"],
            "status_assessment_teks": pf.STATUS_ASSESSMENT.get(
                r["status_assessment"], r["status_assessment"]),
        })

    skor_semua = [x["skor"] for x in karyawan]

    return {
        "type": "performance_report",
        "periode": periode,
        "ringkasan": {
            "jumlah_karyawan": len(karyawan),
            "baik": jumlah["baik"],
            "cukup": jumlah["cukup"],
            "perlu_ditingkatkan": jumlah["perlu ditingkatkan"],
            "perlu_penempatan_ulang": sum(
                1 for x in karyawan if x["perlu_penempatan_ulang"]),
            "rata_rata_skor": round(sum(skor_semua) / len(skor_semua), 2),
            "skor_tertinggi": max(skor_semua),
            "skor_terendah": min(skor_semua),
        },
        "karyawan": karyawan,
        "aturan": _aturan_performance(),
        "catatan": (
            "Kategori dan penandaan penempatan ulang hanya indikasi untuk "
            "ditinjau manusia, bukan keputusan final."
        ),
    }


class EvaluasiIn(BaseModel):
    karyawan_id: str
    periode: str
    indikator: dict
    kompetensi_lemah: str = ""


@router.post("/performance/evaluasi")
def performance_evaluasi(body: EvaluasiIn):
    k = wp.jalankan_sql("SELECT nama, posisi FROM karyawan WHERE karyawan_id=?", (body.karyawan_id,), ambil=True)
    if not k:
        return {"status": "error", "balasan": "Karyawan belum terdaftar. Tempatkan dulu lewat Workforce & Payroll Agent."}

    kompetensi = [x.strip() for x in body.kompetensi_lemah.split(",") if x.strip()]

    mulai = time.perf_counter()

    with _ai_dimatikan():
        h = pf.jalankan({
            "karyawan_id": body.karyawan_id, "nama": k[0]["nama"], "posisi": k[0]["posisi"], "periode": body.periode,
            "indikator": body.indikator,
            "kompetensi_lemah": kompetensi})

    durasi = round(time.perf_counter() - mulai, 2)

    print(f"[Performance] evaluasi: {durasi:.2f} detik")

    data = _data_performance(h, body.indikator, kompetensi)

    hasil = {
        "status": "sukses" if h.get("status") == "sukses" else "error",
        "balasan": _balasan_performance(h, data),
    }

    if data is not None:
        data["processing_time_seconds"] = durasi
        hasil["data"] = data

    return hasil


class LaporanIn(BaseModel):
    periode: str


@router.post("/performance/laporan")
def performance_laporan(body: LaporanIn):
    try:
        wp.parse_periode(body.periode)
    except ValueError:
        return {"status": "error", "balasan": "Format periode harus YYYY-MM."}

    data = _data_laporan(body.periode)

    if data is None:
        return {"status": "error", "balasan": f"Belum ada evaluasi untuk periode {body.periode}."}

    r = data["ringkasan"]

    teks = (
        f"Laporan evaluasi periode **{data['periode']}**: "
        f"{r['jumlah_karyawan']} karyawan (baik {r['baik']}, "
        f"cukup {r['cukup']}, perlu ditingkatkan "
        f"{r['perlu_ditingkatkan']}). "
        f"{r['perlu_penempatan_ulang']} karyawan ditandai perlu "
        "penempatan ulang.\n\nBuka tab **Performance** untuk rincian "
        "per karyawan."
    )

    return {"status": "sukses", "balasan": teks, "data": data}

# ---------- Payroll: analisis dan rekomendasi AI Agent ----------
# BLOK TAMBAHAN (tidak ada kode lama yang dihapus).
#
# Tempel TEPAT DI ATAS baris komentar
#   "# ---------- Performance & Redeployment Agent ----------"
# yang PERTAMA di backend/form_api.py (sekitar baris 501).
#
# Blok ini membungkus fungsi _data_payroll dan _balasan_payroll yang
# sudah ada, supaya hasil analisis dari Workforce & Payroll Agent
# (field "analisis_agent") ikut dikirim ke website.
# Aman ditempel dua kali: pembungkusan hanya terjadi sekali.

STATUS_KEHADIRAN_PAYROLL = {
    "Optimal": "baik",
    "Perlu Perhatian": "cukup",
    "Kritis": "perlu",
}

MODE_AI_PAYROLL = {
    "llm_openrouter": {
        "label": "Saran disusun LLM",
        "tingkat": "ok",
        "catatan": (
            "Ringkasan saran disusun LLM (OpenRouter) dari fakta yang "
            "dihitung agent. Diagnosa dan daftar langkah tetap dihitung "
            "aturan."
        ),
    },
    "analisis_terstruktur": {
        "label": "Aturan terstruktur (tanpa LLM)",
        "tingkat": "off",
        "catatan": (
            "LLM tidak aktif atau tidak menjawab, sehingga diagnosa dan "
            "saran dibuat dari aturan dan angka hasil perhitungan."
        ),
    },
}


def _data_analisis_payroll(a, data):
    """
    Analisis AI Agent untuk dashboard. None jika agent tidak
    menghasilkan analisis.
    """
    if not a:
        return None

    gaji = (data or {}).get("gaji") or {}
    kehadiran = (data or {}).get("kehadiran") or {}

    status = a.get("status_kehadiran") or "-"
    selisih = float(a.get("selisih_target") or 0)
    target = float(a.get("target_gaji") or 0)
    estimasi = float(gaji.get("estimasi") or 0)
    mode = a.get("mode_ai") or "analisis_terstruktur"

    info_mode = MODE_AI_PAYROLL.get(
        mode, MODE_AI_PAYROLL["analisis_terstruktur"]
    )

    # "selisih_target" dari agent = KEKURANGAN terhadap target.
    # Nilai 0 berarti tidak kurang. Selisih sebenarnya dihitung
    # dari estimasi dikurangi target, supaya tidak ambigu.
    selisih_aktual = estimasi - target

    return {
        "status_kehadiran": status,
        "nada": STATUS_KEHADIRAN_PAYROLL.get(status, "cukup"),
        "persentase_hadir": a.get("persentase_hadir"),
        "target_gaji": target,
        "estimasi_gaji": estimasi,
        "kekurangan_target": max(selisih, 0.0),
        "selisih_aktual": selisih_aktual,
        "memenuhi_target": selisih_aktual >= 0,
        "potongan_absen": float(gaji.get("potongan_absen") or 0),
        "potongan_per_hari": float(gaji.get("potongan_per_hari") or 0),
        "upah_lembur": float(gaji.get("upah_lembur") or 0),
        "hari_absen": int(kehadiran.get("absen") or 0),
        "jam_lembur_dibutuhkan": float(a.get("jam_lembur_dibutuhkan") or 0),
        "estimasi_hari_lembur": int(a.get("estimasi_hari_lembur") or 0),
        "hari_absen_perlu_dikurangi": int(
            a.get("hari_absen_perlu_dikurangi") or 0
        ),
        "sisa_kuota_lembur_bulan": a.get("sisa_kuota_lembur_bulan"),
        "layak_kejar_lembur": bool(a.get("layak_kejar_lembur")),
        "batas_lembur": {
            "per_hari": wp.MAKS_LEMBUR_PER_HARI,
            "per_minggu": wp.MAKS_LEMBUR_PER_MINGGU,
        },
        "diagnosa": a.get("diagnosa") or "",
        "rekomendasi": list(a.get("rekomendasi") or []),
        "ringkasan_saran": a.get("ringkasan_saran") or "",
        "mode_ai": mode,
        "mode_label": info_mode["label"],
        "mode_tingkat": info_mode["tingkat"],
        "mode_catatan": info_mode["catatan"],
    }


def _bungkus_data_payroll(asli):
    def _data_payroll_dengan_analisis(h, aksi, dicatat=None):
        data = asli(h, aksi, dicatat)

        if data is not None:
            data["analisis"] = _data_analisis_payroll(
                h.get("analisis_agent"), data
            )

        return data

    _data_payroll_dengan_analisis._dibungkus_ai = True

    return _data_payroll_dengan_analisis


def _bungkus_balasan_payroll(asli):
    def _balasan_payroll_dengan_analisis(h, data):
        teks = asli(h, data)
        a = (data or {}).get("analisis")

        if not a:
            return teks

        tambahan = f"\n\n**Analisis AI Agent:** {a['diagnosa']}"

        if a["rekomendasi"]:
            tambahan += f"\n\nSaran utama: {a['rekomendasi'][0]}"

        penanda = "\n\nBuka tab **Workforce & Payroll**"

        if penanda in teks:
            return teks.replace(penanda, tambahan + penanda, 1)

        return teks + tambahan

    _balasan_payroll_dengan_analisis._dibungkus_ai = True

    return _balasan_payroll_dengan_analisis


if "_data_payroll" in globals() and "_balasan_payroll" in globals():
    if not getattr(_data_payroll, "_dibungkus_ai", False):
        _data_payroll = _bungkus_data_payroll(_data_payroll)

    if not getattr(_balasan_payroll, "_dibungkus_ai", False):
        _balasan_payroll = _bungkus_balasan_payroll(_balasan_payroll)
else:
    print(
        "[Payroll AI] _data_payroll atau _balasan_payroll tidak "
        "ditemukan di form_api.py. Blok ini dilewati."
    )
# ---------- Payroll: analisis dan rekomendasi AI Agent ----------
# BLOK TAMBAHAN (tidak ada kode lama yang dihapus).
#
# Tempel TEPAT DI ATAS baris komentar
#   "# ---------- Performance & Redeployment Agent ----------"
# yang PERTAMA di backend/form_api.py (sekitar baris 501).
#
# Blok ini membungkus fungsi _data_payroll dan _balasan_payroll yang
# sudah ada, supaya hasil analisis dari Workforce & Payroll Agent
# (field "analisis_agent") ikut dikirim ke website.
# Aman ditempel dua kali: pembungkusan hanya terjadi sekali.

STATUS_KEHADIRAN_PAYROLL = {
    "Optimal": "baik",
    "Perlu Perhatian": "cukup",
    "Kritis": "perlu",
}

MODE_AI_PAYROLL = {
    "llm_openrouter": {
        "label": "Saran disusun LLM",
        "tingkat": "ok",
        "catatan": (
            "Ringkasan saran disusun LLM (OpenRouter) dari fakta yang "
            "dihitung agent. Diagnosa dan daftar langkah tetap dihitung "
            "aturan."
        ),
    },
    "analisis_terstruktur": {
        "label": "Aturan terstruktur (tanpa LLM)",
        "tingkat": "off",
        "catatan": (
            "LLM tidak aktif atau tidak menjawab, sehingga diagnosa dan "
            "saran dibuat dari aturan dan angka hasil perhitungan."
        ),
    },
}


def _data_analisis_payroll(a, data):
    """
    Analisis AI Agent untuk dashboard. None jika agent tidak
    menghasilkan analisis.
    """
    if not a:
        return None

    gaji = (data or {}).get("gaji") or {}
    kehadiran = (data or {}).get("kehadiran") or {}

    status = a.get("status_kehadiran") or "-"
    selisih = float(a.get("selisih_target") or 0)
    target = float(a.get("target_gaji") or 0)
    estimasi = float(gaji.get("estimasi") or 0)
    mode = a.get("mode_ai") or "analisis_terstruktur"

    info_mode = MODE_AI_PAYROLL.get(
        mode, MODE_AI_PAYROLL["analisis_terstruktur"]
    )

    # "selisih_target" dari agent = KEKURANGAN terhadap target.
    # Nilai 0 berarti tidak kurang. Selisih sebenarnya dihitung
    # dari estimasi dikurangi target, supaya tidak ambigu.
    selisih_aktual = estimasi - target

    return {
        "status_kehadiran": status,
        "nada": STATUS_KEHADIRAN_PAYROLL.get(status, "cukup"),
        "persentase_hadir": a.get("persentase_hadir"),
        "target_gaji": target,
        "estimasi_gaji": estimasi,
        "kekurangan_target": max(selisih, 0.0),
        "selisih_aktual": selisih_aktual,
        "memenuhi_target": selisih_aktual >= 0,
        "potongan_absen": float(gaji.get("potongan_absen") or 0),
        "potongan_per_hari": float(gaji.get("potongan_per_hari") or 0),
        "upah_lembur": float(gaji.get("upah_lembur") or 0),
        "hari_absen": int(kehadiran.get("absen") or 0),
        "jam_lembur_dibutuhkan": float(a.get("jam_lembur_dibutuhkan") or 0),
        "estimasi_hari_lembur": int(a.get("estimasi_hari_lembur") or 0),
        "hari_absen_perlu_dikurangi": int(
            a.get("hari_absen_perlu_dikurangi") or 0
        ),
        "sisa_kuota_lembur_bulan": a.get("sisa_kuota_lembur_bulan"),
        "layak_kejar_lembur": bool(a.get("layak_kejar_lembur")),
        "batas_lembur": {
            "per_hari": wp.MAKS_LEMBUR_PER_HARI,
            "per_minggu": wp.MAKS_LEMBUR_PER_MINGGU,
        },
        "diagnosa": a.get("diagnosa") or "",
        "rekomendasi": list(a.get("rekomendasi") or []),
        "ringkasan_saran": a.get("ringkasan_saran") or "",
        "mode_ai": mode,
        "mode_label": info_mode["label"],
        "mode_tingkat": info_mode["tingkat"],
        "mode_catatan": info_mode["catatan"],
    }


def _bungkus_data_payroll(asli):
    def _data_payroll_dengan_analisis(h, aksi, dicatat=None):
        data = asli(h, aksi, dicatat)

        if data is not None:
            data["analisis"] = _data_analisis_payroll(
                h.get("analisis_agent"), data
            )

        return data

    _data_payroll_dengan_analisis._dibungkus_ai = True

    return _data_payroll_dengan_analisis


def _bungkus_balasan_payroll(asli):
    def _balasan_payroll_dengan_analisis(h, data):
        teks = asli(h, data)
        a = (data or {}).get("analisis")

        if not a:
            return teks

        tambahan = f"\n\n**Analisis AI Agent:** {a['diagnosa']}"

        if a["rekomendasi"]:
            tambahan += f"\n\nSaran utama: {a['rekomendasi'][0]}"

        penanda = "\n\nBuka tab **Workforce & Payroll**"

        if penanda in teks:
            return teks.replace(penanda, tambahan + penanda, 1)

        return teks + tambahan

    _balasan_payroll_dengan_analisis._dibungkus_ai = True

    return _balasan_payroll_dengan_analisis


if "_data_payroll" in globals() and "_balasan_payroll" in globals():
    if not getattr(_data_payroll, "_dibungkus_ai", False):
        _data_payroll = _bungkus_data_payroll(_data_payroll)

    if not getattr(_balasan_payroll, "_dibungkus_ai", False):
        _balasan_payroll = _bungkus_balasan_payroll(_balasan_payroll)
else:
    print(
        "[Payroll AI] _data_payroll atau _balasan_payroll tidak "
        "ditemukan di form_api.py. Blok ini dilewati."
    )

# ---------- Performance: rekomendasi AI untuk dashboard ----------
# BLOK TAMBAHAN. Tempel di PALING BAWAH backend/form_api.py
# (setelah semua kode lain, termasuk blok Payroll AI).
#
# TIDAK ADA kode lama yang dihapus. Fungsi bernama sama di bawah ini
# menimpa versi lama saat file dimuat, sehingga route Performance yang
# sudah ada otomatis memakai versi baru.
import json

STATUS_AI = {
    "generated": {
        "label": "Dihasilkan LLM",
        "tingkat": "ok",
        "catatan": (
            "Ringkasan dan rencana perbaikan disusun LLM dan lolos "
            "semua penyaringan."
        ),
    },
    "generated_difilter": {
        "label": "LLM + disaring",
        "tingkat": "warn",
        "catatan": (
            "LLM menjawab, tetapi sebagian isinya dibuang karena "
            "melanggar aturan dan diganti template."
        ),
    },
    "fallback_rule_based": {
        "label": "Template (tanpa LLM)",
        "tingkat": "off",
        "catatan": (
            "LLM tidak dipakai atau tidak menjawab, sehingga ringkasan "
            "dan rencana memakai template dari aturan."
        ),
    },
}

# Rekomendasi kontrak. Nilainya ditentukan aturan skor (bukan LLM).
KONTRAK = {
    "Recommend Renewal Review": {
        "label": "Layak ditinjau untuk perpanjangan",
        "nada": "baik",
        "arti": "Kinerja mendukung pertimbangan perpanjangan kontrak.",
    },
    "Conditional Renewal Review": {
        "label": "Perpanjangan dengan syarat",
        "nada": "cukup",
        "arti": (
            "Perpanjangan perlu disertai evaluasi dan rencana perbaikan."
        ),
    },
    "Further Contract Review Required": {
        "label": "Perlu peninjauan lebih lanjut",
        "nada": "perlu",
        "arti": (
            "Perlu evaluasi lanjutan sebelum HR memutuskan kontrak."
        ),
    },
}

# Teks bawaan Assessment untuk kompetensi yang tidak ada di bank soal.
PENANDA_REKOMENDASI_UMUM = "Latihan terarah dan praktik terukur"


def _aturan_performance():
    """Aturan penilaian yang benar-benar dipakai Performance Agent."""
    return {
        "indikator": [
            {"kunci": kunci, "label": label, "bobot": bobot}
            for kunci, (label, bobot) in pf.INDIKATOR.items()
        ],
        "batas_baik": pf.BATAS_BAIK,
        "batas_cukup": pf.BATAS_CUKUP,
        "batas_aspek_lemah": pf.BATAS_ASPEK_LEMAH,
        "batas_kritis": pf.BATAS_INDIKATOR_KRITIS,
        "min_aspek_lemah": pf.MIN_ASPEK_LEMAH_REDEPLOY,
    }


def _status_indikator(nilai):
    """Tingkat kondisi satu indikator berdasarkan ambang Agent 6."""
    if nilai < pf.BATAS_INDIKATOR_KRITIS:
        return "kritis"

    if nilai < pf.BATAS_ASPEK_LEMAH:
        return "lemah"

    if nilai < pf.BATAS_BAIK:
        return "cukup"

    return "baik"


def _tabel_indikator(indikator):
    """Nilai, bobot, dan kontribusi tiap indikator terhadap skor total."""
    total_bobot = sum(bobot for _, bobot in pf.INDIKATOR.values())
    tabel = []

    for kunci, (label, bobot) in pf.INDIKATOR.items():
        try:
            nilai = float(indikator.get(kunci))
        except (TypeError, ValueError):
            nilai = 0.0

        tabel.append({
            "kunci": kunci,
            "label": label,
            "nilai": nilai,
            "bobot": bobot,
            "kontribusi": round(nilai * bobot / total_bobot, 2),
            "status": _status_indikator(nilai),
        })

    return tabel


def _aturan_penempatan(skor, aspek_lemah):
    """
    Tiga aturan penempatan ulang beserta status terpenuhi atau tidaknya.
    Logikanya sama dengan tool_cek_penempatan pada Agent 6.
    """
    kritis = [
        a["aspek"] for a in aspek_lemah
        if a["nilai"] < pf.BATAS_INDIKATOR_KRITIS
    ]

    return [
        {
            "kode": "skor_rendah",
            "teks": f"Skor kinerja di bawah {pf.BATAS_CUKUP}",
            "terpenuhi": skor < pf.BATAS_CUKUP,
            "detail": f"Skor kinerja {skor:g}",
        },
        {
            "kode": "indikator_kritis",
            "teks": f"Ada indikator di bawah {pf.BATAS_INDIKATOR_KRITIS}",
            "terpenuhi": bool(kritis),
            "detail": ", ".join(kritis) if kritis else "Tidak ada",
        },
        {
            "kode": "banyak_aspek_lemah",
            "teks": (
                f"Minimal {pf.MIN_ASPEK_LEMAH_REDEPLOY} aspek di bawah "
                f"{pf.BATAS_ASPEK_LEMAH}"
            ),
            "terpenuhi": len(aspek_lemah) >= pf.MIN_ASPEK_LEMAH_REDEPLOY,
            "detail": (
                f"{len(aspek_lemah)} aspek di bawah {pf.BATAS_ASPEK_LEMAH}"
            ),
        },
    ]


def _handoff_assessment(a):
    """Status pengiriman kompetensi lemah ke Assessment & Training."""
    status = a.get("status")
    diterima = list(a.get("diterima") or [])
    tidak_dikenali = list(a.get("tidak_dikenali") or [])
    rekomendasi = list(a.get("rekomendasi") or [])

    jumlah_umum = sum(
        1 for teks in rekomendasi if PENANDA_REKOMENDASI_UMUM in str(teks)
    )

    if status == "diteruskan":
        pesan = (
            f"{len(diterima)} kompetensi diteruskan ke Assessment & "
            "Training Agent dan menghasilkan rekomendasi pelatihan."
        )

        if tidak_dikenali:
            pesan += (
                f" {len(tidak_dikenali)} lainnya tidak dikenali Assessment."
            )

        hasil = "sent"

    elif status == "tidak_perlu":
        pesan = (
            "Tidak ada kompetensi lemah, jadi tidak ada yang perlu "
            "diteruskan."
        )
        hasil = "not_applicable"

    else:
        pesan = (
            pf.STATUS_ASSESSMENT.get(status)
            or "Belum diteruskan ke Assessment & Training."
        )

        # Kompetensi yang tidak ada di bank soal bukan kegagalan sistem.
        if status in {"tidak_ada_rekomendasi", "posisi_tanpa_bank_soal"}:
            hasil = "skipped"
        else:
            hasil = "failed"

    return {
        "target": "Assessment & Training Agent",
        "status": hasil,
        "status_asli": status,
        "message": pesan,
        "diterima": diterima,
        "tidak_dikenali": tidak_dikenali,
        "rekomendasi": rekomendasi,
        "jumlah_umum": jumlah_umum,
        "detail": [],
    }


def _data_ai(ai):
    """Rekomendasi AI untuk dashboard. None jika agent belum membuatnya."""
    if not ai:
        return None

    kode = ai.get("contract_recommendation") or ""

    info_kontrak = KONTRAK.get(kode, {
        "label": kode or "Belum tersedia",
        "nada": "cukup",
        "arti": "",
    })

    info_status = STATUS_AI.get(
        ai.get("ai_status"), STATUS_AI["fallback_rule_based"]
    )

    return {
        "ringkasan": ai.get("performance_summary") or "",
        "kontrak": {
            "kode": kode,
            "label": info_kontrak["label"],
            "nada": info_kontrak["nada"],
            "arti": info_kontrak["arti"],
        },
        "alasan": list(ai.get("recommendation_reason") or []),
        "rencana": list(ai.get("improvement_plan") or []),
        "status": ai.get("ai_status"),
        "status_label": info_status["label"],
        "status_tingkat": info_status["tingkat"],
        "status_catatan": info_status["catatan"],
        "bagian_difilter": list(ai.get("bagian_difilter") or []),
    }


def _workflow_performance(perlu, handoff, ai):
    """Langkah proses sesuai alur LangGraph Performance Agent."""
    if handoff["status"] == "sent":
        status_handoff = "completed"
    elif handoff["status"] == "not_applicable":
        status_handoff = "waiting"
    else:
        status_handoff = "attention"

    status_ai = (
        "completed" if ai and ai.get("status") == "generated"
        else "attention"
    )

    return [
        {"step": 1, "label": "Input divalidasi", "status": "completed"},
        {"step": 2, "label": "Skor berbobot dihitung",
         "status": "completed"},
        {"step": 3, "label": "Aspek lemah dan evidence",
         "status": "completed"},
        {
            "step": 4,
            "label": "Penempatan ulang dicek",
            "status": "attention" if perlu else "completed",
        },
        {
            "step": 5,
            "label": "AI menyusun ringkasan dan rencana",
            "status": status_ai,
        },
        {
            "step": 6,
            "label": (
                "Diteruskan ke Assessment"
                if handoff["status"] != "not_applicable"
                else "Assessment (tidak perlu)"
            ),
            "status": status_handoff,
        },
        {"step": 7, "label": "Laporan disimpan", "status": "completed"},
    ]


def _data_performance(h, indikator, kompetensi_input):
    """
    Data terstruktur evaluasi kinerja untuk dashboard frontend.
    Angka berasal dari output Performance Agent; kontribusi tiap
    indikator dihitung dari bobot yang sama dengan agent.
    """
    if h.get("status") != "sukses":
        return None

    skor = float(h["skor_kinerja"])
    lemah = list(h.get("aspek_perlu_diperbaiki") or [])
    penempatan = h.get("penempatan_ulang") or {}
    handoff = _handoff_assessment(h.get("diteruskan_ke_assessment") or {})
    evidence = h.get("performance_evidence") or {}
    ai = _data_ai(h.get("ai_recommendation"))
    perlu = bool(penempatan.get("perlu"))

    return {
        "type": "performance_result",
        "pesan": h.get("pesan"),
        "periode": h["periode"],
        "karyawan": {
            "karyawan_id": h["karyawan_id"],
            "nama": h["nama"],
            "posisi": h["posisi"],
        },
        "skor": skor,
        "kategori": h["kategori"],
        "indikator": _tabel_indikator(indikator),
        "kekuatan": [
            x.get("aspek") for x in (evidence.get("kekuatan") or [])
        ],
        "aspek_lemah": lemah,
        "kompetensi_input": list(kompetensi_input or []),
        "ai": ai,
        "penempatan": {
            "perlu": perlu,
            "alasan": list(penempatan.get("alasan") or []),
            "aturan": _aturan_penempatan(skor, lemah),
        },
        "assessment": handoff,
        "aturan": _aturan_performance(),
        "workflow": _workflow_performance(perlu, handoff, ai),
        "catatan": (
            "Hasil ini hanya indikasi untuk ditinjau manusia, bukan "
            "keputusan final. Rekomendasi kontrak ditentukan aturan "
            "skor; LLM hanya menyusun ringkasan dan rencana perbaikan. "
            "Sistem tidak memilih posisi baru."
        ),
    }


def _balasan_performance(h, data):
    """Balasan chat/form dibuat singkat; rincian ada di tab Performance."""
    if data is None:
        return pf.teks_output(h)

    k = data["karyawan"]
    ai = data.get("ai")

    teks = (
        f"Evaluasi kinerja **{k['nama']}** ({k['karyawan_id']}) periode "
        f"**{data['periode']}** selesai: skor **{data['skor']:g}** "
        f"(kategori **{data['kategori']}**)."
    )

    if ai:
        teks += (
            f"\n\nRekomendasi AI: **{ai['kontrak']['label']}**. "
            "Keputusan kontrak final tetap dilakukan HR."
        )

        if ai["alasan"]:
            teks += f"\n\nAlasan utama: {ai['alasan'][0]}"

        if ai["status"] != "generated":
            teks += (
                "\n\nCatatan: ringkasan dan rencana berstatus "
                f"**{ai['status_label']}**."
            )

    if data["penempatan"]["perlu"]:
        teks += (
            "\n\n**Ditandai perlu penempatan ulang** sebagai indikasi "
            "untuk ditinjau. Sistem tidak memilih posisi baru."
        )

    a = data["assessment"]

    if a["status"] == "sent":
        teks += (
            f"\n\n{len(a['diterima'])} kompetensi diteruskan ke "
            "**Assessment & Training Agent**."
        )
    elif a["status"] in {"failed", "skipped"}:
        teks += f"\n\n{a['message']}"

    teks += (
        "\n\nBuka tab **Performance** untuk rekomendasi, alasan, "
        "evidence, dan rencana perbaikan."
    )

    return teks


def _data_laporan(periode):
    """Data terstruktur laporan seluruh evaluasi pada satu periode."""
    rows = wp.jalankan_sql(
        """
        SELECT
            e.karyawan_id, e.nama, e.posisi, e.indikator, e.skor,
            e.kategori, e.aspek_lemah, e.perlu_penempatan_ulang,
            e.alasan_penempatan, e.status_assessment,
            a.performance_summary, a.contract_recommendation,
            a.recommendation_reason, a.improvement_plan, a.ai_status
        FROM evaluasi_kinerja e
        LEFT JOIN performance_ai_report a
          ON e.karyawan_id = a.karyawan_id AND e.periode = a.periode
        WHERE e.periode=?
        ORDER BY e.skor DESC
        """,
        (periode,), ambil=True)

    if not rows:
        return None

    jumlah = {"baik": 0, "cukup": 0, "perlu ditingkatkan": 0}
    kontrak_jumlah = {}
    karyawan = []

    def baca_json(teks):
        try:
            nilai = json.loads(teks or "[]")
        except ValueError:
            return []

        return nilai if isinstance(nilai, list) else []

    for r in rows:
        try:
            ind = json.loads(r["indikator"] or "{}")
        except ValueError:
            ind = {}

        jumlah[r["kategori"]] = jumlah.get(r["kategori"], 0) + 1

        ai = None

        if r.get("contract_recommendation"):
            ai = _data_ai({
                "performance_summary": r["performance_summary"],
                "contract_recommendation": r["contract_recommendation"],
                "recommendation_reason": baca_json(
                    r["recommendation_reason"]),
                "improvement_plan": baca_json(r["improvement_plan"]),
                "ai_status": r["ai_status"],
            })

            kode = ai["kontrak"]["kode"]
            kontrak_jumlah[kode] = kontrak_jumlah.get(kode, 0) + 1

        karyawan.append({
            "karyawan_id": r["karyawan_id"],
            "nama": r["nama"],
            "posisi": r["posisi"],
            "skor": float(r["skor"]),
            "kategori": r["kategori"],
            "indikator": _tabel_indikator(ind),
            "aspek_lemah": [
                x for x in (r["aspek_lemah"] or "").split(", ") if x
            ],
            "perlu_penempatan_ulang": bool(r["perlu_penempatan_ulang"]),
            "alasan": [
                x for x in (r["alasan_penempatan"] or "").split("; ") if x
            ],
            "ai": ai,
            "status_assessment": r["status_assessment"],
            "status_assessment_teks": pf.STATUS_ASSESSMENT.get(
                r["status_assessment"], r["status_assessment"]),
        })

    skor_semua = [x["skor"] for x in karyawan]

    return {
        "type": "performance_report",
        "periode": periode,
        "ringkasan": {
            "jumlah_karyawan": len(karyawan),
            "baik": jumlah["baik"],
            "cukup": jumlah["cukup"],
            "perlu_ditingkatkan": jumlah["perlu ditingkatkan"],
            "perlu_penempatan_ulang": sum(
                1 for x in karyawan if x["perlu_penempatan_ulang"]),
            "rata_rata_skor": round(sum(skor_semua) / len(skor_semua), 2),
            "skor_tertinggi": max(skor_semua),
            "skor_terendah": min(skor_semua),
            "kontrak": kontrak_jumlah,
        },
        "karyawan": karyawan,
        "aturan": _aturan_performance(),
        "catatan": (
            "Rekomendasi kontrak dan penandaan penempatan ulang hanya "
            "indikasi untuk ditinjau manusia, bukan keputusan final."
        ),
    }