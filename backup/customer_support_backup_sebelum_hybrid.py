"""Agent 1 - Customer Support Agent (LangGraph + LangChain).

Alur graph:
  pahami_pesan -> (info_layanan | tanya_jenis | cek_kelengkapan) -> simpan_dan_teruskan
"""
import re
from typing import TypedDict, Optional, Literal
from pydantic import BaseModel
from langgraph.graph import StateGraph, START, END
from langgraph.checkpoint.memory import InMemorySaver

from llm import tanya_llm
from database import koneksi_db

# ---------- Data wajib & pertanyaan ----------
WAJIB = {
    "perusahaan": ["nama_perusahaan", "posisi", "jumlah", "kualifikasi", "lokasi", "kontak"],
    "pencari_kerja": ["nama", "kontak", "bidang_minat"],
}
PERTANYAAN = {
    "nama_perusahaan": "Apa nama perusahaan Anda?",
    "posisi": "Posisi apa yang dibutuhkan?",
    "jumlah": "Berapa jumlah tenaga kerja yang dibutuhkan?",
    "kualifikasi": "Apa kualifikasi yang dibutuhkan (pendidikan minimal, pengalaman, keterampilan)?",
    "lokasi": "Di mana lokasi penempatan kerjanya?",
    "kontak": "Boleh minta kontak yang bisa dihubungi (email atau nomor HP)?",
    "nama": "Siapa nama lengkap Anda?",
    "bidang_minat": "Bidang atau posisi apa yang Anda minati?",
}
INFO_LAYANAN = (
    "Kami adalah layanan penyaluran tenaga kerja. Yang bisa saya bantu:\n"
    "- **Perusahaan**: sampaikan kebutuhan tenaga kerja (posisi, jumlah, kualifikasi, lokasi).\n"
    "- **Pencari kerja**: daftarkan diri (nama, kontak, bidang yang diminati), lalu unggah CV PDF.\n"
    "- **Penjadwalan**: wawancara, tes, onboarding, pelatihan, atau evaluasi.\n"
    "Silakan ceritakan kebutuhan Anda."
)


class Pemahaman(BaseModel):
    """Format hasil pemahaman pesan oleh LLM."""
    jenis_pengguna: Optional[Literal["perusahaan", "pencari_kerja"]] = None
    maksud: Optional[Literal["kebutuhan_tenaga_kerja", "daftar_kandidat", "info_layanan", "sapaan"]] = None
    nama_perusahaan: Optional[str] = None
    posisi: Optional[str] = None
    jumlah: Optional[int] = None
    kualifikasi: Optional[str] = None
    lokasi: Optional[str] = None
    nama: Optional[str] = None
    kontak: Optional[str] = None
    bidang_minat: Optional[str] = None


class CSState(TypedDict, total=False):
    pesan: str
    jenis_pengguna: str
    maksud: str
    data: dict
    menunggu: str      # field yang sedang ditanyakan
    status: str        # perlu_informasi | tersimpan | info
    balasan: str
    record_id: int
    record_tipe: str
    dibatalkan: bool
    ditolak: bool
    calon: str         # isian yang menunggu konfirmasi pengguna
    salah_nama: bool   # pengguna menolak isian yang dikonfirmasi


# ---------- Pemahaman sederhana (fallback tanpa LLM) ----------
def cari_kontak(teks):
    m = re.search(r"[\w.+-]+@[\w-]+\.[\w.]+", teks) or re.search(r"(?:\+62|62|0)8\d{7,12}", teks.replace(" ", "").replace("-", ""))
    return m.group(0) if m else None


def cari_jumlah(teks):
    m = re.search(r"(\d+)\s*(?:orang|staf|staff|karyawan|tenaga|posisi)?", teks)
    return int(m.group(1)) if m else None


