"""Agent 6 - Performance & Redeployment Agent (LangGraph + LangChain).
Fungsi: terima data karyawan + indikator -> skor berbobot -> kategori -> aspek lemah
-> tandai penempatan ulang (tanpa mencari posisi baru) -> teruskan kompetensi lemah ke Assessment & Training -> laporan.
Alur: validasi -> hitung_skor -> kategorikan -> cari_aspek_lemah -> cek_penempatan -> teruskan_assessment -> simpan_laporan -> susun_output
"""
import json
from datetime import datetime
from typing import TypedDict

from langchain_core.tools import tool
from langgraph.graph import END, START, StateGraph

from agents.workforce_payroll import jalankan_sql   # database bersama (config.DB_PATH)

# ---------- Aturan penilaian (asumsi kelompok, ubah di sini bila perlu) ----------
INDIKATOR = {                       # kunci: (label, bobot %)
    "kualitas_kerja": ("Kualitas Kerja", 30),
    "produktivitas": ("Produktivitas", 25),
    "kehadiran": ("Kehadiran & Kedisiplinan", 15),
    "kerja_sama": ("Kerja Sama", 15),
    "inisiatif": ("Inisiatif", 15),
}
BATAS_BAIK = 80                     # skor >= 80  -> baik
BATAS_CUKUP = 60                    # skor 60-79  -> cukup; di bawahnya -> perlu ditingkatkan
BATAS_ASPEK_LEMAH = 60              # indikator < 60 dianggap perlu diperbaiki
BATAS_INDIKATOR_KRITIS = 40         # indikator < 40 memicu penempatan ulang
MIN_ASPEK_LEMAH_REDEPLOY = 3        # >= 3 aspek lemah memicu penempatan ulang


def init_db():
    jalankan_sql("""CREATE TABLE IF NOT EXISTS evaluasi_kinerja (
        karyawan_id TEXT NOT NULL, periode TEXT NOT NULL, nama TEXT, posisi TEXT, indikator TEXT,
        skor REAL, kategori TEXT, aspek_lemah TEXT, perlu_penempatan_ulang INTEGER, alasan_penempatan TEXT,
        status_assessment TEXT, dibuat_pada TEXT, PRIMARY KEY (karyawan_id, periode))""")


# ---------- Tool LangChain ----------
@tool
def tool_hitung_skor(indikator: dict) -> dict:
    """Hitung skor kinerja 0-100 sebagai rata-rata berbobot dari nilai indikator (masing-masing 0-100)."""
    total_bobot = sum(b for _, b in INDIKATOR.values())
    skor = sum(float(indikator[k]) * INDIKATOR[k][1] for k in INDIKATOR) / total_bobot
    return {"skor": round(skor, 2)}


@tool
def tool_kategorikan(skor: float) -> dict:
    """Kelompokkan skor menjadi baik, cukup, atau perlu ditingkatkan."""
    if skor >= BATAS_BAIK:
        return {"kategori": "baik"}
    return {"kategori": "cukup" if skor >= BATAS_CUKUP else "perlu ditingkatkan"}


@tool
def tool_aspek_lemah(indikator: dict) -> dict:
    """Cari indikator dengan nilai di bawah ambang (urut dari yang terendah)."""
    lemah = [{"kunci": k, "aspek": INDIKATOR[k][0], "nilai": float(indikator[k])}
             for k in INDIKATOR if float(indikator[k]) < BATAS_ASPEK_LEMAH]
    return {"aspek_lemah": sorted(lemah, key=lambda x: x["nilai"])}


@tool
def tool_cek_penempatan(skor: float, aspek_lemah: list) -> dict:
    """Tandai kebutuhan penempatan ulang beserta alasannya (tanpa mencari posisi baru)."""
    alasan = []
    if skor < BATAS_CUKUP:
        alasan.append(f"skor kinerja {skor} di bawah {BATAS_CUKUP}")
    kritis = [a["aspek"] for a in aspek_lemah if a["nilai"] < BATAS_INDIKATOR_KRITIS]
    if kritis:
        alasan.append(f"indikator sangat rendah (di bawah {BATAS_INDIKATOR_KRITIS}): " + ", ".join(kritis))
    if len(aspek_lemah) >= MIN_ASPEK_LEMAH_REDEPLOY:
        alasan.append(f"{len(aspek_lemah)} aspek berada di bawah {BATAS_ASPEK_LEMAH}")
    return {"perlu_penempatan_ulang": bool(alasan), "alasan": alasan}


