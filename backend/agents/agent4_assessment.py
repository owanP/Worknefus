"""Agent 4 - Assessment & Training Agent (LangGraph + LangChain).
Kode milik teman (dari notebook Agent4_Assessment_Training.ipynb), dikonversi ke modul Python:
database memakai config.DB_PATH, dataset dibaca dari backend/data/agent4/, dan LLM memakai Gemini bila ada
GOOGLE_API_KEY, atau OpenRouter bila ada OPENROUTER_API_KEY. Tanpa LLM, soal uraian dinilai dengan skor manual."""
import json, os, re, sqlite3
from datetime import datetime
from pathlib import Path
from typing import Literal, TypedDict
import pandas as pd

from config import DB_PATH, BASE_DIR
from llm import get_llm

# ---------- Dataset (6 file CSV milik tim) ----------
FOLDER_DATA = BASE_DIR / "data" / "agent4"
EXPECTED = {"abilities.csv", "essential_skills.csv", "job_titles.csv", "knowledge.csv",
            "occupation_data.csv", "bank_soal_assessment_4_posisi.csv"}
_hilang = sorted(n for n in EXPECTED if not (FOLDER_DATA / n).exists())
if _hilang:
    raise FileNotFoundError(f"File dataset Agent 4 belum ada di {FOLDER_DATA}: {_hilang}")
raw = {n: pd.read_csv(FOLDER_DATA / n, low_memory=False) for n in sorted(EXPECTED)}

def norm_onet(df):
    return df.copy().rename(columns={"O*NET-SOC Code":"onet_soc_code","Title":"occupation_title","Element ID":"element_id",
      "Element Name":"element_name","Scale ID":"scale_id","Scale Name":"scale_name","Data Value":"data_value",
      "Recommend Suppress":"recommend_suppress","Not Relevant":"not_relevant","Standard Error":"standard_error",
      "Lower CI Bound":"lower_ci_bound","Upper CI Bound":"upper_ci_bound","Domain Source":"domain_source"})
work={n:d.copy(deep=True) for n,d in raw.items()}
for n in ["abilities.csv","essential_skills.csv","job_titles.csv","knowledge.csv","occupation_data.csv"]:work[n]=norm_onet(work[n])
bank=work["bank_soal_assessment_4_posisi.csv"].copy()
bank["skor_maksimal"]=pd.to_numeric(bank["skor_maksimal"],errors="coerce")
if bank["skor_maksimal"].isna().any() or (bank["skor_maksimal"]<=0).any():raise ValueError("skor_maksimal harus positif")
aliases={"data analyst":"Data Analyst","business intelligence analyst":"Business Intelligence Analyst","data scientist":"Data Scientist","market research analyst":"Market Research Analyst"}
def canonical(pos):return aliases.get(str(pos).strip().casefold())
positions=sorted(bank["posisi"].dropna().astype(str).str.strip().unique())


POSITION_CODE={"Business Intelligence Analyst":"15-2051.01","Data Scientist":"15-2051.00","Market Research Analyst":"13-1161.00","Data Analyst":"15-2051.00"}
DATA_ANALYST_CANDIDATES={"13-2099.01":"Financial Quantitative Analysts","15-1243.00":"Database Architects","15-2041.00":"Statisticians","15-2051.00":"Data Scientists","15-2051.01":"Business Intelligence Analysts","19-1029.01":"Bioinformatics Scientists","19-3022.00":"Survey Researchers","19-4061.00":"Social Science Research Assistants"}
def onet_candidates(title):
    d=work["job_titles.csv"]
    return d[d["Job Title"].astype(str).str.casefold().eq(title.casefold())][["onet_soc_code","occupation_title","Job Title"]].drop_duplicates()