def pahami_kata_kunci(teks):
    t = teks.lower()
    hasil = {}
    if re.search(r"\b(melamar|lamar|pelamar|cari kerja|mencari kerja|cari pekerjaan|daftar kerja|mendaftar|daftarkan)\b", t):
        hasil["jenis_pengguna"], hasil["maksud"] = "pencari_kerja", "daftar_kandidat"
    elif re.search(r"\b(butuh|membutuhkan|rekrut|merekrut|lowongan|perusahaan|tenaga kerja|karyawan)\b", t):
        hasil["jenis_pengguna"], hasil["maksud"] = "perusahaan", "kebutuhan_tenaga_kerja"
    elif re.search(r"\b(layanan|cara|bagaimana|apa itu|biaya|info|informasi|bantuan)\b", t):
        hasil["maksud"] = "info_layanan"
    elif re.search(r"\b(halo|hai|hi|selamat|assalamualaikum|permisi)\b", t):
        hasil["maksud"] = "sapaan"
    if (k := cari_kontak(teks)):
        hasil["kontak"] = k
    return hasil


# ---------- Validasi jawaban isian ----------
LABEL = {"nama_perusahaan": "nama perusahaan", "posisi": "nama posisi atau jabatan", "kualifikasi": "kualifikasi pekerjaan",
         "lokasi": "lokasi kerja", "nama": "nama orang", "bidang_minat": "bidang atau posisi yang diminati"}
KATA_DILUAR = ["presiden", "wakil presiden", "menteri", "gubernur", "bupati", "walikota", "wali kota",
               "partai", "pemilu", "pilpres", "capres", "cawapres", "politik"]


def jawaban_valid(field, teks):
    """Pemeriksaan sederhana: menolak jawaban yang jelas tidak cocok untuk isian (bukan memverifikasi kebenarannya)."""
    if field not in LABEL:
        return True
    t = teks.strip()
    low = t.lower()
    if len(t) < 2 or len(t) > 200 or not re.search(r"[A-Za-z]", t):
        return False
    if any(re.search(rf"\b{re.escape(k)}\b", low) for k in KATA_DILUAR):
        return False
    if field == "nama" and (len(t.split()) > 5 or re.search(r"\d", t)):
        return False
    if field in ("nama_perusahaan", "posisi", "lokasi", "bidang_minat") and len(t) > 80:
        return False
    return True


PENANDA_USAHA = ["pt", "cv", "ud", "pd", "firma", "koperasi", "yayasan", "toko", "warung", "bank", "rs", "rsu", "klinik",
                 "puskesmas", "universitas", "sekolah", "hotel", "restoran", "resto", "cafe", "kafe", "bengkel", "apotek",
                 "pabrik", "grup", "group", "corp", "inc", "ltd", "tbk", "persero", "studio", "agensi", "konsultan",
                 "kontraktor", "logistik", "trading", "mart", "store", "shop", "salon", "laundry", "travel", "dinas", "kantor"]


KATA_POSISI = ["staff", "staf", "admin", "administrasi", "operator", "manager", "manajer", "supervisor", "teknisi", "analyst",
               "analis", "engineer", "insinyur", "developer", "programmer", "kasir", "sales", "driver", "sopir", "security",
               "satpam", "cleaning", "office", "akuntan", "accounting", "finance", "hr", "hrd", "designer", "desainer",
               "marketing", "customer", "service", "koordinator", "asisten", "sekretaris", "guru", "dosen", "perawat",
               "dokter", "apoteker", "koki", "chef", "barista", "waiter", "pelayan", "mekanik", "tukang", "kurir", "gudang",
               "produksi", "quality", "data", "content", "editor", "penulis", "resepsionis", "receptionist", "leader",
               "kepala", "direktur", "magang", "intern", "trainee", "consultant", "konsultan", "specialist", "spesialis",
               "executive", "officer", "agent", "agen", "pegawai", "karyawan", "pekerja"]
CONTOH = {"nama_perusahaan": "PT Indah Jaya", "posisi": "Staff Admin"}


