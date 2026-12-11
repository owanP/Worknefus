# Website Penyaluran Tenaga Kerja - 3 AI Agent

Chatbot web dengan tiga AI agent (LangGraph + LangChain): **Customer Support**, **Recruitment**, **Scheduling**.
Pertanyaan di luar alur proyek (mis. "siapa presiden?") ditolak oleh Supervisor Agent.

## Struktur
```
backend/
  main.py                    API FastAPI + menyajikan frontend
  config.py, llm.py          pengaturan & koneksi OpenRouter (LangChain)
  database.py                SQLite: job_orders, candidates, chat_log
  agents/
    router.py                Supervisor (LangGraph): pilih agent / tolak di luar cakupan
    customer_support.py      Agent 1 (LangGraph)
    recruitment.py           Agent 2 (LangGraph)
    scheduling.py            Agent 3 (dari Agent_Scheduling.ipynb)
frontend/                    index.html, style.css, app.js
scripts/buat_cv_contoh.py    membuat 3 CV PDF contoh
```
Database: `backend/data/tenaga_kerja.db` (dibuat otomatis, satu file dipakai ketiga agent).

## Menjalankan di VS Code
```bash
cd backend
python -m venv venv
venv\Scripts\activate          # Windows  (Mac/Linux: source venv/bin/activate)
pip install -r requirements.txt
copy .env.example .env         # opsional: isi OPENROUTER_API_KEY
uvicorn main:app --reload
python -m uvicorn main:app --reload #untuk menjalankan web
```
Buka http://127.0.0.1:8000. (Python 3.10+.)

Tanpa API key, agent tetap jalan memakai aturan sederhana (tanya satu per satu + Regex).
Dengan API key, OpenRouter membantu memahami kalimat bebas dan membaca CV.
Untuk CV contoh: `pip install reportlab` lalu `python scripts/buat_cv_contoh.py`.

## Alur demo
1. "Perusahaan kami butuh karyawan" -> jawab pertanyaan agent -> tercatat sebagai JOB-1.
2. Klik **Chat baru**, "Saya mau melamar kerja" -> isi data -> klik **Unggah CV** (PDF) -> ulangi untuk beberapa kandidat.
3. Chat baru lagi, ketik "proses rekrutmen JOB-1" -> shortlist berurutan skor.
4. "Jadwalkan wawancara dengan Maya besok jam 10:00" -> "setuju".
5. "Siapa presiden Indonesia?" -> ditolak (di luar cakupan).
6. Tombol **Lihat data sistem** menampilkan isi database.

## Skor kecocokan (0-100)
Keterampilan 40, pengalaman 25, pendidikan 20, sertifikasi 15 (nilai tambah).

Batasan yang kita catat untuk diperbaiki besok 4/12/2026

Assessment/Scheduling masih bisa membaca data kandidat lama berdasarkan nama

Kasusnya Budi Santoso K-18 masih sempat muncul walaupun data K-18 sudah dihapus.
Seharusnya yang dipakai adalah K-22.
Kita menduga ada stale data atau pencarian kandidat masih berbasis nama, bukan ID unik.

Chatbot pusat belum menghubungkan jawaban tes dengan sesi Assessment secara benar

Saat tes dilakukan melalui chatbot, jawaban belum tersambung dengan baik ke sesi Assessment.
Kata seperti“kandidat” juga sempat ikut terbaca sebagai nama.
Untuk sementara tes kompetensi dilakukan melalui form Assessment.

Skill hasil ekstraksi CV masih memasukkan beberapa item yang sebenarnya bukan skill

Dampaknya terutama pada tampilan/hasil ekstraksi skill.
Catatan kita waktu itu menyebut scoring tidak terpengaruh.

Bar “Performance Score” belum ter-render

Data/perhitungan Performance ada, tetapi visual bar-nya tidak tampil sebagaimana mestinya.
Ini kita kategorikan sebagai masalah tampilan frontend

update tgl 06/12/2026
