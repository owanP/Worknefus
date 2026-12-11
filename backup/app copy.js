const $ = id => document.getElementById(id);


/* =========================================================
   SESSION CHATBOT PUSAT
========================================================= */

let sid = localStorage.getItem("worknefus_central_sid");

if (!sid) {
  sid = "s-" + Math.random().toString(36).slice(2, 10);
  localStorage.setItem("worknefus_central_sid", sid);
}

function gunakanSesiAgent() {
  return sid;
}


/* =========================================================
   UTILITAS
========================================================= */

const esc = value =>
  String(value ?? "").replace(/[&<>"']/g, karakter => ({
    "&": "&amp;",
    "<": "&lt;",
    ">": "&gt;",
    '"': "&quot;",
    "'": "&#39;"
  })[karakter]);


/*
 * Mengubah teks sederhana dari backend menjadi HTML.
 * Mendukung **tebal**, *miring*, bullet list, dan baris baru.
 */
const format = value => {
  const baris = esc(value)
    .replace(/\*\*(.+?)\*\*/g, "<b>$1</b>")
    .replace(/\*(.+?)\*/g, "<i>$1</i>")
    .split("\n");

  let output = "";
  let daftarTerbuka = false;

  for (const barisTeks of baris) {
    const bullet = barisTeks.match(/^\s*[-•]\s+(.*)$/);

    if (bullet) {
      if (!daftarTerbuka) {
        output += "<ul>";
        daftarTerbuka = true;
      }

      output += `<li>${bullet[1]}</li>`;
      continue;
    }

    if (daftarTerbuka) {
      output += "</ul>";
      daftarTerbuka = false;
    }

    output += barisTeks.trim() === ""
      ? "<br>"
      : `${barisTeks}<br>`;
  }

  if (daftarTerbuka) {
    output += "</ul>";
  }

  return output;
};


function angka(nilai, desimal = 1) {
  const nomor = Number(nilai);

  if (!Number.isFinite(nomor)) {
    return "0";
  }

  return nomor.toLocaleString("id-ID", {
    minimumFractionDigits: 0,
    maximumFractionDigits: desimal
  });
}


/* Merapikan huruf besar/kecil nama dan skill (hanya satu definisi). */
const LABEL_SKILL = {
  "sql": "SQL",
  "power bi": "Power BI",
  "python": "Python",
  "excel": "Excel",
  "microsoft excel": "Microsoft Excel",
  "tableau": "Tableau",
  "javascript": "JavaScript",
  "html": "HTML",
  "css": "CSS",
  "c++": "C++",
  "c#": "C#",
  "php": "PHP",
  "git": "Git",
  "github": "GitHub",
  "machine learning": "Machine Learning",
  "deep learning": "Deep Learning",
  "data analysis": "Data Analysis",
  "data cleaning": "Data Cleaning",
  "data visualization": "Data Visualization",
  "microsoft office": "Microsoft Office"
};

function rapikanLabel(teks) {
  const kecil = String(teks ?? "").trim().toLowerCase();

  if (LABEL_SKILL[kecil]) {
    return LABEL_SKILL[kecil];
  }

  return kecil.replace(
    /\b\p{L}/gu,
    huruf => huruf.toUpperCase()
  );
}


/* =========================================================
   KOMUNIKASI BACKEND
========================================================= */

async function api(url, opsi = {}) {
  const response = await fetch(url, opsi);

  const data = await response
    .json()
    .catch(() => ({}));

  if (!response.ok) {
    throw new Error(
      typeof data.detail === "string"
        ? data.detail
        : `Server gagal memproses data (${response.status}).`
    );
  }

  return data;
}


const kirimJSON = (url, isi) =>
  api(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(isi || {})
  });


function unggahCV(kandidatId, file) {
  const formData = new FormData();

  formData.append("session_id", sid);
  formData.append("kandidat_id", kandidatId);
  formData.append("file", file);

  return api("/api/upload-cv", {
    method: "POST",
    body: formData
  });
}


const kirimCS = (jenisPengguna, data) =>
  kirimJSON("/api/form/customer-support", {
    jenis_pengguna: jenisPengguna,
    data,
    session_id: sid
  });


const assess = pesan =>
  kirimJSON("/api/form/assessment", {
    session_id: sid,
    pesan
  });


const daftar = async (tabel, pembuatTeks) => {
  const data = await api(`/api/data/${tabel}`);

  return data.map(item => [
    item.id,
    pembuatTeks(item)
  ]);
};


/* =========================================================
   PEMBUAT KOLOM FORM
========================================================= */

function kolom([nama, label, tipe = "text", pilihan]) {
  let input;

  if (tipe === "select") {
    const daftarPilihan = Array.isArray(pilihan) ? pilihan : [];

    input = `
      <select name="${esc(nama)}" required>
        <option value="">-- Pilih ${esc(label)} --</option>
        ${daftarPilihan.map(([value, teks]) => `
          <option value="${esc(value)}">${esc(teks)}</option>
        `).join("")}
      </select>
    `;
  } else if (tipe === "textarea") {
    input = `<textarea name="${esc(nama)}" rows="3" required></textarea>`;
  } else {
    const atributTambahan =
      tipe === "file"
        ? 'accept="application/pdf"'
        : tipe === "number"
          ? 'min="0" step="any"'
          : "";

    const wajib = label.toLowerCase().includes("opsional")
      ? ""
      : "required";

    input = `
      <input
        name="${esc(nama)}"
        type="${esc(tipe)}"
        ${atributTambahan}
        ${wajib}
      >
    `;
  }

  return `<label>${esc(label)}${input}</label>`;
}


/* =========================================================
   DEFINISI ENAM AGENT
========================================================= */

const AGEN = [

  /* ---------- AGENT 1: CUSTOMER SUPPORT ---------- */
  {
    nama: "Customer Support Agent",
    kunci: "customer_support",
    warna: "#0e6b6f",
    info: "Kebutuhan tenaga kerja perusahaan dan pendaftaran kandidat.",

    form: [
      {
        judul: "Perusahaan",
        tombol: "Kirim kebutuhan",

        kolom: () => [
          ["nama_perusahaan", "Nama perusahaan (contoh: PT Indah Jaya)"],
          ["posisi", "Posisi"],
          ["jumlah", "Jumlah orang", "number"],
          ["kualifikasi", "Kualifikasi", "textarea"],
          ["lokasi", "Lokasi"],
          ["kontak", "Email / nomor HP"]
        ],

        kirim: data => kirimCS("perusahaan", data)
      },

      {
        judul: "Pencari kerja",
        tombol: "Daftar",

        kolom: () => [
          ["nama", "Nama lengkap"],
          ["kontak", "Email / nomor HP"],
          ["bidang_minat", "Bidang atau posisi yang diminati"],
          ["pendidikan", "Pendidikan (contoh: S1 Informatika)"],
          ["pengalaman_tahun", "Pengalaman (tahun, 0 jika belum ada)", "number"],
          ["keterampilan", "Keterampilan", "textarea"],
          ["cv", "CV PDF (opsional)", "file"]
        ],

        kirim: async ({ cv, ...data }) => {
          const hasil = await kirimCS("pencari_kerja", data);

          if (hasil.status === "tersimpan" && cv && cv.size) {
            try {
              const hasilUpload = await unggahCV(hasil.record_id, cv);
              hasil.balasan += `\n\n${hasilUpload.balasan}`;
            } catch (error) {
              hasil.balasan +=
                "\n\nCV gagal diunggah. " +
                "Silakan coba melalui Recruitment Agent.";
            }
          }

          return hasil;
        }
      }
    ]
  },


  /* ---------- AGENT 2: RECRUITMENT ---------- */
  {
    nama: "Recruitment Agent",
    kunci: "recruitment",
    warna: "#5b4bc4",
    info: "Membaca CV, menghitung skor, dan menyusun shortlist.",

    form: [
      {
        judul: "Proses shortlist",
        tombol: "Proses rekrutmen",

        kolom: async () => [
          [
            "job",
            "Job order",
            "select",
            await daftar(
              "job_orders",
              item =>
                `JOB-${item.id} - ${item.posisi} ` +
                `(${item.nama_perusahaan})`
            )
          ]
        ],

        kirim: data => kirimJSON(`/api/recruitment/${data.job}`)
      },

      {
        judul: "Unggah CV",
        tombol: "Unggah",

        kolom: async () => [
          [
            "id",
            "Kandidat",
            "select",
            await daftar(
              "candidates",
              item => `K-${item.id} - ${item.nama}`
            )
          ],
          ["cv", "CV PDF", "file"]
        ],

        kirim: data => unggahCV(data.id, data.cv)
      }
    ]
  },


  /* ---------- AGENT 3: SCHEDULING ---------- */
  {
    nama: "Scheduling Agent",
    kunci: "scheduling",
    warna: "#c2620a",
    info: "Menjadwalkan wawancara, tes, onboarding, pelatihan, atau evaluasi.",

    form: [
      {
        judul: "Buat jadwal",
        tombol: "Cek jadwal",

        kolom: () => [
          [
            "jenis_kegiatan",
            "Jenis kegiatan",
            "select",
            ["wawancara", "tes", "onboarding", "pelatihan", "evaluasi"]
              .map(item => [item, item])
          ],
          ["tanggal", "Tanggal", "date"],
          ["jam_mulai", "Jam mulai", "time"],
          ["durasi_menit", "Durasi menit (opsional)", "number"],
          ["peserta", "Peserta (pisahkan dengan koma)"]
        ],

        kirim: data =>
          kirimJSON("/api/form/jadwal", {
            ...data,
            durasi_menit: data.durasi_menit || null
          })
      }
    ]
  },


  /* ---------- AGENT 4: ASSESSMENT & TRAINING ---------- */
  {
    nama: "Assessment & Training Agent",
    kunci: "assessment",
    warna: "#2a7fba",
    info: "Tes kompetensi dan rekomendasi pelatihan.",

    form: [
      {
        judul: "Tes kompetensi",
        tombol: "Mulai tes",

        kolom: () => [
          ["nama", "Nama kandidat"]
        ],

        kirim: data => assess(`mulai tes untuk ${data.nama}`)
      },

      {
        judul: "Rekomendasi pelatihan",
        tombol: "Buat rekomendasi",

        kolom: () => [
          [
            "posisi",
            "Posisi",
            "select",
            [
              "Data Analyst",
              "Business Intelligence Analyst",
              "Data Scientist",
              "Market Research Analyst"
            ].map(item => [item, item])
          ],
          [
            "kompetensi",
            "Kompetensi yang perlu ditingkatkan " +
            "(pisahkan dengan koma)"
          ]
        ],

        kirim: data =>
          assess(
            "rekomendasi pelatihan " +
            `posisi ${data.posisi} ` +
            `kompetensi ${data.kompetensi}`
          )
      }
    ]
  },


  /* ---------- AGENT 5: WORKFORCE & PAYROLL ---------- */
  {
    nama: "Workforce & Payroll Agent",
    kunci: "workforce_payroll",
    warna: "#8a5a00",
    info: "Data karyawan, kehadiran, jam kerja, dan estimasi gaji.",

    form: [
      {
        judul: "Tempatkan karyawan",
        tombol: "Simpan & hitung gaji",

        kolom: async () => [
          [
            "kandidat_id",
            "Kandidat",
            "select",
            await daftar(
              "candidates",
              item => `K-${item.id} - ${item.nama}`
            )
          ],
          [
            "job_id",
            "Ditempatkan pada job order",
            "select",
            await daftar(
              "job_orders",
              item =>
                `JOB-${item.id} - ${item.posisi}, ${item.lokasi}`
            )
          ],
          ["tanggal_mulai", "Tanggal mulai kerja", "date"],
          [
            "periode",
            "Periode gaji (opsional, kosong = bulan mulai kerja)",
            "month"
          ]
        ],

        kirim: data =>
          kirimJSON("/api/form/payroll/tempatkan", {
            ...data,
            kandidat_id: Number(data.kandidat_id),
            job_id: Number(data.job_id)
          })
      },

      {
        judul: "Catat absensi",
        tombol: "Catat & hitung ulang",

        kolom: async () => {
          const karyawan = await api("/api/form/payroll/karyawan");

          return [
            [
              "karyawan_id",
              "Karyawan",
              "select",
              karyawan.map(item => [
                item.karyawan_id,
                `${item.karyawan_id} - ${item.nama} (${item.posisi})`
              ])
            ],
            ["tanggal", "Tanggal", "date"],
            [
              "status_kehadiran",
              "Status",
              "select",
              [["hadir", "Hadir"], ["absen", "Absen"]]
            ],
            ["jam_masuk", "Jam masuk (opsional jika absen)", "time"],
            ["jam_pulang", "Jam pulang (opsional jika absen)", "time"]
          ];
        },

        kirim: data => kirimJSON("/api/form/payroll/absensi", data)
      },

      {
        judul: "Rekap periode",
        tombol: "Lihat rekap",

        kolom: () => [
          ["periode", "Periode", "month"]
        ],

        kirim: data => kirimJSON("/api/form/payroll/rekap", data)
      }
    ]
  },


  /* ---------- AGENT 6: PERFORMANCE & REDEPLOYMENT ---------- */
  {
    nama: "Performance & Redeployment Agent",
    kunci: "performance",
    warna: "#a3366b",
    info:
      "Evaluasi kinerja, aspek yang perlu diperbaiki, " +
      "dan penandaan penempatan ulang.",

    form: [
      {
        judul: "Evaluasi karyawan",
        tombol: "Hitung evaluasi",

        kolom: async () => {
          const karyawan = await api("/api/form/payroll/karyawan");

          return [
            [
              "karyawan_id",
              "Karyawan",
              "select",
              karyawan.map(item => [
                item.karyawan_id,
                `${item.karyawan_id} - ${item.nama} (${item.posisi})`
              ])
            ],
            ["periode", "Periode", "month"],
            ["kualitas_kerja", "Kualitas Kerja (1-100, bobot 30%)", "number"],
            ["produktivitas", "Produktivitas (1-100, bobot 25%)", "number"],
            [
              "kehadiran",
              "Kehadiran & Kedisiplinan (1-100, bobot 15%)",
              "number"
            ],
            ["kerja_sama", "Kerja Sama (1-100, bobot 15%)", "number"],
            ["inisiatif", "Inisiatif (1-100, bobot 15%)", "number"],
            [
              "kompetensi_lemah",
              "Kompetensi teknis yang lemah (opsional, pisahkan koma)"
            ]
          ];
        },

        kirim: data =>
          kirimJSON("/api/form/performance/evaluasi", {
            karyawan_id: data.karyawan_id,
            periode: data.periode,
            kompetensi_lemah: data.kompetensi_lemah,
            indikator: {
              kualitas_kerja: Number(data.kualitas_kerja),
              produktivitas: Number(data.produktivitas),
              kehadiran: Number(data.kehadiran),
              kerja_sama: Number(data.kerja_sama),
              inisiatif: Number(data.inisiatif)
            }
          })
      },

      {
        judul: "Laporan periode",
        tombol: "Lihat laporan",

        kolom: () => [
          ["periode", "Periode", "month"]
        ],

        kirim: data => kirimJSON("/api/form/performance/laporan", data)
      }
    ]
  }
];