def periksa_jawaban(field, teks):
    """Hasil: 'ok', 'tolak' (tidak cocok), atau 'konfirmasi' (posisi yang tidak lazim, minta ditegaskan)."""
    if not jawaban_valid(field, teks):
        return "tolak"
    low = teks.lower()
    if field == "nama_perusahaan" and not any(re.search(rf"\b{k}\b", low) for k in PENANDA_USAHA):
        return "tolak"                                         # nama perusahaan wajib menyertakan bentuk usaha
    if field == "posisi" and not any(re.search(rf"\b{k}\b", low) for k in KATA_POSISI):
        return "konfirmasi"
    return "ok"


def nilai_valid(v):
    """Menolak nilai kosong atau sampah dari LLM (mis. 'null' atau teks berisi '=')."""
    if v in (None, ""):
        return False
    if isinstance(v, str):
        t = v.strip().lower()
        return t not in ("null", "none", "-", "n/a", "tidak ada") and "=" not in t
    return True


def pesan_batal(teks):
    return bool(re.search(r"\b(batal|batalkan|tidak jadi|gak jadi|ga jadi|nggak jadi|tidak usah|gak usah|ga usah|jangan disimpan)\b", teks.lower()))


# ---------- Node graph ----------
def node_pahami(state: CSState):
    pesan = state["pesan"]
    if state.get("status") == "perlu_informasi" and pesan_batal(pesan):
        return {"dibatalkan": True, "data": {}, "jenis_pengguna": None, "maksud": None, "menunggu": None}
    if (state.get("status") == "perlu_informasi" and state.get("menunggu") in ("nama_perusahaan", "posisi") and state.get("calon")
            and re.fullmatch(r"\s*(ya|iya|benar|betul|ok|oke|yes)\s*[.!]?\s*", pesan, re.I)):
        data = dict(state.get("data") or {})                   # pengguna menegaskan: isian itu memang benar
        data[state["menunggu"]] = state["calon"]
        return {"data": data, "calon": None, "menunggu": None, "ditolak": False, "dibatalkan": False}
    if (state.get("status") == "perlu_informasi" and state.get("menunggu") in ("nama_perusahaan", "posisi") and state.get("calon")
            and re.fullmatch(r"\s*(tidak|bukan|enggak|nggak|gak|ga|no|salah)\s*[.!]?\s*", pesan, re.I)):
        return {"ditolak": True, "dibatalkan": False, "calon": None, "salah_nama": True}   # isian ditolak pengguna: tanya ulang
    if state.get("status") == "perlu_informasi" and state.get("menunggu"):
        hasil = periksa_jawaban(state["menunggu"], pesan)
        if hasil == "tolak":                                   # jawaban tidak cocok: tanya ulang, field tetap sama
            return {"ditolak": True, "dibatalkan": False, "calon": None, "salah_nama": False}
        if hasil == "konfirmasi":                              # minta pengguna menegaskan isian yang tidak lazim
            return {"ditolak": True, "dibatalkan": False, "calon": pesan.strip(), "salah_nama": False}
    # Mulai percakapan baru jika permintaan sebelumnya sudah tersimpan
    if state.get("status") in ("tersimpan", "info"):
        state = {**state, "data": {}, "jenis_pengguna": None, "maksud": None, "menunggu": None}
    data = dict(state.get("data") or {})
    jenis, maksud = state.get("jenis_pengguna"), state.get("maksud")

    # Aturan sederhana selalu dijalankan sebagai cadangan; hasil LLM menimpa hanya untuk field yang terisi
    temuan = pahami_kata_kunci(pesan)
    hasil_llm = tanya_llm(Pemahaman,
        "Ekstrak informasi dari pesan pengguna layanan penyaluran tenaga kerja ke dalam field yang tersedia. "
        "Field posisi berisi nama jabatan saja (contoh: Staff Admin, Operator Produksi). "
        "Isi null bila informasinya tidak disebut di pesan. Jangan mengarang dan jangan menyalin instruksi ini.\n"
        f"Pesan: {pesan}")
    if hasil_llm:
        temuan.update({k: v for k, v in hasil_llm.model_dump().items() if nilai_valid(v)})

    jenis = temuan.pop("jenis_pengguna", None) or jenis
    m = temuan.pop("maksud", None)
    maksud = maksud if (maksud in ("kebutuhan_tenaga_kerja", "daftar_kandidat") and m in (None, "sapaan", "info_layanan")) else (m or maksud)
    for k, v in temuan.items():
        if k in PERTANYAAN and v:
            data[k] = v

    # Jawaban dari pertanyaan yang sedang ditunggu (cara sederhana tanpa LLM)
    menunggu = state.get("menunggu")
    if menunggu and menunggu in PERTANYAAN and not data.get(menunggu):
        if menunggu == "jumlah":
            if (j := cari_jumlah(pesan)):
                data["jumlah"] = j
        elif menunggu == "kontak":
            if (k := cari_kontak(pesan)):
                data["kontak"] = k
        else:
            data[menunggu] = pesan.strip()
    if menunggu == "jenis_pengguna" and not jenis:
        t = pesan.lower()
        if "perusahaan" in t or "rekrut" in t:
            jenis = "perusahaan"
        elif "kerja" in t or "pelamar" in t or "melamar" in t or "kandidat" in t:
            jenis = "pencari_kerja"

    if jenis and not maksud:
        maksud = "kebutuhan_tenaga_kerja" if jenis == "perusahaan" else "daftar_kandidat"
    return {"data": data, "jenis_pengguna": jenis, "maksud": maksud, "menunggu": None, "dibatalkan": False, "ditolak": False, "calon": None, "salah_nama": False}


