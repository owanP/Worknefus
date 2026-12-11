"""
WORKNEFUS AI
AGENT 6: PERFORMANCE & REDEPLOYMENT

Fungsi:
1. Validasi data karyawan
2. Perhitungan skor kinerja berbobot
3. Identifikasi aspek lemah
4. Analisis kebutuhan redeployment
5. AI Performance Summary
6. AI Contract Review Recommendation
7. AI Decision Explanation
8. Improvement Plan
9. Handoff ke Assessment & Training
10. Penyimpanan dan laporan evaluasi

LangGraph mengatur workflow.
LangChain Tools menjalankan perhitungan.
LLM menghasilkan ringkasan dan rencana perbaikan.

Keputusan kontrak final tetap dilakukan HR.
"""

import json
import os
import re
from datetime import datetime
from typing import TypedDict

from pydantic import BaseModel, Field
from langchain_core.tools import tool
from langgraph.graph import StateGraph, START, END

from agents.workforce_payroll import jalankan_sql


# =========================================================
# KONFIGURASI
# =========================================================

INDIKATOR = {
    "kualitas_kerja": ("Kualitas Kerja", 30),
    "produktivitas": ("Produktivitas", 25),
    "kehadiran": ("Kehadiran & Kedisiplinan", 15),
    "kerja_sama": ("Kerja Sama", 15),
    "inisiatif": ("Inisiatif", 15),
}

BATAS_BAIK = 80
BATAS_CUKUP = 60
BATAS_ASPEK_LEMAH = 60
BATAS_INDIKATOR_KRITIS = 40
MIN_ASPEK_LEMAH_REDEPLOY = 3

# Set PERFORMANCE_PAKAI_AI=0 untuk mematikan LLM sepenuhnya.
PAKAI_AI = os.getenv(
    "PERFORMANCE_PAKAI_AI", "1"
).strip().lower() in {"1", "true", "yes", "ya"}


# =========================================================
# DATABASE
# =========================================================

def init_db():

    jalankan_sql("""
        CREATE TABLE IF NOT EXISTS evaluasi_kinerja (
            karyawan_id TEXT NOT NULL,
            periode TEXT NOT NULL,
            nama TEXT,
            posisi TEXT,
            indikator TEXT,
            skor REAL,
            kategori TEXT,
            aspek_lemah TEXT,
            perlu_penempatan_ulang INTEGER,
            alasan_penempatan TEXT,
            status_assessment TEXT,
            dibuat_pada TEXT,
            PRIMARY KEY (karyawan_id, periode)
        )
    """)

    jalankan_sql("""
        CREATE TABLE IF NOT EXISTS performance_ai_report (
            karyawan_id TEXT NOT NULL,
            periode TEXT NOT NULL,
            performance_summary TEXT,
            contract_recommendation TEXT,
            recommendation_reason TEXT,
            improvement_plan TEXT,
            ai_status TEXT,
            dibuat_pada TEXT,
            PRIMARY KEY (karyawan_id, periode)
        )
    """)


# =========================================================
# LANGCHAIN TOOLS
# =========================================================

@tool
def tool_hitung_skor(indikator: dict) -> dict:
    """Menghitung skor kinerja berdasarkan bobot indikator."""

    total_bobot = sum(
        bobot for _, bobot in INDIKATOR.values()
    )

    skor = sum(
        float(indikator[k]) * INDIKATOR[k][1]
        for k in INDIKATOR
    ) / total_bobot

    return {"skor": round(skor, 2)}


@tool
def tool_kategorikan(skor: float) -> dict:
    """Menentukan kategori kinerja."""

    if skor >= BATAS_BAIK:
        kategori = "baik"

    elif skor >= BATAS_CUKUP:
        kategori = "cukup"

    else:
        kategori = "perlu ditingkatkan"

    return {"kategori": kategori}


