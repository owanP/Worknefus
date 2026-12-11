"""Supervisor / Router (LangGraph): mengarahkan permintaan ke enam agent Worknefus."""

import re
from typing import TypedDict, Literal, Optional

from pydantic import BaseModel
from langgraph.graph import StateGraph, START, END

from llm import tanya_llm
from agents.customer_support import jalankan_customer_support
from agents.recruitment import proses_rekrutmen
from agents.scheduling import jalankan_agent as jalankan_scheduling
from agents import assessment
from datetime import date
from agents import workforce_payroll as wp, performance as pf


# =====================================
# IDENTITAS AGENT
# =====================================

NAMA_AGENT = {
    "customer_support": "Customer Support Agent",
    "recruitment": "Recruitment Agent",
    "scheduling": "Scheduling Agent",
    "assessment": "Assessment & Training Agent",
    "workforce_payroll": "Workforce & Payroll Agent",
    "performance": "Performance & Redeployment Agent",
    "di_luar_cakupan": "Supervisor Agent",
}

PENOLAKAN = (
    "Maaf, pertanyaan tersebut berada di luar cakupan Worknefus AI. "
    "Saya melayani kebutuhan perusahaan dan pencari kerja, rekrutmen, "
    "penjadwalan, assessment dan pelatihan, pengelolaan karyawan dan payroll, "
    "serta evaluasi kinerja dan penempatan ulang."
)


# =====================================
# PENYIMPANAN STATUS PER SESI
# =====================================

SESI: dict[str, dict] = {}


class Klasifikasi(BaseModel):
    agen: Literal[
        "customer_support",
        "recruitment",
        "scheduling",
        "assessment",
        "workforce_payroll",
        "performance",
        "di_luar_cakupan",
    ]


class RouterState(TypedDict, total=False):
    session_id: str
    pesan: str
    agent_hint: str
    agen: str
    balasan: str
    status: str
    data: dict


# =====================================
# DETEKSI PERMINTAAN
# =====================================

def klasifikasi_kata_kunci(teks: str) -> Optional[str]:
    """
    Mengidentifikasi agent berdasarkan kata kunci.
    Urutan pemeriksaan dibuat untuk mengurangi salah routing.
    """

    t = teks.lower().strip()

    # 1. Permintaan penjadwalan secara eksplisit
    # Didahulukan agar "jadwalkan tes" tidak dianggap sebagai tes assessment.
    if re.search(
        r"\b(jadwalkan|buatkan jadwal|buat jadwal|atur jadwal|"
        r"reschedule|ubah jadwal|geser jadwal|cek jadwal|"
        r"waktu kosong|waktu tersedia)\b",
        t
    ):
        return "scheduling"

    # 2. Workforce & Payroll
    if re.search(
        r"\b(absen|absensi|kehadiran|jam masuk|jam pulang|"
        r"lembur|payroll|penggajian|gaji|slip gaji|"
        r"rekap gaji|rekap absensi|data karyawan|"
        r"tempatkan karyawan|penempatan karyawan|"
        r"karyawan baru|daftar karyawan)\b",
        t
    ):
        return "workforce_payroll"

    # 3. Performance & Redeployment
    if re.search(
        r"\b(evaluasi kinerja|penilaian kinerja|performa karyawan|"
        r"kinerja karyawan|skor kinerja|indikator kinerja|"
        r"penempatan ulang|redeployment|kompetensi lemah|"
        r"laporan kinerja|hasil evaluasi karyawan)\b",
        t
    ):
        return "performance"

    # 4. Assessment & Training
    if re.search(
        r"\b(assessment|asesmen|tes kompetensi|uji kompetensi|"
        r"mulai tes|ikut tes|hasil tes|hasil assessment|"
        r"rekomendasi pelatihan|rekomendasi training|"
        r"materi pelatihan|soal tes|jawaban tes)\b",
        t
    ):
        return "assessment"

    # 5. Scheduling untuk aktivitas tanpa kata kerja jadwal eksplisit
    if re.search(
        r"\b(wawancara|interview|onboarding|orientasi|"
        r"jadwal|penjadwalan|pelatihan|training)\b",
        t
    ):
        return "scheduling"

    # 6. Recruitment
    if (
        re.search(
            r"\b(shortlist|rekrutmen|recruitment|"
            r"peringkat kandidat|ranking kandidat|"
            r"skor kandidat|kandidat terbaik|"
            r"analisis cv|seleksi kandidat|"
            r"proses seleksi|cocok untuk posisi)\b",
            t
        )
        or re.search(r"\bjob[\s-]*\d+\b", t)
    ):
        return "recruitment"

    # 7. Customer Support
    if re.search(
        r"\b(halo|hai|hi|selamat|permisi|bantuan|layanan|"
        r"lowongan|melamar|lamar|daftar|mendaftar|"
        r"pendaftaran|perusahaan|butuh tenaga kerja|"
        r"membutuhkan tenaga kerja|kualifikasi|"
        r"pencari kerja|informasi pekerjaan|"
        r"cara mendaftar|registrasi)\b",
        t
    ):
        return "customer_support"

    return None