def teruskan_ke_assessment(posisi, kompetensi):
    """Kirim kompetensi lemah ke Assessment & Training (a4.recommend). Hanya melaporkan yang benar-benar terproses."""
    if not kompetensi:
        return {"status": "tidak_perlu", "diterima": [], "tidak_dikenali": [], "rekomendasi": []}
    from agents import assessment
    if not getattr(assessment, "SIAP", False):
        return {"status": "assessment_nonaktif", "diterima": [], "tidak_dikenali": list(kompetensi), "rekomendasi": []}
    a4 = assessment.a4
    pos = a4.canonical(posisi)
    if not pos:
        return {"status": "posisi_tanpa_bank_soal", "diterima": [], "tidak_dikenali": list(kompetensi), "rekomendasi": []}
    diterima, ditolak, rek = [], [], []
    for k in kompetensi:
        try:
            r = a4.recommend(pos, [k], "performance")
            hasil = r.get("rekomendasi", [])
        except Exception:
            hasil = []
        if hasil:
            diterima.append(k)
            rek += [f"{x['kompetensi']}: {x['materi_latihan']}" for x in hasil]
        else:
            ditolak.append(k)
    return {"status": "diteruskan" if diterima else "tidak_ada_rekomendasi",
            "diterima": diterima, "tidak_dikenali": ditolak, "rekomendasi": rek}


# ---------- LangGraph (B.6) ----------
class State(TypedDict, total=False):
    input: dict
    skor: float
    kategori: str
    aspek_lemah: list
    penempatan: dict
    assessment: dict
    output: dict
    error: str


def node_validasi(state: State):
    d = state["input"]
    for f in ("karyawan_id", "nama", "posisi", "periode"):
        if not str(d.get(f, "")).strip():
            return {"error": f"Field wajib belum diisi: {f}"}
    try:
        datetime.strptime(str(d["periode"]).strip(), "%Y-%m")
    except ValueError:
        return {"error": "Format periode harus YYYY-MM."}
    ind = d.get("indikator") or {}
    for k, (label, _) in INDIKATOR.items():
        try:
            v = float(ind[k])
        except (KeyError, TypeError, ValueError):
            return {"error": f"Nilai indikator '{label}' wajib diisi berupa angka."}
        if not 0 <= v <= 100:
            return {"error": f"Nilai indikator '{label}' harus 0-100."}
    return {}


def node_gagal(state: State):
    return {"output": {"status": "gagal", "pesan": state["error"]}}


def node_hitung_skor(state: State):
    return {"skor": tool_hitung_skor.invoke({"indikator": state["input"]["indikator"]})["skor"]}


def node_kategorikan(state: State):
    return {"kategori": tool_kategorikan.invoke({"skor": state["skor"]})["kategori"]}


def node_cari_aspek_lemah(state: State):
    return {"aspek_lemah": tool_aspek_lemah.invoke({"indikator": state["input"]["indikator"]})["aspek_lemah"]}


def node_cek_penempatan(state: State):
    return {"penempatan": tool_cek_penempatan.invoke({"skor": state["skor"], "aspek_lemah": state["aspek_lemah"]})}


def node_teruskan_assessment(state: State):
    d = state["input"]
    kompetensi = [a["aspek"] for a in state["aspek_lemah"]] + list(d.get("kompetensi_lemah") or [])
    kompetensi = list(dict.fromkeys(kompetensi))
    try:
        hasil = teruskan_ke_assessment(str(d["posisi"]).strip(), kompetensi)
    except Exception as e:
        hasil = {"status": "gagal", "pesan": str(e), "diterima": [], "tidak_dikenali": kompetensi, "rekomendasi": []}
    return {"assessment": hasil}


def node_simpan_laporan(state: State):
    d, p = state["input"], state["penempatan"]
    jalankan_sql("INSERT OR REPLACE INTO evaluasi_kinerja VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                 (str(d["karyawan_id"]).strip(), str(d["periode"]).strip(), str(d["nama"]).strip(), str(d["posisi"]).strip(),
                  json.dumps(d["indikator"]), state["skor"], state["kategori"],
                  ", ".join(a["aspek"] for a in state["aspek_lemah"]), int(p["perlu_penempatan_ulang"]),
                  "; ".join(p["alasan"]), state["assessment"]["status"], datetime.now().isoformat(timespec="seconds")))
    return {}


def node_susun_output(state: State):
    d = state["input"]
    return {"output": {
        "status": "sukses", "pesan": f"Evaluasi kinerja periode {d['periode']} berhasil diproses.",
        "karyawan_id": str(d["karyawan_id"]).strip(), "nama": str(d["nama"]).strip(), "posisi": str(d["posisi"]).strip(),
        "periode": str(d["periode"]).strip(), "skor_kinerja": state["skor"], "kategori": state["kategori"],
        "aspek_perlu_diperbaiki": state["aspek_lemah"],
        "penempatan_ulang": {"perlu": state["penempatan"]["perlu_penempatan_ulang"], "alasan": state["penempatan"]["alasan"]},
        "diteruskan_ke_assessment": state["assessment"]}}