def profile(pos,n=10):
    pos=canonical(pos) or pos;code=POSITION_CODE.get(pos)
    out={"posisi":pos,"kode_onet":code,"status":"terpetakan" if code else "tinjauan_manual","kompetensi_bank":sorted(bank.loc[bank.posisi.eq(pos),"kompetensi"].dropna().unique()),"skills":[],"knowledge":[],"abilities":[]}
    if not code:return out
    for key,file in [("skills","essential_skills.csv"),("knowledge","knowledge.csv"),("abilities","abilities.csv")]:
        d=work[file];s=d[(d.onet_soc_code==code)&(d.scale_name=="Importance")]
        out[key]=s.sort_values("data_value",ascending=False)[["element_name","data_value"]].head(n).to_dict("records")
    return out
profiles={p:profile(p) for p in positions}


required=["id","posisi","kompetensi","jenis_soal","kesulitan","pertanyaan","opsi","kunci_jawaban","rubrik","skor_maksimal","alasan","acuan_onet","label_data"]
assert not (set(required)-set(bank.columns)),set(required)-set(bank.columns)
bank_report={"duplicate_id":int(bank.id.duplicated().sum()),"empty_question":int(bank.pertanyaan.astype(str).str.strip().eq("").sum()),
 "empty_key":int(bank.kunci_jawaban.astype(str).str.strip().eq("").sum()),"empty_rubric":int(bank.rubrik.astype(str).str.strip().eq("").sum()),
 "empty_options_by_type":bank.loc[bank.opsi.astype(str).str.strip().eq(""),"jenis_soal"].value_counts().to_dict(),
 "labels":bank.label_data.value_counts().to_dict(),"types":bank.groupby(["posisi","jenis_soal"]).size().unstack(fill_value=0).to_dict("index")}
assert not any(bank_report[k] for k in ["duplicate_id","empty_question","empty_key","empty_rubric"])


REVIEW_THRESHOLD=70.0
def select_questions(pos,count=None):
    pos=canonical(pos) or pos;d=bank[bank.posisi.eq(pos)].copy()
    if d.empty:raise ValueError(f"Bank soal tidak ditemukan: {pos}")
    if count is None or count>=len(d):return d.reset_index(drop=True)
    if count<=0:raise ValueError("count harus positif")
    groups=[g for _,g in d.groupby(["kompetensi","kesulitan"],sort=True)];out=[]
    while len(out)<count and any(len(g) for g in groups):
        for i,g in enumerate(groups):
            if len(g) and len(out)<count:out.append(g.iloc[0]);groups[i]=g.iloc[1:]
    return pd.DataFrame(out).reset_index(drop=True)
def answer_letter(x):
    m=re.match(r"^\s*([A-D])(?:[.)\s]|$)",str(x),re.I);return m.group(1).upper() if m else None
def score_mc(answer,key,mx):
    ok=answer_letter(answer) is not None and answer_letter(answer)==answer_letter(key)
    return {"score":int(mx) if ok else 0,"max_score":int(mx),"feedback":"Sesuai kunci." if ok else "Tidak sesuai kunci.","method":"answer_key"}
def _score_rubric_asli(q,answer,manual=None):
    mx=int(q["skor_maksimal"])
    if manual is not None:
        if not isinstance(manual,int) or not 0<=manual<=mx:raise ValueError(f"Skor {q['id']} harus dalam rentang 0..{mx}")
        return {"score":manual,"max_score":mx,"feedback":"Dinilai manual sesuai rubrik.","method":"manual"}
    if rubric_chain is None:return {"score":None,"max_score":mx,"feedback":"Perlu Gemini atau skor manual.","method":"pending"}
    g=rubric_chain.invoke({"question":q["pertanyaan"],"key":q["kunci_jawaban"],"rubric":q["rubrik"],"maximum":mx,"answer":answer})
    return {"score":max(0,min(mx,int(g.score))),"max_score":mx,"feedback":g.feedback,"criteria_met":g.criteria_met,"method":"gemini"}
