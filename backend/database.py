"""Database SQLite untuk Customer Support & Recruitment Agent.
(Tabel milik Scheduling Agent dibuat di agents/scheduling.py pada file database yang sama.)"""
import sqlite3
from contextlib import contextmanager
from config import DB_PATH


@contextmanager
def koneksi_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def siapkan_tabel():
    with koneksi_db() as conn:
        conn.executescript("""
        CREATE TABLE IF NOT EXISTS job_orders (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            nama_perusahaan TEXT, posisi TEXT, jumlah INTEGER,
            kualifikasi TEXT, lokasi TEXT, kontak TEXT,
            status TEXT DEFAULT 'diteruskan_ke_recruitment',
            dibuat_pada TEXT DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS candidates (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            nama TEXT, kontak TEXT, bidang_minat TEXT,
            cv_text TEXT, pendidikan TEXT, pengalaman_tahun REAL,
            keterampilan TEXT, sertifikasi TEXT,
            skor REAL, job_id INTEGER, status TEXT DEFAULT 'terdaftar',
            dibuat_pada TEXT DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS chat_log (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            session_id TEXT, peran TEXT, agent TEXT, isi TEXT,
            waktu TEXT DEFAULT CURRENT_TIMESTAMP
        );
        """)


def simpan_log(session_id, peran, isi, agent=""):
    with koneksi_db() as conn:
        conn.execute("INSERT INTO chat_log(session_id,peran,agent,isi) VALUES(?,?,?,?)",
                     (session_id, peran, agent, isi))


def ambil_tabel(nama):
    """Dipakai panel 'Data Sistem' di frontend (hanya tabel yang diizinkan)."""
    kolom = {
        "job_orders": "id,nama_perusahaan,posisi,jumlah,kualifikasi,lokasi,kontak,status",
        "candidates": "id,nama,kontak,bidang_minat,pendidikan,pengalaman_tahun,keterampilan,sertifikasi,skor,status",
        "blok_sibuk": "id,nama,tanggal,jam_mulai,jam_selesai,keterangan,sumber",
        "jadwal": "j.id,j.jenis_kegiatan,j.tanggal,j.jam_mulai,j.jam_selesai,j.status,"
                  "(SELECT GROUP_CONCAT(nama,', ') FROM peserta_jadwal p WHERE p.jadwal_id=j.id) AS peserta",
    }
    if nama not in kolom:
        return []
    sumber = "jadwal j" if nama == "jadwal" else nama
    with koneksi_db() as conn:
        rows = conn.execute(f"SELECT {kolom[nama]} FROM {sumber} ORDER BY 1 DESC LIMIT 50").fetchall()
    return [dict(r) for r in rows]



TABEL_HAPUS = {"job_orders", "candidates", "jadwal", "blok_sibuk"}


def hapus_baris(tabel, id_):
    """Menghapus satu baris dari panel Data Sistem. Mengembalikan jumlah baris yang terhapus."""
    if tabel not in TABEL_HAPUS:
        raise ValueError("Tabel ini tidak boleh dihapus.")
    with koneksi_db() as conn:
        if tabel == "jadwal":                       # hapus juga daftar pesertanya
            conn.execute("DELETE FROM peserta_jadwal WHERE jadwal_id=?", (id_,))
        if tabel == "job_orders":                   # kandidat tetap ada, hanya lepas dari job order ini
            conn.execute("UPDATE candidates SET job_id=NULL WHERE job_id=?", (id_,))
        return conn.execute(f"DELETE FROM {tabel} WHERE id=?", (id_,)).rowcount