@tool
def tool_aspek_lemah(indikator: dict) -> dict:
    """Mengidentifikasi indikator di bawah batas minimum."""

    lemah = []

    for kunci, (nama, _) in INDIKATOR.items():

        nilai = float(indikator[kunci])

        if nilai < BATAS_ASPEK_LEMAH:

            lemah.append({
                "kunci": kunci,
                "aspek": nama,
                "nilai": nilai
            })

    lemah.sort(key=lambda item: item["nilai"])

    return {"aspek_lemah": lemah}


@tool
def tool_cek_penempatan(skor: float, aspek_lemah: list) -> dict:
    """Memeriksa indikasi kebutuhan penempatan ulang."""

    alasan = []

    if skor < BATAS_CUKUP:
        alasan.append(
            f"skor kinerja {skor} di bawah {BATAS_CUKUP}"
        )

    kritis = [
        a["aspek"]
        for a in aspek_lemah
        if a["nilai"] < BATAS_INDIKATOR_KRITIS
    ]

    if kritis:
        alasan.append(
            "indikator sangat rendah "
            f"(di bawah {BATAS_INDIKATOR_KRITIS}): "
            + ", ".join(kritis)
        )

    if len(aspek_lemah) >= MIN_ASPEK_LEMAH_REDEPLOY:
        alasan.append(
            f"{len(aspek_lemah)} aspek berada "
            f"di bawah {BATAS_ASPEK_LEMAH}"
        )

    return {
        "perlu_penempatan_ulang": bool(alasan),
        "alasan": alasan
    }


# =========================================================
# ANALISIS EVIDENCE
# =========================================================

def analisis_evidence(indikator, skor, aspek_lemah):

    kekuatan = []
    kelemahan = []
    kritis = []

    for kunci, (nama, bobot) in INDIKATOR.items():

        nilai = float(indikator[kunci])

        informasi = {
            "aspek": nama,
            "nilai": nilai,
            "bobot": bobot,
            "kontribusi": round(nilai * bobot / 100, 2)
        }

        if nilai >= BATAS_BAIK:
            kekuatan.append(informasi)

        elif nilai < BATAS_INDIKATOR_KRITIS:
            kritis.append(informasi)
            kelemahan.append(informasi)

        elif nilai < BATAS_ASPEK_LEMAH:
            kelemahan.append(informasi)

    return {
        "skor_total": skor,
        "kekuatan": kekuatan,
        "kelemahan": kelemahan,
        "indikator_kritis": kritis,
        "jumlah_aspek_lemah": len(aspek_lemah),
        "batas_cukup": BATAS_CUKUP,
        "batas_baik": BATAS_BAIK,
        "batas_kritis": BATAS_INDIKATOR_KRITIS
    }


# =========================================================
# OUTPUT AI TERSTRUKTUR
# =========================================================

class AIRecommendation(BaseModel):

    performance_summary: str = Field(
        description="Ringkasan kinerja berdasarkan data."
    )

    contract_recommendation: str = Field(
        description=(
            "Rekomendasi awal peninjauan kontrak, "
            "bukan keputusan final."
        )
    )

    recommendation_reason: list[str] = Field(
        description="Alasan yang didukung evidence."
    )

    improvement_plan: list[str] = Field(
        description="Tindakan perbaikan yang disarankan."
    )


# =========================================================
# REKOMENDASI DASAR (BATAS AMAN, DARI ATURAN SKOR)
# =========================================================

