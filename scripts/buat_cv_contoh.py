"""Membuat 3 CV PDF contoh (berteks) untuk demo. Jalankan: python scripts/buat_cv_contoh.py"""
from pathlib import Path
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

CV = {
    "CV_Maya.pdf": ["Maya Putri", "Pendidikan: S1 Administrasi Bisnis", "Pengalaman: 2021 - 2025 Staff Administrasi di PT Sentosa",
                    "", "Keterampilan:", "Microsoft Excel, Komunikasi, Pengarsipan, Administrasi", "",
                    "Sertifikasi:", "Sertifikat MOS Excel"],
    "CV_Tono.pdf": ["Tono Wijaya", "Pendidikan: D3 Manajemen", "Pengalaman: 1 tahun sebagai admin gudang", "",
                    "Keterampilan:", "Microsoft Excel, Pengarsipan"],
    "CV_Rani.pdf": ["Rani Lestari", "Pendidikan: SMK Akuntansi", "Pengalaman: magang 6 bulan", "",
                    "Keterampilan:", "Mengetik, Komunikasi"],
}
out = Path(__file__).parent / "cv_contoh"
out.mkdir(exist_ok=True)
for nama, baris in CV.items():
    c = canvas.Canvas(str(out / nama), pagesize=A4)
    y = 800
    for b in baris:
        c.drawString(60, y, b)
        y -= 20
    c.save()
print("CV contoh dibuat di", out)
