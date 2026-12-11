"""Penghubung Agent 4 (Assessment & Training) ke chat dan database proyek.

Alur:
  Recruitment (shortlist)     -> kirim_shortlist()    [B.2]
  Scheduling (tes disetujui)  -> kirim_jadwal_tes()   [B.3]
  Chat/form "mulai tes untuk <nama>" -> soal satu per satu
                              -> hasil + rekomendasi pelatihan

Jika dataset Agent 4 belum ada di backend/data/agent4/, fitur ini nonaktif
dan agent lain tetap berjalan.

Perubahan utama dibanding versi lama:
- kirim_shortlist() memakai format kandidat Recruitment yang sebenarnya
  (id, nama, skor, info) dan TIDAK lagi menelan error secara diam-diam.
- kirim_jadwal_tes() mengembalikan status handoff yang jujur.
- Hasil tes, progres tes, dan rekomendasi pelatihan disertai field "data"
  terstruktur agar frontend dapat menampilkan dashboard.
"""

import json
import os
import re
import threading
import time
from contextlib import contextmanager

try:
    from agents import agent4_assessment as a4
    SIAP, ALASAN = True, ""
except Exception as e:  # dataset belum ada / library kurang
    a4, SIAP, ALASAN = None, False, str(e)

JUMLAH_SOAL = 5
NAMA_AGENT = "Assessment & Training Agent"

# ------------------------------------------------------------
# PENGATURAN KECEPATAN
#
# Agent 4 asli memanggil LLM setiap kali hasil tes dihitung:
#   - menilai soal uraian dengan rubrik, dan
#   - menyusun "penjelasan AI" pelatihan (train_chain).
# Setiap panggilan bisa memakan puluhan detik, dan jika gagal
# ditunggu sampai timeout. Hasilnya: penilaian 5 soal bisa 3 menit.
#
# Penilaian pilihan ganda memakai kunci jawaban dan rekomendasi
# pelatihan memakai bank soal, jadi keduanya tidak butuh LLM.
#
# Default: LLM NONAKTIF (cepat). Untuk mengaktifkan kembali:
#   Windows PowerShell :  $env:ASSESSMENT_PAKAI_AI = "1"
# lalu jalankan ulang uvicorn.
# ------------------------------------------------------------
PAKAI_AI = os.getenv("ASSESSMENT_PAKAI_AI", "0").strip().lower() in {
    "1", "true", "ya", "yes"
}

_KUNCI_AI = threading.Lock()

print(
    "[Assessment] Penilaian & penjelasan AI: "
    + ("AKTIF (lebih lambat)" if PAKAI_AI else "nonaktif (cepat)")
)


@contextmanager
def _atur_ai():
    """
    Saat PAKAI_AI False, penjelasan AI pelatihan dimatikan sementara
    selama perhitungan hasil tes, lalu dikembalikan.

    Penjelasan AI memang tidak dipakai pada hasil tes (hanya disimpan
    ke tabel a4_training), jadi dashboard tidak kehilangan apa pun.
    """
    if PAKAI_AI or a4 is None:
        yield
        return

    with _KUNCI_AI:
        asli = a4.train_chain
        a4.train_chain = None

        try:
            yield
        finally:
            a4.train_chain = asli

# Sesi tes yang sedang berjalan: session_id -> status tes
TES: dict[str, dict] = {}


def _json_default(nilai):
    """Mengubah tipe numpy/pandas menjadi tipe Python biasa."""
    if hasattr(nilai, "item"):
        try:
            return nilai.item()
        except Exception:
            pass
    return str(nilai)


def _aman(data):
    """Memastikan data dapat dikirim sebagai JSON."""
    return json.loads(json.dumps(data, ensure_ascii=False, default=_json_default))


# ============================================================
# MENERIMA DATA DARI AGENT LAIN
# ============================================================