def rekomendasi_dasar(skor, evidence):
    """
    Menentukan rekomendasi kontrak dari aturan skor.

    LLM hanya boleh menyusun ringkasan dan rencana perbaikan.
    LLM tidak boleh mengubah rekomendasi ini.
    """

    if skor >= BATAS_BAIK:
        rekomendasi = "Recommend Renewal Review"

    elif skor >= BATAS_CUKUP:
        rekomendasi = "Conditional Renewal Review"

    else:
        rekomendasi = "Further Contract Review Required"

    alasan = []

    if skor < BATAS_CUKUP:
        alasan.append(
            f"Skor {skor} berada di bawah "
            f"batas cukup {BATAS_CUKUP}."
        )

    elif skor < BATAS_BAIK:
        alasan.append(
            f"Skor {skor} berada pada kategori cukup."
        )

    else:
        alasan.append(
            f"Skor {skor} memenuhi kategori baik."
        )

    for item in evidence["indikator_kritis"]:
        alasan.append(
            f"{item['aspek']} bernilai "
            f"{item['nilai']:g}, di bawah "
            f"batas kritis {BATAS_INDIKATOR_KRITIS}."
        )

    for item in evidence["kelemahan"]:
        if item not in evidence["indikator_kritis"]:
            alasan.append(
                f"{item['aspek']} bernilai "
                f"{item['nilai']:g}, di bawah "
                f"batas {BATAS_ASPEK_LEMAH}."
            )

    return {
        "contract_recommendation": rekomendasi,
        "recommendation_reason": alasan
    }


# =========================================================
# PENYARING KELUARAN LLM
# =========================================================

KATA_TERLARANG = (
    "sanksi", "pemecatan", "memecat", "phk", "pengakhiran kontrak",
    "mengakhiri kontrak", "penurunan kompensasi", "pemotongan gaji",
    "potong gaji", "dipecat", "diberhentikan", "pemutusan",
    "tidak diperpanjang", "tidak akan diperpanjang",
    "tidak perlu diperpanjang", "kontrak ditolak",
    "menolak perpanjangan", "tolak perpanjangan",
)


def mengandung_kata_terlarang(teks):
    t = str(teks).lower()
    return any(k in t for k in KATA_TERLARANG)


def skor_muncul(teks, skor):
    """Ringkasan harus menyebut skor yang benar."""
    t = str(teks)
    kandidat = {
        f"{skor:g}",
        f"{skor:g}".replace(".", ","),
        f"{skor:.2f}",
        f"{skor:.2f}".replace(".", ","),
    }
    return any(k in t for k in kandidat)


def salah_baca_persen(teks):
    """Nilai indikator adalah skor 0-100, bukan persentase atau jumlah hari."""
    t = str(teks).lower()
    return bool(
        re.search(r"kehadiran[^.]{0,40}\d+\s*%|\d+\s*hari dari", t)
    )


def bersihkan_ai(
    ringkasan, rencana, skor, ringkasan_cadangan, rencana_cadangan
):

    ringkasan = str(ringkasan or "").strip()
    ditolak = []

    if (
        not ringkasan
        or mengandung_kata_terlarang(ringkasan)
        or not skor_muncul(ringkasan, skor)
        or salah_baca_persen(ringkasan)
    ):
        ditolak.append("ringkasan")
        ringkasan = ringkasan_cadangan

    rencana_aman = [
        str(x).strip()
        for x in (rencana or [])
        if isinstance(x, str) and x.strip()
        and not mengandung_kata_terlarang(x)
    ]

    if len(rencana_aman) < len(rencana or []):
        ditolak.append("rencana")

    if not rencana_aman:
        rencana_aman = rencana_cadangan

    return ringkasan, rencana_aman, ditolak


# =========================================================
# AI ANALYSIS
# =========================================================

