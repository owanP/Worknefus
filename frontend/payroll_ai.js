/* =========================================================
   WORKNEFUS - ANALISIS AI AGENT PADA WORKFORCE & PAYROLL

   File ini dimuat SETELAH app.js dan performance.js (lihat
   index.html). Memakai: esc, angka, renderKartuTeks, dan
   RENDERER_AGENT dari app.js. Dashboard Payroll yang sudah ada
   tidak diganti; kartu analisis disisipkan tepat di bawah
   bagian hero.

   Isi kartu:
   1. Apakah gaji memenuhi target kontrak (selisih)
   2. Mengapa (kehadiran, potongan, lembur)
   3. Jalur pemulihan jika gaji di bawah target
   4. Langkah yang disarankan agent
   5. Sumber isi (aturan atau LLM), ditulis apa adanya
========================================================= */

function paRupiah(nilai) {
  const n = Number(nilai);

  if (!Number.isFinite(n)) {
    return "Rp0";
  }

  const tanda = n < 0 ? "-" : "";

  return tanda + "Rp" + Math.round(Math.abs(n)).toLocaleString("id-ID");
}

const PA_NADA = {
  baik: { kelas: "pa-baik", ikon: "&#10003;" },
  cukup: { kelas: "pa-cukup", ikon: "&#9888;" },
  perlu: { kelas: "pa-perlu", ikon: "!" }
};

const PA_TINGKAT = {
  ok: "pa-src-ok",
  warn: "pa-src-warn",
  off: "pa-src-off"
};


/* ---------- Batang perbandingan target dan estimasi ---------- */

function paBatang(label, nilai, maksimum, kelas) {
  const lebar = maksimum > 0
    ? Math.min(100, Math.max(0, (nilai / maksimum) * 100))
    : 0;

  return `
    <div class="pa-bar-row">
      <div class="pa-bar-head">
        <span>${esc(label)}</span>
        <strong>${paRupiah(nilai)}</strong>
      </div>

      <div class="pa-bar-track">
        <div class="pa-bar-fill ${kelas}" style="width: ${lebar}%"></div>
      </div>
    </div>
  `;
}


/* ---------- Jalur pemulihan (hanya jika gaji di bawah target) ---------- */

function paJalurPemulihan(a) {
  const adaAbsen = a.hari_absen_perlu_dikurangi > 0;
  const adaLembur = a.jam_lembur_dibutuhkan > 0;
  const batas = a.batas_lembur || {};

  const kartuAbsen = `
    <div class="pa-path">
      <span class="pa-path-tag">Jalur 1</span>
      <h5>Kurangi hari absen</h5>

      ${
        adaAbsen
          ? `
            <strong class="pa-path-value">
              ${esc(a.hari_absen_perlu_dikurangi)} hari
            </strong>

            <p>
              Setiap hari absen memotong
              ${paRupiah(a.potongan_per_hari)}. Menghindari
              ${esc(a.hari_absen_perlu_dikurangi)} hari absen pada
              periode berikutnya menutup kekurangan gaji.
            </p>
          `
          : `
            <strong class="pa-path-value muted">Tidak ada</strong>
            <p>Tidak ada hari absen yang bisa dikurangi.</p>
          `
      }
    </div>
  `;

  const kartuLembur = `
    <div class="pa-path">
      <span class="pa-path-tag">Jalur 2</span>
      <h5>Lembur terukur</h5>

      ${
        adaLembur
          ? `
            <strong class="pa-path-value">
              ${angka(a.jam_lembur_dibutuhkan, 1)} jam
            </strong>

            <p>
              Sekitar ${esc(a.estimasi_hari_lembur)} hari kerja
              dengan pola 2 jam per hari. Sisa kuota lembur bulan ini
              ${angka(a.sisa_kuota_lembur_bulan, 1)} jam.
              Lembur memerlukan persetujuan perusahaan.
            </p>

            <span class="pa-chip ${a.layak_kejar_lembur ? "ok" : "bad"}">
              ${
                a.layak_kejar_lembur
                  ? "Dalam batas PP 35/2021"
                  : "Melewati batas lembur"
              }
            </span>
          `
          : `
            <strong class="pa-path-value muted">Tidak perlu</strong>
            <p>Tidak ada kekurangan yang perlu ditutup dengan lembur.</p>
          `
      }

      <small>
        Batas: maks ${esc(batas.per_hari ?? 4)} jam per hari dan
        ${esc(batas.per_minggu ?? 18)} jam per minggu.
      </small>
    </div>
  `;

  return `
    <h5 class="pa-sub">Jalur pemulihan yang dihitung agent</h5>
    <div class="pa-paths">${kartuAbsen}${kartuLembur}</div>
  `;
}


/* ---------- Kartu analisis utama ---------- */