def evaluate(pos,answers,manual_scores=None,count=None,question_ids=None):
    qs=select_questions(pos,count)
    if question_ids:qs=bank[bank.id.astype(str).isin([str(i) for i in question_ids])].reset_index(drop=True)
    manual_scores=manual_scores or {};rows=[]
    for q in qs.to_dict("records"):
        qid=str(q["id"])
        if qid not in answers:r={"score":None,"max_score":int(q["skor_maksimal"]),"feedback":"Jawaban belum ada.","method":"missing"}
        elif q["jenis_soal"].casefold()=="pilihan ganda":r=score_mc(answers[qid],q["kunci_jawaban"],q["skor_maksimal"])
        else:r=score_rubric(q,str(answers[qid]),manual_scores.get(qid))
        rows.append({"id":qid,"kompetensi":q["kompetensi"],"jenis_soal":q["jenis_soal"],**r})
    done=all(r["score"] is not None for r in rows);got=sum(r["score"] or 0 for r in rows);mx=sum(r["max_score"] for r in rows);cs={}
    for comp in sorted({r["kompetensi"] for r in rows}):
        a=[r for r in rows if r["kompetensi"]==comp];valid=all(r["score"] is not None for r in a);cm=sum(r["max_score"] for r in a);cg=sum(r["score"] or 0 for r in a)
        cs[comp]={"score":cg if valid else None,"max_score":cm,"percentage":round(100*cg/cm,2) if valid and cm else None}
    return {"posisi":canonical(pos) or pos,"score":got if done else None,"max_score":mx,"percentage":round(100*got/mx,2) if done and mx else None,"grading_complete":done,"question_results":rows,"competency_scores":cs}
def weak(report):return [k for k,v in report["competency_scores"].items() if v["percentage"] is not None and v["percentage"]<REVIEW_THRESHOLD]

def score_rubric(q,answer,manual=None):
    """Pembungkus: jika penilaian AI gagal, soal uraian ditandai pending (perlu skor manual)."""
    try:return _score_rubric_asli(q,answer,manual)
    except ValueError:raise
    except Exception:return {"score":None,"max_score":int(q["skor_maksimal"]),"feedback":"Penilaian AI gagal; perlu skor manual.","method":"pending"}