def generate_ai_recommendation(
    nama,
    posisi,
    periode,
    skor,
    kategori,
    indikator,
    evidence,
    penempatan
):

    dasar = rekomendasi_dasar(skor, evidence)

    ringkasan_fallback = (
        f"{nama} memperoleh skor kinerja {skor} "
        f"pada periode {periode}, dengan kategori "
        f"{kategori}. "
        f"Terdapat {evidence['jumlah_aspek_lemah']} "
        "aspek yang perlu diperbaiki."
    )

    rencana_fallback = [
        "Verifikasi penyebab indikator kinerja yang rendah.",
        "Susun rencana perbaikan bersama karyawan.",
        "Berikan pembinaan atau pelatihan yang relevan.",
        "Lakukan evaluasi ulang pada periode berikutnya."
    ]

    fallback = {
        "performance_summary": ringkasan_fallback,
        "contract_recommendation":
            dasar["contract_recommendation"],
        "recommendation_reason":
            dasar["recommendation_reason"],
        "improvement_plan": rencana_fallback,
        "ai_status": "fallback_rule_based",
        "bagian_difilter": []
    }

    if not PAKAI_AI:
        return fallback

    try:

        from llm import tanya_llm

        konteks = {
            "nama": nama,
            "posisi": posisi,
            "periode": periode,
            "skor": skor,
            "kategori": kategori,
            "indikator": indikator,
            "evidence": evidence,
            "redeployment": penempatan,
            "rekomendasi_awal":
                dasar["contract_recommendation"]
        }

        prompt = f"""
Kamu adalah AI Performance Analysis Assistant
pada sistem Worknefus AI.

Tugas:
1. Analisis kondisi kinerja karyawan.
2. Buat ringkasan kinerja yang spesifik.
3. Sarankan tindakan perbaikan yang relevan.

DATA TERSTRUKTUR:
{json.dumps(konteks, ensure_ascii=False)}

CARA MEMBACA DATA:
- Setiap indikator adalah SKOR 0-100, bukan persentase
  dan bukan jumlah hari.
- Contoh benar: "Kehadiran bernilai 35 dari 100".
- Contoh salah: "kehadiran 35%" atau "35 hari dari 100".

ATURAN WAJIB:
- Sebut skor total ({skor}) pada ringkasan.
- Gunakan hanya informasi yang tersedia.
- Jangan mengarang riwayat karyawan.
- Jangan mengarang informasi kontrak.
- Jangan menyatakan kontrak diperpanjang atau ditolak.
- Jangan mengubah skor atau kategori.
- Jangan menyebut sanksi, pemecatan, PHK,
  pengakhiran kontrak, atau pemotongan gaji.
- Jika penyebab masalah belum diketahui,
  sarankan verifikasi oleh HR.
- Jangan menganggap semua ketidakhadiran
  sebagai pelanggaran.
- Gunakan bahasa Indonesia profesional.

Isi:
performance_summary: 2-3 kalimat.
contract_recommendation: tulis
"{dasar["contract_recommendation"]}" saja.
recommendation_reason: boleh dikosongkan.
improvement_plan: 3-5 tindakan pembinaan.
"""

        hasil = tanya_llm(AIRecommendation, prompt)

        if hasil is None:
            return fallback

        if hasattr(hasil, "model_dump"):
            hasil = hasil.model_dump()

        if not isinstance(hasil, dict):
            return fallback

        summary = str(
            hasil.get("performance_summary") or ""
        ).strip()

        rencana_ai = hasil.get("improvement_plan") or []

        ringkasan_final, rencana_final, ditolak = bersihkan_ai(
            summary,
            rencana_ai,
            skor,
            ringkasan_fallback,
            rencana_fallback
        )

        # Jika ringkasan dan rencana sama-sama ditolak,
        # tidak ada yang berasal dari LLM.
        if (
            "ringkasan" in ditolak
            and rencana_final == rencana_fallback
        ):
            status = "fallback_rule_based"

        elif ditolak:
            status = "generated_difilter"

        else:
            status = "generated"

        return {
            "performance_summary": ringkasan_final,
            "contract_recommendation":
                dasar["contract_recommendation"],
            "recommendation_reason":
                dasar["recommendation_reason"],
            "improvement_plan": rencana_final,
            "ai_status": status,
            "bagian_difilter": ditolak
        }

    except Exception as error:

        print("[Performance AI] Fallback:", str(error))

        return fallback


# =========================================================
# HANDOFF KE ASSESSMENT
# =========================================================

