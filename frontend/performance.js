/* =========================================================
   WORKNEFUS - DASHBOARD PERFORMANCE & REDEPLOYMENT

   File ini dimuat SETELAH app.js (lihat index.html) dan memakai
   fungsi yang sudah ada di app.js: esc, angka, rapikanLabel,
   renderWorkflow, renderHandoff, renderKartuTeks, dan
   RENDERER_AGENT.

   CSS dashboard ini ikut dipasang oleh file ini sendiri
   (lihat pasangGayaPerformance di bawah), jadi tidak perlu
   menempel CSS ke style.css.

   Urutan tampilan:
   1. Skor karyawan
   2. Rekomendasi AI (paling menonjol)
   3. Mengapa rekomendasi ini muncul (evidence)
   4. Rencana perbaikan
   5. Indikator, aspek lemah, penempatan ulang, handoff, aturan
========================================================= */

const PERF_KATEGORI = {
  "baik": { label: "Baik", kelas: "cat-baik" },
  "cukup": { label: "Cukup", kelas: "cat-cukup" },
  "perlu ditingkatkan": { label: "Perlu ditingkatkan", kelas: "cat-perlu" }
};

const PERF_STATUS_INDIKATOR = {
  kritis: { label: "Kritis", kelas: "ind-kritis" },
  lemah: { label: "Lemah", kelas: "ind-lemah" },
  cukup: { label: "Cukup", kelas: "ind-cukup" },
  baik: { label: "Baik", kelas: "ind-baik" }
};

const PERF_NADA_KONTRAK = {
  baik: { kelas: "tone-baik", ikon: "&#10003;" },
  cukup: { kelas: "tone-cukup", ikon: "&#9888;" },
  perlu: { kelas: "tone-perlu", ikon: "!" }
};

const PERF_TINGKAT_AI = {
  ok: "src-ok",
  warn: "src-warn",
  off: "src-off"
};


function perfInfoKategori(kategori) {
  return PERF_KATEGORI[kategori] || {
    label: kategori || "-",
    kelas: "cat-cukup"
  };
}

function perfBatas(nilai) {
  return Math.min(Math.max(Number(nilai) || 0, 0), 100);
}

/* Alasan dari agent diawali huruf kecil; kapitalkan huruf pertamanya. */
function perfKalimat(teks) {
  const nilai = String(teks ?? "").trim();

  return nilai.charAt(0).toUpperCase() + nilai.slice(1);
}

/* Chip tanpa mengubah huruf (nama kompetensi harus tetap asli). */
function perfChips(items, tipe) {
  const daftar = Array.isArray(items) ? items.filter(Boolean) : [];

  if (!daftar.length) {
    return `<span class="empty-inline">Tidak ada</span>`;
  }

  return daftar.map(item => `
    <span class="data-chip ${esc(tipe)}">${esc(item)}</span>
  `).join("");
}


/* ---------- Skala skor: perlu ditingkatkan / cukup / baik ---------- */

function perfSkala(skor, aturan) {
  const cukup = Number(aturan?.batas_cukup) || 60;
  const baik = Number(aturan?.batas_baik) || 80;
  const posisi = perfBatas(skor);

  return `
    <div class="perf-scale">
      <div class="perf-scale-bar">
        <span class="seg seg-perlu" style="width: ${cukup}%"></span>
        <span class="seg seg-cukup" style="width: ${baik - cukup}%"></span>
        <span class="seg seg-baik" style="width: ${100 - baik}%"></span>
        <i class="perf-scale-marker" style="left: ${posisi}%"></i>
      </div>

      <div class="perf-scale-labels">
        <span class="first">0</span>
        <span style="left: ${cukup}%">${esc(cukup)}</span>
        <span style="left: ${baik}%">${esc(baik)}</span>
        <span class="last">100</span>
      </div>

      <div class="perf-scale-legend">
        <span><i class="dot seg-perlu"></i> Perlu ditingkatkan (&lt; ${esc(cukup)})</span>
        <span><i class="dot seg-cukup"></i> Cukup (${esc(cukup)}-${esc(baik - 1)})</span>
        <span><i class="dot seg-baik"></i> Baik (&ge; ${esc(baik)})</span>
      </div>
    </div>
  `;
}


/* ---------- Indikator ---------- */

function perfBarisIndikator(x, aturan) {
  const nilai = perfBatas(x.nilai);
  const info = PERF_STATUS_INDIKATOR[x.status] || PERF_STATUS_INDIKATOR.cukup;
  const kritis = Number(aturan?.batas_kritis) || 40;
  const lemah = Number(aturan?.batas_aspek_lemah) || 60;

  return `
    <div class="perf-ind">
      <div class="perf-ind-head">
        <div class="perf-ind-name">
          <span>${esc(x.label)}</span>
          <small>Bobot ${angka(x.bobot, 0)}%</small>
        </div>

        <div class="perf-ind-val">
          <strong class="${info.kelas}">${angka(nilai, 1)}</strong>
          <span class="ind-tag ${info.kelas}">${esc(info.label)}</span>
        </div>
      </div>

      <div class="perf-ind-track">
        <div class="perf-ind-fill ${info.kelas}" style="width: ${nilai}%"></div>
        <i class="perf-tick" style="left: ${kritis}%" title="Batas kritis ${esc(kritis)}"></i>
        <i class="perf-tick" style="left: ${lemah}%" title="Batas lemah ${esc(lemah)}"></i>
      </div>

      <small class="perf-ind-calc">
        ${angka(nilai, 1)} &times; ${angka(x.bobot, 0)}% =
        <b>${angka(x.kontribusi, 2)}</b> poin
      </small>
    </div>
  `;
}