function payrollKartuAnalisis(data) {
  const a = data.analisis;

  if (!a) {
    return "";
  }

  const nada = PA_NADA[a.nada] || PA_NADA.cukup;
  const memenuhi = Boolean(a.memenuhi_target);
  const selisih = Number(a.selisih_aktual) || 0;
  const lebih = Math.abs(selisih);
  const maksimum = Math.max(
    Number(a.target_gaji) || 0,
    Number(a.estimasi_gaji) || 0
  );

  const judul = memenuhi
    ? "Estimasi gaji memenuhi target kontrak"
    : "Estimasi gaji di bawah target kontrak";

  const subjudul = memenuhi
    ? (
        lebih > 0
          ? `Melebihi target sebesar ${paRupiah(lebih)}.`
          : "Tepat sesuai target."
      )
    : `Kurang ${paRupiah(lebih)} dari target ${paRupiah(a.target_gaji)}.`;

  const langkah = Array.isArray(a.rekomendasi) ? a.rekomendasi : [];
  const kelasSumber = PA_TINGKAT[a.mode_tingkat] || "pa-src-off";
  const dariLlm = String(a.mode_ai || "").startsWith("llm");

  return `
    <section class="pa-card ${nada.kelas}">
      <span class="pa-eyebrow">AI agent analysis</span>

      <div class="pa-headline">
        <span class="pa-icon">${nada.ikon}</span>

        <div>
          <h3>${esc(judul)}</h3>
          <p>${esc(subjudul)}</p>
        </div>

        <span class="pa-status">${esc(a.status_kehadiran)}</span>
      </div>

      <div class="pa-bars">
        ${paBatang(
          "Target gaji (kontrak)",
          a.target_gaji,
          maksimum,
          "target"
        )}

        ${paBatang(
          "Estimasi gaji",
          a.estimasi_gaji,
          maksimum,
          memenuhi ? "ok" : "gap"
        )}
      </div>

      <div class="pa-why">
        <h5>Mengapa hasilnya begini?</h5>

        <div class="pa-facts">
          <div>
            <span>Kehadiran</span>
            <strong>${angka(a.persentase_hadir, 1)}%</strong>
            <small>${esc(a.hari_absen)} hari absen</small>
          </div>

          <div>
            <span>Potongan absen</span>
            <strong class="minus">${paRupiah(a.potongan_absen)}</strong>
            <small>${paRupiah(a.potongan_per_hari)} per hari</small>
          </div>

          <div>
            <span>Upah lembur</span>
            <strong class="plus">${paRupiah(a.upah_lembur)}</strong>
            <small>sudah masuk estimasi</small>
          </div>

          <div>
            <span>Selisih target</span>
            <strong class="${memenuhi ? "plus" : "minus"}">
              ${memenuhi ? "+" : "-"}${paRupiah(lebih)}
            </strong>
            <small>${memenuhi ? "di atas target" : "di bawah target"}</small>
          </div>
        </div>

        <p class="pa-diagnosa">${esc(a.diagnosa)}</p>
      </div>

      ${memenuhi ? "" : paJalurPemulihan(a)}

      ${
        langkah.length
          ? `
            <h5 class="pa-sub">Langkah yang disarankan agent</h5>

            <ol class="pa-steps">
              ${langkah.map(x => `<li>${esc(x)}</li>`).join("")}
            </ol>
          `
          : ""
      }

      ${
        dariLlm && a.ringkasan_saran
          ? `
            <div class="pa-llm">
              <h5>Ringkasan saran (disusun LLM)</h5>
              <p>${esc(a.ringkasan_saran)}</p>
            </div>
          `
          : ""
      }

      <div class="pa-source">
        <div class="pa-source-row">
          <span>Diagnosa dan langkah</span>
          <b class="pa-src pa-src-rule">Dihitung aturan</b>
        </div>

        <div class="pa-source-row">
          <span>Ringkasan saran</span>
          <b class="pa-src ${kelasSumber}">${esc(a.mode_label)}</b>
        </div>

        <p>${esc(a.mode_catatan)}</p>
      </div>

      <p class="pa-disclaimer">
        Saran ini membantu karyawan dan HR memahami selisih gaji. Estimasi
        dihitung dari aturan kelompok dan bukan slip gaji resmi.
      </p>
    </section>
  `;
}


/* ---------- Pasang ke renderer Payroll yang sudah ada ---------- */

(function pasangAnalisisPayroll() {
  const rendererAsli = RENDERER_AGENT.workforce_payroll;

  RENDERER_AGENT.workforce_payroll = function (hasil) {
    const html = typeof rendererAsli === "function"
      ? rendererAsli(hasil)
      : renderKartuTeks(hasil);

    const data = hasil && hasil.data;

    if (!data || data.type !== "payroll_result" || !data.analisis) {
      return html;
    }

    const kartu = payrollKartuAnalisis(data);

    // Sisipkan tepat setelah bagian hero (penutup section pertama).
    const penanda = "</section>";
    const posisi = html.indexOf(penanda);

    if (posisi < 0) {
      return html + kartu;
    }

    const batas = posisi + penanda.length;

    return html.slice(0, batas) + kartu + html.slice(batas);
  };
})();