def teruskan_ke_assessment(posisi, kompetensi):

    if not kompetensi:

        return {
            "status": "tidak_perlu",
            "diterima": [],
            "tidak_dikenali": [],
            "rekomendasi": []
        }

    from agents import assessment

    if not getattr(assessment, "SIAP", False):

        return {
            "status": "assessment_nonaktif",
            "diterima": [],
            "tidak_dikenali": list(kompetensi),
            "rekomendasi": []
        }

    a4 = assessment.a4

    pos = a4.canonical(posisi)

    if not pos:

        return {
            "status": "posisi_tanpa_bank_soal",
            "diterima": [],
            "tidak_dikenali": list(kompetensi),
            "rekomendasi": []
        }

    diterima = []
    ditolak = []
    rekomendasi = []

    for item_kompetensi in kompetensi:

        try:

            # use_llm=False agar tidak ada panggilan LLM berulang.
            hasil = a4.recommend(
                pos,
                [item_kompetensi],
                "performance",
                use_llm=False
            )

            daftar = hasil.get("rekomendasi", [])

        except Exception:
            daftar = []

        if daftar:

            diterima.append(item_kompetensi)

            rekomendasi.extend([
                f"{item['kompetensi']}: "
                f"{item['materi_latihan']}"
                for item in daftar
            ])

        else:
            ditolak.append(item_kompetensi)

    return {
        "status":
            "diteruskan" if diterima else "tidak_ada_rekomendasi",
        "diterima": diterima,
        "tidak_dikenali": ditolak,
        "rekomendasi": rekomendasi
    }


# =========================================================
# LANGGRAPH STATE
# =========================================================

class PerformanceState(TypedDict, total=False):

    input: dict

    skor: float
    kategori: str

    aspek_lemah: list
    penempatan: dict

    evidence: dict
    ai_recommendation: dict

    assessment: dict

    output: dict
    error: str


# =========================================================
# LANGGRAPH NODES
# =========================================================

def node_validasi(state):

    data = state["input"]

    for field in ("karyawan_id", "nama", "posisi", "periode"):

        if not str(data.get(field, "")).strip():

            return {
                "error": f"Field wajib belum diisi: {field}"
            }

    try:
        datetime.strptime(str(data["periode"]).strip(), "%Y-%m")

    except ValueError:
        return {"error": "Format periode harus YYYY-MM."}

    indikator = data.get("indikator") or {}

    for kunci, (label, _) in INDIKATOR.items():

        try:
            nilai = float(indikator[kunci])

        except (KeyError, TypeError, ValueError):

            return {
                "error":
                    f"Nilai indikator '{label}' "
                    "wajib diisi berupa angka."
            }

        if not 0 <= nilai <= 100:

            return {
                "error":
                    f"Nilai indikator '{label}' harus 0-100."
            }

    return {}


def node_gagal(state):

    return {
        "output": {
            "status": "gagal",
            "pesan": state["error"]
        }
    }


def node_hitung_skor(state):

    hasil = tool_hitung_skor.invoke({
        "indikator": state["input"]["indikator"]
    })

    return {"skor": hasil["skor"]}


def node_kategorikan(state):

    hasil = tool_kategorikan.invoke({"skor": state["skor"]})

    return {"kategori": hasil["kategori"]}


def node_cari_aspek_lemah(state):

    hasil = tool_aspek_lemah.invoke({
        "indikator": state["input"]["indikator"]
    })

    return {"aspek_lemah": hasil["aspek_lemah"]}


def node_cek_penempatan(state):

    hasil = tool_cek_penempatan.invoke({
        "skor": state["skor"],
        "aspek_lemah": state["aspek_lemah"]
    })

    return {"penempatan": hasil}


def node_analisis_evidence(state):

    hasil = analisis_evidence(
        state["input"]["indikator"],
        state["skor"],
        state["aspek_lemah"]
    )

    return {"evidence": hasil}