def mirip_pertanyaan_luar(teks: str) -> bool:
    """Mendeteksi pertanyaan umum ketika sesi agent sedang menunggu jawaban."""

    t = teks.strip().lower()

    return (
        "?" in t
        or bool(
            re.match(
                r"(siapa|apa|kapan|dimana|di mana|bagaimana|"
                r"berapa|mengapa|kenapa)\b",
                t
            )
        )
    )


def pesan_batal(teks: str) -> bool:
    """Mendeteksi pembatalan proses yang sedang berlangsung."""

    return bool(
        re.search(
            r"\b(batal|batalkan|cancel|hentikan|stop)\b",
            teks.lower()
        )
    )


# =====================================
# NODE KLASIFIKASI
# =====================================

def node_klasifikasi(state: RouterState):
    session_id = state["session_id"]
    pesan = state["pesan"]

    sesi = SESI.setdefault(session_id, {})

    # Cari maksud pesan terlebih dahulu.
    agen = klasifikasi_kata_kunci(pesan)

    # Jika sedang ada proses yang menunggu jawaban:
    # - Jawaban lanjutan tetap masuk ke agent sebelumnya.
    # - Permintaan baru yang jelas dapat berpindah agent.
    if sesi.get("aktif"):

        aktif = sesi["aktif"]

        # Pembatalan tetap dikirim ke agent yang sedang aktif
        # agar proses internalnya dapat dibersihkan.
        if pesan_batal(pesan):
            return {"agen": aktif}

        # Jika pesan memiliki maksud agent lain yang jelas,
        # izinkan pengguna berpindah agent.
        if agen and agen != aktif:
            return {"agen": agen}

        # Jika tidak ada maksud baru, lanjutkan proses sebelumnya.
        if not agen:
            return {"agen": aktif}

    # Gunakan hasil deteksi kata kunci.
    if agen:
        return {"agen": agen}

    # Jika tidak dikenali, minta LLM mengklasifikasikan
    # ke seluruh enam agent.
    h = tanya_llm(
        Klasifikasi,
        (
            "Kamu adalah router untuk aplikasi Worknefus, "
            "sistem penyaluran dan pengelolaan tenaga kerja.\n\n"

            "Pilih tepat satu kategori berdasarkan maksud pesan:\n"
            "- customer_support: pendaftaran perusahaan, kebutuhan tenaga kerja, "
            "pendaftaran pencari kerja, informasi layanan.\n"
            "- recruitment: analisis CV, pencarian kandidat, shortlist, "
            "seleksi dan pencocokan kandidat dengan pekerjaan.\n"
            "- scheduling: penjadwalan wawancara, tes, onboarding, "
            "pelatihan, dan evaluasi.\n"
            "- assessment: tes kompetensi, pengerjaan tes, hasil tes, "
            "dan rekomendasi pelatihan.\n"
            "- workforce_payroll: data karyawan, absensi, jam kerja, "
            "lembur, penggajian dan rekap payroll.\n"
            "- performance: evaluasi kinerja, penilaian karyawan, "
            "analisis performa dan penempatan ulang.\n"
            "- di_luar_cakupan: pertanyaan yang tidak berhubungan "
            "dengan fungsi Worknefus.\n\n"

            "Jangan memilih agent hanya berdasarkan satu kata. "
            "Perhatikan tujuan utama pesan pengguna.\n\n"
            f"Pesan pengguna: {pesan}"
        )
    )

    if h and h.agen in NAMA_AGENT:
        return {"agen": h.agen}

    return {"agen": "di_luar_cakupan"}