function perfDaftarIndikator(indikator, aturan) {
  const daftar = Array.isArray(indikator) ? indikator : [];

  if (!daftar.length) {
    return `<p class="empty-inline">Data indikator belum tersedia.</p>`;
  }

  const total = daftar.reduce(
    (jumlah, x) => jumlah + (Number(x.kontribusi) || 0),
    0
  );

  return `
    <div class="perf-ind-list">
      ${daftar.map(x => perfBarisIndikator(x, aturan)).join("")}

      <div class="perf-ind-total">
        <span>Skor kinerja = jumlah kontribusi</span>
        <strong>${angka(total, 2)}</strong>
      </div>
    </div>

    <p class="method-note">
      Garis pada bar menandai batas kritis (${esc(aturan?.batas_kritis ?? 40)})
      dan batas lemah (${esc(aturan?.batas_aspek_lemah ?? 60)}).
    </p>
  `;
}


/* ---------- Penempatan ulang ---------- */

function perfAturanPenempatan(daftarAturan) {
  const aturan = Array.isArray(daftarAturan) ? daftarAturan : [];

  return `
    <ul class="rule-list">
      ${aturan.map(r => `
        <li class="rule ${r.terpenuhi ? "hit" : "ok"}">
          <span class="rule-mark">${r.terpenuhi ? "!" : "&#10003;"}</span>

          <div>
            <b>${esc(r.teks)}</b>
            <small>${esc(r.detail)}</small>
          </div>

          <em>${r.terpenuhi ? "Terpenuhi" : "Tidak"}</em>
        </li>
      `).join("")}
    </ul>
  `;
}


/* =========================================================
   KARTU REKOMENDASI AI
========================================================= */

/* Dua baris sumber: dari mana rekomendasi dan ringkasan berasal. */
function perfSumber(ai) {
  const kelas = PERF_TINGKAT_AI[ai.status_tingkat] || "src-off";

  return `
    <div class="ai-source">
      <div class="ai-source-row">
        <span>Rekomendasi kontrak</span>
        <b class="src-chip src-rule">Ditentukan aturan skor</b>
      </div>

      <div class="ai-source-row">
        <span>Ringkasan dan rencana</span>
        <b class="src-chip ${kelas}">${esc(ai.status_label)}</b>
      </div>

      <p>${esc(ai.status_catatan)}</p>
    </div>
  `;
}

function perfKartuRekomendasi(data) {
  const ai = data.ai;

  if (!ai) {
    return `
      <section class="dashboard-section">
        <div class="empty-dashboard">
          Rekomendasi AI belum tersedia untuk evaluasi ini.
        </div>
      </section>
    `;
  }

  const nada = PERF_NADA_KONTRAK[ai.kontrak.nada] || PERF_NADA_KONTRAK.cukup;

  return `
    <section class="ai-card ${nada.kelas}">
      <span class="ai-eyebrow">AI agent recommendation</span>

      <div class="ai-headline">
        <span class="ai-icon">${nada.ikon}</span>

        <div>
          <h3>${esc(ai.kontrak.label)}</h3>
          <p>${esc(ai.kontrak.arti)}</p>
        </div>
      </div>

      <div class="ai-summary">
        <h5>Ringkasan kinerja</h5>
        <p>${esc(ai.ringkasan)}</p>
      </div>

      ${perfSumber(ai)}

      <p class="ai-disclaimer">
        Ini rekomendasi awal untuk membantu HR, bukan keputusan kontrak.
        Keputusan final dilakukan manusia.
      </p>
    </section>
  `;
}

function perfKartuAlasan(data) {
  const ai = data.ai;
  const aturan = data.aturan || {};

  if (!ai) {
    return "";
  }

  const alasan = Array.isArray(ai.alasan) ? ai.alasan : [];

  return `
    <section class="dashboard-section">
      <div class="section-title-row">
        <div>
          <span class="section-kicker">Why this recommendation</span>
          <h4>Mengapa Rekomendasi Ini Muncul?</h4>
        </div>

        <span class="section-count">${alasan.length} alasan</span>
      </div>

      ${perfSkala(data.skor, aturan)}

      <ol class="why-list ${esc(
        (PERF_NADA_KONTRAK[ai.kontrak.nada] || PERF_NADA_KONTRAK.cukup).kelas
      )}">
        ${alasan.map(a => `<li>${esc(a)}</li>`).join("")}
      </ol>

      <p class="method-note">
        Alasan di atas dihitung langsung dari nilai indikator dan batas
        penilaian, bukan ditulis bebas oleh LLM.
      </p>
    </section>
  `;
}