def node_ai_recommendation(state):

    data = state["input"]

    hasil = generate_ai_recommendation(
        nama=str(data["nama"]).strip(),
        posisi=str(data["posisi"]).strip(),
        periode=str(data["periode"]).strip(),
        skor=state["skor"],
        kategori=state["kategori"],
        indikator=data["indikator"],
        evidence=state["evidence"],
        penempatan=state["penempatan"]
    )

    return {"ai_recommendation": hasil}


def node_teruskan_assessment(state):

    data = state["input"]

    kompetensi = [a["aspek"] for a in state["aspek_lemah"]]

    kompetensi.extend(data.get("kompetensi_lemah") or [])

    kompetensi = list(dict.fromkeys(kompetensi))

    try:

        hasil = teruskan_ke_assessment(
            str(data["posisi"]).strip(),
            kompetensi
        )

    except Exception as error:

        hasil = {
            "status": "gagal",
            "pesan": str(error),
            "diterima": [],
            "tidak_dikenali": kompetensi,
            "rekomendasi": []
        }

    return {"assessment": hasil}


def node_simpan_laporan(state):

    data = state["input"]
    penempatan = state["penempatan"]
    ai = state["ai_recommendation"]

    sekarang = datetime.now().isoformat(timespec="seconds")

    jalankan_sql(
        """
        INSERT OR REPLACE INTO evaluasi_kinerja
        VALUES (?,?,?,?,?,?,?,?,?,?,?,?)
        """,
        (
            str(data["karyawan_id"]).strip(),
            str(data["periode"]).strip(),
            str(data["nama"]).strip(),
            str(data["posisi"]).strip(),

            json.dumps(data["indikator"]),

            state["skor"],
            state["kategori"],

            ", ".join(a["aspek"] for a in state["aspek_lemah"]),

            int(penempatan["perlu_penempatan_ulang"]),

            "; ".join(penempatan["alasan"]),

            state["assessment"]["status"],
            sekarang
        )
    )

    jalankan_sql(
        """
        INSERT OR REPLACE INTO performance_ai_report
        VALUES (?,?,?,?,?,?,?,?)
        """,
        (
            str(data["karyawan_id"]).strip(),
            str(data["periode"]).strip(),

            ai["performance_summary"],
            ai["contract_recommendation"],

            json.dumps(
                ai["recommendation_reason"], ensure_ascii=False
            ),

            json.dumps(
                ai["improvement_plan"], ensure_ascii=False
            ),

            ai["ai_status"],
            sekarang
        )
    )

    return {}


def node_susun_output(state):

    data = state["input"]

    return {
        "output": {

            "status": "sukses",

            "pesan":
                f"Evaluasi kinerja periode "
                f"{str(data['periode']).strip()} "
                "berhasil diproses.",

            "karyawan_id": str(data["karyawan_id"]).strip(),
            "nama": str(data["nama"]).strip(),
            "posisi": str(data["posisi"]).strip(),
            "periode": str(data["periode"]).strip(),

            "skor_kinerja": state["skor"],
            "kategori": state["kategori"],

            "aspek_perlu_diperbaiki": state["aspek_lemah"],

            "penempatan_ulang": {
                "perlu":
                    state["penempatan"]["perlu_penempatan_ulang"],
                "alasan": state["penempatan"]["alasan"]
            },

            "performance_evidence": state["evidence"],
            "ai_recommendation": state["ai_recommendation"],

            "diteruskan_ke_assessment": state["assessment"]
        }
    }


# =========================================================
# LANGGRAPH WORKFLOW
# =========================================================