def _kandidat_b2(d):
    """
    Mengubah satu kandidat shortlist Recruitment menjadi format B.2.

    Format Recruitment: id, nama, skor, info{keterampilan, ...}
    Format B.2        : kandidat_id, nama, skor_kecocokan, skill
    """
    info = d.get("info") or {}

    return {
        "kandidat_id": d.get("kandidat_id") or f"K-{d['id']}",
        "nama": d["nama"],
        "skor_kecocokan": float(d["skor"]),
        "skill": list(info.get("keterampilan") or []),
    }


def kirim_shortlist(job, lolos):
    """
    B.2: Recruitment -> Assessment.

    Mengembalikan hasil Agent 4 jika berhasil. Jika gagal, melempar
    RuntimeError agar Recruitment dapat menampilkan status handoff
    yang sebenarnya (bukan "terkirim" palsu).
    """
    if not lolos:
        return {"status": "skipped", "pesan": "Tidak ada kandidat shortlist."}

    if not SIAP:
        raise RuntimeError(f"Assessment belum aktif: {ALASAN}")

    hasil = a4.jalankan({
        "job_id": f"JOB-{job['id']}",
        "posisi": job["posisi"],
        "shortlist": [_kandidat_b2(d) for d in lolos],
    })

    if hasil.get("status") != "sukses":
        raise RuntimeError(
            hasil.get("pesan") or "Assessment menolak data shortlist."
        )

    return hasil


def kirim_jadwal_tes(h):
    """
    B.3: Scheduling -> Assessment.

    Dipanggil saat jadwal tersimpan. Hanya jadwal berjenis 'tes' yang
    diteruskan. Mengembalikan status handoff yang jujur.
    """
    dasar = {"target": NAMA_AGENT, "detail": []}

    if h.get("jenis_kegiatan") != "tes":
        return {
            **dasar,
            "status": "not_applicable",
            "message": (
                "Jadwal ini bukan jadwal tes, jadi tidak perlu diteruskan "
                "ke Assessment & Training Agent."
            ),
        }

    if not SIAP:
        return {
            **dasar,
            "status": "failed",
            "message": f"Assessment belum aktif: {ALASAN}",
        }

    detail = []

    try:
        # Ambil data kandidat dulu, lalu tutup koneksi sebelum menulis.
        with a4.db() as c:
            kandidat = {}

            for nama in h.get("peserta") or []:
                baris = c.execute(
                    "SELECT job_id, kandidat_id, nama FROM a4_candidates "
                    "WHERE lower(nama)=lower(?) ORDER BY rowid DESC LIMIT 1",
                    (nama,)
                ).fetchone()

                kandidat[nama] = dict(baris) if baris else None

        for nama, cand in kandidat.items():
            if not cand:
                detail.append({
                    "peserta": nama,
                    "status": "skipped",
                    "pesan": "Bukan kandidat shortlist.",
                })
                continue

            hasil = a4.jalankan({
                "job_id": cand["job_id"],
                "kandidat_id": cand["kandidat_id"],
                "jenis_kegiatan": "tes",
                "tanggal": h["tanggal"],
                "jam_mulai": h["jam_mulai"],
                "durasi_menit": int(h["durasi_menit"]),
                "peserta": list(h["peserta"]),
                "status_jadwal": "disetujui",
            })

            detail.append({
                "peserta": cand["nama"],
                "kandidat_id": cand["kandidat_id"],
                "status": "sent" if hasil.get("status") == "sukses" else "failed",
                "pesan": hasil.get("pesan", ""),
            })

    except Exception as error:
        return {
            **dasar,
            "status": "failed",
            "message": f"{type(error).__name__}: {error}",
        }

    terkirim = [d for d in detail if d["status"] == "sent"]
    gagal = [d for d in detail if d["status"] == "failed"]

    if terkirim and not gagal:
        status = "sent"
        pesan = (
            "Jadwal tes diteruskan untuk "
            + ", ".join(d["peserta"] for d in terkirim) + "."
        )
    elif gagal:
        status = "failed"
        pesan = "; ".join(f"{d['peserta']}: {d['pesan']}" for d in gagal)
    else:
        status = "skipped"
        pesan = (
            "Peserta belum ada di shortlist Assessment, sehingga jadwal "
            "tidak diteruskan. Jalankan proses rekrutmen terlebih dahulu."
        )

    return {**dasar, "status": status, "message": pesan, "detail": detail}