def _recommend_asli(pos, weak_items, source: Literal["assessment", "performance"], context=None, use_llm=True):
    pos = canonical(pos) or pos
    role = bank[bank.posisi.eq(pos)]
    items = []

    # Alias input pengguna ke kompetensi yang tersedia di bank
    alias_map = {
        "sql": [
            "SQL: filter dan agregasi",
            "SQL: JOIN",
            "SQL: agregasi bersyarat"
        ],
        "statistik": [
            "Analisis data dan statistik deskriptif"
        ]
    }

    # Materi dan aktivitas pelatihan offline
    training_map = {
        "sql: filter dan agregasi": {
            "materi": "Penggunaan SELECT, WHERE, GROUP BY, HAVING, COUNT, SUM, dan AVG untuk mengambil serta meringkas data berdasarkan kondisi tertentu.",
            "aktivitas": [
                "Pelajari SELECT, WHERE, GROUP BY, dan fungsi agregasi COUNT, SUM, serta AVG.",
                "Praktikkan analisis data transaksi dengan memfilter data berdasarkan status, lalu hitung jumlah dan total transaksi per kategori.",
                "Periksa hasil query dan pastikan jumlah serta nilai agregasi sesuai dengan data yang digunakan."
            ]
        },
        "sql: join": {
            "materi": "Relasi antar tabel, primary key, foreign key, INNER JOIN, LEFT JOIN, dan penggunaan ON untuk menggabungkan data.",
            "aktivitas": [
                "Pelajari hubungan antar tabel, key, dan perbedaan INNER JOIN dengan LEFT JOIN.",
                "Praktikkan penggabungan tabel pelanggan dan transaksi menggunakan customer ID.",
                "Validasi hasil JOIN dengan memeriksa data yang tidak cocok, hilang, atau terduplikasi."
            ]
        },
        "sql: agregasi bersyarat": {
            "materi": "Agregasi berdasarkan kondisi menggunakan WHERE, CASE WHEN, COUNT, SUM, dan GROUP BY untuk menghasilkan ringkasan sesuai kriteria bisnis.",
            "aktivitas": [
                "Pelajari penggunaan WHERE dan CASE WHEN untuk membentuk kondisi dalam analisis data.",
                "Praktikkan perhitungan jumlah transaksi berstatus paid dan total pendapatannya per pelanggan.",
                "Bandingkan hasil agregasi dengan data sumber untuk memastikan kondisi dan perhitungan sudah benar."
            ]
        },
        "analisis data dan statistik deskriptif": {
            "materi": "Statistik deskriptif meliputi mean, median, modus, minimum, maksimum, rentang, distribusi data, dan pengaruh outlier terhadap hasil analisis.",
            "aktivitas": [
                "Pelajari mean, median, modus, rentang, distribusi data, serta karakteristik outlier.",
                "Praktikkan analisis pada dataset penjualan dan bandingkan mean dengan median ketika terdapat nilai ekstrem.",
                "Interpretasikan hasil statistik dan tentukan ukuran yang paling sesuai untuk menggambarkan kondisi data."
            ]
        }
    }

    for comp in dict.fromkeys(str(x).strip() for x in weak_items if str(x).strip()):

        # Cek apakah input memiliki alias
        aliases = alias_map.get(comp.casefold())

        if aliases:
            match = role[
                role.kompetensi.astype(str).str.casefold().isin(
                    [a.casefold() for a in aliases]
                )
            ]
        else:
            # Pencarian exact match
            match = role[
                role.kompetensi.astype(str).str.casefold().eq(comp.casefold())
            ]

            if match.empty:
                match = bank[
                    bank.kompetensi.astype(str).str.casefold().eq(comp.casefold())
                ]

        if match.empty:
            materi = training_map.get(comp.casefold())

            items.append({
                "kompetensi": comp,
                "materi_latihan": (
                    materi["materi"] if materi
                    else f"Latihan terarah dan praktik terukur untuk {comp}."
                ),
                "alasan": "Tim perlu menetapkan materi untuk kompetensi ini.",
                "basis": "usulan_internal_perlu_tinjauan",
                "acuan_onet": "",
                "aktivitas": (
                    materi["aktivitas"] if materi
                    else [
                        f"Pelajari konsep inti {comp}.",
                        f"Kerjakan studi kasus terkait {comp}.",
                        "Minta umpan balik menggunakan rubrik."
                    ]
                )
            })

        else:
            # Setiap kompetensi yang cocok dari bank dibuat sebagai rekomendasi
            for _, q in match.iterrows():
                kompetensi_bank = str(q.kompetensi)
                materi = training_map.get(kompetensi_bank.casefold())

                items.append({
                    "kompetensi": kompetensi_bank,
                    "materi_latihan": (
                        materi["materi"] if materi
                        else f"Latihan terarah dan praktik terukur untuk {kompetensi_bank}."
                    ),
                    "alasan": str(q.alasan),
                    "basis": "bank_soal_assessment",
                    "acuan_onet": str(q.acuan_onet),
                    "aktivitas": (
                        materi["aktivitas"] if materi
                        else [
                            f"Pelajari konsep inti {kompetensi_bank}.",
                            f"Kerjakan studi kasus terkait {kompetensi_bank}.",
                            "Minta umpan balik menggunakan rubrik."
                        ]
                    )
                })

    out = {
        "sumber_rekomendasi": source,
        "posisi": pos,
        "rekomendasi": items,
        "catatan": "Data internal; bukan keputusan penempatan."
    }

    if use_llm and train_chain is not None and items:
        x = train_chain.invoke({
            "position": pos,
            "recommendations": json.dumps(items, ensure_ascii=False),
            "context": json.dumps(context or {}, ensure_ascii=False)
        })
        out["penjelasan_ai"] = x.model_dump()

    return out


