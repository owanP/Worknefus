"""Agent 1 - Customer Support: AI agent berbasis LLM dengan tool calling (LangGraph).

Chat:  agent (LLM) <-> tools, sampai LLM memberi jawaban akhir.
LLM yang memahami pesan, memutuskan pertanyaan berikutnya, dan memilih tool.
Bagian di bawah "KHUSUS FORMULIR" hanya validasi form, dipakai form_api.py.
"""
import re
from typing import TypedDict

from langchain_core.messages import HumanMessage, SystemMessage, ToolMessage
from langchain_core.tools import tool
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import StateGraph, MessagesState, START
from langgraph.prebuilt import ToolNode, tools_condition

from database import koneksi_db
from llm import get_llm

WAJIB = {
    "perusahaan": [
        "nama_perusahaan",
        "posisi",
        "jumlah",
        "kualifikasi",
        "lokasi",
        "kontak"
    ],
    "pencari_kerja": [
        "nama",
        "kontak",
        "bidang_minat",
        "pendidikan",
        "pengalaman_tahun",
        "keterampilan"
    ],
}
TABEL = {"perusahaan": "job_orders", "pencari_kerja": "candidates"}

KATA_TIDAK_VALID = {
    "asdf", "qwerty", "test", "testing", "contoh",
    "tidak ada", "belum tahu", "xxx", "abc", "null",
    "none", "kosong", "123", "12345"
}

def teks_masuk_akal(value, min_panjang=2):
    """Memastikan teks bukan angka, simbol, atau input asal."""
    if not isinstance(value, str):
        return False

    teks = value.strip().lower()

    if len(teks) < min_panjang or len(teks) > 200:
        return False

    if teks in KATA_TIDAK_VALID:
        return False

    # Harus mengandung huruf
    if not re.search(r"[a-zA-Z]", teks):
        return False

    # Menolak karakter berulang seperti aaaaa
    if re.fullmatch(r"(.)\1{4,}", teks):
        return False

    return True


def validasi_data(jenis, data):
    """Validasi kewajaran seluruh data sebelum masuk database."""

    for field in WAJIB[jenis]:
        nilai = data.get(field)

        if nilai is None or not str(nilai).strip():
            return f"{field}: data tidak boleh kosong."

        # Validasi jumlah tenaga kerja
        if field == "jumlah":
            if isinstance(nilai, bool):
                return "Jumlah harus berupa angka bulat."

            try:
                angka = int(nilai)
            except (ValueError, TypeError):
                return "Jumlah harus berupa angka, bukan teks."

            if str(nilai).strip() != str(angka):
                return "Jumlah harus berupa angka bulat tanpa tambahan teks."

            if not 1 <= angka <= 1000:
                return "Jumlah tenaga kerja harus antara 1-1000."

            data[field] = angka
            continue

        # Validasi kontak
        if field == "kontak":
            if not cari_kontak(str(nilai)):
                return "Kontak harus berupa email atau nomor HP yang valid."
            continue

        # Validasi nama
        if field == "nama":
            if not teks_masuk_akal(nilai):
                return "Nama harus berupa nama orang yang valid."

            if len(nilai.split()) > 5 or re.search(r"\d", nilai):
                return "Nama tidak boleh mengandung angka atau terlalu banyak kata."

            continue

        # Validasi nama perusahaan
        if field == "nama_perusahaan":
            if not teks_masuk_akal(nilai):
                return "Nama perusahaan tidak valid."

            continue

        # Validasi lokasi
        if field == "lokasi":
            if not teks_masuk_akal(nilai):
                return "Lokasi harus berupa nama tempat atau wilayah."

            if re.fullmatch(r"[\d\s.,/-]+", nilai):
                return "Lokasi tidak boleh hanya berupa angka."

            continue

        # Validasi posisi pekerjaan
        if field == "posisi":
            if not teks_masuk_akal(nilai):
                return "Posisi harus berupa nama pekerjaan."

            continue

        # Validasi kualifikasi
        if field == "kualifikasi":
            if not teks_masuk_akal(nilai, min_panjang=8):
                return "Kualifikasi harus menjelaskan persyaratan pekerjaan."

            continue

        # Validasi bidang minat
        if field == "bidang_minat":
            if not teks_masuk_akal(nilai):
                return "Bidang minat harus berupa bidang pekerjaan yang jelas."

            continue

        # Validasi pendidikan
        if field == "pendidikan":
            pendidikan_valid = [
                "sd", "smp", "sma", "smk", "d1", "d2",
                "d3", "d4", "s1", "s2", "s3",
                "sarjana", "magister", "doktor"
            ]

            if not teks_masuk_akal(nilai):
                return "Pendidikan harus diisi dengan jenjang pendidikan."

            if not any(
                re.search(rf"\b{p}\b", nilai.lower())
                for p in pendidikan_valid
            ):
                return "Pendidikan harus mencantumkan jenjang yang valid."

            continue

        # Validasi pengalaman kerja
        if field == "pengalaman_tahun":
            if isinstance(nilai, bool) or not str(nilai).isdigit():
                return "Pengalaman harus berupa angka tahun."

            if not 0 <= int(nilai) <= 60:
                return "Pengalaman harus antara 0-60 tahun."

            data[field] = int(nilai)
            continue

        # Validasi keterampilan
        if field == "keterampilan":
            if not teks_masuk_akal(nilai, min_panjang=3):
                return "Keterampilan harus diisi dengan kemampuan yang jelas."

            continue
            return None