/* =========================================================
   PEMETAAN AGENT
========================================================= */

const HASIL_AGENT = {
  "Customer Support Agent": "customer_support",
  "Recruitment Agent": "recruitment",
  "Scheduling Agent": "scheduling",
  "Assessment & Training Agent": "assessment",
  "Workforce & Payroll Agent": "workforce_payroll",
  "Performance & Redeployment Agent": "performance"
};

const TAB_KE_AGENT = {
  customer_support: "Customer Support Agent",
  recruitment: "Recruitment Agent",
  scheduling: "Scheduling Agent",
  assessment: "Assessment & Training Agent",
  workforce_payroll: "Workforce & Payroll Agent",
  performance: "Performance & Redeployment Agent"
};

function kunciHasilAgent(nama) {
  return HASIL_AGENT[nama] || null;
}

function cariAgentDariTab(kunci) {
  const namaAgent = TAB_KE_AGENT[kunci];

  if (!namaAgent) {
    return null;
  }

  return AGEN.find(agent => agent.nama === namaAgent) || null;
}


/* =========================================================
   RECRUITMENT DASHBOARD
========================================================= */

function labelStatusKandidat(status) {
  const daftarStatus = {
    shortlisted: "Shortlisted",
    minimum_not_met: "Minimum tidak terpenuhi",
    not_shortlisted: "Tidak masuk shortlist"
  };

  return daftarStatus[status] || status || "Belum diketahui";
}

function kelasStatusKandidat(status) {
  const daftarKelas = {
    shortlisted: "status-success",
    minimum_not_met: "status-danger",
    not_shortlisted: "status-neutral"
  };

  return daftarKelas[status] || "status-neutral";
}

function chipDaftar(items, tipe = "", rapikan = true) {
  const daftarItem = Array.isArray(items)
    ? items.filter(Boolean)
    : [];

  if (!daftarItem.length) {
    return `<span class="empty-inline">Tidak ada</span>`;
  }

  return daftarItem.map(item => `
    <span class="data-chip ${esc(tipe)}">
      ${esc(rapikan ? rapikanLabel(item) : item)}
    </span>
  `).join("");
}

function progressSkor(nilai, maksimum = 100) {
  const max = Number(maksimum) || 100;

  const angkaNilai = Math.max(
    0,
    Math.min(Number(nilai) || 0, max)
  );

  const lebar = max > 0
    ? Math.min((angkaNilai / max) * 100, 100)
    : 0;

  return `
    <div class="score-progress">
      <div class="score-progress-fill" style="width: ${lebar}%"></div>
    </div>
  `;
}

function renderWorkflow(workflow, judul = "Proses Recruitment Agent") {
  const daftarLangkah = Array.isArray(workflow) ? workflow : [];

  if (!daftarLangkah.length) {
    return "";
  }

  return `
    <section class="dashboard-section">
      <div class="section-title-row">
        <div>
          <span class="section-kicker">Agent workflow</span>
          <h4>${esc(judul)}</h4>
        </div>
      </div>

      <div class="workflow-track">
        ${daftarLangkah.map(item => `
          <div class="workflow-step ${esc(item.status)}">
            <span class="workflow-number">${esc(item.step)}</span>
            <span class="workflow-label">${esc(item.label)}</span>
          </div>
        `).join("")}
      </div>
    </section>
  `;
}

function renderKomponenSkor(komponen) {
  const daftarKomponen = Object.values(komponen || {});

  if (!daftarKomponen.length) {
    return `
      <p class="empty-inline">Rincian skor belum tersedia.</p>
    `;
  }

  return `
    <div class="score-breakdown">
      ${daftarKomponen.map(item => `
        <div class="score-breakdown-item">
          <div class="score-breakdown-head">
            <span>${esc(item.label)}</span>
            <strong>${angka(item.nilai)} / ${angka(item.maksimum)}</strong>
          </div>

          ${progressSkor(item.nilai, item.maksimum)}

          <small>Bobot dasar ${angka(item.bobot_asli, 0)}%</small>
        </div>
      `).join("")}
    </div>
  `;
}

function renderKandidatRecruitment(kandidat) {
  const alasan = Array.isArray(kandidat.alasan) ? kandidat.alasan : [];

  return `
    <article class="candidate-card">
      <div class="candidate-main-row">
        <div class="rank-badge">#${esc(kandidat.ranking)}</div>

        <div class="candidate-identity">
          <h4>${esc(rapikanLabel(kandidat.nama))}</h4>

          <p>
            ${esc(kandidat.candidate_id)}
            · ${esc(kandidat.bidang_minat || "-")}
          </p>
        </div>

        <div class="candidate-score">
          <strong>${angka(kandidat.skor_total)}</strong>
          <span>Match score</span>
        </div>
      </div>

      <div class="candidate-status-row">
        <span class="status-badge ${kelasStatusKandidat(kandidat.status)}">
          ${esc(labelStatusKandidat(kandidat.status))}
        </span>

        <span class="candidate-meta">
          Pendidikan:
          <b>${esc(kandidat.pendidikan || "Tidak teridentifikasi")}</b>
        </span>

        <span class="candidate-meta">
          Pengalaman:
          <b>${angka(kandidat.pengalaman_tahun)} tahun</b>
        </span>
      </div>

      <div class="candidate-overall-progress">
        ${progressSkor(kandidat.skor_total, 100)}
      </div>

      <details class="candidate-details">
        <summary>Lihat analisis kandidat</summary>

        <div class="candidate-detail-content">
          <section class="candidate-subsection">
            <h5>Komponen skor</h5>
            ${renderKomponenSkor(kandidat.komponen_skor)}
          </section>

          <div class="candidate-two-column">
            <section class="candidate-subsection">
              <h5>Keterampilan cocok</h5>
              <div class="chip-list">
                ${chipDaftar(kandidat.skill_cocok, "matched")}
              </div>
            </section>

            <section class="candidate-subsection">
              <h5>Keterampilan belum ditemukan</h5>
              <div class="chip-list">
                ${chipDaftar(kandidat.skill_belum_cocok, "missing")}
              </div>
            </section>
          </div>

          <section class="candidate-subsection">
            <h5>Mengapa hasil ini diberikan?</h5>

            ${
              alasan.length
                ? `
                  <ul class="evidence-list">
                    ${alasan.map(item => `<li>${esc(item)}</li>`).join("")}
                  </ul>
                `
                : `<p>Alasan belum tersedia.</p>`
            }
          </section>

          <section class="candidate-subsection">
            <h5>Keputusan kelayakan</h5>

            <p class="decision-note">
              ${esc(kandidat.alasan_kelayakan || "Belum tersedia.")}
            </p>
          </section>
        </div>
      </details>
    </article>
  `;
}