def rute(state: RouterState):
    return state["agen"]


# =====================================
# CUSTOMER SUPPORT AGENT
# =====================================

def node_customer_support(state: RouterState):
    sesi = SESI[state["session_id"]]

    h = jalankan_customer_support(
        state["session_id"],
        state["pesan"]
    )

    status = h.get("status", "selesai")

    sesi["aktif"] = (
        "customer_support"
        if status == "perlu_informasi"
        else None
    )

    if h.get("record_tipe") == "job_order":
        sesi["job_id"] = h.get("record_id")

    elif h.get("record_tipe") == "kandidat":
        sesi["kandidat_id"] = h.get("record_id")

    return {
        "balasan": h.get("balasan", "Tidak ada respons."),
        "status": status,
        "data": h,
    }


# =====================================
# RECRUITMENT AGENT
# =====================================

def node_recruitment(state: RouterState):
    sesi = SESI[state["session_id"]]

    m = re.search(
        r"job[\s-]*(\d+)",
        state["pesan"],
        re.I
    )

    job_id = (
        int(m.group(1))
        if m
        else sesi.get("job_id")
    )

    if not job_id:
        return {
            "balasan": (
                "Job order yang mana? "
                "Contoh: **proses rekrutmen JOB-1**."
            ),
            "status": "perlu_informasi",
        }

    h = proses_rekrutmen(job_id)

    return {
        "balasan": h.get("balasan", "Tidak ada respons."),
        "status": h.get("status", "selesai"),
        "data": h,
    }


# =====================================
# SCHEDULING AGENT
# =====================================

def node_scheduling(state: RouterState):
    sesi = SESI[state["session_id"]]

    h = jalankan_scheduling(
        state["pesan"],
        thread_id=f"sch-{state['session_id']}"
    )

    status = h.get("status", "")

    masih_berlanjut = (
        status in (
            "perlu_informasi",
            "menunggu_persetujuan"
        )
        or (
            status == "bentrok"
            and bool(h.get("alternatif_waktu"))
        )
    )

    sesi["aktif"] = (
        "scheduling"
        if masih_berlanjut
        else None
    )

    # Jika jadwal tes berhasil disimpan,
    # teruskan informasi jadwal ke Assessment Agent.
    if status == "tersimpan":
        try:
            assessment.kirim_jadwal_tes(h)
        except Exception as e:
            print(
                "Integrasi Scheduling ke Assessment gagal:",
                str(e)
            )

    return {
        "balasan": h.get("pesan", "Tidak ada respons."),
        "status": status,
        "data": h,
    }


# =====================================
# ASSESSMENT & TRAINING AGENT
# =====================================

def node_assessment(state: RouterState):
    sesi = SESI[state["session_id"]]

    h = assessment.jawab_assessment(
        state["session_id"],
        state["pesan"]
    )

    status = h.get("status", "selesai")

    sesi["aktif"] = (
        "assessment"
        if status == "menunggu_jawaban"
        else None
    )

    return {
        "balasan": h.get("balasan", "Tidak ada respons."),
        "status": status,
        "data": h,
    }


# =====================================
# WORKFORCE & PAYROLL AGENT
# =====================================

# =====================================
# JAWABAN BERBASIS DATA (PAYROLL & PERFORMANCE)
# =====================================

def _periode_dari_pesan(t: str):
    m = re.search(r"\b(20\d{2})-(0[1-9]|1[0-2])\b", t)
    if m:
        return m.group(0)

    hari_ini = date.today()
    if "bulan ini" in t:
        return hari_ini.strftime("%Y-%m")
    if "bulan lalu" in t:
        if hari_ini.month > 1:
            return f"{hari_ini.year}-{hari_ini.month - 1:02d}"
        return f"{hari_ini.year - 1}-12"
    return None