PROMPT = """Kamu adalah Customer Support Agent Worknefus, layanan penyaluran tenaga kerja.
Berbicaralah dalam bahasa pengguna, ramah dan ringkas.

Tugasmu:
- Perusahaan yang butuh tenaga kerja: kumpulkan nama perusahaan, posisi, jumlah,
  kualifikasi, lokasi, dan kontak (email atau nomor HP).
- Pencari kerja: kumpulkan nama, kontak, dan bidang minat. Setelah terdaftar,
  minta mereka mengunggah CV (PDF).
- Jawab pertanyaan tentang layanan dan lowongan yang tersedia.
- Jangan mendaftarkan kandidat jika masih ada satu saja
  informasi yang belum lengkap.
- Setelah semua informasi terkumpul, tampilkan ringkasan
  dan tunggu persetujuan kandidat sebelum menyimpan.
- Setelah berhasil terdaftar, minta kandidat mengunggah CV PDF.


Aturan:
- Ambil semua informasi yang sudah disebut; jangan menanyakannya lagi.
- Tanyakan langsung seluruh informasi yang dibutuhkan
- Tanyakan yang masih kurang, satu atau dua hal sekaligus.
- Jangan mengarang data. Jika isian tidak masuk akal, minta penjelasan.
- Sebelum menyimpan, tampilkan ringkasan dan tunggu persetujuan pengguna.
- Data dianggap tersimpan hanya jika tool melaporkan berhasil.
- Untuk lowongan, pakai tool lihat_lowongan.
- Chat ini bisa mengubah atau menghapus data, menjadwalkan, atau mengurus jika belum tersimpan
  gaji dan penilaian. Arahkan pengguna ke menu agent terkait.
- Tolak dengan sopan topik di luar layanan Worknefus.
- Jangan mendaftarkan kandidat jika masih ada satu saja
  informasi yang belum lengkap.
- Setelah semua informasi terkumpul, tampilkan ringkasan
  dan tunggu persetujuan kandidat sebelum menyimpan.
- Setelah berhasil terdaftar, minta kandidat mengunggah CV PDF.
"""


def cari_kontak(teks):
    m = re.search(r"[\w.+-]+@[\w-]+\.[\w.]+", teks) or re.search(
        r"(?:\+62|62|0)8\d{7,12}", teks.replace(" ", "").replace("-", ""))
    return m.group(0) if m else None


def _simpan(jenis, data):
    kolom = WAJIB[jenis]
    with koneksi_db() as conn:
        cur = conn.execute(
            f"INSERT INTO {TABEL[jenis]}({','.join(kolom)}) VALUES({','.join('?' * len(kolom))})",
            [data[k] for k in kolom])
        return cur.lastrowid

def _simpan_dari_chat(jenis, data):
    """Validasi data dari LLM sebelum menyimpan."""

    error = validasi_data(jenis, data)

    if error:
        return f"GAGAL: {error}", None

    kontak = cari_kontak(str(data["kontak"]))

    if not kontak:
        return "GAGAL: kontak tidak valid.", None

    data["kontak"] = kontak

    syarat = " AND ".join(f"{k}=?" for k in WAJIB[jenis])

    with koneksi_db() as conn:
        lama = conn.execute(
            f"SELECT id FROM {TABEL[jenis]} WHERE {syarat}",
            [data[k] for k in WAJIB[jenis]]
        ).fetchone()

    rid = lama["id"] if lama else _simpan(jenis, data)

    tipe, kode = (
        ("job_order", f"JOB-{rid}")
        if jenis == "perusahaan"
        else ("kandidat", f"K-{rid}")
    )

    return (
        f"BERHASIL: tersimpan sebagai {kode}.",
        {"record_id": rid, "record_tipe": tipe}
    )

# ---------- Tools ----------
@tool(response_format="content_and_artifact")
def simpan_lowongan(
    nama_perusahaan: str,
    posisi: str,
    jumlah: int,
    kualifikasi: str,
    lokasi: str,
    kontak: str
):
    """Simpan kebutuhan tenaga kerja setelah persetujuan pengguna."""

    return _simpan_dari_chat("perusahaan", {
        "nama_perusahaan": nama_perusahaan,
        "posisi": posisi,
        "jumlah": jumlah,
        "kualifikasi": kualifikasi,
        "lokasi": lokasi,
        "kontak": kontak
    })