function perfKartuRencana(data) {
  const ai = data.ai;

  if (!ai) {
    return "";
  }

  const rencana = Array.isArray(ai.rencana) ? ai.rencana : [];
  const kinerjaBaik = ai.kontrak && ai.kontrak.nada === "baik";

  return `
    <section class="dashboard-section">
      <div class="section-title-row">
        <div>
          <span class="section-kicker">Recommended actions</span>
          <h4>${
            kinerjaBaik
              ? "Rencana Pengembangan yang Disarankan"
              : "Rencana Perbaikan yang Disarankan"
          }</h4>
        </div>

        <span class="section-count">${rencana.length} tindakan</span>
      </div>

      ${
        rencana.length
          ? `
            <ol class="plan-list">
              ${rencana.map(r => `<li>${esc(r)}</li>`).join("")}
            </ol>
          `
          : `<p class="empty-inline">Belum ada rencana perbaikan.</p>`
      }

      ${
        ai.bagian_difilter && ai.bagian_difilter.length
          ? `
            <p class="method-note">
              Sebagian jawaban LLM dibuang oleh penyaring aturan
              (${esc(ai.bagian_difilter.join(", "))}) dan diganti
              template.
            </p>
          `
          : ""
      }
    </section>
  `;
}


/* =========================================================
   HASIL EVALUASI SATU KARYAWAN
========================================================= */

function renderPerformanceResult(data) {
  const k = data.karyawan || {};
  const aturan = data.aturan || {};
  const kat = perfInfoKategori(data.kategori);
  const indikator = Array.isArray(data.indikator) ? data.indikator : [];
  const lemah = Array.isArray(data.aspek_lemah) ? data.aspek_lemah : [];
  const kekuatan = Array.isArray(data.kekuatan) ? data.kekuatan : [];
  const penempatan = data.penempatan || {};
  const assessment = data.assessment || {};
  const perlu = Boolean(penempatan.perlu);

  const jumlahKritis = indikator.filter(x => x.status === "kritis").length;
  const diterima = Array.isArray(assessment.diterima) ? assessment.diterima : [];
  const tidakDikenali = Array.isArray(assessment.tidak_dikenali)
    ? assessment.tidak_dikenali
    : [];
  const rekomendasi = Array.isArray(assessment.rekomendasi)
    ? assessment.rekomendasi
    : [];
  const jumlahUmum = Number(assessment.jumlah_umum) || 0;

  const waktuProses = Number(data.processing_time_seconds);

  return `
    <div class="agent-dashboard performance-dashboard">

      <section class="dashboard-hero">
        <div>
          <span class="dashboard-eyebrow">Performance evaluation</span>

          <h3>${esc(rapikanLabel(k.nama))}</h3>

          <p>
            ${esc(k.karyawan_id)} · ${esc(k.posisi || "-")}
            · Periode ${esc(data.periode)}
            ${
              Number.isFinite(waktuProses)
                ? `· Diproses ${angka(waktuProses, 2)} detik`
                : ""
            }
          </p>
        </div>

        <div class="hero-score hero-perf">
          <strong>${angka(data.skor, 2)}</strong>
          <span class="cat-badge ${kat.kelas}">${esc(kat.label)}</span>
        </div>
      </section>

      ${perfKartuRekomendasi(data)}

      ${perfKartuAlasan(data)}

      ${perfKartuRencana(data)}

      <section class="summary-grid">
        <div class="summary-card warning">
          <span>Aspek lemah</span>
          <strong>${lemah.length}</strong>
        </div>

        <div class="summary-card ${jumlahKritis ? "danger" : "success"}">
          <span>Indikator kritis</span>
          <strong>${jumlahKritis}</strong>
        </div>

        <div class="summary-card ${perlu ? "danger" : "success"}">
          <span>Penempatan ulang</span>
          <strong>${perlu ? "Ya" : "Tidak"}</strong>
        </div>

        <div class="summary-card primary">
          <span>Ke Assessment</span>
          <strong>${diterima.length}</strong>
        </div>
      </section>

      <section class="dashboard-section">
        <div class="section-title-row">
          <div>
            <span class="section-kicker">Raw data</span>
            <h4>Indikator, Bobot, dan Kontribusi</h4>
          </div>

          <span class="section-count">${indikator.length} indikator</span>
        </div>

        ${perfDaftarIndikator(indikator, aturan)}
      </section>

      <section class="dashboard-section">
        <div class="section-title-row">
          <div>
            <span class="section-kicker">Strengths and weak areas</span>
            <h4>Kekuatan dan Aspek yang Perlu Diperbaiki</h4>
          </div>
        </div>

        <div class="requirement-list">
          <span>Kekuatan (nilai &ge; ${esc(aturan.batas_baik ?? 80)})</span>
          <div class="chip-list">${perfChips(kekuatan, "matched")}</div>
        </div>

        ${
          lemah.length
            ? `
              <div class="weak-list">
                ${lemah.map(a => `
                  <div class="weak-item ${a.nilai < (aturan.batas_kritis ?? 40) ? "kritis" : ""}">
                    <span>${esc(a.aspek)}</span>
                    <strong>${angka(a.nilai, 1)}</strong>
                  </div>
                `).join("")}
              </div>
            `
            : `
              <div class="empty-dashboard">
                Tidak ada indikator di bawah
                ${esc(aturan.batas_aspek_lemah ?? 60)}.
              </div>
            `
        }
      </section>

      <section class="dashboard-section">
        <div class="section-title-row">
          <div>
            <span class="section-kicker">Redeployment analysis</span>
            <h4>Penempatan Ulang</h4>
          </div>
        </div>

        <div class="redeploy-banner ${perlu ? "yes" : "no"}">
          <strong>
            ${perlu
              ? "Ditandai perlu penempatan ulang"
              : "Tidak perlu penempatan ulang"}
          </strong>

          <p>
            ${perlu
              ? "Ini indikasi untuk ditinjau manusia. Sistem tidak memilih posisi baru."
              : "Tidak ada aturan penempatan ulang yang terpenuhi."}
          </p>
        </div>

        <h5 class="sub-heading">Pemeriksaan aturan</h5>
        ${perfAturanPenempatan(penempatan.aturan)}
      </section>

      <section class="dashboard-section">
        <div class="section-title-row">
          <div>
            <span class="section-kicker">Weak competency → training</span>
            <h4>Kompetensi yang Diteruskan ke Assessment</h4>
          </div>
        </div>

        ${
          diterima.length || tidakDikenali.length
            ? `
              <div class="requirement-list">
                <span>Diteruskan ke Assessment</span>
                <div class="chip-list">${perfChips(diterima, "matched")}</div>
              </div>

              ${
                tidakDikenali.length
                  ? `
                    <div class="requirement-list">
                      <span>Tidak dikenali Assessment</span>
                      <div class="chip-list">${perfChips(tidakDikenali, "missing")}</div>
                    </div>
                  `
                  : ""
              }
            `
            : `
              <div class="empty-dashboard">
                Tidak ada kompetensi lemah yang perlu diteruskan.
              </div>
            `
        }

        ${
          rekomendasi.length
            ? `
              <h5 class="sub-heading">Rekomendasi pelatihan dari Assessment</h5>
              <ul class="evidence-list">
                ${rekomendasi.map(r => `<li>${esc(r)}</li>`).join("")}
              </ul>
            `
            : ""
        }

        ${
          jumlahUmum
            ? `
              <p class="method-note">
                ${esc(jumlahUmum)} rekomendasi di atas berupa teks umum
                bawaan Assessment, bukan materi dari bank soal. Bank soal
                Assessment berisi kompetensi teknis, sedangkan aspek
                perilaku seperti kehadiran atau kerja sama belum punya
                materi khusus.
              </p>
            `
            : ""
        }
      </section>

      ${renderHandoff(assessment, "Performance & Redeployment", "Assessment & Training")}

      ${renderWorkflow(data.workflow, "Proses Performance & Redeployment Agent")}

      <section class="dashboard-section">
        <div class="section-title-row">
          <div>
            <span class="section-kicker">Scoring rules</span>
            <h4>Aturan yang Dipakai</h4>
          </div>
        </div>

        <div class="weight-grid">
          ${(aturan.indikator || []).map(x => `
            <div>
              <span>${esc(x.label)}</span>
              <strong>${angka(x.bobot, 0)}%</strong>
            </div>
          `).join("")}
        </div>

        <p class="method-note">
          Baik jika skor &ge; ${esc(aturan.batas_baik)}, cukup jika
          ${esc(aturan.batas_cukup)}-${esc((aturan.batas_baik ?? 80) - 1)},
          dan perlu ditingkatkan jika di bawah ${esc(aturan.batas_cukup)}.
          Aspek dianggap lemah jika di bawah ${esc(aturan.batas_aspek_lemah)}.
        </p>
      </section>

      <p class="method-note">${esc(data.catatan || "")}</p>

    </div>
  `;
}