def bangun_graph():

    graph = StateGraph(PerformanceState)

    graph.add_node("validasi", node_validasi)
    graph.add_node("gagal", node_gagal)
    graph.add_node("hitung_skor", node_hitung_skor)
    graph.add_node("kategorikan", node_kategorikan)
    graph.add_node("cari_aspek_lemah", node_cari_aspek_lemah)
    graph.add_node("cek_penempatan", node_cek_penempatan)
    graph.add_node("analisis_evidence", node_analisis_evidence)
    graph.add_node("ai_recommendation", node_ai_recommendation)
    graph.add_node("teruskan_assessment", node_teruskan_assessment)
    graph.add_node("simpan_laporan", node_simpan_laporan)
    graph.add_node("susun_output", node_susun_output)

    graph.add_edge(START, "validasi")

    graph.add_conditional_edges(
        "validasi",
        lambda state: "gagal" if state.get("error") else "lanjut",
        {
            "lanjut": "hitung_skor",
            "gagal": "gagal"
        }
    )

    graph.add_edge("hitung_skor", "kategorikan")
    graph.add_edge("kategorikan", "cari_aspek_lemah")
    graph.add_edge("cari_aspek_lemah", "cek_penempatan")
    graph.add_edge("cek_penempatan", "analisis_evidence")
    graph.add_edge("analisis_evidence", "ai_recommendation")
    graph.add_edge("ai_recommendation", "teruskan_assessment")
    graph.add_edge("teruskan_assessment", "simpan_laporan")
    graph.add_edge("simpan_laporan", "susun_output")
    graph.add_edge("susun_output", END)
    graph.add_edge("gagal", END)

    return graph.compile()


_app = bangun_graph()


# =========================================================
# JALANKAN AGENT
# =========================================================

def jalankan(input: dict) -> dict:

    try:

        init_db()

        hasil = _app.invoke({"input": input})

        return hasil["output"]

    except Exception as error:

        return {
            "status": "gagal",
            "pesan": f"Kesalahan internal: {error}"
        }


# =========================================================
# STATUS ASSESSMENT
# =========================================================

STATUS_ASSESSMENT = {

    "diteruskan":
        "diteruskan ke Assessment & Training",

    "tidak_perlu":
        "tidak ada kompetensi lemah, tidak ada yang diteruskan",

    "assessment_nonaktif":
        "BELUM diteruskan: dataset Assessment & Training "
        "belum aktif",

    "posisi_tanpa_bank_soal":
        "BELUM diteruskan: posisi ini belum punya bank soal "
        "di Assessment & Training",

    "tidak_ada_rekomendasi":
        "BELUM diteruskan: Assessment tidak mengenali "
        "kompetensi tersebut",

    "gagal":
        "BELUM diteruskan: terjadi kesalahan di "
        "Assessment & Training"
}


# =========================================================
# OUTPUT TEKS
# =========================================================

def teks_output(hasil):

    if hasil.get("status") != "sukses":
        return hasil.get("pesan", "Evaluasi gagal.")

    ai = hasil.get("ai_recommendation", {})

    alasan = ai.get("recommendation_reason", [])
    rencana = ai.get("improvement_plan", [])

    baris = [
        f"**Performance Evaluation: {hasil['nama']}**",
        "",
        f"Skor kinerja: **{hasil['skor_kinerja']}**",
        f"Kategori: **{hasil['kategori']}**",
        "",
        "**AI Performance Summary**",
        ai.get("performance_summary", "-"),
        "",
        "**AI Contract Recommendation**",
        ai.get("contract_recommendation", "-"),
        "",
        "**Why This Recommendation?**"
    ]

    baris.extend(f"- {item}" for item in alasan)

    baris.extend(["", "**Recommended Improvement Plan**"])

    baris.extend(f"- {item}" for item in rencana)

    baris.extend([
        "",
        "**Catatan:** Rekomendasi merupakan dukungan "
        "keputusan. Keputusan kontrak final tetap "
        "dilakukan HR."
    ])

    return "\n".join(baris)


# =========================================================
# LAPORAN PERIODE
# =========================================================

