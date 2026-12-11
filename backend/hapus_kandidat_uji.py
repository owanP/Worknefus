
import sqlite3
import shutil
from pathlib import Path
from config import DB_PATH

# Lokasi database
db = Path(DB_PATH)

# Cadangkan database sebelum penghapusan
backup = db.with_name("tenaga_kerja_backup.db")
shutil.copy2(db, backup)
print(f"Backup berhasil dibuat: {backup}")

# Cari kandidat yang akan dihapus
conn = sqlite3.connect(db)
cursor = conn.cursor()

cursor.execute(
    "SELECT id, nama, kontak FROM candidates WHERE nama = ? AND kontak = ?",
    ("Andi Saputra", "andi.testing@gmail.com")
)

data = cursor.fetchall()

if len(data) != 1:
    print(f"Penghapusan dibatalkan. Data cocok ditemukan: {len(data)}")
else:
    print("Data kandidat yang ditemukan:")
    print(data[0])

    konfirmasi = input("Ketik HAPUS untuk menghapus data ini: ")

    if konfirmasi == "HAPUS":
        cursor.execute(
            "DELETE FROM candidates WHERE id = ?",
            (data[0][0],)
        )
        conn.commit()
        print("Data Andi Saputra berhasil dihapus.")
    else:
        print("Penghapusan dibatalkan.")

conn.close()
