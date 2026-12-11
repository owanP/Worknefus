"""Backend FastAPI: menyajikan frontend dan API chat untuk ketiga AI agent."""
import json
from dotenv import load_dotenv
from pathlib import Path
load_dotenv(Path(__file__).resolve().parent / ".env")
from pathlib import Path
from fastapi import FastAPI, File, Form, UploadFile, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from database import siapkan_tabel, simpan_log, ambil_tabel, hapus_baris
from agents import scheduling
from agents.router import jawab, SESI
from agents.customer_support import baca_unggahan, terima_formulir
from agents.recruitment import simpan_cv_kandidat, proses_rekrutmen
from form_api import router as form_router

app = FastAPI(title="Penyaluran Tenaga Kerja - AI Agents")
app.include_router(form_router)
FRONTEND = Path(__file__).parent.parent / "frontend"


@app.on_event("startup")
def startup():
    siapkan_tabel()
    scheduling.siapkan_database()
    scheduling.siapkan_data_uji()   # blok sibuk contoh (label data_uji) untuk demo


class ChatIn(BaseModel):
    session_id: str
    message: str
    agent: str | None = None


@app.post("/api/chat")
def chat(body: ChatIn):
    pesan = body.message.strip()
    if not pesan:
        raise HTTPException(400, "Pesan kosong.")
    simpan_log(body.session_id, "user", pesan)
    try:
        h = jawab(
    body.session_id,
    pesan,
    agent_hint=body.agent
)
    except Exception as e:
        h = {"balasan": f"Terjadi kesalahan pada sistem: {e}", "agent": "Sistem", "status": "error"}
    simpan_log(body.session_id, "bot", h["balasan"], h["agent"])
    return h


@app.post("/api/chat/upload-pdf")
def chat_pdf(session_id: str = Form(...), file: UploadFile = File(...)):
    nama = file.filename or ""
    isi = file.file.read(5 * 1024 * 1024 + 1)
    try:
        if not nama.lower().endswith(".pdf") or len(isi) > 5 * 1024 * 1024:
            raise ValueError("File harus PDF dengan ukuran maksimal 5 MB.")
        data = baca_unggahan(session_id, nama, isi)
        h = {"balasan": data["balasan"], "status": data["status"],
             "agent": "Customer Support Agent", "data": data}
    except Exception as e:
        h = {"balasan": f"PDF gagal diproses: {e}", "agent": "Customer Support Agent", "status": "error"}
    simpan_log(session_id, "user", f"[Unggah PDF: {nama}]")
    simpan_log(session_id, "bot", h["balasan"], h["agent"])
    return h


@app.post("/api/chat/form")
def chat_form(session_id: str = Form(...), data: str = Form(...),
              file: UploadFile | None = File(None)):
    try:
        isi = file.file.read(5 * 1024 * 1024 + 1) if file else b""
        if len(isi) > 5 * 1024 * 1024:
            raise ValueError("CV maksimal 5 MB.")
        hasil = terima_formulir(session_id, json.loads(data), isi)
    except ValueError as e:
        raise HTTPException(400, str(e))
    h = {**hasil, "agent": "Customer Support Agent"}
    simpan_log(session_id, "user", "[Kirim formulir pencari kerja]")
    simpan_log(session_id, "bot", h["balasan"], h["agent"])
    return h


@app.post("/api/upload-cv")
async def upload_cv(session_id: str = Form(...), file: UploadFile = File(...), kandidat_id: int | None = Form(None)):
    kid = kandidat_id or SESI.get(session_id, {}).get("kandidat_id")
    if not kid:
        return {"balasan": "Daftarkan diri dulu lewat chat (nama, kontak, bidang minat), baru unggah CV.",
                "agent": "Recruitment Agent", "status": "perlu_informasi"}
    if not (file.filename or "").lower().endswith(".pdf"):
        return {"balasan": "File harus berformat PDF.", "agent": "Recruitment Agent", "status": "error"}
    try:
        h = simpan_cv_kandidat(kid, await file.read())
    except ValueError as e:
        h = {"balasan": str(e), "status": "error"}
    simpan_log(session_id, "bot", h["balasan"], "Recruitment Agent")
    return {**h, "agent": "Recruitment Agent"}


@app.post("/api/recruitment/{job_id}")
def jalankan_rekrutmen(job_id: int):
    return proses_rekrutmen(job_id)


@app.get("/api/data/{tabel}")
def data(tabel: str):
    return ambil_tabel(tabel)

@app.delete("/api/data/{tabel}/{baris_id}")
def hapus_data(tabel: str, baris_id: int):
    try:
        jumlah = hapus_baris(tabel, baris_id)
    except ValueError as e:
        raise HTTPException(400, str(e))
    if not jumlah:
        raise HTTPException(404, "Data tidak ditemukan.")
    return {"dihapus": jumlah}
app.mount("/static", StaticFiles(directory=FRONTEND), name="static")


@app.get("/")
def index():
    return FileResponse(FRONTEND / "index.html")