def rute_setelah_pahami(state: CSState):
    if state.get("dibatalkan"):
        return "batal"
    if state.get("ditolak"):
        return "tolak_isian"
    if state.get("maksud") in ("info_layanan", "sapaan", None) and not state.get("jenis_pengguna"):
        return "info"
    if not state.get("jenis_pengguna"):
        return "tanya_jenis"
    return "cek"


def node_tolak_isian(state: CSState):
    m = state["menunggu"]
    if state.get("salah_nama"):
        return {"status": "perlu_informasi", "balasan": f"Baik, silakan ketik {LABEL[m]} yang benar (contoh: {CONTOH.get(m, '-')})."}
    if state.get("calon"):
        return {"status": "perlu_informasi",
                "balasan": f"Apakah **{state['calon']}** memang {LABEL[m]} yang dimaksud? Balas **ya** jika benar, "
                           f"atau ketik ulang (contoh: {CONTOH.get(m, '-')})."}
    if m == "nama_perusahaan":
        return {"status": "perlu_informasi", "balasan": "Maaf, nama perusahaan perlu menyertakan bentuk usahanya, misalnya **PT Indah Jaya**, **CV Maju Bersama**, atau **UD Sinar**. Apa nama perusahaan Anda?"}
    return {"status": "perlu_informasi", "balasan": f"Maaf, jawaban itu sepertinya bukan {LABEL[m]}. {PERTANYAAN[m]}"}


def node_batal(state: CSState):
    return {"status": "info", "balasan": "Baik, permintaan dibatalkan dan data tidak disimpan. Ada lagi yang bisa dibantu?"}


def node_info(state: CSState):
    return {"status": "info", "balasan": ("Halo! " if state.get("maksud") == "sapaan" else "") + INFO_LAYANAN}


def node_tanya_jenis(state: CSState):
    return {"status": "perlu_informasi", "menunggu": "jenis_pengguna",
            "balasan": "Apakah Anda mewakili **perusahaan** yang mencari tenaga kerja, atau **pencari kerja**?"}