def bangun_graph():
    g = StateGraph(State)
    for nama, fn in [("validasi", node_validasi), ("gagal", node_gagal), ("hitung_skor", node_hitung_skor),
                     ("kategorikan", node_kategorikan), ("cari_aspek_lemah", node_cari_aspek_lemah),
                     ("cek_penempatan", node_cek_penempatan), ("teruskan_assessment", node_teruskan_assessment),
                     ("simpan_laporan", node_simpan_laporan), ("susun_output", node_susun_output)]:
        g.add_node(nama, fn)
    g.add_edge(START, "validasi")
    g.add_conditional_edges("validasi", lambda s: "gagal" if s.get("error") else "lanjut",
                            {"lanjut": "hitung_skor", "gagal": "gagal"})
    for a, b in [("hitung_skor", "kategorikan"), ("kategorikan", "cari_aspek_lemah"), ("cari_aspek_lemah", "cek_penempatan"),
                 ("cek_penempatan", "teruskan_assessment"), ("teruskan_assessment", "simpan_laporan"),
                 ("simpan_laporan", "susun_output"), ("susun_output", END), ("gagal", END)]:
        g.add_edge(a, b)
    return g.compile()


_app = bangun_graph()


def jalankan(input: dict) -> dict:
    """Fungsi utama Performance & Redeployment Agent: input B.6 -> laporan evaluasi."""
    try:
        init_db()
        return _app.invoke({"input": input})["output"]
    except Exception as e:
        return {"status": "gagal", "pesan": f"Kesalahan internal: {e}"}


# ---------- Tampilan teks & laporan ----------
STATUS_ASSESSMENT = {
    "diteruskan": "diteruskan ke Assessment & Training",
    "tidak_perlu": "tidak ada kompetensi lemah, tidak ada yang diteruskan",
    "assessment_nonaktif": "BELUM diteruskan: dataset Assessment & Training belum aktif",
    "posisi_tanpa_bank_soal": "BELUM diteruskan: posisi ini belum punya bank soal di Assessment & Training",
    "tidak_ada_rekomendasi": "BELUM diteruskan: Assessment tidak mengenali kompetensi tersebut",
    "gagal": "BELUM diteruskan: terjadi kesalahan di Assessment & Training",
}


def teks_output(h):
    if h.get("status") != "sukses":
        return h.get("pesan", "Gagal diproses.")
    p, a = h["penempatan_ulang"], h["diteruskan_ke_assessment"]
    baris = [h["pesan"], "", f"**{h['nama']}** ({h['karyawan_id']}, {h['posisi']}), periode {h['periode']}",
             f"- Skor kinerja: **{h['skor_kinerja']}** (kategori: **{h['kategori']}**)"]
    if h["aspek_perlu_diperbaiki"]:
        baris.append("- Aspek yang perlu diperbaiki: " + ", ".join(f"{x['aspek']} ({x['nilai']:g})" for x in h["aspek_perlu_diperbaiki"]))
    else:
        baris.append("- Tidak ada aspek di bawah ambang.")
    if p["perlu"]:
        baris.append("- **Ditandai perlu penempatan ulang.** Alasan: " + "; ".join(p["alasan"]) + ". (Pemilihan posisi baru belum dilakukan sistem.)")
    else:
        baris.append("- Tidak perlu penempatan ulang.")
    baris.append("- Assessment & Training: " + STATUS_ASSESSMENT.get(a["status"], a["status"]))
    if a["diterima"]:
        baris.append("  Kompetensi diteruskan: " + ", ".join(a["diterima"]))
    if a["tidak_dikenali"] and a["status"] in ("diteruskan", "tidak_ada_rekomendasi"):
        baris.append("  Belum dikenali Assessment: " + ", ".join(a["tidak_dikenali"]))
    baris += [f"  - {x}" for x in a["rekomendasi"]]
    return "\n".join(baris)


def laporan_periode(periode):
    """Laporan seluruh evaluasi pada satu periode (untuk ditampilkan di frontend)."""
    init_db()
    rows = jalankan_sql("SELECT * FROM evaluasi_kinerja WHERE periode=? ORDER BY skor DESC", (periode,), ambil=True)
    if not rows:
        return f"Belum ada evaluasi untuk periode {periode}."
    n = {"baik": 0, "cukup": 0, "perlu ditingkatkan": 0}
    for r in rows:
        n[r["kategori"]] += 1
    baris = [f"Laporan evaluasi periode {periode}: {len(rows)} karyawan "
             f"(baik {n['baik']}, cukup {n['cukup']}, perlu ditingkatkan {n['perlu ditingkatkan']}).", "", "Per karyawan:"]
    for r in rows:
        s = f"- **{r['nama']}** ({r['karyawan_id']}, {r['posisi']}): skor {r['skor']} - {r['kategori']}"
        if r["aspek_lemah"]:
            s += f"; perbaiki: {r['aspek_lemah']}"
        if r["perlu_penempatan_ulang"]:
            s += "; **perlu penempatan ulang**"
        baris.append(s)
    return "\n".join(baris)