/* =========================================================
   LAPORAN PERIODE
========================================================= */

function perfBarisKaryawan(x, indeks, aturan) {
  const kat = perfInfoKategori(x.kategori);
  const alasan = Array.isArray(x.alasan) ? x.alasan : [];
  const ai = x.ai || null;
  const nada = ai
    ? (PERF_NADA_KONTRAK[ai.kontrak.nada] || PERF_NADA_KONTRAK.cukup)
    : null;

  return `
    <details class="perf-emp">
      <summary>
        <span class="perf-rank">#${indeks + 1}</span>

        <span class="perf-emp-who">
          <b>${esc(rapikanLabel(x.nama))}</b>
          <small>${esc(x.karyawan_id)} · ${esc(x.posisi || "-")}</small>
        </span>

        ${
          ai
            ? `<span class="contract-pill ${nada.kelas}">${esc(ai.kontrak.label)}</span>`
            : ""
        }

        <span class="perf-emp-score">
          <strong>${angka(x.skor, 2)}</strong>
          <span class="cat-badge ${kat.kelas}">${esc(kat.label)}</span>
        </span>
      </summary>

      <div class="perf-emp-body">
        ${
          ai
            ? `
              <div class="ai-summary compact">
                <h5>Ringkasan kinerja</h5>
                <p>${esc(ai.ringkasan)}</p>
                <span class="src-chip ${PERF_TINGKAT_AI[ai.status_tingkat] || "src-off"}">
                  ${esc(ai.status_label)}
                </span>
              </div>

              <h5 class="sub-heading">Mengapa rekomendasi ini muncul?</h5>
              <ol class="why-list ${nada.kelas}">
                ${(ai.alasan || []).map(a => `<li>${esc(a)}</li>`).join("")}
              </ol>

              <h5 class="sub-heading">Rencana perbaikan</h5>
              <ol class="plan-list">
                ${(ai.rencana || []).map(r => `<li>${esc(r)}</li>`).join("")}
              </ol>
            `
            : `
              <p class="empty-inline">
                Rekomendasi AI belum tersedia (evaluasi dibuat sebelum
                fitur ini ada).
              </p>
            `
        }

        ${perfDaftarIndikator(x.indikator, aturan)}

        <div class="requirement-list">
          <span>Aspek yang perlu diperbaiki</span>
          <div class="chip-list">${perfChips(x.aspek_lemah, "missing")}</div>
        </div>

        ${
          x.perlu_penempatan_ulang
            ? `
              <h5 class="sub-heading">Alasan penempatan ulang</h5>
              <ul class="evidence-list">
                ${alasan.map(a => `<li>${esc(perfKalimat(a))}</li>`).join("")}
              </ul>
            `
            : ""
        }

        <p class="method-note">
          Assessment &amp; Training:
          ${esc(x.status_assessment_teks || "-")}
        </p>
      </div>
    </details>
  `;
}