function renderRecruitmentDashboard(hasil) {
  const data = hasil.data;

  if (!data || data.type !== "recruitment_result") {
    return `
      <div class="result-card">
        <p><b>Status:</b> ${esc(hasil.status || "selesai")}</p>
        <div>${format(hasil.balasan || "Tidak ada hasil.")}</div>
      </div>
    `;
  }

  const job = data.job || {};
  const summary = data.summary || {};
  const requirements = data.requirements || {};
  const handoff = data.handoff || {};

  const candidates = Array.isArray(data.candidates)
    ? data.candidates
    : [];

  const handoffClass =
    handoff.status === "sent"
      ? "handoff-success"
      : handoff.status === "failed"
        ? "handoff-danger"
        : "handoff-neutral";

  const statusHandoff =
    handoff.status === "sent"
      ? "Sent"
      : handoff.status === "failed"
        ? "Failed"
        : "Not sent";

  const waktuProses = Number(data.processing_time_seconds);

  return `
    <div class="agent-dashboard recruitment-dashboard">

      <section class="dashboard-hero">
        <div>
          <span class="dashboard-eyebrow">Recruitment analysis</span>

          <h3>
            ${esc(job.job_id || "JOB")} · ${esc(job.posisi || "Posisi")}
          </h3>

          <p>
            ${esc(job.nama_perusahaan || "-")}
            · ${esc(job.lokasi || "-")}
            · Membutuhkan ${esc(job.jumlah_dibutuhkan || 0)} orang
            ${
              Number.isFinite(waktuProses)
                ? `· Diproses ${angka(waktuProses, 2)} detik`
                : ""
            }
          </p>
        </div>

        <div class="hero-score">
          <strong>${angka(summary.skor_tertinggi)}</strong>
          <span>Skor tertinggi</span>
        </div>
      </section>

      <section class="summary-grid">
        <div class="summary-card">
          <span>CV dianalisis</span>
          <strong>${esc(summary.total_cv_dianalisis || 0)}</strong>
        </div>

        <div class="summary-card success">
          <span>Memenuhi syarat</span>
          <strong>${esc(summary.memenuhi_syarat || 0)}</strong>
        </div>

        <div class="summary-card primary">
          <span>Shortlisted</span>
          <strong>${esc(summary.masuk_shortlist || 0)}</strong>
        </div>

        <div class="summary-card warning">
          <span>Belum memenuhi</span>
          <strong>${esc(summary.belum_memenuhi_syarat || 0)}</strong>
        </div>
      </section>

      ${renderWorkflow(data.workflow)}

      <section class="dashboard-section">
        <div class="section-title-row">
          <div>
            <span class="section-kicker">Position requirements</span>
            <h4>Persyaratan Job Order</h4>
          </div>
        </div>

        <div class="requirement-grid">
          <div class="requirement-item">
            <span>Pendidikan minimum</span>
            <strong>
              ${esc(requirements.pendidikan_minimum || "Tidak ditentukan")}
            </strong>
          </div>

          <div class="requirement-item">
            <span>Pengalaman minimum</span>
            <strong>
              ${angka(requirements.pengalaman_minimum_tahun)} tahun
            </strong>
          </div>
        </div>

        <div class="requirement-list">
          <span>Keterampilan yang dibutuhkan</span>
          <div class="chip-list">
            ${chipDaftar(requirements.keterampilan, "required")}
          </div>
        </div>

        <div class="requirement-list">
          <span>Sertifikasi yang dibutuhkan</span>
          <div class="chip-list">
            ${chipDaftar(requirements.sertifikasi, "certificate")}
          </div>
        </div>
      </section>

      <section class="dashboard-section">
        <div class="section-title-row">
          <div>
            <span class="section-kicker">Candidate ranking</span>
            <h4>Ranking dan Analisis Kandidat</h4>
          </div>

          <span class="section-count">${candidates.length} kandidat</span>
        </div>

        <div class="candidate-list">
          ${
            candidates.length
              ? candidates.map(renderKandidatRecruitment).join("")
              : `
                <div class="empty-dashboard">
                  Belum ada kandidat yang dianalisis.
                </div>
              `
          }
        </div>
      </section>

      <section class="dashboard-section">
        <div class="section-title-row">
          <div>
            <span class="section-kicker">Scoring method</span>
            <h4>Metode Perhitungan</h4>
          </div>
        </div>

        <div class="weight-grid">
          <div><span>Keterampilan</span><strong>40%</strong></div>
          <div><span>Pengalaman</span><strong>25%</strong></div>
          <div><span>Pendidikan</span><strong>20%</strong></div>
          <div><span>Sertifikasi</span><strong>15%</strong></div>
        </div>

        <p class="method-note">
          ${esc(
            data.scoring_method?.catatan ||
            "Skor dinormalisasi menjadi 0 sampai 100."
          )}
        </p>
      </section>

      <section class="handoff-card ${handoffClass}">
        <div>
          <span class="section-kicker">Agent handoff</span>

          <h4>
            Recruitment
            <span class="handoff-arrow">→</span>
            Assessment & Training
          </h4>

          <p>
            ${esc(handoff.message || "Status handoff belum tersedia.")}
          </p>
        </div>

        <span class="handoff-status">${esc(statusHandoff)}</span>
      </section>

    </div>
  `;
}


/* ==== DASHBOARD SCHEDULING & ASSESSMENT: MULAI ==== */

/* =========================================================
   UTILITAS DASHBOARD BARU
========================================================= */

function formatTanggal(iso, pendek = false) {
  if (!iso) {
    return "-";
  }

  const tanggal = new Date(`${iso}T00:00:00`);

  if (Number.isNaN(tanggal.getTime())) {
    return String(iso);
  }

  return tanggal.toLocaleDateString("id-ID", {
    weekday: pendek ? "short" : "long",
    day: "numeric",
    month: pendek ? "short" : "long",
    year: "numeric"
  });
}

function renderKartuTeks(hasil) {
  return `
    <div class="result-card">
      <p><b>Status:</b> ${esc(hasil.status || "selesai")}</p>
      <div>${format(hasil.balasan || "Tidak ada hasil.")}</div>
    </div>
  `;
}

function renderHandoff(handoff, dari, ke) {
  if (!handoff) {
    return "";
  }

  const kelas = {
    sent: "handoff-success",
    ready: "handoff-success",
    failed: "handoff-danger"
  }[handoff.status] || "handoff-neutral";

  const label = {
    sent: "Sent",
    ready: "Siap",
    failed: "Failed",
    skipped: "Skipped",
    not_applicable: "Tidak perlu"
  }[handoff.status] || "Belum ada";

  return `
    <section class="handoff-card ${kelas}">
      <div>
        <span class="section-kicker">Agent handoff</span>

        <h4>
          ${esc(dari)}
          <span class="handoff-arrow">→</span>
          ${esc(ke)}
        </h4>

        <p>${esc(handoff.message || "Status handoff belum tersedia.")}</p>
      </div>

      <span class="handoff-status">${esc(label)}</span>
    </section>
  `;
}


/* =========================================================
   SCHEDULING DASHBOARD
========================================================= */

const STATUS_JADWAL = {
  menunggu_persetujuan: {
    label: "Slot tersedia",
    catatan: "Menunggu persetujuan",
    kelas: "status-success"
  },
  bentrok: {
    label: "Bentrok",
    catatan: "Konflik terdeteksi",
    kelas: "status-danger"
  },
  tersimpan: {
    label: "Tersimpan",
    catatan: "Jadwal disetujui",
    kelas: "status-success"
  },
  dibatalkan: {
    label: "Dibatalkan",
    catatan: "Tidak disimpan",
    kelas: "status-neutral"
  },
  perlu_informasi: {
    label: "Perlu info",
    catatan: "Data belum lengkap",
    kelas: "status-neutral"
  },
  gagal_simpan: {
    label: "Gagal simpan",
    catatan: "Jadwal belum tersimpan",
    kelas: "status-danger"
  }
};

function workflowJadwal(data) {
  const status = data.status;
  const batal = status === "dibatalkan";
  const adaKonflik = (data.konflik || []).length > 0;
  /* Jadwal yang dibatalkan setelah bentrok tetap pernah melewati BFS. */
  const bentrok = status === "bentrok" || (batal && adaKonflik);
  const lengkap = status !== "perlu_informasi";
  const adaAlternatif = (data.alternatif || []).length > 0;
  const tersimpan = status === "tersimpan";

  return [
    {
      step: 1,
      label: "Permintaan dibaca",
      status: lengkap ? "completed" : "attention"
    },
    {
      step: 2,
      label: "Jam & hari kerja dicek",
      status: lengkap ? "completed" : "waiting"
    },
    {
      step: 3,
      label: "Benturan jadwal dicek",
      status: !lengkap ? "waiting" : bentrok ? "attention" : "completed"
    },
    {
      step: 4,
      label: bentrok ? "Alternatif dicari (BFS)" : "Alternatif (tidak perlu)",
      status: bentrok
        ? (adaAlternatif || batal ? "completed" : "attention")
        : "waiting"
    },
    {
      step: 5,
      label: "Persetujuan pengguna",
      status: tersimpan ? "completed" : batal ? "attention" : "waiting"
    },
    {
      step: 6,
      label: "Jadwal disimpan",
      status: tersimpan ? "completed" : "waiting"
    }
  ];
}

function renderAlternatifJadwal(alternatif) {
  return `
    <div class="alt-grid">
      ${alternatif.map((a, i) => `
        <div class="alt-card">
          <span class="alt-rank">Opsi ${i + 1}</span>
          <strong>${esc(formatTanggal(a.tanggal, true))}</strong>
          <em>${esc(a.jam_mulai)} - ${esc(a.jam_selesai)}</em>
          <small>Tersedia untuk semua peserta</small>
        </div>
      `).join("")}
    </div>
  `;
}

