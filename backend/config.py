"""Pengaturan utama aplikasi (dibaca dari file .env)."""
import os
from pathlib import Path
from dotenv import load_dotenv

BASE_DIR = Path(__file__).parent
load_dotenv(BASE_DIR / ".env")

# Satu database SQLite dipakai bersama oleh ketiga agent
DB_PATH = str(BASE_DIR / "data" / "tenaga_kerja.db")

# OpenRouter bersifat opsional: tanpa API key, agent memakai aturan sederhana (fallback)
OPENROUTER_API_KEY = os.getenv("OPENROUTER_API_KEY", "")
OPENROUTER_MODEL = os.getenv("OPENROUTER_MODEL", "openrouter/free")