def recommend(pos,weak_items,source,context=None,use_llm=True):
    """Pembungkus: jika penjelasan AI gagal, rekomendasi tetap dibuat tanpa penjelasan AI."""
    try:return _recommend_asli(pos,weak_items,source,context,use_llm)
    except Exception:return _recommend_asli(pos,weak_items,source,context,False)


from pydantic import BaseModel,Field
from langchain_core.prompts import ChatPromptTemplate
class RubricGrade(BaseModel):
    score:int=Field(description="Integer 0..skor maksimum sesuai rubrik")
    criteria_met:list[str]
    feedback:str
class TrainingExplanation(BaseModel):
    summary:str
    rationale:list[str]
    next_steps:list[str]
    limitation:str
rubric_chain=None;train_chain=None
def _buat_llm():
    key=os.getenv("GOOGLE_API_KEY") or os.getenv("GEMINI_API_KEY")
    if key:
        try:
            from langchain_google_genai import ChatGoogleGenerativeAI
            return ChatGoogleGenerativeAI(model=os.getenv("GEMINI_MODEL","gemini-3.8-flash"),api_key=key,temperature=0)
        except Exception:pass
    return get_llm()   # OpenRouter (None bila tidak ada API key)
llm=_buat_llm()
if llm is not None:
    rp=ChatPromptTemplate.from_messages([("system","Nilai hanya dengan rubrik. Jangan tambah kriteria. Skor integer 0..maksimum. Beri penilaian sebagai dukungan reviewer manusia, bukan keputusan seleksi kerja."),
      ("human","Pertanyaan: {question}\nKunci: {key}\nRubrik: {rubric}\nMaksimum: {maximum}\nJawaban: {answer}")])
    rubric_chain=rp|llm.with_structured_output(RubricGrade)
    tp = ChatPromptTemplate.from_messages([
    ("system", """
Kamu adalah AI pendamping pengembangan kompetensi karyawan.

Tugasmu adalah menyusun rekomendasi pelatihan yang praktis,
spesifik, dan relevan berdasarkan data rekomendasi yang diberikan.

Aturan:
1. Gunakan bahasa Indonesia yang mudah dipahami.
2. Jelaskan materi secara spesifik sesuai kompetensi, jangan memberikan
   aktivitas generik yang sama untuk semua kompetensi.
3. Berikan langkah belajar yang bisa dilakukan secara berurutan.
4. Buat next_steps yang berisi tindakan nyata, latihan praktik,
   dan cara mengevaluasi pemahaman.
5. Jika kompetensi berkaitan dengan SQL, berikan latihan query
   yang relevan dengan kompetensinya.
6. Jika kompetensi berkaitan dengan statistik, berikan latihan
   analisis data yang sesuai.
7. Jangan mengarang sumber, referensi, atau klaim O*NET.
8. Bedakan informasi yang berasal dari data dengan saran yang
   kamu hasilkan sendiri.
9. Jika konteks kurang lengkap, tetap berikan saran yang berguna
   tetapi jelaskan keterbatasannya.
10. Jangan memberikan keputusan penerimaan, penolakan, atau
    penempatan karyawan.

Format:
- summary: ringkasan rekomendasi pelatihan.
- rationale: alasan mengapa kompetensi tersebut perlu dipelajari.
- next_steps: langkah belajar yang konkret dan berurutan.
- limitation: keterbatasan data atau rekomendasi.
"""),
    ("human", """
Posisi: {position}

Rekomendasi kompetensi:
{recommendations}

Konteks tambahan:
{context}

Buat rekomendasi pelatihan yang relevan dengan kompetensi di atas.
""")
])