# ============================================================
# PERCAKAPAN TES
# ============================================================

def _pilih_soal(posisi, n=JUMLAH_SOAL):
    semua = a4.select_questions(posisi)

    # Tanpa AI, hanya pilihan ganda yang bisa dinilai otomatis.
    if not PAKAI_AI or a4.rubric_chain is None:
        semua = semua[
            semua.jenis_soal.astype(str).str.casefold() == "pilihan ganda"
        ]

    grup = [g.to_dict("records") for _, g in semua.groupby("kompetensi")]
    soal = []

    # Bergiliran antar kompetensi.
    while len(soal) < n and any(grup):
        for g in grup:
            if g and len(soal) < n:
                soal.append(g.pop(0))

    return soal


def _tampil_soal(sesi):
    q = sesi["soal"][sesi["idx"]]
    i, n = sesi["idx"] + 1, len(sesi["soal"])

    teks = f"**Soal {i}/{n}** ({q['kompetensi']})\n{q['pertanyaan']}"

    if str(q["jenis_soal"]).casefold() == "pilihan ganda":
        opsi = [
            o.strip()
            for o in re.split(
                r"\s*(?=\b[A-D][.)]\s)|\s*\|\s*|\n",
                str(q["opsi"])
            )
            if o.strip()
        ]
        teks += "\n" + "\n".join(opsi) + "\n\nJawab dengan huruf A-D."
    else:
        teks += "\n\nKetik jawabanmu."

    return teks


def _data_progres(sesi):
    """Data terstruktur untuk dashboard saat tes sedang berlangsung."""
    q = sesi["soal"][sesi["idx"]]

    return _aman({
        "type": "assessment_progress",
        "nama": sesi["nama"],
        "kandidat_id": sesi["kandidat_id"],
        "posisi": sesi.get("posisi"),
        "soal_ke": sesi["idx"] + 1,
        "total_soal": len(sesi["soal"]),
        "kompetensi_saat_ini": q["kompetensi"],
        "jenis_soal": str(q["jenis_soal"]),
        "kesulitan": str(q.get("kesulitan", "")),
        "kompetensi_tes": sorted({s["kompetensi"] for s in sesi["soal"]}),
        "ambang_review": float(a4.REVIEW_THRESHOLD),
    })


def _data_hasil(sesi, rep):
    """Data terstruktur hasil tes untuk dashboard."""
    ambang = float(a4.REVIEW_THRESHOLD)
    soal = {str(q["id"]): q for q in sesi["soal"]}

    kompetensi = []

    for nama, v in rep["competency_scores"].items():
        persen = v.get("percentage")

        kompetensi.append({
            "nama": nama,
            "skor": v.get("score"),
            "maksimum": v.get("max_score"),
            "persen": persen,
            "status": (
                "perlu_ditingkatkan"
                if persen is not None and persen < ambang
                else "baik"
            ),
        })

    ulasan = []

    for r in rep["question_results"]:
        q = soal.get(str(r["id"]), {})
        skor, maks = r.get("score"), r.get("max_score")

        ulasan.append({
            "id": str(r["id"]),
            "kompetensi": r.get("kompetensi"),
            "jenis_soal": r.get("jenis_soal"),
            "pertanyaan": q.get("pertanyaan", ""),
            "jawaban": sesi["jawaban"].get(str(r["id"]), ""),
            "kunci": q.get("kunci_jawaban", ""),
            "skor": skor,
            "maksimum": maks,
            "benar": skor is not None and skor == maks,
            "umpan_balik": r.get("feedback", ""),
        })

    lemah = list(rep.get("kompetensi_lemah") or [])
    baik = list(rep.get("kompetensi_baik") or [])

    return _aman({
        "type": "assessment_result",
        "kandidat": {
            "nama": sesi["nama"],
            "kandidat_id": sesi["kandidat_id"],
            "posisi": rep.get("posisi"),
        },
        "ringkasan": {
            "skor": rep.get("score"),
            "maksimum": rep.get("max_score"),
            "persen": rep.get("percentage"),
            "soal_benar": sum(1 for u in ulasan if u["benar"]),
            "total_soal": len(ulasan),
            "jumlah_lemah": len(lemah),
            "jumlah_baik": len(baik),
            "ambang_review": ambang,
        },
        "kompetensi": kompetensi,
        "kompetensi_lemah": lemah,
        "kompetensi_baik": baik,
        "rekomendasi": list(rep.get("rekomendasi_pelatihan") or []),
        "soal": ulasan,
        "workflow": [
            {"step": 1, "label": "Shortlist diterima", "status": "completed"},
            {"step": 2, "label": "Jadwal tes disetujui", "status": "completed"},
            {"step": 3, "label": "Soal dipilih", "status": "completed"},
            {"step": 4, "label": "Jawaban dinilai", "status": "completed"},
            {"step": 5, "label": "Kompetensi dianalisis", "status": "completed"},
            {
                "step": 6,
                "label": "Pelatihan direkomendasikan",
                "status": "completed" if lemah else "waiting",
            },
        ],
        "catatan": (
            "Hasil bersifat internal dan bukan keputusan kelulusan "
            "atau penempatan."
        ),
    })