def laporan_periode(periode):

    init_db()

    rows = jalankan_sql(
        """
        SELECT
            e.*,
            a.performance_summary,
            a.contract_recommendation,
            a.recommendation_reason,
            a.improvement_plan,
            a.ai_status
        FROM evaluasi_kinerja e
        LEFT JOIN performance_ai_report a
          ON e.karyawan_id = a.karyawan_id
         AND e.periode = a.periode
        WHERE e.periode=?
        ORDER BY e.skor DESC
        """,
        (periode,),
        ambil=True
    )

    if not rows:
        return f"Belum ada evaluasi untuk periode {periode}."

    baris = [f"**Laporan Kinerja {periode}**", ""]

    for item in rows:

        baris.extend([
            f"**{item['nama']}**",
            f"Skor: {item['skor']}",
            f"Kategori: {item['kategori']}",
            "Rekomendasi kontrak: "
            + str(
                item.get("contract_recommendation")
                or "Belum tersedia"
            ),
            ""
        ])

    return "\n".join(baris)


# =========================================================
# TAMBAHAN: PENYARING BAHASA KELUARAN LLM
# Tempel di PALING BAWAH backend/agents/performance.py.
# Tidak ada kode lama yang dihapus. Fungsi bersihkan_ai di bawah
# membungkus versi lama; generate_ai_recommendation otomatis
# memakai versi baru karena memanggilnya lewat nama global.
# Jawaban LLM yang berbahasa Inggris diganti template Indonesia.
# =========================================================

KATA_INGGRIS = {
    "the", "and", "of", "to", "with", "his", "her", "their", "is", "are",
    "was", "were", "for", "this", "that", "by", "from", "has", "have",
    "achieved", "placing", "category", "strongest", "respectively",
    "enroll", "attend", "seek", "strengthen", "enhance", "increase",
    "set", "clear", "using", "through", "while", "within",
}

KATA_INDONESIA = {
    "yang", "dan", "dengan", "pada", "untuk", "dari", "di", "ke", "ini",
    "itu", "adalah", "karena", "sebagai", "atau", "dalam", "oleh", "bagi",
    "tidak", "sudah", "perlu", "lakukan", "susun", "berikan", "verifikasi",
    "kehadiran", "kinerja", "skor", "karyawan", "periode", "nilai",
    "berada", "menjadi", "terhadap", "sebelum", "bersama", "secara",
    "agar", "serta", "masih", "kategori", "rencana", "evaluasi",
}


def terlihat_bahasa_inggris(teks):
    """True jika teks lebih banyak memuat kata Inggris daripada Indonesia."""
    kata = re.findall(r"[a-zA-Z]+", str(teks).lower())

    if len(kata) < 4:
        return False

    inggris = sum(1 for k in kata if k in KATA_INGGRIS)
    indonesia = sum(1 for k in kata if k in KATA_INDONESIA)

    return inggris >= 2 and inggris > indonesia


_bersihkan_ai_asli = bersihkan_ai


def bersihkan_ai(
    ringkasan, rencana, skor, ringkasan_cadangan, rencana_cadangan
):
    """Penyaring lama + penyaring bahasa (harus Indonesia)."""
    ditolak = []

    if terlihat_bahasa_inggris(ringkasan):
        ringkasan = ""

    rencana_ok = []

    for item in (rencana or []):
        if isinstance(item, str) and terlihat_bahasa_inggris(item):
            continue

        rencana_ok.append(item)

    bahasa_membuang_rencana = len(rencana_ok) < len(rencana or [])

    ringkasan_final, rencana_final, ditolak = _bersihkan_ai_asli(
        ringkasan,
        rencana_ok,
        skor,
        ringkasan_cadangan,
        rencana_cadangan
    )

    ditolak = list(ditolak)

    if bahasa_membuang_rencana and "rencana" not in ditolak:
        ditolak.append("rencana")

    return ringkasan_final, rencana_final, ditolak