function renderPerformanceReport(data) {
  const r = data.ringkasan || {};
  const karyawan = Array.isArray(data.karyawan) ? data.karyawan : [];
  const aturan = data.aturan || {};
  const total = Number(r.jumlah_karyawan) || 0;
  const kontrak = r.kontrak || {};

  const bagian = jumlah => (
    total ? Math.round((Number(jumlah) / total) * 1000) / 10 : 0
  );

  return `
    <div class="agent-dashboard performance-dashboard">

      <section class="dashboard-hero">
        <div>
          <span class="dashboard-eyebrow">Performance report</span>

          <h3>Laporan Kinerja ${esc(data.periode)}</h3>

          <p>
            ${esc(total)} karyawan dievaluasi · skor tertinggi
            ${angka(r.skor_tertinggi, 2)} · terendah
            ${angka(r.skor_terendah, 2)}
          </p>
        </div>

        <div class="hero-score hero-perf">
          <strong>${angka(r.rata_rata_skor, 2)}</strong>
          <span>Rata-rata skor</span>
        </div>
      </section>

      <section class="summary-grid">
        <div class="summary-card success">
          <span>Baik</span>
          <strong>${esc(r.baik || 0)}</strong>
        </div>

        <div class="summary-card warning">
          <span>Cukup</span>
          <strong>${esc(r.cukup || 0)}</strong>
        </div>

        <div class="summary-card danger">
          <span>Perlu ditingkatkan</span>
          <strong>${esc(r.perlu_ditingkatkan || 0)}</strong>
        </div>

        <div class="summary-card primary">
          <span>Penempatan ulang</span>
          <strong>${esc(r.perlu_penempatan_ulang || 0)}</strong>
        </div>
      </section>

      <section class="dashboard-section">
        <div class="section-title-row">
          <div>
            <span class="section-kicker">Contract recommendation</span>
            <h4>Sebaran Rekomendasi Kontrak</h4>
          </div>
        </div>

        <div class="weight-grid">
          <div>
            <span>Layak ditinjau perpanjangan</span>
            <strong>${esc(kontrak["Recommend Renewal Review"] || 0)}</strong>
          </div>

          <div>
            <span>Perpanjangan dengan syarat</span>
            <strong>${esc(kontrak["Conditional Renewal Review"] || 0)}</strong>
          </div>

          <div>
            <span>Perlu peninjauan lebih lanjut</span>
            <strong>${esc(kontrak["Further Contract Review Required"] || 0)}</strong>
          </div>
        </div>

        <h5 class="sub-heading">Sebaran kategori kinerja</h5>

        <div class="perf-dist">
          <span class="seg seg-baik" style="width: ${bagian(r.baik)}%"></span>
          <span class="seg seg-cukup" style="width: ${bagian(r.cukup)}%"></span>
          <span class="seg seg-perlu" style="width: ${bagian(r.perlu_ditingkatkan)}%"></span>
        </div>

        <div class="perf-scale-legend">
          <span><i class="dot seg-baik"></i> Baik ${bagian(r.baik)}%</span>
          <span><i class="dot seg-cukup"></i> Cukup ${bagian(r.cukup)}%</span>
          <span><i class="dot seg-perlu"></i> Perlu ditingkatkan ${bagian(r.perlu_ditingkatkan)}%</span>
        </div>
      </section>

      <section class="dashboard-section">
        <div class="section-title-row">
          <div>
            <span class="section-kicker">Per employee</span>
            <h4>Peringkat Karyawan</h4>
          </div>

          <span class="section-count">${karyawan.length} karyawan</span>
        </div>

        <div class="perf-emp-list">
          ${karyawan.map((x, i) => perfBarisKaryawan(x, i, aturan)).join("")}
        </div>
      </section>

      <p class="method-note">${esc(data.catatan || "")}</p>

    </div>
  `;
}


/* =========================================================
   PINTU MASUK
========================================================= */

function renderPerformanceDashboard(hasil) {
  const data = hasil.data;

  if (!data) {
    return renderKartuTeks(hasil);
  }

  if (data.type === "performance_result") {
    return renderPerformanceResult(data);
  }

  if (data.type === "performance_report") {
    return renderPerformanceReport(data);
  }

  return renderKartuTeks(hasil);
}

