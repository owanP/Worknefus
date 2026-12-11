"""Menjalankan Recruitment untuk satu job dan menampilkan hasil handoff
ke Assessment secara apa adanya.

Letakkan di folder backend (sejajar dengan main.py), lalu jalankan:
    python cek_handoff.py          (memakai job order terbaru)
    python cek_handoff.py 19       (memakai JOB-19)

Hentikan server uvicorn terlebih dahulu agar database tidak terkunci.
"""
import sys
import traceback

from database import koneksi_db

print("=== 1. Import modul ===")

try:
    from agents import assessment, recruitment
    print("agents.assessment dan agents.recruitment berhasil di-import")
except Exception:
    print("GAGAL import:")
    traceback.print_exc()
    sys.exit(1)

print()
print("=== 2. Status Assessment ===")
print("SIAP   :", assessment.SIAP)
print("ALASAN :", assessment.ALASAN or "-")

if not assessment.SIAP:
    print()
    print("Assessment tidak aktif, jadi handoff pasti gagal.")
    print("Perbaiki dulu penyebab di baris ALASAN di atas.")
    sys.exit(1)

if len(sys.argv) > 1:
    job_id = int(sys.argv[1])
else:
    with koneksi_db() as conn:
        baris = conn.execute("SELECT MAX(id) AS id FROM job_orders").fetchone()
        job_id = baris["id"]

print()
print(f"=== 3. Menjalankan Recruitment untuk JOB-{job_id} ===")

hasil = recruitment.proses_rekrutmen(job_id)

print("status  :", hasil.get("status"))
print("balasan :", (hasil.get("balasan") or "")[:150].replace("\n", " "))

data = hasil.get("data")

if not data:
    print()
    print("Tidak ada data dashboard (job tidak ada atau belum ada CV).")
    sys.exit(1)

handoff = data["handoff"]

print()
print("=== 4. Handoff ke Assessment ===")
print("status  :", handoff.get("status"))
print("message :", handoff.get("message"))

if handoff.get("error"):
    print("ERROR   :", handoff["error"])

print()
print("=== 5. Isi tabel Assessment (a4_candidates) ===")

with assessment.a4.db() as conn:
    rows = conn.execute(
        "SELECT job_id, kandidat_id, nama, posisi, skor_kecocokan "
        "FROM a4_candidates"
    ).fetchall()

if not rows:
    print("(kosong)")

for row in rows:
    print("  ", dict(row))