def _karyawan_disebut(t: str):
    hasil = []
    for k in wp.daftar_karyawan():
        pola = r"\b" + re.escape(k["nama"].lower()) + r"\b"
        if re.search(pola, t) or k["karyawan_id"].lower() in t:
            hasil.append(k)
    return hasil


def jawab_data_payroll(pesan: str):
    """Jawaban dari database, atau None bila pesan bukan permintaan data."""
    t = pesan.lower()
    try:
        periode = _periode_dari_pesan(t)
        disebut = _karyawan_disebut(t)

        kata_rekap = ("rekap", "gaji", "lembur", "absen", "hadir",
                      "jam kerja", "laporan", "ringkasan")

        if periode and any(k in t for k in kata_rekap):
            rows = wp.ambil_rekap(periode)
            if disebut:
                ids = {k["karyawan_id"] for k in disebut}
                rows = [r for r in rows if r["karyawan_id"] in ids]
            if not rows:
                return (f"Belum ada rekap untuk periode {periode}. "
                        "Catat absensi lewat form di sebelah kiri terlebih dahulu.")
            baris = [f"Rekap periode **{periode}**:"]
            baris += [
                f"- **{r['nama']}** ({r['karyawan_id']}, {r['posisi']}): "
                f"hadir {r['jumlah_hadir']}, absen {r['jumlah_absen']}, "
                f"jam kerja {r['jam_kerja']} (lembur {r['jam_lembur']}), "
                f"estimasi {wp.rp(r['estimasi_gaji'])}"
                for r in rows
            ]
            return "\n".join(baris)

        daftar = ("daftar karyawan", "siapa saja", "berapa karyawan",
                  "jumlah karyawan", "data karyawan")
        if any(k in t for k in daftar) or disebut:
            karyawan = disebut or wp.daftar_karyawan()
            if not karyawan:
                return "Belum ada karyawan terdaftar. Gunakan form **Tempatkan karyawan** di sebelah kiri."
            baris = [f"Ada **{len(karyawan)}** karyawan:"]
            baris += [
                f"- **{k['nama']}** ({k['karyawan_id']}): {k['posisi']}, "
                f"{k['lokasi_kerja']}, mulai {k['tanggal_mulai']}, "
                f"gaji pokok {wp.rp(k['gaji_pokok'])}"
                for k in karyawan
            ]
            return "\n".join(baris)
    except Exception:
        return None
    return None


def jawab_data_performance(pesan: str):
    t = pesan.lower()
    try:
        periode = _periode_dari_pesan(t)
        disebut = _karyawan_disebut(t)

        if periode and any(k in t for k in ("laporan", "rekap", "seluruh", "semua")):
            return pf.laporan_periode(periode)

        if any(k in t for k in ("penempatan ulang", "dipindah", "redeploy", "pindah posisi")):
            sql = ("SELECT nama, karyawan_id, posisi, periode, skor, alasan_penempatan "
                   "FROM evaluasi_kinerja WHERE perlu_penempatan_ulang=1")
            par = ()
            if periode:
                sql += " AND periode=?"
                par = (periode,)
            rows = wp.jalankan_sql(sql + " ORDER BY periode DESC, skor", par, ambil=True)
            if not rows:
                return "Belum ada karyawan yang ditandai perlu penempatan ulang" + (
                    f" pada periode {periode}." if periode else ".")
            baris = ["Karyawan yang ditandai perlu penempatan ulang:"]
            baris += [
                f"- **{r['nama']}** ({r['karyawan_id']}, {r['posisi']}), periode {r['periode']}, "
                f"skor {r['skor']}. Alasan: {r['alasan_penempatan']}"
                for r in rows
            ]
            return "\n".join(baris)

        if disebut:
            baris = []
            for k in disebut:
                rows = wp.jalankan_sql(
                    "SELECT periode, skor, kategori, aspek_lemah, perlu_penempatan_ulang "
                    "FROM evaluasi_kinerja WHERE karyawan_id=? ORDER BY periode DESC LIMIT 3",
                    (k["karyawan_id"],), ambil=True)
                if not rows:
                    baris.append(f"**{k['nama']}** ({k['karyawan_id']}) belum pernah dievaluasi.")
                    continue
                baris.append(f"Evaluasi terbaru **{k['nama']}** ({k['karyawan_id']}):")
                for r in rows:
                    s = f"- {r['periode']}: skor {r['skor']} - {r['kategori']}"
                    if r["aspek_lemah"]:
                        s += f"; perbaiki: {r['aspek_lemah']}"
                    if r["perlu_penempatan_ulang"]:
                        s += "; **perlu penempatan ulang**"
                    baris.append(s)
            return "\n".join(baris)
    except Exception:
        return None
    return None


