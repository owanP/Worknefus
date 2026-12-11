"""Cek cepat: apakah handoff ke Assessment benar-benar tersimpan?

Letakkan di folder backend (sejajar dengan main.py), lalu jalankan:
    python cek_assessment.py
"""
import sqlite3
from pathlib import Path

from config import DB_PATH

BASE = Path(__file__).parent


def versi(file, penanda):
    path = BASE / file

    if not path.exists():
        return f"FILE TIDAK ADA ({path})"

    return (
        "versi BARU"
        if penanda in path.read_text(encoding="utf-8")
        else "versi LAMA  <-- ganti dengan file baru"
    )


print("=== Versi file ===")
print("agents/assessment.py  :", versi("agents/assessment.py", "_kandidat_b2"))
print("agents/recruitment.py :", versi("agents/recruitment.py", "info_dari_database"))
print("form_api.py           :", versi("form_api.py", "_data_jadwal"))

print()
print("=== Database yang dipakai ===")
print(DB_PATH)

conn = sqlite3.connect(DB_PATH)
conn.row_factory = sqlite3.Row


def tampil(judul, sql):
    print(f"\n=== {judul} ===")

    try:
        rows = conn.execute(sql).fetchall()
    except sqlite3.Error as error:
        print("  error:", error)
        return

    if not rows:
        print("  (kosong)")

    for row in rows:
        print("  ", dict(row))


tampil(
    "Kandidat di Assessment (a4_candidates)",
    "SELECT job_id, kandidat_id, nama, posisi, skor_kecocokan "
    "FROM a4_candidates"
)

tampil(
    "Jadwal tes di Assessment (a4_schedules)",
    "SELECT job_id, kandidat_id, jenis_kegiatan, tanggal, jam_mulai, "
    "status_jadwal FROM a4_schedules"
)

tampil(
    "Jadwal di Scheduling (jadwal)",
    "SELECT id, jenis_kegiatan, tanggal, jam_mulai, jam_selesai FROM jadwal"
)

conn.close()