def _hasil_tes(sesi):
    """Mengembalikan (balasan_singkat, status, data_terstruktur)."""
    payload = {
        "kandidat_id": sesi["kandidat_id"],
        "jawaban": sesi["jawaban"],
        "id_soal": [str(q["id"]) for q in sesi["soal"]],
    }

    mulai = time.perf_counter()

    with _atur_ai():
        r = a4.workflow.invoke({"payload": payload})

    print(
        f"[Assessment] hitung hasil tes: "
        f"{time.perf_counter() - mulai:.2f} detik"
    )

    rep = r.get("internal_result") or {}

    if r.get("status") != "sukses":
        return (
            f"Hasil tes belum bisa dihitung: {r.get('pesan', '-')}",
            "gagal",
            None,
        )

    baris = [
        f"Hasil tes **{sesi['nama']}** ({rep['posisi']}): "
        f"skor {rep['score']}/{rep['max_score']} (**{rep['percentage']}%**)",
        "",
        "Per kompetensi:",
    ]
    baris += [
        f"- {k}: {v['percentage']}%"
        for k, v in rep["competency_scores"].items()
    ]

    if rep.get("kompetensi_lemah"):
        baris += [
            "",
            f"Perlu ditingkatkan (di bawah {a4.REVIEW_THRESHOLD:g}%): "
            + ", ".join(rep["kompetensi_lemah"]),
        ]
    else:
        baris += ["", "Semua kompetensi di atas ambang review."]

    baris += [
        "",
        "Buka tab **Assessment** untuk rincian kompetensi, rekomendasi "
        "pelatihan, dan review soal.",
        "",
        "Catatan: hasil bersifat internal dan bukan keputusan kelulusan "
        "atau penempatan.",
    ]

    return "\n".join(baris), "selesai", _data_hasil(sesi, rep)