def node_workforce_help(state: RouterState):
    t = state["pesan"].lower()

    jawaban = jawab_data_payroll(state["pesan"])
    if jawaban:
        return {"balasan": jawaban, "status": "sukses"}

    if any(k in t for k in (
        "absen",
        "absensi",
        "kehadiran",
        "jam masuk",
        "jam pulang"
    )):
        balasan = (
            "Untuk mencatat kehadiran, buka form **Catat absensi** "
            "di sebelah kiri. Pilih karyawan, tanggal, status hadir/absen, "
            "lalu isi jam masuk dan jam pulang jika hadir. "
            "Kirim form untuk menyimpan absensi dan memperbarui "
            "perhitungan jam kerja."
        )

    elif any(k in t for k in (
        "rekap",
        "laporan",
        "ringkasan"
    )):
        balasan = (
            "Untuk melihat rekap, buka form **Rekap periode**, "
            "pilih bulan yang ingin dilihat, lalu tekan **Lihat rekap**. "
            "Rekap menampilkan ringkasan kehadiran, jam kerja, "
            "lembur, dan estimasi gaji per karyawan."
        )

    elif any(k in t for k in (
        "gaji",
        "payroll",
        "penempatan",
        "tempatkan",
        "karyawan baru"
    )):
        balasan = (
            "Untuk mendaftarkan penempatan karyawan, gunakan form "
            "**Tempatkan karyawan**. Pilih kandidat dan job order "
            "yang tersedia, isi tanggal mulai kerja, lalu periode gaji "
            "jika diperlukan. Sistem akan menyimpan data karyawan "
            "dan menghitung estimasi gaji berdasarkan aturan "
            "dan asumsi proyek."
        )

    else:
        balasan = (
            "Workforce & Payroll Agent membantu tiga proses melalui "
            "form di sebelah kiri:\n"
            "1. **Tempatkan karyawan** — pilih kandidat, job order, "
            "dan tanggal mulai kerja.\n"
            "2. **Catat absensi** — pilih karyawan, tanggal, status "
            "kehadiran, serta jam masuk/pulang.\n"
            "3. **Rekap periode** — pilih bulan untuk melihat "
            "kehadiran, jam kerja, lembur, dan estimasi gaji.\n\n"
            "Chat ini membantu menjelaskan langkahnya. Untuk "
            "menyimpan atau menghitung data, kirim form yang sesuai."
        )

    return {
        "balasan": balasan,
        "status": "panduan",
    }


# =====================================
# PERFORMANCE & REDEPLOYMENT AGENT
# =====================================