/* Daftarkan ke pemetaan renderer milik app.js. */
RENDERER_AGENT.performance = renderPerformanceDashboard;


/* =========================================================
   CSS DASHBOARD PERFORMANCE (dipasang otomatis)
========================================================= */

(function pasangGayaPerformance() {
  if (document.getElementById("gaya-performance")) {
    return;
  }

  const gaya = document.createElement("style");

  gaya.id = "gaya-performance";

  gaya.textContent = `
/* ---------- Lebar: konten tidak boleh melebihi panel ---------- */
.agent-dashboard { display: grid; grid-template-columns: minmax(0, 1fr) !important; width: 100%; min-width: 0; max-width: 100%; }
.agent-tab-content, .result-content, .agent-result-wrapper, .agent-dashboard > * { min-width: 0; max-width: 100%; box-sizing: border-box; }
.result-content { overflow-x: hidden !important; }
.summary-grid { grid-template-columns: repeat(auto-fit, minmax(105px, 1fr)); }
.workflow-track { grid-template-columns: repeat(auto-fit, minmax(105px, 1fr)); overflow-x: visible; }
.workflow-step { min-width: 0; }
.workflow-step.waiting { border-style: dashed; background: #f6f8f8; opacity: 0.7; }
.workflow-step.waiting .workflow-number { background: #a9b6b4; }
.weight-grid { grid-template-columns: repeat(auto-fit, minmax(90px, 1fr)); }

/* ---------- Umum ---------- */
.summary-card.danger { border-color: #f2cdc7; background: #fff3f1; }
.summary-card.danger strong { color: #c0453a; }
.sub-heading { margin: 14px 0 6px; color: #405654; font-size: 11px; }
.cat-badge { display: inline-flex; align-items: center; padding: 4px 10px; border-radius: 999px; font-size: 9.5px; font-weight: 850; letter-spacing: 0.3px; text-transform: uppercase; }
.cat-baik { background: #e3f6ec; color: #1f7448; }
.cat-cukup { background: #fff1d6; color: #9a5f00; }
.cat-perlu { background: #ffe6e2; color: #b6402f; }
.hero-perf strong { font-size: 30px; }
.hero-perf .cat-badge { margin-top: 8px; }

/* ---------- Skala skor ---------- */
.perf-scale { padding: 4px 4px 0; }
.perf-scale-bar { position: relative; display: flex; height: 14px; border-radius: 999px; background: #e8eeee; }
.seg { display: block; height: 100%; }
.perf-scale-bar .seg:first-child { border-radius: 999px 0 0 999px; }
.perf-scale-bar .seg:nth-child(3) { border-radius: 0 999px 999px 0; }
.seg-perlu { background: linear-gradient(90deg, #e2675a, #ee8f84); }
.seg-cukup { background: linear-gradient(90deg, #efb44d, #f4c978); }
.seg-baik { background: linear-gradient(90deg, #3aa874, #66c595); }
.perf-scale-marker { position: absolute; top: -6px; bottom: -6px; width: 4px; margin-left: -2px; border: 2px solid #ffffff; border-radius: 4px; background: #2f2869; box-shadow: 0 1px 5px rgba(47, 40, 105, 0.45); }
.perf-scale-labels { position: relative; height: 18px; margin-top: 8px; color: #7a8987; font-size: 9.5px; }
.perf-scale-labels span { position: absolute; transform: translateX(-50%); }
.perf-scale-labels .first { left: 0; transform: none; }
.perf-scale-labels .last { right: 0; transform: none; }
.perf-scale-legend { display: flex; flex-wrap: wrap; gap: 6px 16px; margin-top: 10px; color: #758482; font-size: 9.5px; }
.perf-scale-legend span { display: inline-flex; align-items: center; gap: 6px; }
.dot { display: inline-block; width: 10px; height: 10px; border-radius: 50%; }

/* ---------- Indikator berbobot ---------- */
.perf-ind-list { display: grid; gap: 15px; }
.perf-ind { min-width: 0; }
.perf-ind-head { display: flex; align-items: flex-start; justify-content: space-between; gap: 12px; margin-bottom: 7px; }
.perf-ind-name { min-width: 0; }
.perf-ind-name span { display: block; color: #3f5654; font-size: 11.5px; font-weight: 700; overflow-wrap: anywhere; }
.perf-ind-name small { color: #8a9896; font-size: 9.5px; }
.perf-ind-val { display: flex; flex-shrink: 0; align-items: center; gap: 8px; }
.perf-ind-val strong { font-size: 15px; }
.ind-tag { padding: 3px 8px; border-radius: 999px; font-size: 8.5px; font-weight: 850; text-transform: uppercase; }
.perf-ind-val strong.ind-kritis, .perf-ind-val strong.ind-lemah { color: #c0453a; }
.perf-ind-val strong.ind-cukup { color: #b87500; }
.perf-ind-val strong.ind-baik { color: #248653; }
.ind-tag.ind-kritis { background: #ffd9d4; color: #a8362a; }
.ind-tag.ind-lemah { background: #ffe9e5; color: #c0453a; }
.ind-tag.ind-cukup { background: #fff1d6; color: #9a5f00; }
.ind-tag.ind-baik { background: #e3f6ec; color: #1f7448; }
.perf-ind-track { position: relative; height: 9px; border-radius: 999px; background: #e8eeee; }
.perf-ind-fill { height: 100%; border-radius: inherit; }
.perf-ind-fill.ind-kritis { background: linear-gradient(90deg, #cf4a3d, #e8786c); }
.perf-ind-fill.ind-lemah { background: linear-gradient(90deg, #dc5f52, #ee9186); }
.perf-ind-fill.ind-cukup { background: linear-gradient(90deg, #e5a53f, #f2c36f); }
.perf-ind-fill.ind-baik { background: linear-gradient(90deg, #2f9e66, #5cc48f); }
.perf-tick { position: absolute; top: -3px; bottom: -3px; width: 1.5px; background: rgba(63, 86, 84, 0.45); }
.perf-ind-calc { display: block; margin-top: 6px; color: #82918f; font-size: 9.5px; }
.perf-ind-calc b { color: #3f5654; }
.perf-ind-total { display: flex; align-items: center; justify-content: space-between; gap: 12px; margin-top: 2px; padding: 12px 14px; border: 1px solid #d9d3ff; border-radius: 10px; background: #f3f0ff; }
.perf-ind-total span { color: #3d3480; font-size: 11.5px; font-weight: 700; }
.perf-ind-total strong { color: #5b4bc4; font-size: 16px; }

/* ---------- Aspek lemah ---------- */
.weak-list { display: grid; gap: 8px; margin-top: 12px; }
.weak-item { display: flex; align-items: center; justify-content: space-between; gap: 12px; padding: 11px 14px; border-radius: 10px; background: #fff4f2; color: #8f3328; font-size: 11.5px; font-weight: 650; }
.weak-item strong { flex-shrink: 0; font-size: 14px; }
.weak-item.kritis { border-left: 4px solid #cf4a3d; background: #ffe9e5; }

/* ---------- Penempatan ulang ---------- */
.redeploy-banner { margin-bottom: 4px; padding: 14px 16px; border-left: 4px solid; border-radius: 10px; }
.redeploy-banner strong { display: block; font-size: 13px; }
.redeploy-banner p { margin: 5px 0 0; font-size: 10.5px; line-height: 1.6; }
.redeploy-banner.yes { border-color: #cf4a3d; background: #fff1ef; color: #8f3328; }
.redeploy-banner.no { border-color: #2f9e66; background: #effaf4; color: #1f6b46; }
.rule-list { display: grid; gap: 8px; margin: 0; padding: 0; list-style: none; }
.rule { display: flex; align-items: center; gap: 12px; min-width: 0; padding: 11px 13px; border: 1px solid #e3e9e8; border-radius: 10px; background: #f8faf9; }
.rule > div { flex: 1; min-width: 0; }
.rule b { display: block; color: #3f5654; font-size: 11px; }
.rule small { display: block; margin-top: 2px; color: #8a9896; font-size: 9.5px; overflow-wrap: anywhere; }
.rule em { flex-shrink: 0; color: #8a9896; font-size: 9px; font-style: normal; font-weight: 800; text-transform: uppercase; }
.rule-mark { display: grid; flex-shrink: 0; width: 24px; height: 24px; place-items: center; border-radius: 50%; background: #dff2e8; color: #1f7448; font-size: 12px; font-weight: 900; }
.rule.hit { border-color: #f2cdc7; background: #fff3f1; }
.rule.hit .rule-mark { background: #cf4a3d; color: #ffffff; }
.rule.hit em { color: #b6402f; }

/* ---------- Laporan periode ---------- */
.perf-dist { display: flex; height: 14px; overflow: hidden; border-radius: 999px; background: #e8eeee; }
.perf-emp-list { display: grid; gap: 10px; }
.perf-emp { overflow: hidden; border: 1px solid #e1e8e7; border-radius: 12px; background: #ffffff; }
.perf-emp summary { display: flex; align-items: center; gap: 10px; padding: 12px 14px; cursor: pointer; }
.perf-rank { display: grid; flex-shrink: 0; width: 32px; height: 32px; place-items: center; border-radius: 10px; background: #f0edff; color: #5b4bc4; font-size: 11px; font-weight: 850; }
.perf-emp-who { flex: 1; min-width: 0; }
.perf-emp-who b { display: block; color: #294747; font-size: 12.5px; overflow-wrap: anywhere; }
.perf-emp-who small { color: #7b8987; font-size: 10px; }
.perf-emp-score { display: grid; flex-shrink: 0; justify-items: end; gap: 4px; }
.perf-emp-score strong { color: #5b4bc4; font-size: 16px; line-height: 1; }
.perf-emp-body { display: grid; gap: 14px; padding: 4px 14px 16px; border-top: 1px solid #edf1f0; background: #fbfcfc; }
.perf-emp-body .perf-ind-list { margin-top: 10px; }
.contract-pill { flex-shrink: 0; max-width: 190px; padding: 4px 10px; border-radius: 999px; font-size: 9px; font-weight: 800; line-height: 1.3; text-align: center; }
.contract-pill.tone-baik { background: #e3f6ec; color: #1f7448; }
.contract-pill.tone-cukup { background: #fff1d6; color: #9a5f00; }
.contract-pill.tone-perlu { background: #ffe6e2; color: #b6402f; }

/* ---------- Kartu rekomendasi AI ---------- */
.ai-card { min-width: 0; padding: 20px 22px; border: 1px solid #dcd7fb; border-left: 6px solid #5b4bc4; border-radius: 15px; background: linear-gradient(135deg, #f8f6ff, #ffffff 70%); }
.ai-card.tone-baik { border-color: #cdeadb; border-left-color: #2f9e66; background: linear-gradient(135deg, #f1fbf6, #ffffff 70%); }
.ai-card.tone-cukup { border-color: #f2dfb8; border-left-color: #e0a030; background: linear-gradient(135deg, #fff9ec, #ffffff 70%); }
.ai-card.tone-perlu { border-color: #f3cdc7; border-left-color: #cf4a3d; background: linear-gradient(135deg, #fff4f2, #ffffff 70%); }
.ai-eyebrow { display: block; margin-bottom: 10px; color: #5b4bc4; font-size: 10px; font-weight: 850; letter-spacing: 0.9px; text-transform: uppercase; }
.ai-headline { display: flex; align-items: flex-start; gap: 14px; }
.ai-headline > div { min-width: 0; }
.ai-headline h3 { margin: 0; color: #2f2869; font-size: 19px; line-height: 1.3; overflow-wrap: anywhere; }
.ai-headline p { margin: 5px 0 0; color: #6b6784; font-size: 11.5px; line-height: 1.6; }
.ai-icon { display: grid; flex-shrink: 0; width: 40px; height: 40px; place-items: center; border-radius: 12px; background: #5b4bc4; color: #ffffff; font-size: 18px; font-weight: 900; }
.tone-baik .ai-icon { background: #2f9e66; }
.tone-cukup .ai-icon { background: #e0a030; }
.tone-perlu .ai-icon { background: #cf4a3d; }
.tone-baik .ai-headline h3 { color: #1f6b46; }
.tone-cukup .ai-headline h3 { color: #8a5c0a; }
.tone-perlu .ai-headline h3 { color: #a8362a; }
.ai-summary { margin-top: 16px; padding: 14px 16px; border-radius: 11px; background: rgba(255, 255, 255, 0.85); border: 1px solid rgba(91, 75, 196, 0.12); }
.ai-summary h5 { margin: 0 0 6px; color: #405654; font-size: 11px; }
.ai-summary p { margin: 0; color: #44514f; font-size: 12px; line-height: 1.75; overflow-wrap: anywhere; }
.ai-summary.compact { margin: 0; background: #ffffff; }
.ai-summary.compact .src-chip { margin-top: 10px; }
.ai-source { display: grid; gap: 8px; margin-top: 14px; padding: 12px 14px; border: 1px dashed #d4cff0; border-radius: 10px; background: rgba(255, 255, 255, 0.6); }
.ai-source-row { display: flex; align-items: center; justify-content: space-between; gap: 10px; color: #6a7977; font-size: 10.5px; }
.ai-source-row span { min-width: 0; }
.ai-source p { margin: 2px 0 0; color: #8a9896; font-size: 9.5px; line-height: 1.55; }
.src-chip { display: inline-flex; flex-shrink: 0; align-items: center; padding: 4px 10px; border-radius: 999px; font-size: 9px; font-weight: 850; letter-spacing: 0.3px; text-transform: uppercase; }
.src-rule { border: 1px solid #d8d2ff; background: #f0edff; color: #5b4bc4; }
.src-ok { border: 1px solid #c4e6d3; background: #e8f8ef; color: #237b4d; }
.src-warn { border: 1px solid #f0cf9a; background: #fff3df; color: #a35f00; }
.src-off { border: 1px solid #dbe2e1; background: #eef2f2; color: #667876; }
.ai-disclaimer { margin: 12px 0 0; color: #8a9896; font-size: 9.5px; line-height: 1.6; }
.why-list, .plan-list { display: grid; gap: 9px; margin: 14px 0 0; padding: 0; list-style: none; counter-reset: urut; }
.why-list li, .plan-list li { position: relative; min-width: 0; padding: 11px 14px 11px 46px; border-radius: 10px; font-size: 11.5px; line-height: 1.65; overflow-wrap: anywhere; counter-increment: urut; }
.why-list li::before, .plan-list li::before { content: counter(urut); position: absolute; top: 10px; left: 12px; display: grid; width: 23px; height: 23px; place-items: center; border-radius: 50%; color: #ffffff; font-size: 10px; font-weight: 850; }
.why-list li { background: #fff4f2; color: #8f3328; }
.why-list li::before { background: #cf4a3d; }
.plan-list li { background: #f3f1ff; color: #453d80; }
.plan-list li::before { background: #5b4bc4; }
.why-list.tone-baik li { background: #effaf4; color: #1f6b46; }
.why-list.tone-baik li::before { background: #2f9e66; }
.why-list.tone-cukup li { background: #fff7e6; color: #8a5c0a; }
.why-list.tone-cukup li::before { background: #e0a030; }

@media (max-width: 600px) {
  .ai-card { padding: 16px; }
  .ai-headline h3 { font-size: 16px; }
  .ai-source-row { flex-wrap: wrap; }
  .contract-pill { max-width: 100%; }
  .perf-emp summary { flex-wrap: wrap; }
  .perf-emp-score { justify-items: start; }
  .rule { flex-wrap: wrap; }
}
`;

  document.head.appendChild(gaya);
})();