def _mulai_tes(session_id, pesan):
    m = re.search(
        r"(?:mulai|kerjakan|ikut)\s+(?:tes|assessment|asesmen)\s*"
        r"(?:untuk|dengan|oleh)?\s*(.*)$",
        pesan,
        re.I
    )
    nama = (m.group(1) if m else "").strip(" .")

    if not nama:
        return {
            "balasan": "Siapa peserta tesnya? Contoh: **mulai tes untuk Maya**.",
            "status": "info",
        }

    with a4.db() as c:
        cand = c.execute(
            "SELECT * FROM a4_candidates WHERE lower(nama) LIKE ? "
            "ORDER BY rowid DESC LIMIT 1",
            (f"%{nama.lower()}%",)
        ).fetchone()

        if not cand:
            return {
                "balasan": (
                    f"Kandidat **{nama}** belum ada di daftar shortlist "
                    "yang diterima Assessment. Proses rekrutmen dulu sampai "
                    "kandidat masuk shortlist."
                ),
                "status": "info",
            }

        jadwal = c.execute(
            "SELECT 1 FROM a4_schedules WHERE job_id=? AND kandidat_id=? "
            "AND jenis_kegiatan='tes' AND status_jadwal='disetujui'",
            (cand["job_id"], cand["kandidat_id"])
        ).fetchone()

    if not jadwal:
        return {
            "balasan": (
                f"Jadwal tes yang disetujui untuk **{cand['nama']}** belum "
                "ada. Jadwalkan dulu di tab Scheduling dengan jenis kegiatan "
                f"**tes** dan peserta **{cand['nama']}**."
            ),
            "status": "info",
        }

    if not a4.canonical(cand["posisi"]):
        return {
            "balasan": (
                f"Bank soal belum tersedia untuk posisi **{cand['posisi']}**. "
                f"Posisi yang punya soal: {', '.join(a4.positions)}."
            ),
            "status": "info",
        }

    soal = _pilih_soal(cand["posisi"])

    if not soal:
        return {
            "balasan": (
                "Soal yang bisa dinilai otomatis belum tersedia untuk "
                "posisi ini."
            ),
            "status": "info",
        }

    TES[session_id] = {
        "kandidat_id": cand["kandidat_id"],
        "nama": cand["nama"],
        "posisi": cand["posisi"],
        "soal": soal,
        "idx": 0,
        "jawaban": {},
    }

    return {
        "balasan": (
            f"Tes untuk **{cand['nama']}** dimulai: {len(soal)} soal. "
            "Ketik **batal** untuk berhenti.\n\n"
            + _tampil_soal(TES[session_id])
        ),
        "status": "menunggu_jawaban",
        "data": _data_progres(TES[session_id]),
    }


def _jawab_soal(session_id, pesan):
    sesi = TES[session_id]
    q = sesi["soal"][sesi["idx"]]

    if str(q["jenis_soal"]).casefold() == "pilihan ganda":
        huruf = a4.answer_letter(pesan)

        if not huruf:
            return {
                "balasan": (
                    "Jawab dengan huruf A, B, C, atau D.\n\n"
                    + _tampil_soal(sesi)
                ),
                "status": "menunggu_jawaban",
                "data": _data_progres(sesi),
            }

        sesi["jawaban"][str(q["id"])] = huruf
    else:
        sesi["jawaban"][str(q["id"])] = pesan.strip()

    sesi["idx"] += 1

    if sesi["idx"] < len(sesi["soal"]):
        return {
            "balasan": _tampil_soal(sesi),
            "status": "menunggu_jawaban",
            "data": _data_progres(sesi),
        }

    teks, status, data = _hasil_tes(sesi)
    del TES[session_id]

    hasil = {"balasan": teks, "status": status}

    if data is not None:
        hasil["data"] = data

    return hasil


# ============================================================
# REKOMENDASI PELATIHAN
# ============================================================