def node_performance_help(state: RouterState):
    t = state["pesan"].lower()

    jawaban = jawab_data_performance(state["pesan"])
    if jawaban:
        return {"balasan": jawaban, "status": "sukses"}

    if any(k in t for k in (
        "laporan",
        "rekap",
        "seluruh",
        "semua karyawan"
    )):
        balasan = (
            "Untuk melihat laporan evaluasi, gunakan form "
            "**Laporan periode** di sebelah kiri. Pilih periode "
            "dalam format YYYY-MM, lalu tekan tombol laporan. "
            "Sistem menampilkan jumlah karyawan per kategori "
            "dan ringkasan skor masing-masing karyawan."
        )

    elif any(k in t for k in (
        "nilai",
        "indikator",
        "skor",
        "evaluasi",
        "performa",
        "kinerja"
    )):
        balasan = (
            "Untuk melakukan evaluasi, gunakan form "
            "**Evaluasi karyawan**. Pilih karyawan dan periode, "
            "kemudian isi lima indikator dengan nilai 1–100:\n"
            "- Kualitas kerja (30%)\n"
            "- Produktivitas (25%)\n"
            "- Kehadiran dan kedisiplinan (15%)\n"
            "- Kerja sama (15%)\n"
            "- Inisiatif (15%)\n\n"
            "Kompetensi teknis yang lemah boleh diisi secara opsional "
            "dan dipisahkan dengan koma. Tekan **Hitung evaluasi** "
            "untuk memperoleh skor, kategori, aspek yang perlu "
            "diperbaiki, dan penandaan kebutuhan penempatan ulang."
        )

    else:
        balasan = (
            "Performance & Redeployment Agent digunakan untuk dua "
            "proses melalui form di sebelah kiri:\n"
            "1. **Evaluasi karyawan** — menilai lima indikator "
            "kinerja dengan skala 1–100 dan melihat hasil evaluasi.\n"
            "2. **Laporan periode** — melihat ringkasan hasil "
            "evaluasi pada bulan tertentu.\n\n"
            "Hasil dapat menunjukkan kategori kinerja, aspek yang "
            "perlu diperbaiki, dan apakah karyawan ditandai perlu "
            "penempatan ulang. Sistem belum memilih posisi baru "
            "secara otomatis. Untuk memproses evaluasi, kirim form."
        )

    return {
        "balasan": balasan,
        "status": "panduan",
    }


# =====================================
# PENOLAKAN DI LUAR CAKUPAN
# =====================================

def node_tolak(state: RouterState):
    teks = PENOLAKAN

    if SESI.get(state["session_id"], {}).get("aktif"):
        teks += (
            "\n\nProses sebelumnya masih menunggu jawaban. "
            "Kamu dapat melanjutkannya atau mengetik **batal**."
        )

    return {
        "balasan": teks,
        "status": "di_luar_cakupan",
    }


# =====================================
# MEMBANGUN LANGGRAPH
# =====================================

def bangun_graph():
    g = StateGraph(RouterState)

    g.add_node("klasifikasi", node_klasifikasi)
    g.add_node("customer_support", node_customer_support)
    g.add_node("recruitment", node_recruitment)
    g.add_node("scheduling", node_scheduling)
    g.add_node("assessment", node_assessment)
    g.add_node("workforce_payroll", node_workforce_help)
    g.add_node("performance", node_performance_help)
    g.add_node("di_luar_cakupan", node_tolak)

    g.add_edge(START, "klasifikasi")

    g.add_conditional_edges(
        "klasifikasi",
        rute,
        [
            "customer_support",
            "recruitment",
            "scheduling",
            "assessment",
            "workforce_payroll",
            "performance",
            "di_luar_cakupan",
        ]
    )

    for nama in (
        "customer_support",
        "recruitment",
        "scheduling",
        "assessment",
        "workforce_payroll",
        "performance",
        "di_luar_cakupan",
    ):
        g.add_edge(nama, END)

    return g.compile()


_app = bangun_graph()


# =====================================
# FUNGSI UTAMA YANG DIPANGGIL API
# =====================================

def jawab_cs(session_id: str, pesan: str) -> dict:
    SESI.setdefault(session_id, {})
    h = node_customer_support({"session_id": session_id, "pesan": pesan})
    return {**h, "agent": NAMA_AGENT["customer_support"]}


def jawab(
    session_id: str,
    pesan: str,
    agent_hint: str | None = None
) -> dict:

    # Chat khusus Customer Support: tidak lewat Supervisor.
    if agent_hint == NAMA_AGENT["customer_support"]:
        return jawab_cs(session_id, pesan)

    h = _app.invoke({
        "session_id": session_id,
        "pesan": pesan,
        "agent_hint": "",
    })

    agen = h.get("agen", "di_luar_cakupan")

    hasil = {
        "balasan": h.get("balasan", "Tidak ada respons."),
        "agent": NAMA_AGENT.get(agen, "Supervisor Agent"),
        "status": h.get("status", "selesai"),
    }

    # Data terstruktur dikirim agar frontend dapat
    # menampilkan detail hasil pada tab agent.
    if h.get("data") is not None:
        hasil["data"] = h["data"]

    return hasil