function renderSchedulingDashboard(hasil) {
  const data = hasil.data;

  if (!data || data.type !== "scheduling_result") {
    return renderKartuTeks(hasil);
  }

  const info = STATUS_JADWAL[data.status] || {
    label: data.status || "Selesai",
    catatan: "",
    kelas: "status-neutral"
  };

  const konflik = Array.isArray(data.konflik) ? data.konflik : [];
  const alternatif = Array.isArray(data.alternatif) ? data.alternatif : [];
  const fieldKurang = Array.isArray(data.field_kurang) ? data.field_kurang : [];
  const pertanyaan = Array.isArray(data.pertanyaan) ? data.pertanyaan : [];
  const aturan = data.aturan || {};

  const rentangWaktu = data.jam_mulai
    ? `${data.jam_mulai}${data.jam_selesai ? ` - ${data.jam_selesai}` : ""}`
    : "-";

  return `
    <div class="agent-dashboard scheduling-dashboard">

      <section class="dashboard-hero">
        <div>
          <span class="dashboard-eyebrow">Scheduling decision</span>

          <h3>
            ${esc(rapikanLabel(data.jenis_kegiatan || "Kegiatan"))}
            · ${esc(formatTanggal(data.tanggal, true))}
          </h3>

          <p>
            ${esc(rentangWaktu)}
            ${data.durasi_menit ? `· ${esc(data.durasi_menit)} menit` : ""}
            ${data.jadwal_id ? `· Jadwal #${esc(data.jadwal_id)}` : ""}
          </p>
        </div>

        <div class="hero-score hero-status">
          <strong>${esc(info.label)}</strong>
          <span>${esc(info.catatan)}</span>
        </div>
      </section>

      ${renderWorkflow(workflowJadwal(data), "Proses Scheduling Agent")}

      <section class="dashboard-section">
        <div class="section-title-row">
          <div>
            <span class="section-kicker">Requested slot</span>
            <h4>Jadwal yang Diminta</h4>
          </div>

          <span class="status-badge ${info.kelas}">${esc(info.label)}</span>
        </div>

        <div class="slot-grid">
          <div class="slot-item">
            <span>Kegiatan</span>
            <strong>${esc(rapikanLabel(data.jenis_kegiatan || "-"))}</strong>
          </div>

          <div class="slot-item">
            <span>Tanggal</span>
            <strong>${esc(formatTanggal(data.tanggal))}</strong>
          </div>

          <div class="slot-item">
            <span>Waktu</span>
            <strong>${esc(rentangWaktu)}</strong>
          </div>

          <div class="slot-item">
            <span>Durasi</span>
            <strong>${data.durasi_menit ? `${esc(data.durasi_menit)} menit` : "-"}</strong>
          </div>
        </div>

        <div class="requirement-list">
          <span>Peserta</span>
          <div class="chip-list">
            ${chipDaftar(data.peserta, "required")}
          </div>
        </div>
      </section>

      ${
        konflik.length
          ? `
            <section class="dashboard-section conflict-section">
              <div class="section-title-row">
                <div>
                  <span class="section-kicker">Conflict detection</span>
                  <h4>Konflik yang Ditemukan</h4>
                </div>

                <span class="section-count">${konflik.length} konflik</span>
              </div>

              <ul class="conflict-list">
                ${konflik.map(item => `<li>${esc(item)}</li>`).join("")}
              </ul>
            </section>
          `
          : ""
      }

      ${
        data.status === "bentrok"
          ? `
            <section class="dashboard-section">
              <div class="section-title-row">
                <div>
                  <span class="section-kicker">AI search · BFS</span>
                  <h4>Alternatif Waktu</h4>
                </div>

                <span class="section-count">${alternatif.length} opsi</span>
              </div>

              ${
                alternatif.length
                  ? `
                    ${renderAlternatifJadwal(alternatif)}

                    <p class="method-note">
                      Alternatif dicari dengan
                      ${esc(aturan.metode_alternatif || "BFS")}:
                      slot kerja diperiksa setiap
                      ${esc(aturan.langkah_menit || 30)} menit, dimulai dari
                      waktu yang paling dekat dengan permintaan.
                      Pilih salah satu opsi lewat tombol di panel formulir.
                    </p>
                  `
                  : `
                    <div class="empty-dashboard">
                      Tidak ditemukan alternatif dalam rentang
                      ${esc(aturan.maks_hari_pencarian || 10)} hari pencarian.
                    </div>
                  `
              }
            </section>
          `
          : ""
      }

      ${
        data.status === "perlu_informasi"
          ? `
            <section class="dashboard-section">
              <div class="section-title-row">
                <div>
                  <span class="section-kicker">Missing information</span>
                  <h4>Informasi yang Masih Kurang</h4>
                </div>
              </div>

              <div class="chip-list">
                ${chipDaftar(fieldKurang.map(f => f.replace(/_/g, " ")), "missing")}
              </div>

              ${
                pertanyaan.length
                  ? `
                    <ul class="evidence-list">
                      ${pertanyaan.map(item => `<li>${esc(item)}</li>`).join("")}
                    </ul>
                  `
                  : ""
              }
            </section>
          `
          : ""
      }

      <section class="dashboard-section">
        <div class="section-title-row">
          <div>
            <span class="section-kicker">Scheduling rules</span>
            <h4>Aturan yang Dipakai</h4>
          </div>
        </div>

        <div class="weight-grid">
          <div>
            <span>Jam kerja</span>
            <strong>${esc(aturan.jam_kerja || "-")}</strong>
          </div>

          <div>
            <span>Hari kerja</span>
            <strong>${esc(aturan.hari_kerja || "-")}</strong>
          </div>

          <div>
            <span>Pencarian</span>
            <strong>${esc(aturan.metode_alternatif ? "BFS" : "-")}</strong>
          </div>

          <div>
            <span>Langkah</span>
            <strong>${esc(aturan.langkah_menit || "-")} mnt</strong>
          </div>
        </div>
      </section>

      ${renderHandoff(data.handoff, "Scheduling", "Assessment & Training")}

    </div>
  `;
}


/* =========================================================
   ASSESSMENT & TRAINING DASHBOARD
========================================================= */

const LABEL_BASIS_PELATIHAN = {
  bank_soal_assessment: "Dari bank soal",
  usulan_internal_perlu_tinjauan: "Usulan internal"
};

function renderKartuPelatihan(
  daftarRekomendasi,
  daftarKompetensi = [],
  ambang = 70
) {
  const items = Array.isArray(daftarRekomendasi) ? daftarRekomendasi : [];

  /* Peta nama kompetensi -> nilai, untuk alasan rekomendasi. */
  const nilaiKompetensi = {};

  (Array.isArray(daftarKompetensi) ? daftarKompetensi : []).forEach(k => {
    nilaiKompetensi[k.nama] = Number(k.persen);
  });

  if (!items.length) {
    return `
      <div class="empty-dashboard">
        Tidak ada rekomendasi pelatihan.
      </div>
    `;
  }

  return `
    <div class="training-list">
      ${items.map(x => {
        const aktivitas = Array.isArray(x.aktivitas) ? x.aktivitas : [];

        return `
          <article class="training-card">
            <div class="training-head">
              <h5>${esc(x.kompetensi)}</h5>

              <span class="data-chip certificate">
                ${esc(LABEL_BASIS_PELATIHAN[x.basis] || x.basis || "Rekomendasi")}
              </span>
            </div>

            <p>${esc(x.materi_latihan)}</p>

            ${
              Number.isFinite(nilaiKompetensi[x.kompetensi])
                ? `
                  <div class="training-why">
                    <b>Mengapa direkomendasikan?</b>
                    Nilai ${angka(nilaiKompetensi[x.kompetensi])}%
                    berada di bawah ambang review ${angka(ambang, 0)}%.
                  </div>
                `
                : ""
            }

            ${
              x.alasan
                ? `
                  <div class="training-concept">
                    <b>Konsep kunci:</b> ${esc(x.alasan)}
                  </div>
                `
                : ""
            }

            ${
              aktivitas.length
                ? `
                  <ol class="training-steps">
                    ${aktivitas.map(a => `<li>${esc(a)}</li>`).join("")}
                  </ol>
                `
                : ""
            }

            ${
              x.acuan_onet
                ? `<small class="training-ref">Acuan O*NET: ${esc(x.acuan_onet)}</small>`
                : ""
            }
          </article>
        `;
      }).join("")}
    </div>
  `;
}

function renderKompetensiAssessment(daftarKompetensi, ambang) {
  const items = Array.isArray(daftarKompetensi) ? daftarKompetensi : [];

  if (!items.length) {
    return `<p class="empty-inline">Belum ada data kompetensi.</p>`;
  }

  const batas = Number(ambang) || 70;

  return `
    <div class="competency-list">
      ${items.map(k => {
        const persen = Number(k.persen);
        const nilai = Number.isFinite(persen) ? persen : 0;
        const lemah = k.status === "perlu_ditingkatkan";
        const kelas = lemah ? "low" : "ok";

        return `
          <div class="competency-row">
            <div class="competency-head">
              <span>${esc(k.nama)}</span>
              <strong class="${kelas}">${angka(nilai)}%</strong>
            </div>

            <div class="competency-track">
              <div
                class="competency-fill ${kelas}"
                style="width: ${Math.min(Math.max(nilai, 0), 100)}%"
              ></div>

              <div
                class="competency-threshold"
                style="left: ${Math.min(Math.max(batas, 0), 100)}%"
              ></div>
            </div>

            <small>
              ${angka(k.skor, 2)} / ${angka(k.maksimum, 2)} poin
              · ${lemah
                ? `di bawah ambang ${angka(batas, 0)}%`
                : "memenuhi ambang"}
            </small>
          </div>
        `;
      }).join("")}
    </div>

    <p class="method-note">
      Garis oranye menandai ambang review ${angka(batas, 0)}%.
    </p>
  `;
}

function renderProgresAssessment(data) {
  const total = Number(data.total_soal) || 0;
  const sudahDijawab = Math.max((Number(data.soal_ke) || 1) - 1, 0);

  return `
    <div class="agent-dashboard assessment-dashboard">

      <section class="dashboard-hero">
        <div>
          <span class="dashboard-eyebrow">Assessment berlangsung</span>

          <h3>${esc(rapikanLabel(data.nama))}</h3>

          <p>
            ${esc(data.posisi || "-")}
            · ${esc(data.kandidat_id || "-")}
          </p>
        </div>

        <div class="hero-score">
          <strong>${esc(data.soal_ke)} / ${esc(total)}</strong>
          <span>Soal</span>
        </div>
      </section>

      <section class="dashboard-section">
        <div class="section-title-row">
          <div>
            <span class="section-kicker">Progress</span>
            <h4>${sudahDijawab} dari ${total} soal sudah dijawab</h4>
          </div>
        </div>

        ${progressSkor(sudahDijawab, total)}

        <div class="requirement-list">
          <span>Kompetensi pada soal saat ini</span>

          <div class="chip-list">
            <span class="data-chip required">
              ${esc(data.kompetensi_saat_ini || "-")}
            </span>

            <span class="data-chip">
              ${esc(data.jenis_soal || "-")}
            </span>

            ${
              data.kesulitan
                ? `<span class="data-chip">${esc(data.kesulitan)}</span>`
                : ""
            }
          </div>
        </div>

        <div class="requirement-list">
          <span>Kompetensi yang diuji</span>

          <div class="chip-list">
            ${chipDaftar(data.kompetensi_tes, "required", false)}
          </div>
        </div>

        <p class="method-note">
          Jawab melalui tombol atau kolom di panel formulir sebelah kiri.
          Hasil lengkap muncul di tab ini setelah semua soal dijawab.
        </p>
      </section>

    </div>
  `;
}

function renderHasilAssessment(data) {
  const kandidat = data.kandidat || {};
  const ringkasan = data.ringkasan || {};
  const ambang = Number(ringkasan.ambang_review) || 70;
  const soal = Array.isArray(data.soal) ? data.soal : [];
  const lemah = Array.isArray(data.kompetensi_lemah) ? data.kompetensi_lemah : [];

  const persen = Number(ringkasan.persen);
  const perluReview = Number.isFinite(persen) && persen < ambang;

  return `
    <div class="agent-dashboard assessment-dashboard">

      <section class="dashboard-hero">
        <div>
          <span class="dashboard-eyebrow">Assessment result</span>

          <h3>${esc(rapikanLabel(kandidat.nama))}</h3>

          <p>
            ${esc(kandidat.posisi || "-")}
            · ${esc(kandidat.kandidat_id || "-")}
          </p>
        </div>

        <div class="hero-score">
          <strong>${angka(ringkasan.persen)}%</strong>
          <span>${perluReview ? "Perlu review" : "Di atas ambang"}</span>
        </div>
      </section>

      <section class="summary-grid">
        <div class="summary-card">
          <span>Skor</span>
          <strong>${angka(ringkasan.skor, 2)} / ${angka(ringkasan.maksimum, 2)}</strong>
        </div>

        <div class="summary-card success">
          <span>Soal benar</span>
          <strong>${esc(ringkasan.soal_benar || 0)} / ${esc(ringkasan.total_soal || 0)}</strong>
        </div>

        <div class="summary-card primary">
          <span>Kompetensi baik</span>
          <strong>${esc(ringkasan.jumlah_baik || 0)}</strong>
        </div>

        <div class="summary-card warning">
          <span>Perlu ditingkatkan</span>
          <strong>${esc(ringkasan.jumlah_lemah || 0)}</strong>
        </div>
      </section>

      ${renderWorkflow(data.workflow, "Proses Assessment & Training Agent")}

      <section class="dashboard-section">
        <div class="section-title-row">
          <div>
            <span class="section-kicker">Competency analysis</span>
            <h4>Nilai per Kompetensi</h4>
          </div>

          <span class="section-count">${(data.kompetensi || []).length} kompetensi</span>
        </div>

        ${renderKompetensiAssessment(data.kompetensi, ambang)}
      </section>

      <section class="dashboard-section">
        <div class="section-title-row">
          <div>
            <span class="section-kicker">Competency gap → training</span>
            <h4>Rekomendasi Pelatihan</h4>
          </div>

          <span class="section-count">${lemah.length} gap</span>
        </div>

        ${
          lemah.length
            ? `
              <div class="chip-list gap-chips">
                ${chipDaftar(lemah, "missing", false)}
              </div>

              ${renderKartuPelatihan(data.rekomendasi, data.kompetensi, ambang)}
            `
            : `
              <div class="empty-dashboard">
                Semua kompetensi berada di atas ambang review.
                Tidak ada pelatihan yang direkomendasikan.
              </div>
            `
        }
      </section>

      <section class="dashboard-section">
        <div class="section-title-row">
          <div>
            <span class="section-kicker">Answer review</span>
            <h4>Review Soal</h4>
          </div>
        </div>

        <div class="question-list">
          ${soal.map((s, i) => `
            <details class="question-item">
              <summary>
                <span class="status-badge ${s.benar ? "status-success" : "status-danger"}">
                  ${s.benar ? "Benar" : "Salah"}
                </span>

                <span class="question-title">
                  ${i + 1}. ${esc(s.kompetensi)}
                </span>

                <span class="question-score">
                  ${angka(s.skor, 2)} / ${angka(s.maksimum, 2)}
                </span>
              </summary>

              <div class="question-body">
                <p>${esc(s.pertanyaan)}</p>

                <div class="question-answers">
                  <span>Jawaban: <b>${esc(s.jawaban || "-")}</b></span>
                  <span>Kunci: <b>${esc(s.kunci || "-")}</b></span>
                </div>

                ${
                  s.umpan_balik
                    ? `<small>${esc(s.umpan_balik)}</small>`
                    : ""
                }
              </div>
            </details>
          `).join("")}
        </div>
      </section>

      <p class="method-note">${esc(data.catatan || "")}</p>

    </div>
  `;
}

function renderRekomendasiPelatihan(data) {
  const ai = data.penjelasan_ai || null;

  return `
    <div class="agent-dashboard assessment-dashboard">

      <section class="dashboard-hero">
        <div>
          <span class="dashboard-eyebrow">Training recommendation</span>

          <h3>${esc(data.posisi || "Posisi")}</h3>

          <p>
            ${(data.rekomendasi || []).length} kompetensi
            direkomendasikan untuk dilatih
          </p>
        </div>
      </section>

      <section class="dashboard-section">
        <div class="section-title-row">
          <div>
            <span class="section-kicker">Input</span>
            <h4>Kompetensi yang Perlu Ditingkatkan</h4>
          </div>
        </div>

        <div class="chip-list">
          ${chipDaftar(data.kompetensi_input, "missing", false)}
        </div>
      </section>

      <section class="dashboard-section">
        <div class="section-title-row">
          <div>
            <span class="section-kicker">Training plan</span>
            <h4>Materi dan Aktivitas</h4>
          </div>
        </div>

        ${renderKartuPelatihan(data.rekomendasi)}
      </section>

      ${
        ai
          ? `
            <section class="dashboard-section">
              <div class="section-title-row">
                <div>
                  <span class="section-kicker">AI explanation</span>
                  <h4>Penjelasan Pendamping</h4>
                </div>
              </div>

              ${ai.summary ? `<p class="decision-note">${esc(ai.summary)}</p>` : ""}

              ${
                Array.isArray(ai.rationale) && ai.rationale.length
                  ? `
                    <h5 class="sub-heading">Alasan</h5>
                    <ul class="evidence-list">
                      ${ai.rationale.map(x => `<li>${esc(x)}</li>`).join("")}
                    </ul>
                  `
                  : ""
              }

              ${
                Array.isArray(ai.next_steps) && ai.next_steps.length
                  ? `
                    <h5 class="sub-heading">Langkah berikutnya</h5>
                    <ol class="training-steps">
                      ${ai.next_steps.map(x => `<li>${esc(x)}</li>`).join("")}
                    </ol>
                  `
                  : ""
              }

              ${
                ai.limitation
                  ? `<p class="method-note">Keterbatasan: ${esc(ai.limitation)}</p>`
                  : ""
              }
            </section>
          `
          : ""
      }

      <p class="method-note">${esc(data.catatan || "")}</p>

    </div>
  `;
}

function renderAssessmentDashboard(hasil) {
  const data = hasil.data;

  if (!data) {
    return renderKartuTeks(hasil);
  }

  if (data.type === "assessment_result") {
    return renderHasilAssessment(data);
  }

  if (data.type === "assessment_progress") {
    return renderProgresAssessment(data);
  }

  if (data.type === "training_recommendation") {
    return renderRekomendasiPelatihan(data);
  }

  return renderKartuTeks(hasil);
}

/* ==== DASHBOARD SCHEDULING & ASSESSMENT: SELESAI ==== */


/* ==== DASHBOARD PAYROLL: MULAI ==== */

/* =========================================================
   WORKFORCE & PAYROLL DASHBOARD
========================================================= */

function rupiah(nilai) {
  const nomor = Number(nilai);

  if (!Number.isFinite(nomor)) {
    return "Rp0";
  }

  return "Rp" + Math.round(nomor).toLocaleString("id-ID");
}

const SUMBER_ABSENSI = {
  simulasi: { label: "Simulasi", kelas: "source-sim" },
  nyata: { label: "Nyata", kelas: "source-real" },
  campuran: { label: "Campuran", kelas: "source-mix" },
  "tidak ada": { label: "Tidak ada", kelas: "source-none" }
};

function badgeSumber(sumber) {
  const info = SUMBER_ABSENSI[sumber] || SUMBER_ABSENSI["tidak ada"];

  return `<span class="source-badge ${info.kelas}">${esc(info.label)}</span>`;
}

function bannerSimulasi(sumber, perSumber) {
  if (sumber !== "simulasi" && sumber !== "campuran") {
    return "";
  }

  const sim = Number(perSumber?.simulasi) || 0;
  const nyata = Number(perSumber?.nyata) || 0;

  const penjelasan = sumber === "campuran"
    ? `${sim} hari berasal dari data simulasi dan ${nyata} hari dicatat manual.`
    : "Bulan ini belum punya catatan absensi, jadi sistem membuat absensi " +
      "simulasi (sekitar 6% hari dibuat absen secara acak).";

  return `
    <section class="sim-banner">
      <div>
        <strong>Data absensi bukan data operasional nyata</strong>
        <p>
          ${esc(penjelasan)}
          Angka gaji di bawah adalah estimasi untuk keperluan demo.
        </p>
      </div>

      ${badgeSumber(sumber)}
    </section>
  `;
}

function renderKalenderAbsensi(daftarHarian) {
  const harian = Array.isArray(daftarHarian) ? daftarHarian : [];

  if (!harian.length) {
    return `<p class="empty-inline">Belum ada catatan absensi.</p>`;
  }

  return `
    <div class="att-grid">
      ${harian.map(h => {
        const hadir = h.status_kehadiran === "hadir";
        const jam = hadir && h.jam_masuk && h.jam_pulang
          ? ` ${h.jam_masuk}-${h.jam_pulang}`
          : "";

        const judul =
          `${h.tanggal} · ${h.status_kehadiran}${jam} · ${h.sumber}`;

        return `
          <span
            class="att-cell ${hadir ? "hadir" : "absen"}
                   ${h.sumber === "simulasi" ? "sim" : ""}"
            title="${esc(judul)}"
          >${esc(String(h.tanggal).slice(8, 10))}</span>
        `;
      }).join("")}
    </div>

    <div class="att-legend">
      <span><i class="att-dot hadir"></i> Hadir</span>
      <span><i class="att-dot absen"></i> Absen</span>
      <span><i class="att-dot sim"></i> Garis putus-putus = simulasi</span>
    </div>
  `;
}

function renderRincianGaji(data) {
  const g = data.gaji || {};
  const keh = data.kehadiran || {};
  const jam = data.jam || {};

  const potongan = Number(g.potongan_absen) || 0;

  return `
    <div class="salary-list">
      <div class="salary-row muted">
        <div>
          <span>Gaji pokok posisi</span>
          <small>
            ${esc(data.karyawan?.posisi || "-")} · asumsi kelompok
          </small>
        </div>
        <strong>${rupiah(g.gaji_pokok)}</strong>
      </div>

      <div class="salary-row plus">
        <div>
          <span>Gaji dasar</span>
          <small>
            ${esc(keh.hari_kerja_efektif)} dari
            ${esc(keh.hari_kerja_penuh)} hari kerja bulan ini
          </small>
        </div>
        <strong>+ ${rupiah(g.gaji_dasar)}</strong>
      </div>

      <div class="salary-row minus">
        <div>
          <span>Potongan absen</span>
          <small>
            ${esc(keh.absen)} hari × ${rupiah(g.potongan_per_hari)}
          </small>
        </div>
        <strong>− ${rupiah(potongan)}</strong>
      </div>

      <div class="salary-row plus">
        <div>
          <span>Upah lembur</span>
          <small>
            ${angka(jam.lembur, 2)} jam · upah per jam
            ${rupiah(g.upah_per_jam)}
          </small>
        </div>
        <strong>+ ${rupiah(g.upah_lembur)}</strong>
      </div>

      <div class="salary-row total">
        <div><span>Estimasi gaji</span></div>
        <strong>${rupiah(g.estimasi)}</strong>
      </div>
    </div>
  `;
}

function renderAturanPayroll(aturan) {
  const a = aturan || {};

  return `
    <div class="weight-grid">
      <div>
        <span>Jam reguler</span>
        <strong>${esc(a.jam_reguler_per_hari)} jam/hari</strong>
      </div>

      <div>
        <span>Upah per jam</span>
        <strong>1/${esc(a.pembagi_upah_jam)}</strong>
      </div>

      <div>
        <span>Maks lembur</span>
        <strong>${esc(a.maks_lembur_per_hari)} jam/hari</strong>
      </div>

      <div>
        <span>Lembur minimal</span>
        <strong>${angka(a.lembur_minimal, 1)} jam</strong>
      </div>
    </div>

    <p class="method-note">
      Lembur dibayar 1,5× untuk jam pertama dan 2× untuk jam berikutnya
      pada hari yang sama. Maksimal ${esc(a.maks_lembur_per_minggu)} jam
      lembur per minggu. Gaji pokok mengikuti posisi; posisi yang tidak
      terdaftar memakai UMK acuan ${rupiah(a.umk_acuan)}.
    </p>
  `;
}

function renderPayrollResult(data) {
  const k = data.karyawan || {};
  const keh = data.kehadiran || {};
  const jam = data.jam || {};
  const g = data.gaji || {};
  const dicatat = data.dicatat || null;

  const judulAksi = data.aksi === "absensi"
    ? "Absensi dicatat"
    : "Karyawan ditempatkan";

  return `
    <div class="agent-dashboard payroll-dashboard">

      <section class="dashboard-hero">
        <div>
          <span class="dashboard-eyebrow">Payroll summary</span>

          <h3>${esc(rapikanLabel(k.nama))}</h3>

          <p>
            ${esc(k.karyawan_id)} · ${esc(k.posisi || "-")}
            · ${esc(k.lokasi_kerja || "-")}
            · Periode ${esc(data.periode)}
          </p>
        </div>

        <div class="hero-score hero-money">
          <strong>${rupiah(g.estimasi)}</strong>
          <span>Estimasi gaji</span>
        </div>
      </section>

      ${bannerSimulasi(data.sumber_absensi, data.jumlah_per_sumber)}

      <section class="summary-grid">
        <div class="summary-card success">
          <span>Hari hadir</span>
          <strong>${esc(keh.hadir)}</strong>
        </div>

        <div class="summary-card warning">
          <span>Hari absen</span>
          <strong>${esc(keh.absen)}</strong>
        </div>

        <div class="summary-card">
          <span>Jam kerja</span>
          <strong>${angka(jam.kerja, 1)}</strong>
        </div>

        <div class="summary-card primary">
          <span>Jam lembur</span>
          <strong>${angka(jam.lembur, 1)}</strong>
        </div>
      </section>

      ${renderWorkflow(data.workflow, "Proses Workforce & Payroll Agent")}

      ${
        dicatat
          ? `
            <section class="dashboard-section">
              <div class="section-title-row">
                <div>
                  <span class="section-kicker">${esc(judulAksi)}</span>
                  <h4>Absensi yang Baru Dicatat</h4>
                </div>

                ${badgeSumber("nyata")}
              </div>

              <div class="slot-grid">
                <div class="slot-item">
                  <span>Tanggal</span>
                  <strong>${esc(formatTanggal(dicatat.tanggal))}</strong>
                </div>

                <div class="slot-item">
                  <span>Status</span>
                  <strong>${esc(rapikanLabel(dicatat.status))}</strong>
                </div>

                <div class="slot-item">
                  <span>Jam masuk</span>
                  <strong>${esc(dicatat.jam_masuk || "-")}</strong>
                </div>

                <div class="slot-item">
                  <span>Jam pulang</span>
                  <strong>${esc(dicatat.jam_pulang || "-")}</strong>
                </div>
              </div>
            </section>
          `
          : ""
      }

      <section class="dashboard-section">
        <div class="section-title-row">
          <div>
            <span class="section-kicker">Salary calculation</span>
            <h4>Perhitungan Estimasi Gaji</h4>
          </div>

          <span class="section-count">
            ${angka(keh.persen_hadir, 1)}% hadir
          </span>
        </div>

        ${renderRincianGaji(data)}
      </section>

      <section class="dashboard-section">
        <div class="section-title-row">
          <div>
            <span class="section-kicker">Attendance</span>
            <h4>Kehadiran Bulan ${esc(data.periode)}</h4>
          </div>

          <span class="section-count">
            ${(data.absensi_harian || []).length} hari tercatat
          </span>
        </div>

        ${renderKalenderAbsensi(data.absensi_harian)}
      </section>

      <section class="dashboard-section">
        <div class="section-title-row">
          <div>
            <span class="section-kicker">Payroll rules</span>
            <h4>Aturan yang Dipakai</h4>
          </div>
        </div>

        ${renderAturanPayroll(data.aturan)}
      </section>

      ${renderHandoff(
        data.handoff,
        "Workforce & Payroll",
        "Performance & Redeployment"
      )}

      <p class="method-note">${esc(data.catatan || "")}</p>

    </div>
  `;
}

function renderPayrollRecap(data) {
  const r = data.ringkasan || {};
  const karyawan = Array.isArray(data.karyawan) ? data.karyawan : [];
  const total = Number(r.total_estimasi_gaji) || 0;

  const daftarSumber = new Set(karyawan.map(x => x.sumber_absensi));

  const sumberKeseluruhan = daftarSumber.size === 1
    ? [...daftarSumber][0]
    : "campuran";

  return `
    <div class="agent-dashboard payroll-dashboard">

      <section class="dashboard-hero">
        <div>
          <span class="dashboard-eyebrow">Payroll recap</span>

          <h3>Rekap Periode ${esc(data.periode)}</h3>

          <p>${esc(r.jumlah_karyawan)} karyawan tercatat</p>
        </div>

        <div class="hero-score hero-money">
          <strong>${rupiah(total)}</strong>
          <span>Total estimasi gaji</span>
        </div>
      </section>

      ${
        data.ada_simulasi
          ? `
            <section class="sim-banner">
              <div>
                <strong>Sebagian absensi adalah data simulasi</strong>
                <p>
                  Karyawan yang bulan ini belum punya catatan absensi diisi
                  absensi simulasi. Total di bawah adalah estimasi demo.
                </p>
              </div>

              ${badgeSumber(sumberKeseluruhan)}
            </section>
          `
          : ""
      }

      <section class="summary-grid">
        <div class="summary-card">
          <span>Karyawan</span>
          <strong>${esc(r.jumlah_karyawan)}</strong>
        </div>

        <div class="summary-card success">
          <span>Total hadir</span>
          <strong>${esc(r.total_hadir)}</strong>
        </div>

        <div class="summary-card warning">
          <span>Total absen</span>
          <strong>${esc(r.total_absen)}</strong>
        </div>

        <div class="summary-card primary">
          <span>Total jam kerja</span>
          <strong>${angka(r.total_jam_kerja, 1)}</strong>
        </div>
      </section>

      <section class="dashboard-section">
        <div class="section-title-row">
          <div>
            <span class="section-kicker">Per employee</span>
            <h4>Ringkasan per Karyawan</h4>
          </div>

          <span class="section-count">${karyawan.length} karyawan</span>
        </div>

        <div class="payroll-list">
          ${karyawan.map(x => {
            const bagian = total > 0
              ? Math.min(100, (Number(x.estimasi_gaji) / total) * 100)
              : 0;

            return `
              <article class="payroll-row">
                <div class="payroll-row-head">
                  <div class="payroll-who">
                    <h5>${esc(rapikanLabel(x.nama))}</h5>
                    <p>${esc(x.karyawan_id)} · ${esc(x.posisi || "-")}</p>
                  </div>

                  <div class="payroll-money">
                    <strong>${rupiah(x.estimasi_gaji)}</strong>
                    ${badgeSumber(x.sumber_absensi)}
                  </div>
                </div>

                <div class="payroll-stats">
                  <span>Hadir <b>${esc(x.jumlah_hadir)}</b></span>
                  <span>Absen <b>${esc(x.jumlah_absen)}</b></span>
                  <span>Jam kerja <b>${angka(x.jam_kerja, 1)}</b></span>
                  <span>Lembur <b>${angka(x.jam_lembur, 1)}</b></span>
                </div>

                ${progressSkor(bagian, 100)}
              </article>
            `;
          }).join("")}
        </div>

        <p class="method-note">
          Bar menunjukkan porsi estimasi gaji karyawan terhadap total
          periode.
        </p>
      </section>

      <section class="dashboard-section">
        <div class="section-title-row">
          <div>
            <span class="section-kicker">Payroll rules</span>
            <h4>Aturan yang Dipakai</h4>
          </div>
        </div>

        ${renderAturanPayroll(data.aturan)}
      </section>

      <p class="method-note">${esc(data.catatan || "")}</p>

    </div>
  `;
}

function renderPayrollDashboard(hasil) {
  const data = hasil.data;

  if (!data) {
    return renderKartuTeks(hasil);
  }

  if (data.type === "payroll_result") {
    return renderPayrollResult(data);
  }

  if (data.type === "payroll_recap") {
    return renderPayrollRecap(data);
  }

  return renderKartuTeks(hasil);
}

/* ==== DASHBOARD PAYROLL: SELESAI ==== */




/* =========================================================
   HASIL DAN RIWAYAT AGENT
========================================================= */

const RENDERER_AGENT = {
  recruitment: renderRecruitmentDashboard,
  scheduling: renderSchedulingDashboard,
  assessment: renderAssessmentDashboard,
  workforce_payroll: renderPayrollDashboard
};

const INFO_AGENT = {
  customer_support: {
    fungsi:
      "Menerima pendaftaran perusahaan dan pencari kerja, " +
      "memeriksa kelengkapan data, dan meneruskan data ke agent terkait.",

    contoh: [
      "Apa saja yang bisa dilakukan Worknefus?",
      "Bagaimana cara perusahaan mendaftar?",
      "Data apa yang perlu disiapkan pencari kerja?"
    ]
  },

  recruitment: {
    fungsi:
      "Membaca CV, mencocokkan kandidat dengan lowongan, " +
      "menghitung skor, dan menyusun peringkat kandidat.",

    contoh: [
      "Cari kandidat untuk lowongan saya",
      "Bagaimana cara kerja pencocokan kandidat?"
    ]
  },

  scheduling: {
    fungsi:
      "Mengatur jadwal wawancara, tes, onboarding, " +
      "pelatihan, atau evaluasi dan memeriksa benturan jadwal.",

    contoh: [
      "Jadwalkan wawancara besok jam 10",
      "Bagaimana kalau jadwalnya bentrok?"
    ]
  },

  assessment: {
    fungsi:
      "Mengelola tes keterampilan, menghitung nilai, " +
      "menganalisis competency gap, dan merekomendasikan pelatihan.",

    contoh: [
      "Mulai tes untuk kandidat",
      "Buat rekomendasi pelatihan Data Analyst"
    ]
  },

  workforce_payroll: {
    fungsi:
      "Mengelola data karyawan, absensi, jam kerja, " +
      "dan estimasi penggajian.",

    contoh: [
      "Daftar karyawan",
      "Tampilkan rekap bulan ini",
      "Bagaimana cara menghitung gaji?"
    ]
  },

  performance: {
    fungsi:
      "Menghitung skor kinerja, menemukan aspek lemah, " +
      "dan menandai kebutuhan redeployment review.",

    contoh: [
      "Siapa yang perlu penempatan ulang?",
      "Tampilkan laporan bulan ini",
      "Bagaimana penilaian kinerja dihitung?"
    ]
  }
};

const RIWAYAT = {};

function renderHasilAgent(kunci, hasil) {
  const renderer = RENDERER_AGENT[kunci];

  if (renderer) {
    return renderer(hasil);
  }

  let isi = format(hasil.balasan || "Tidak ada hasil.");

  const data = hasil.data || hasil.hasil || null;

  if (data) {
    isi += `
      <details class="detail-hasil">
        <summary>Lihat data hasil terstruktur</summary>
        <pre>${esc(JSON.stringify(data, null, 2))}</pre>
      </details>
    `;
  }

  return `
    <div class="result-card">
      <p><b>Status:</b> ${esc(hasil.status || "selesai")}</p>
      <div>${isi}</div>
    </div>
  `;
}

function renderTab(kunci) {
  const area = $(`hasil-${kunci}`);

  if (!area) {
    return;
  }

  const info = INFO_AGENT[kunci];

  let html = "";

  if (info) {
    html += `
      <div class="info-agent">
        <b>Fungsi agent</b>
        <p>${esc(info.fungsi)}</p>

        <div class="chips">
          ${info.contoh.map(contoh => `
            <button type="button" class="chip" data-q="${esc(contoh)}">
              ${esc(contoh)}
            </button>
          `).join("")}
        </div>
      </div>
    `;
  }

  const daftarHasil = RIWAYAT[kunci] || [];

  if (daftarHasil.length) {
    html += daftarHasil.map(item => item.html).join("");
  } else {
    html += `
      <p>
        Belum ada hasil dari agent ini.
        Isi form di sebelah kiri atau tanyakan lewat tab Chat.
      </p>
    `;
  }

  area.innerHTML = html;
}

function simpanHasilAgent(namaAgent, hasil, bukaTab = false) {
  const kunci = kunciHasilAgent(namaAgent);

  if (!kunci) {
    return;
  }

  const waktu = new Date().toLocaleTimeString("id-ID", {
    hour: "2-digit",
    minute: "2-digit"
  });

  const hasilTerender = renderHasilAgent(kunci, hasil);

  const html = `
    <div class="agent-result-wrapper">
      <div class="result-meta">
        <span>${esc(namaAgent)}</span>
        <span>${esc(hasil.status || "selesai")} · ${esc(waktu)}</span>
      </div>

      ${hasilTerender}
    </div>
  `;

  if (!RIWAYAT[kunci]) {
    RIWAYAT[kunci] = [];
  }

  /* Progres tes hanya menampilkan soal terbaru, tidak menumpuk. */
  const tipeData = hasil.data?.type;

  if (
    tipeData === "assessment_progress" ||
    tipeData === "assessment_result"
  ) {
    RIWAYAT[kunci] = RIWAYAT[kunci].filter(
      item => item.data?.data?.type !== "assessment_progress"
    );
  }

  RIWAYAT[kunci].unshift({ html, data: hasil });
  RIWAYAT[kunci] = RIWAYAT[kunci].slice(0, 10);

  renderTab(kunci);

  if (bukaTab) {
    bukaTabAgent(kunci);
  } else {
    const tombol = document.querySelector(
      `.tab-agent[data-tab="${kunci}"]`
    );

    if (tombol && !tombol.classList.contains("aktif")) {
      tombol.classList.add("baru");
    }
  }
}


/* =========================================================
   TAB CHAT DAN TAB HASIL
========================================================= */

function bukaTabAgent(kunci) {
  document.querySelectorAll(".tab-agent").forEach(button => {
    const aktif = button.dataset.tab === kunci;

    button.classList.toggle("aktif", aktif);

    if (aktif) {
      button.classList.remove("baru");
    }
  });

  document.querySelectorAll(".agent-tab-content").forEach(element => {
    const aktif = element.id === `tab-${kunci}`;

    element.classList.toggle("aktif", aktif);
    element.hidden = !aktif;
  });
}

/*
 * Klik tab kanan:
 * 1. Mengganti form kiri sesuai agent.
 * 2. Membuka hasil agent yang dipilih di kanan.
 */
document.querySelectorAll(".tab-agent").forEach(button => {
  button.addEventListener("click", async () => {
    const kunci = button.dataset.tab;

    if (kunci === "chat") {
      bukaTabAgent("chat");
      return;
    }

    const agent = cariAgentDariTab(kunci);

    if (!agent) {
      bukaTabAgent(kunci);
      return;
    }

    await bukaAgen(agent, kunci);
  });
});

document.addEventListener("click", event => {
  const tombol = event.target.closest(".chip");

  if (!tombol) {
    return;
  }

  bukaTabAgent("chat");
  kirimChat(tombol.dataset.q);
});

Object.keys(INFO_AGENT).forEach(renderTab);


/* =========================================================
   NAVIGASI DAN FORM AGENT
========================================================= */

let nomor = 0;
let agentAktif = null;

function bersihkan() {
  nomor++;

  $("hasil").innerHTML = "";
  $("hasil").className = "";
}

function beranda() {
  bersihkan();

  agentAktif = null;

  $("panel").hidden = true;
  $("kartu").hidden = false;
}

/*
 * tabTujuan:
 * - "chat" jika agent dibuka dari card awal.
 * - nama tab agent jika dibuka dari tab kanan.
 */
async function bukaAgen(agent, tabTujuan = "chat") {
  bersihkan();

  agentAktif = agent;

  gunakanSesiAgent();
  tampilkanAreaChat();

  $("kartu").hidden = true;
  $("panel").hidden = false;
  $("chat-card").hidden = false;

  $("judul").textContent = "Worknefus AI Workspace";

  $("deskripsi").textContent =
    "Gunakan formulir agent di sebelah kiri " +
    "atau chatbot pusat untuk meminta bantuan.";

  $("chat-title").textContent = "Worknefus AI Assistant";

  $("form-heading").textContent = agent.nama;

  if ($("form-description")) {
    $("form-description").textContent =
      `Formulir khusus untuk ${agent.nama}.`;
  }

  $("menu").innerHTML = "";

  agent.form.forEach((formAgent, index) => {
    const button = document.createElement("button");

    button.type = "button";
    button.textContent = formAgent.judul;
    button.onclick = () => bukaForm(agent, index);

    $("menu").appendChild(button);
  });

  await bukaForm(agent, 0);

  bukaTabAgent(tabTujuan);
}

async function bukaForm(agent, indexForm) {
  bersihkan();

  const nomorProses = nomor;
  const definisiForm = agent.form[indexForm];
  const elementForm = $("form");

  [...$("menu").children].forEach((button, index) => {
    button.classList.toggle("aktif", index === indexForm);
  });

  elementForm.innerHTML = "<p>Memuat formulir...</p>";
  elementForm.onsubmit = event => event.preventDefault();

  try {
    const daftarKolom = await definisiForm.kolom();

    if (nomorProses !== nomor) {
      return;
    }

    const dataPendukungKosong = daftarKolom.some(item =>
      item[2] === "select" && (!item[3] || !item[3].length)
    );

    if (dataPendukungKosong) {
      elementForm.innerHTML = `
        <p>
          Belum ada data pendukung.
          Selesaikan proses pada agent sebelumnya terlebih dahulu.
        </p>
      `;

      return;
    }

    elementForm.innerHTML =
      daftarKolom.map(kolom).join("") +
      `<button type="submit">${esc(definisiForm.tombol)}</button>`;
  } catch (error) {
    elementForm.textContent = error.message;
    return;
  }

  elementForm.onsubmit = event => {
    event.preventDefault();

    const data = Object.fromEntries(new FormData(elementForm));

    proses(
      agent,
      () => definisiForm.kirim(data),
      elementForm.querySelector('button[type="submit"]')
    );
  };
}


/* =========================================================
   PROSES FORM
========================================================= */

async function proses(agent, aksi, tombol) {
  bersihkan();

  const nomorProses = nomor;

  if (tombol) {
    tombol.disabled = true;
  }

  $("hasil").textContent = "Agent sedang memproses...";

  try {
    const hasil = await aksi();

    if (nomorProses === nomor) {
      tampilHasil(agent, hasil);
    }
  } catch (error) {
    if (nomorProses === nomor) {
      tampilHasil(agent, {
        status: "error",
        balasan: error.message
      });
    }
  } finally {
    if (tombol && nomorProses === nomor) {
      tombol.disabled = false;
    }
  }
}


/* =========================================================
   HASIL FORM DAN TINDAKAN LANJUTAN
========================================================= */

function tampilHasil(agent, hasil) {
  const areaHasil = $("hasil");

  areaHasil.className = hasil.status === "error" ? "error" : "";

  areaHasil.innerHTML = `
    ${format(hasil.balasan || "Tidak ada hasil.")}

    <small>
      Diproses oleh: <b>${esc(agent.nama)}</b>
    </small>

    <div class="tombol"></div>
  `;

  simpanHasilAgent(agent.nama, hasil, true);

  const tambahTombol = (label, aksi) => {
    const button = document.createElement("button");

    button.type = "button";
    button.textContent = label;
    button.onclick = () => proses(agent, aksi, button);

    areaHasil.querySelector(".tombol").appendChild(button);
  };

  const balasJadwal = pesan => () =>
    kirimJSON("/api/form/jadwal/balas", {
      thread_id: hasil.thread_id,
      pesan
    });

  if (hasil.thread_id && hasil.status === "menunggu_persetujuan") {
    tambahTombol("Setuju & simpan", balasJadwal("setuju"));
    tambahTombol("Batal", balasJadwal("batal"));
  }

  if (hasil.thread_id && hasil.status === "bentrok") {
    (hasil.alternatif || []).forEach((alternatif, index) => {
      tambahTombol(
        `${alternatif.tanggal} ${alternatif.jam_mulai}`,
        balasJadwal(`pilih ${index + 1}`)
      );
    });

    /* Batal selalu tersedia, termasuk saat tidak ada alternatif. */
    tambahTombol("Batal", balasJadwal("batal"));
  }

  if (hasil.status === "menunggu_jawaban") {
    if (/(^|\n)A[.)]/.test(hasil.balasan || "")) {
      ["A", "B", "C", "D"].forEach(jawaban => {
        tambahTombol(jawaban, () => assess(jawaban));
      });
    } else {
      const textarea = document.createElement("textarea");

      textarea.rows = 3;
      textarea.placeholder = "Jawaban Anda";

      areaHasil.querySelector(".tombol").before(textarea);

      tambahTombol("Kirim jawaban", () => {
        const jawaban = textarea.value.trim();

        return jawaban
          ? assess(jawaban)
          : Promise.resolve(hasil);
      });
    }

    tambahTombol("Batalkan tes", () => assess("batal"));
  }
}


/* =========================================================
   CHATBOT PUSAT
========================================================= */

const chatCS = () => agentAktif?.kunci === "customer_support";

/* Kotak pesan milik CS dibuat sekali; agent lain memakai #chat-messages. */
function areaChat() {
  if (!chatCS()) {
    return $("chat-messages");
  }

  let area = $("chat-messages-cs");

  if (!area) {
    area = document.createElement("div");
    area.id = "chat-messages-cs";
    area.className = "chat-messages";
    area.setAttribute("aria-live", "polite");
    $("chat-messages").after(area);
    tambahPesan(
      "Halo! Saya asisten Customer Support. Saya membantu pendaftaran " +
      "perusahaan, pencari kerja, dan informasi layanan.",
      "assistant",
      area
    );
  }

  return area;
}

/* Tombol unggah PDF, hanya tampil di chat Customer Support. */
function tombolPDF() {
  let tombol = $("chat-pdf");

  if (tombol) {
    return tombol;
  }

  const input = document.createElement("input");
  input.type = "file";
  input.accept = ".pdf";
  input.hidden = true;

  tombol = document.createElement("button");
  tombol.id = "chat-pdf";
  tombol.type = "button";
  tombol.className = "sekunder";
  tombol.textContent = "\u{1F4CE} Unggah PDF";
  tombol.onclick = () => input.click();

  input.onchange = async () => {
    const file = input.files[0];
    input.value = "";

    if (!file) {
      return;
    }

    const area = $("chat-messages-cs");
    const data = new FormData();
    data.append("session_id", sid + "-cs");
    data.append("file", file);

    tambahPesan("\u{1F4CE} " + file.name, "user", area);
    const loading = tambahPesan("Membaca PDF...", "assistant", area);
    tombol.disabled = $("chat-send").disabled = true;

    try {
      const hasil = await api("/api/chat/upload-pdf", { method: "POST", body: data });
      tambahPesan(hasil.balasan, "assistant", area);

      if (hasil.data?.aksi === "buka_form") {
        await antarKeFormulir(hasil.data.isian);
      }

      if (HASIL_AGENT[hasil.agent]) {
        simpanHasilAgent(hasil.agent, hasil);
      }
    } catch (error) {
      tambahPesan("PDF gagal diunggah: " + error.message, "assistant", area);
    } finally {
      loading.remove();
      tombol.disabled = $("chat-send").disabled = false;
    }
  };

  $("chat-form").before(tombol, input);

  return tombol;
}

function tampilkanAreaChat() {
  const aktif = areaChat();
  tombolPDF().style.display = chatCS() ? "" : "none";

  [$("chat-messages"), $("chat-messages-cs")].forEach(area => {
    if (area) {
      area.style.display = area === aktif ? "" : "none";
    }
  });
}

function tambahPesan(pesan, tipe, area = areaChat()) {

  const bubble = document.createElement("div");
  bubble.className = `chat-bubble ${tipe}`;

  if (tipe === "assistant") {
    const nama = document.createElement("span");

    nama.className = "chat-sender";
    nama.textContent = "Worknefus AI";

    bubble.appendChild(nama);
  }

  const isi = document.createElement("div");
  isi.innerHTML = format(pesan);

  bubble.appendChild(isi);
  area.appendChild(bubble);

  area.scrollTop = area.scrollHeight;

  return bubble;
}

function resetChat() {
  const area = $("chat-messages");

  area.innerHTML = "";

  tambahPesan(
    "Halo! Saya Worknefus AI Assistant. " +
    "Saya dapat membantu kebutuhan perusahaan " +
    "melalui enam agent yang tersedia. " +
    "Silakan sampaikan kebutuhanmu.",
    "assistant"
  );

  const contoh = [
    "Saya ingin mendaftarkan perusahaan dan kebutuhan tenaga kerja.",
    "Bantu saya mencari kandidat untuk posisi Data Analyst.",
    "Tolong buatkan jadwal wawancara kandidat.",
    "Saya ingin melakukan assessment kandidat.",
    "Bantu saya melihat rekap absensi dan payroll karyawan.",
    "Tolong evaluasi kinerja karyawan."
  ];

  const wrapper = document.createElement("div");
  wrapper.className = "quick-prompts";

  const label = document.createElement("p");
  label.className = "quick-prompts-title";
  label.textContent = "Contoh permintaan";

  wrapper.appendChild(label);

  contoh.forEach(pertanyaan => {
    const button = document.createElement("button");

    button.type = "button";
    button.className = "quick-prompt";
    button.textContent = pertanyaan;

    button.onclick = () => {
      $("chat-input").value = pertanyaan;
      $("chat-input").focus();
    };

    wrapper.appendChild(button);
  });

  area.appendChild(wrapper);
}

/* Antar pencari kerja ke formulir; isinya dikonfirmasi dulu lewat chat. */
async function antarKeFormulir(isian = {}) {
  const agent = AGEN.find(a => a.kunci === "customer_support");

  await window.bukaAgen(agent, "chat");
  await bukaForm(agent, 1);
  bukaTabAgent("chat");

  const form = $("form");
  const tombol = form.querySelector('button[type="submit"]');

  /* Isi otomatis dengan data yang sudah terbaca dari CV. */
  Object.entries(isian).forEach(([nama, nilai]) => {
    if (form.elements[nama]) {
      form.elements[nama].value = nilai;
    }
  });

  tombol.textContent = "Kirim untuk dikonfirmasi";
  $("hasil").textContent = "Isi formulir ini, lalu konfirmasi datanya di chat.";
  form.scrollIntoView({ behavior: "smooth" });

  form.onsubmit = async event => {
    event.preventDefault();

    const { cv, ...data } = Object.fromEntries(new FormData(form));
    const kiriman = new FormData();
    kiriman.append("session_id", sid + "-cs");
    kiriman.append("data", JSON.stringify(data));

    if (cv && cv.size) {
      kiriman.append("file", cv);
    }

    tombol.disabled = true;
    $("hasil").textContent = "Mengirim data ke chat...";

    try {
      const hasil = await api("/api/chat/form", { method: "POST", body: kiriman });
      tambahPesan(hasil.balasan, "assistant", $("chat-messages-cs"));
      $("hasil").textContent = "Data belum disimpan. Periksa dan konfirmasi di chat.";
      $("chat-input").focus();
    } catch (error) {
      $("hasil").textContent = error.message;
    } finally {
      tombol.disabled = false;
    }
  };
}

async function kirimChat(pesan) {
  const teks = String(pesan || "").trim();

  if (!teks) {
    return;
  }

  /* Simpan tujuan sejak awal agar balasan tidak nyasar bila pindah menu. */
  const area = areaChat();
  const sesiChat = chatCS() ? sid + "-cs" : sid;
  const agentKirim = agentAktif?.nama || "";

  tambahPesan(teks, "user", area);

  const input = $("chat-input");
  const tombol = $("chat-send");

  input.value = "";
  tombol.disabled = true;

  const loading = tambahPesan(
    "Worknefus sedang memproses permintaan...",
    "assistant",
    area
  );

  try {
    const hasil = await kirimJSON("/api/chat", {
      session_id: sesiChat,
      message: teks,
      agent: agentKirim
    });

    loading.remove();

    const namaAgent = hasil.agent || "";

    tambahPesan(
      hasil.balasan || "Agent belum memberikan respons.",
      "assistant",
      area
    );

    if (HASIL_AGENT[namaAgent]) {
      simpanHasilAgent(namaAgent, hasil);
    }

    if (hasil.data?.aksi === "buka_form") {
      await antarKeFormulir();
      /* Dari chat pusat: tampilkan arahan juga di chat Customer Support. */
      if (area.id !== "chat-messages-cs") {
        tambahPesan(hasil.balasan, "assistant", $("chat-messages-cs"));
      }
    }
  } catch (error) {
    loading.remove();

    tambahPesan(
      "Maaf, pesan belum berhasil diproses: " + error.message,
      "assistant",
      area
    );
  } finally {
    tombol.disabled = false;
    input.focus();
  }
}

$("chat-form").onsubmit = event => {
  event.preventDefault();
  kirimChat($("chat-input").value);
};

/* Enter mengirim pesan, Shift+Enter membuat baris baru. */
$("chat-input").addEventListener("keydown", event => {
  if (event.key !== "Enter" || event.shiftKey || event.isComposing) {
    return;
  }

  event.preventDefault();

  /* Jangan kirim ganda selagi balasan sebelumnya diproses. */
  if (!$("chat-send").disabled) {
    kirimChat($("chat-input").value);
  }
});


/* =========================================================
   TAMPILKAN ENAM MENU AGENT
========================================================= */

AGEN.forEach(agent => {
  const button = document.createElement("button");

  button.type = "button";
  button.style.setProperty("--c", agent.warna);

  button.innerHTML = `
    <strong>${esc(agent.nama)}</strong>
    <span>${esc(agent.info)}</span>
    <em>Buka formulir &rarr;</em>
  `;

  button.onclick = () => bukaAgen(agent, "chat");

  $("kartu").appendChild(button);
});

$("kembali").onclick = beranda;


/* =========================================================
   PANEL DATA SISTEM
========================================================= */

async function muatTabel(nama) {
  document.querySelectorAll("#tab button").forEach(button => {
    button.classList.toggle("aktif", button.dataset.t === nama);
  });

  try {
    const rows = await api(`/api/data/${nama}`);

    if (!rows.length) {
      $("tabel").innerHTML = "<p>Belum ada data.</p>";
      return;
    }

    const kolomTabel = Object.keys(rows[0]);

    $("tabel").innerHTML = `
      <table>
        <thead>
          <tr>
            ${kolomTabel.map(item => `<th>${esc(item)}</th>`).join("")}
            <th>Aksi</th>
          </tr>
        </thead>

        <tbody>
          ${rows.map(row => `
            <tr>
              ${kolomTabel.map(item => `
                <td>${esc(row[item] ?? "-")}</td>
              `).join("")}

              <td>
                <button data-id="${esc(row.id)}">Hapus</button>
              </td>
            </tr>
          `).join("")}
        </tbody>
      </table>
    `;

    $("tabel").querySelectorAll("button").forEach(button => {
      button.onclick = async () => {
        const setuju = confirm(
          `Hapus data ID ${button.dataset.id}? ` +
          "Tindakan ini tidak bisa dibatalkan."
        );

        if (!setuju) {
          return;
        }

        try {
          await api(
            `/api/data/${nama}/${button.dataset.id}`,
            { method: "DELETE" }
          );

          await muatTabel(nama);
        } catch (error) {
          alert(error.message);
        }
      };
    });
  } catch (error) {
    $("tabel").textContent = error.message;
  }
}

$("btn-data").onclick = () => {
  $("dlg").showModal();
  muatTabel("job_orders");
};

$("tutup").onclick = () => $("dlg").close();

document.querySelectorAll("#tab button").forEach(button => {
  button.onclick = () => muatTabel(button.dataset.t);
});


/* =========================================================
   INISIALISASI
========================================================= */

resetChat();
bukaTabAgent("chat");