def _rekomendasi_pelatihan(pesan):
    t = pesan.lower()

    # 1. Deteksi posisi.
    posisi = next((v for k, v in a4.aliases.items() if k in t), None)

    if not posisi:
        return {
            "balasan": "Posisi belum dikenali. Contoh: Data Analyst.",
            "status": "info",
        }

    # 2. Ambil kompetensi yang secara eksplisit perlu ditingkatkan.
    pola_lemah = [
        r"(?:masih\s+)?lemah\s+(?:dalam|pada)\s+(.+)",
        r"(?:perlu|harus)\s+ditingkatkan\s+(?:dalam|pada)?\s*(.+)",
        r"belum\s+menguasai\s+(.+)",
        r"kurang\s+(?:menguasai|memahami)\s+(.+)",
    ]

    bagian = None

    for pola in pola_lemah:
        hasil = re.search(pola, pesan, re.I)

        if hasil:
            bagian = hasil.group(1)
            break

    # 3. Jika tidak ada keterangan kelemahan, pakai format
    #    "kompetensi X, Y".
    if bagian is None:
        hasil = re.search(r"kompetensi\s*:?\s*(.+)", pesan, re.I)

        if hasil:
            bagian = hasil.group(1)

    if not bagian:
        return {
            "balasan": (
                "Kompetensi belum terdeteksi. Contoh: rekomendasi pelatihan "
                "posisi Data Analyst kompetensi SQL, Statistik."
            ),
            "status": "info",
        }

    # 4. Bersihkan bagian kalimat yang bukan nama kompetensi.
    bagian = re.sub(
        r"\b(berikan|beri|buat|tolong|rekomendasi|pelatihan)\b.*$",
        "",
        bagian,
        flags=re.I
    )
    bagian = re.sub(r"[.!?]+$", "", bagian.strip())

    # 5. Pecah daftar kompetensi.
    lemah = [
        x.strip()
        for x in re.split(r",|\bdan\b", bagian, flags=re.I)
        if x.strip()
    ]

    # 6. Bersihkan kata penghubung yang tersisa.
    lemah = [
        re.sub(r"^(?:tetapi|namun|dan|atau)\s+", "", x, flags=re.I).strip(" .")
        for x in lemah
    ]
    lemah = list(dict.fromkeys(x for x in lemah if x))

    if not lemah:
        return {
            "balasan": "Kompetensi yang perlu dilatih belum berhasil dikenali.",
            "status": "info",
        }

    # 7. Buat rekomendasi melalui core Agent 4.
    mulai = time.perf_counter()
    r = a4.recommend(posisi, lemah, "performance", use_llm=PAKAI_AI)
    print(
        f"[Assessment] rekomendasi pelatihan: "
        f"{time.perf_counter() - mulai:.2f} detik"
    )
    items = r.get("rekomendasi", [])

    nama_kompetensi = [x["kompetensi"] for x in items]

    balasan = (
        f"Rekomendasi pelatihan untuk **{posisi}** disusun untuk "
        f"{len(items)} kompetensi"
        + (": " + ", ".join(nama_kompetensi) if nama_kompetensi else "")
        + ".\n\nBuka tab **Assessment** untuk melihat materi, aktivitas "
        "pelatihan, dan alasan rekomendasi.\n\n"
        "Catatan: data internal, bukan keputusan penempatan."
    )

    return {
        "balasan": balasan,
        "status": "selesai",
        "data": _aman({
            "type": "training_recommendation",
            "posisi": posisi,
            "kompetensi_input": lemah,
            "rekomendasi": items,
            "penjelasan_ai": r.get("penjelasan_ai"),
            "catatan": r.get("catatan", "Data internal; bukan keputusan penempatan."),
        }),
    }


# ============================================================
# PINTU MASUK CHAT / FORM UNTUK AGENT 4
# ============================================================

def jawab_assessment(session_id: str, pesan: str) -> dict:
    """Pintu masuk chat untuk Agent 4."""
    if not SIAP:
        return {
            "balasan": (
                "Fitur Assessment belum aktif: file dataset Agent 4 belum "
                f"lengkap di backend/data/agent4/. ({ALASAN})"
            ),
            "status": "info",
        }

    if session_id in TES:
        if re.search(r"\b(batal|batalkan|stop)\b", pesan, re.I):
            del TES[session_id]
            return {"balasan": "Tes dibatalkan.", "status": "info"}

        return _jawab_soal(session_id, pesan)

    if re.search(r"rekomendasi\s+pelatihan", pesan, re.I):
        return _rekomendasi_pelatihan(pesan)

    if re.search(r"(mulai|kerjakan|ikut)\s+(tes|assessment|asesmen)", pesan, re.I):
        return _mulai_tes(session_id, pesan)

    return {
        "balasan": (
            "Perintah Assessment: **mulai tes untuk [nama kandidat]** atau "
            "**rekomendasi pelatihan posisi Data Analyst kompetensi SQL, "
            "Statistik**."
        ),
        "status": "info",
    }