train_chain = tp | llm.with_structured_output(TrainingExplanation)

from langgraph.graph import StateGraph,START,END
class State(TypedDict,total=False):
    payload:dict;flow_type:str;valid:bool;errors:list;status:str;pesan:str;internal_result:dict
REQ={"recruitment":{"job_id","posisi","shortlist"},
"scheduling":{"job_id","kandidat_id","jenis_kegiatan","tanggal","jam_mulai","durasi_menit","peserta","status_jadwal"},
"performance":{"karyawan_id","posisi","skor_kinerja","kategori","kompetensi_lemah","perlu_redeployment","alasan"}}
def identify(p):
    k=set(p)
    if {"kandidat_id","jawaban"}<=k and not ({"job_id","jenis_kegiatan"}&k):return "internal_assessment"
    hits=[n for n,r in REQ.items() if r<=k]
    return hits[0] if len(hits)==1 else "unknown"
def validate(p,f):
    errors=[];req=REQ.get(f,{"kandidat_id","jawaban"} if f=="internal_assessment" else None)
    if req is None:return ["Input tidak sesuai B.2/B.3/B.6/submission internal."]
    if req-set(p):errors.append(f"Field wajib kurang: {sorted(req-set(p))}")
    if f=="recruitment":
        if not isinstance(p.get("shortlist"),list) or not p["shortlist"]:errors.append("shortlist harus list tidak kosong")
        else:
            for i,x in enumerate(p["shortlist"]):
                if not isinstance(x,dict) or not {"kandidat_id","nama","skor_kecocokan","skill"}<=set(x):errors.append(f"shortlist[{i}] tidak sesuai B.2")
    if f=="scheduling":
        try:datetime.strptime(str(p.get("tanggal")),"%Y-%m-%d");datetime.strptime(str(p.get("jam_mulai")),"%H:%M")
        except ValueError:errors.append("tanggal YYYY-MM-DD dan jam_mulai HH:MM")
        if not isinstance(p.get("durasi_menit"),int) or p.get("durasi_menit",0)<=0:errors.append("durasi_menit harus positif")
        if p.get("jenis_kegiatan") not in {"wawancara","tes","onboarding","pelatihan","evaluasi"}:errors.append("jenis_kegiatan tidak sesuai B.3")
        if p.get("status_jadwal") not in {"disetujui","bentrok"}:errors.append("status_jadwal tidak valid")
        if not isinstance(p.get("peserta"),list):errors.append("peserta harus list")
    if f=="performance":
        if not isinstance(p.get("kompetensi_lemah"),list):errors.append("kompetensi_lemah harus list")
        if not isinstance(p.get("perlu_redeployment"),bool):errors.append("perlu_redeployment harus boolean")
        if p.get("kategori") not in {"baik","cukup","perlu ditingkatkan"}:errors.append("kategori tidak sesuai B.6")
    if f=="internal_assessment" and not isinstance(p.get("jawaban"),dict):errors.append("jawaban internal harus dictionary")
    return errors


from contextlib import contextmanager
@contextmanager
def db():
    Path(DB_PATH).parent.mkdir(parents=True,exist_ok=True)
    connection=sqlite3.connect(DB_PATH)
    connection.row_factory=sqlite3.Row
    try:
        yield connection
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()
def init_db():
    with db() as c:
        c.executescript("""
    CREATE TABLE IF NOT EXISTS a4_candidates(job_id TEXT,kandidat_id TEXT,nama TEXT,posisi TEXT,skor_kecocokan REAL,skill_json TEXT,PRIMARY KEY(job_id,kandidat_id));
    CREATE TABLE IF NOT EXISTS a4_schedules(job_id TEXT,kandidat_id TEXT,jenis_kegiatan TEXT,tanggal TEXT,jam_mulai TEXT,durasi_menit INTEGER,peserta_json TEXT,status_jadwal TEXT,PRIMARY KEY(job_id,kandidat_id,jenis_kegiatan,tanggal,jam_mulai));
    CREATE TABLE IF NOT EXISTS a4_assessments(kandidat_id TEXT,job_id TEXT,posisi TEXT,report_json TEXT,created_at TEXT DEFAULT CURRENT_TIMESTAMP,PRIMARY KEY(kandidat_id,job_id));
    CREATE TABLE IF NOT EXISTS a4_performance(karyawan_id TEXT,posisi TEXT,input_json TEXT,created_at TEXT DEFAULT CURRENT_TIMESTAMP);
    CREATE TABLE IF NOT EXISTS a4_training(subject_id TEXT,source TEXT,posisi TEXT,report_json TEXT,created_at TEXT DEFAULT CURRENT_TIMESTAMP);
        """)