def node_cek(state: CSState):
    """Memeriksa kelengkapan data dan menanyakan yang belum ada (satu per satu)."""
    data = state.get("data") or {}
    kurang = [f for f in WAJIB[state["jenis_pengguna"]] if not data.get(f)]
    if kurang:
        return {"status": "perlu_informasi", "menunggu": kurang[0], "balasan": PERTANYAAN[kurang[0]]}
    return {"status": "lengkap"}


def rute_setelah_cek(state: CSState):
    return "simpan" if state.get("status") == "lengkap" else "selesai"


def node_simpan(state: CSState):
    """Menyimpan data terstruktur dan meneruskannya ke agent terkait."""
    d = state["data"]
    with koneksi_db() as conn:
        if state["jenis_pengguna"] == "perusahaan":
            cur = conn.execute(
                "INSERT INTO job_orders(nama_perusahaan,posisi,jumlah,kualifikasi,lokasi,kontak) VALUES(?,?,?,?,?,?)",
                (d["nama_perusahaan"], d["posisi"], int(d["jumlah"]), d["kualifikasi"], d["lokasi"], d["kontak"]))
            rid = cur.lastrowid
            balasan = (f"Terima kasih! Kebutuhan tenaga kerja sudah tercatat sebagai **JOB-{rid}** dan "
                       f"diteruskan ke **Recruitment Agent**.\n"
                       f"- Perusahaan: {d['nama_perusahaan']}\n- Posisi: {d['posisi']} ({d['jumlah']} orang)\n"
                       f"- Kualifikasi: {d['kualifikasi']}\n- Lokasi: {d['lokasi']}\n\n"
                       f"Setelah ada kandidat yang mengunggah CV, ketik **proses rekrutmen JOB-{rid}** untuk melihat shortlist.")
            tipe = "job_order"
        else:
            cur = conn.execute("INSERT INTO candidates(nama,kontak,bidang_minat) VALUES(?,?,?)",
                               (d["nama"], d["kontak"], d["bidang_minat"]))
            rid = cur.lastrowid
            balasan = (f"Terima kasih, {d['nama']}! Data Anda tercatat sebagai kandidat **K-{rid}** "
                       f"(bidang: {d['bidang_minat']}) dan diteruskan ke **Recruitment Agent**.\n\n"
                       "Langkah berikutnya: klik tombol **📎 Unggah CV** (PDF berteks) agar CV Anda bisa dibaca.")
            tipe = "kandidat"
    return {"status": "tersimpan", "balasan": balasan, "record_id": rid, "record_tipe": tipe}


def bangun_graph():
    g = StateGraph(CSState)
    g.add_node("pahami", node_pahami)
    g.add_node("info", node_info)
    g.add_node("batal", node_batal)
    g.add_node("tolak_isian", node_tolak_isian)
    g.add_node("tanya_jenis", node_tanya_jenis)
    g.add_node("cek", node_cek)
    g.add_node("simpan", node_simpan)
    g.add_edge(START, "pahami")
    g.add_conditional_edges("pahami", rute_setelah_pahami, {"info": "info", "tanya_jenis": "tanya_jenis", "cek": "cek", "batal": "batal", "tolak_isian": "tolak_isian"})
    g.add_conditional_edges("cek", rute_setelah_cek, {"simpan": "simpan", "selesai": END})
    for n in ("info", "tanya_jenis", "simpan", "batal", "tolak_isian"):
        g.add_edge(n, END)
    return g.compile(checkpointer=InMemorySaver())


_app = bangun_graph()


def jalankan_customer_support(session_id: str, pesan: str) -> dict:
    """Dipanggil oleh router/backend. Mengembalikan balasan, status, dan id data yang disimpan."""
    hasil = _app.invoke({"pesan": pesan, "record_id": None, "record_tipe": None},
                        config={"configurable": {"thread_id": f"cs-{session_id}"}})
    return {"balasan": hasil["balasan"], "status": hasil["status"],
            "record_id": hasil.get("record_id"), "record_tipe": hasil.get("record_tipe")}