@tool(response_format="content_and_artifact")
def daftar_pencari_kerja(
    nama: str,
    kontak: str,
    bidang_minat: str,
    pendidikan: str,
    pengalaman_tahun: int,
    keterampilan: str
):
    """Daftarkan kandidat setelah pengguna menyetujui ringkasan."""

    return _simpan_dari_chat("pencari_kerja", {
        "nama": nama,
        "kontak": kontak,
        "bidang_minat": bidang_minat,
        "pendidikan": pendidikan,
        "pengalaman_tahun": pengalaman_tahun,
        "keterampilan": keterampilan
    })

@tool
def lihat_lowongan(kata_kunci: str = "") -> str:
    """Lihat lowongan, bisa disaring dengan kata kunci posisi atau lokasi."""
    pola = f"%{kata_kunci}%"
    with koneksi_db() as conn:
        rows = conn.execute(
            "SELECT id,posisi,jumlah,kualifikasi,lokasi FROM job_orders "
            "WHERE posisi LIKE ? OR lokasi LIKE ? ORDER BY id DESC LIMIT 10",
            (pola, pola)).fetchall()
    return str([dict(r) for r in rows]) if rows else "Tidak ada lowongan yang cocok."


TOOLS = [simpan_lowongan, daftar_pencari_kerja, lihat_lowongan]


# ---------- Graph agent ----------
def node_agent(state: MessagesState):
    llm = get_llm().bind_tools(TOOLS)
    return {"messages": [llm.invoke([SystemMessage(content=PROMPT), *state["messages"]])]}


def bangun_graph():
    g = StateGraph(MessagesState)
    g.add_node("agent", node_agent)
    g.add_node("tools", ToolNode(TOOLS, handle_tool_errors=True))
    g.add_edge(START, "agent")
    g.add_conditional_edges("agent", tools_condition)
    g.add_edge("tools", "agent")
    return g.compile(checkpointer=InMemorySaver())


_app = bangun_graph()


def _teks(isi):
    if isinstance(isi, str):
        return isi
    return "".join(b.get("text", "") if isinstance(b, dict) else str(b) for b in isi)


def _record_giliran_ini(pesan_list):
    """Data yang disimpan tool sejak pesan terakhir pengguna."""
    for p in reversed(pesan_list):
        if isinstance(p, HumanMessage):
            break
        if isinstance(p, ToolMessage) and p.artifact:
            return p.artifact
    return {}


def jalankan_customer_support(session_id: str, pesan: str) -> dict:
    """Dipanggil router. Mengembalikan balasan, status, dan id data yang disimpan."""
    kosong = {"record_id": None, "record_tipe": None}
    if get_llm() is None:
        return {**kosong, "status": "error",
                "balasan": "AI agent membutuhkan OPENROUTER_API_KEY di file backend/.env."}

    config = {"configurable": {"thread_id": f"cs-{session_id}"}, "recursion_limit": 10}
    try:
        hasil = _app.invoke({"messages": [HumanMessage(content=pesan)]}, config=config)
        balasan = _teks(hasil["messages"][-1].content).strip()
        record = _record_giliran_ini(hasil["messages"])
    except Exception as e:
        print(f"[CS Agent] gagal: {type(e).__name__}: {e}")
        record = _record_giliran_ini(_app.get_state(config).values.get("messages", []))
        balasan = ("Data Anda sudah tersimpan, tetapi balasan AI gagal dibuat." if record
                   else "Maaf, layanan AI sedang bermasalah. Silakan coba lagi.")

    status = "tersimpan" if record else ("perlu_informasi" if "?" in balasan else "selesai")
    return {**kosong, **record, "status": status,
            "balasan": balasan or "Maaf, bisa diulangi?"}


# =====================================
# KHUSUS FORMULIR (dipakai form_api.py)
# =====================================
class CSState(TypedDict, total=False):
    jenis_pengguna: str
    data: dict
    status: str
    record_id: int


PENANDA_USAHA = (
    "pt cv ud pd firma koperasi yayasan toko warung bank rs rsu klinik puskesmas universitas "
    "sekolah hotel restoran resto cafe kafe bengkel apotek pabrik grup group corp inc ltd tbk "
    "persero studio agensi konsultan kontraktor logistik trading mart store shop salon laundry "
    "travel dinas kantor").split()

def periksa_jawaban(field, teks):
    jenis = (
        "perusahaan"
        if field in WAJIB["perusahaan"]
        else "pencari_kerja"
    )

    error = validasi_data(jenis, {field: teks})

    return "tolak" if error else "ok"

def node_cek(state: CSState):
    data = state.get("data") or {}
    lengkap = all(data.get(f) for f in WAJIB[state["jenis_pengguna"]])
    return {"status": "lengkap" if lengkap else "perlu_informasi"}


def rute_setelah_cek(state: CSState):
    return "simpan" if state.get("status") == "lengkap" else "selesai"


def node_simpan(state: CSState):
    return {"status": "tersimpan", "record_id": _simpan(state["jenis_pengguna"], state["data"])}