def save_recruitment(p):
    pos=canonical(p["posisi"]) or p["posisi"]
    with db() as c:
        for x in p["shortlist"]:c.execute("INSERT OR REPLACE INTO a4_candidates VALUES(?,?,?,?,?,?)",(str(p["job_id"]),str(x["kandidat_id"]),x["nama"],pos,float(x["skor_kecocokan"]),json.dumps(x["skill"],ensure_ascii=False)))
    return {"status":"sukses","pesan":"Shortlist tersimpan."}
def save_schedule(p):
    with db() as c:
        found=c.execute("SELECT 1 FROM a4_candidates WHERE job_id=? AND kandidat_id=?",(str(p["job_id"]),str(p["kandidat_id"]))).fetchone()
        if not found:return {"status":"gagal","pesan":"Kandidat tidak ditemukan pada shortlist job_id tersebut."}
        c.execute("INSERT OR REPLACE INTO a4_schedules VALUES(?,?,?,?,?,?,?,?)",(str(p["job_id"]),str(p["kandidat_id"]),p["jenis_kegiatan"],p["tanggal"],p["jam_mulai"],p["durasi_menit"],json.dumps(p["peserta"],ensure_ascii=False),p["status_jadwal"]))
    if p["status_jadwal"]!="disetujui":return {"status":"gagal","pesan":"Jadwal belum disetujui; tes tidak dapat dijalankan."}
    return {"status":"sukses","pesan":"Jadwal tes disetujui."}
def save_performance(p):
    pos=canonical(p["posisi"]) or p["posisi"];r=recommend(pos,p["kompetensi_lemah"],"performance",p)
    with db() as c:
        c.execute("INSERT INTO a4_performance(karyawan_id,posisi,input_json) VALUES(?,?,?)",(str(p["karyawan_id"]),pos,json.dumps(p,ensure_ascii=False)))
        c.execute("INSERT INTO a4_training(subject_id,source,posisi,report_json) VALUES(?,?,?,?)",(str(p["karyawan_id"]),"performance",pos,json.dumps(r,ensure_ascii=False)))
    return r
def run_assessment(p):
    kid=str(p["kandidat_id"])
    with db() as c:
        cand=c.execute("SELECT * FROM a4_candidates WHERE kandidat_id=? ORDER BY rowid DESC LIMIT 1",(kid,)).fetchone()
        if not cand:return {"status":"gagal","pesan":"Kandidat belum diterima dari Recruitment."}
        sched=c.execute("SELECT 1 FROM a4_schedules WHERE job_id=? AND kandidat_id=? AND jenis_kegiatan='tes' AND status_jadwal='disetujui' LIMIT 1",(cand["job_id"],kid)).fetchone()
        if not sched:return {"status":"gagal","pesan":"Jadwal tes disetujui belum ditemukan."}
    r=evaluate(cand["posisi"],p["jawaban"],p.get("skor_rubrik_manual"),p.get("jumlah_soal"),p.get("id_soal"))
    if not r["grading_complete"]:return {"status":"gagal","pesan":"Penilaian belum lengkap; isi skor manual atau aktifkan Gemini.","internal_report":r}
    r["kompetensi_lemah"]=weak(r);r["kompetensi_baik"]=[n for n,s in r["competency_scores"].items() if s["percentage"] is not None and s["percentage"]>=REVIEW_THRESHOLD]
    tr=recommend(cand["posisi"],r["kompetensi_lemah"],"assessment",r);r["rekomendasi_pelatihan"]=tr["rekomendasi"]
    with db() as c:
        c.execute("INSERT OR REPLACE INTO a4_assessments(kandidat_id,job_id,posisi,report_json) VALUES(?,?,?,?)",(kid,cand["job_id"],cand["posisi"],json.dumps(r,ensure_ascii=False)))
        if tr["rekomendasi"]:c.execute("INSERT INTO a4_training(subject_id,source,posisi,report_json) VALUES(?,?,?,?)",(kid,"assessment",cand["posisi"],json.dumps(tr,ensure_ascii=False)))
    return {"status":"sukses","pesan":"Assessment selesai; hasil disimpan internal.","internal_report":r}
def validate_node(s):
    f=identify(s.get("payload",{}));e=validate(s.get("payload",{}),f);return {"flow_type":f,"errors":e,"valid":not e}
def route(s):return s["flow_type"] if s["valid"] else "invalid"
def recruit_node(s):return save_recruitment(s["payload"])
def schedule_node(s):return save_schedule(s["payload"])
def perf_node(s):
    r=save_performance(s["payload"]);return {"status":"sukses","pesan":"Training disimpan internal.","internal_result":r}
def assess_node(s):
    r=run_assessment(s["payload"]);return {"status":r["status"],"pesan":r["pesan"],"internal_result":r.get("internal_report",{})}
def invalid_node(s):return {"status":"gagal","pesan":"; ".join(s["errors"] or ["Input tidak valid."])}
b=StateGraph(State)
for n,f in [("validate",validate_node),("recruitment",recruit_node),("schedule",schedule_node),("performance",perf_node),("assessment",assess_node),("invalid",invalid_node)]:b.add_node(n,f)
b.add_edge(START,"validate")
b.add_conditional_edges("validate",route,{"recruitment":"recruitment","scheduling":"schedule","performance":"performance","internal_assessment":"assessment","invalid":"invalid"})
for n in ["recruitment","schedule","performance","assessment","invalid"]:b.add_edge(n,END)
workflow=b.compile();init_db()


def jalankan(input:dict)->dict:
    if not isinstance(input,dict):return {"status":"gagal","pesan":"Input harus dictionary/JSON object."}
    try:
        r=workflow.invoke({"payload":input})
        return {"status":r.get("status","gagal"),"pesan":r.get("pesan","Workflow tidak memberi pesan.")}
    except Exception as exc:
        return {"status":"gagal","pesan":f"Input gagal diproses: {type(exc).__name__}: {exc}"}
def build_placement_output(karyawan_id,nama,posisi,lokasi_kerja,tanggal_mulai,kandidat_lolos,keputusan_penempatan):
    if not kandidat_lolos or not keputusan_penempatan:return {"status":"gagal","pesan":"B.4 menunggu keputusan lulus dan penempatan."}
    try:datetime.strptime(tanggal_mulai,"%Y-%m-%d")
    except ValueError:return {"status":"gagal","pesan":"tanggal_mulai harus YYYY-MM-DD."}
    if any(not str(x).strip() for x in [karyawan_id,nama,posisi,lokasi_kerja]):return {"status":"gagal","pesan":"Field B.4 tidak boleh kosong."}
    return {"status":"sukses","pesan":"Data kandidat yang ditempatkan siap dikirim.","karyawan_id":karyawan_id,"nama":nama,"posisi":posisi,"lokasi_kerja":lokasi_kerja,"tanggal_mulai":tanggal_mulai}
