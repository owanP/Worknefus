/* =========================================================
   WORKNEFUS - TAMPILAN BARU: PILIH PERAN + SIDEBAR

   Dimuat PALING AKHIR (setelah app.js, performance.js, payroll_ai.js).
   app.js TIDAK diubah. File ini:
   - menampilkan halaman pilih peran (HR / Pencari Kerja / Showcase),
   - membuat sidebar navigasi sesuai peran,
   - menyaring agent dan formulir yang tampil sesuai peran,
   - membuka HASIL agent (bukan chat) saat agent dipilih,
   - memasang CSS-nya sendiri, dibatasi lewat kelas pada <body>
     (ws-landing-mode / ws-app) agar tidak bentrok dengan style.css.

   Memakai dari app.js: AGEN, bukaAgen, bukaForm, beranda, bukaTabAgent.
   Jika salah satunya tidak ada, file ini mundur dengan aman.
========================================================= */

(function () {
  "use strict";

  const KUNCI_SIMPAN = "worknefus_peran";

  const SEMUA = [
    "customer_support",
    "recruitment",
    "scheduling",
    "assessment",
    "workforce_payroll",
    "performance"
  ];

  const KODE = {
    customer_support: "CS",
    recruitment: "RC",
    scheduling: "SC",
    assessment: "AS",
    workforce_payroll: "PY",
    performance: "PF"
  };

  const NAMA_HR = {
    customer_support: "Lowongan & Pendaftaran",
    recruitment: "Seleksi Kandidat",
    scheduling: "Jadwal Interview",
    assessment: "Assessment & Training",
    workforce_payroll: "Karyawan & Payroll",
    performance: "Evaluasi Kinerja"
  };

  const GRUP_UMUM = [
    {
      judul: "Rekrutmen",
      isi: ["customer_support", "recruitment", "scheduling", "assessment"]
    },
    {
      judul: "Karyawan",
      isi: ["workforce_payroll", "performance"]
    }
  ];

  const PERAN = {
    hr: {
      nama: "HR Workspace",
      labelRingkas: "Dashboard HR",
      judulRingkas: "Dashboard HR",
      deskRingkas:
        "Pilih area kerja. Setiap kartu membuka agent beserta " +
        "formulir dan hasilnya.",
      agent: SEMUA,
      nama_agent: NAMA_HR,
      grup: GRUP_UMUM,
      boleh_data: true,
      tampil_io: false
    },

    kandidat: {
      nama: "Candidate Workspace",
      labelRingkas: "Beranda",
      judulRingkas: "Beranda Pencari Kerja",
      deskRingkas:
        "Daftar sebagai pencari kerja, lalu ikuti tes kompetensi.",
      agent: ["customer_support", "assessment"],

      /* Indeks formulir yang boleh dipakai pada agent tersebut. */
      form: { customer_support: 1, assessment: 0 },

      nama_agent: {
        customer_support: "Daftar & Unggah CV",
        assessment: "Tes Kompetensi"
      },

      deskripsi: {
        customer_support: "Daftar sebagai pencari kerja dan unggah CV.",
        assessment: "Ikuti tes kompetensi untuk lowongan yang kamu lamar."
      },

      grup: [
        { judul: "Menu", isi: ["customer_support", "assessment"] }
      ],

      boleh_data: false,
      tampil_io: false
    },

    showcase: {
      nama: "Agent Showcase",
      labelRingkas: "Ringkasan 6 Agent",
      judulRingkas: "Enam agent, satu alur kerja",
      deskRingkas:
        "Klik kartu mana pun untuk membuka agent: formulir di kiri, " +
        "hasil di kanan.",
      agent: SEMUA,
      nama_agent: null,
      grup: GRUP_UMUM,
      boleh_data: true,
      tampil_io: true
    }
  };

  const IO = {
    customer_support: [
      "Data lowongan atau data pelamar",
      "JOB dan kandidat tersimpan"
    ],
    recruitment: [
      "Job order dan CV",
      "Ranking kandidat dan alasan skor"
    ],
    scheduling: [
      "Kegiatan, waktu, dan peserta",
      "Jadwal atau alternatif waktu (BFS)"
    ],
    assessment: [
      "Kandidat dari shortlist",
      "Nilai, competency gap, pelatihan"
    ],
    workforce_payroll: [
      "Absensi dan jam kerja",
      "Estimasi gaji, analisis, saran"
    ],
    performance: [
      "Lima indikator kinerja",
      "Rekomendasi kontrak dan alasannya"
    ]
  };

  const $ = id => document.getElementById(id);


  /* ---------- Pemeriksaan: app.js harus sudah termuat ---------- */

  const siap =
    typeof AGEN !== "undefined" &&
    Array.isArray(AGEN) &&
    typeof bukaAgen === "function" &&
    typeof beranda === "function" &&
    typeof bukaTabAgent === "function" &&
    $("kartu") &&
    $("ws-landing") &&
    $("ws-nav");

  if (!siap) {
    console.error(
      "[Workspace] app.js belum termuat atau elemen hilang. " +
      "Tampilan lama dipakai."
    );

    if ($("ws-landing")) {
      $("ws-landing").hidden = true;
    }

    if ($("kartu")) {
      $("kartu").hidden = false;
    }

    document.body.classList.remove("ws-landing-mode");

    return;
  }


  /* ---------- CSS (dipasang sekali) ---------- */

  function pasangGaya() {
    if ($("gaya-workspace")) {
      return;
    }

    const gaya = document.createElement("style");

    gaya.id = "gaya-workspace";

    gaya.textContent = `
.ws-sembunyi, body .ws-sembunyi, body.ws-app #kartu > button.ws-sembunyi, body.ws-app #ws-nav .ws-sembunyi { display: none !important; }
#ws-landing[hidden], #kartu[hidden], #panel[hidden] { display: none !important; }

/* ================= HALAMAN AWAL ================= */
body.ws-landing-mode { background: linear-gradient(160deg, #eaf6f3, #f1eefc) fixed !important; }
body.ws-landing-mode #ws-sidebar { display: none !important; }
body.ws-landing-mode main { max-width: 1240px !important; margin: 0 auto !important; padding: 0 40px 40px !important; background: transparent !important; }
.ws-landing-bar { display: flex; align-items: center; justify-content: space-between; padding: 22px 60px; }
body.ws-app .ws-landing-bar { display: none !important; }
.ws-logo-teks { font-size: 20px; font-weight: 900; color: #0e6b6f; }
.ws-logo-teks b { color: #5b4bc4; }
.ws-tagline { color: #5d7370; font-size: 13px; }

.ws-hero { padding: 30px 16px 10px; text-align: center; }
.ws-lencana { display: inline-block; padding: 5px 12px; border-radius: 999px; background: #e3f6ee; color: #1f7448; font-size: 12px; font-weight: 800; }
.ws-hero h2 { margin: 16px 0 0; color: #16413f; font-size: 34px; line-height: 1.2; }
.ws-hero h2 span { color: #5b4bc4; }
.ws-hero p { margin: 14px auto 0; max-width: 560px; color: #5d7370; font-size: 15px; line-height: 1.6; }

.ws-peran-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(260px, 1fr)); gap: 20px; margin-top: 26px; }
.ws-peran-kartu { display: flex; flex-direction: column; align-items: flex-start; gap: 8px; padding: 26px; border-top: 6px solid var(--c); border-radius: 18px; background: #ffffff !important; color: #16413f !important; box-shadow: 0 8px 28px rgba(30, 60, 60, 0.09); cursor: pointer; transition: transform 0.15s, box-shadow 0.15s; }
.ws-peran-kartu:hover, .ws-peran-kartu:focus { background: #ffffff !important; color: #16413f !important; transform: translateY(-3px); box-shadow: 0 14px 34px rgba(30, 60, 60, 0.15); }
.ws-peran-kartu:focus-visible { outline: 3px solid var(--c); outline-offset: 2px; }
.ws-ikon { display: grid; width: 52px; height: 52px; place-items: center; border-radius: 14px; background: var(--c); color: #ffffff !important; font-size: 15px; font-weight: 800; }
.ws-peran-kartu strong { margin-top: 6px; color: #16413f !important; font-size: 19px; }
.ws-desk { color: #657a77 !important; font-size: 13.5px; line-height: 1.55; }
.ws-peran-kartu ul { margin: 6px 0 8px 18px; padding: 0; color: #486260; font-size: 13px; line-height: 1.8; }
.ws-peran-kartu em { margin-top: auto; color: var(--c) !important; font-size: 13px; font-style: normal; font-weight: 800; }

/* ================= KERANGKA APLIKASI ================= */
#ws-konten { min-width: 0; }
body.ws-app { background: #f2f6f6 !important; }
body.ws-app #ws-shell { display: grid; grid-template-columns: 250px minmax(0, 1fr); min-height: 100vh; }
#ws-sidebar { display: none; }
body.ws-app #ws-sidebar { display: flex; flex-direction: column; position: sticky; top: 0; height: 100vh; padding: 22px 16px; overflow-y: auto; background: #10302f; color: #cfe3e0; }
body.ws-app main { max-width: none !important; margin: 0 !important; padding: 26px 32px 60px !important; background: transparent !important; }

.ws-logo-side { color: #ffffff; font-size: 18px; font-weight: 900; }
.ws-logo-side b { color: #9d92f0; }
.ws-peran-label { margin: 4px 0 18px; color: #7fa09c; font-size: 11px; }
#ws-nav h6 { margin: 16px 8px 8px; color: #6f918d; font-size: 10px; font-weight: 700; letter-spacing: 1px; text-transform: uppercase; }
.ws-nav-item { display: flex; align-items: center; gap: 10px; margin-bottom: 3px; padding: 10px 12px; border-radius: 10px; color: #cfe3e0; font-size: 13px; cursor: pointer; user-select: none; }
.ws-nav-item i { display: grid; flex-shrink: 0; width: 26px; height: 26px; place-items: center; border-radius: 8px; background: rgba(255, 255, 255, 0.08); color: inherit; font-size: 11px; font-style: normal; font-weight: 800; }
.ws-nav-item span { min-width: 0; }
.ws-nav-item:hover { background: rgba(255, 255, 255, 0.07); }
.ws-nav-item:focus-visible { outline: 2px solid #9d92f0; }
.ws-nav-item.on { background: #1b4a47; color: #ffffff; }
.ws-nav-item.on i { background: var(--c, #0e6b6f); color: #ffffff; }
.ws-side-foot { display: grid; gap: 8px; margin-top: auto; padding-top: 16px; }
.ws-nav-item.ws-kecil { justify-content: center; margin: 0; border: 1px dashed rgba(255, 255, 255, 0.18); color: #9bbab6; font-size: 12px; }
body.ws-app #btn-data { width: 100%; padding: 9px 12px !important; border: 1px solid rgba(255, 255, 255, 0.2) !important; background: transparent !important; box-shadow: none !important; color: #cfe3e0 !important; font-size: 12px !important; }
body.ws-app #btn-data:hover { background: rgba(255, 255, 255, 0.08) !important; color: #ffffff !important; }

/* ================= RINGKASAN AGENT (kartu) ================= */
body.ws-app #kartu { display: grid !important; grid-template-columns: repeat(auto-fill, minmax(280px, 1fr)); gap: 16px; max-width: none; }
body.ws-app #kartu[hidden] { display: none !important; }
.ws-kepala-ringkas { grid-column: 1 / -1; }
.ws-kepala-ringkas h2 { margin: 0; color: #16413f; font-size: 24px; }
.ws-kepala-ringkas p { margin: 4px 0 0; color: #6a807d; font-size: 13px; }
#ws-alur { display: flex; flex-wrap: wrap; align-items: center; grid-column: 1 / -1; gap: 8px; color: #5d7370; font-size: 12px; }
#ws-alur span { padding: 6px 12px; border: 1px solid #dfe9e8; border-radius: 999px; background: #ffffff; }
#ws-alur b { color: #9fb3b0; }

body.ws-app #kartu > button { position: relative; display: flex !important; flex-direction: column; align-items: flex-start; gap: 6px; height: auto !important; min-height: 0 !important; padding: 20px !important; border: 0 !important; border-top: 5px solid var(--c, #0e6b6f) !important; border-radius: 16px !important; background: #ffffff !important; box-shadow: 0 4px 18px rgba(30, 60, 60, 0.07) !important; color: #1f3a38 !important; text-align: left; transition: transform 0.15s, box-shadow 0.15s; }
body.ws-app #kartu > button:hover, body.ws-app #kartu > button:focus { background: #ffffff !important; box-shadow: 0 12px 30px rgba(30, 60, 60, 0.15) !important; color: #1f3a38 !important; transform: translateY(-2px); }
body.ws-app #kartu > button strong { color: #1f3a38 !important; font-size: 15px; }
body.ws-app #kartu > button > span:not(.ws-tambahan) { color: #677d7a !important; font-size: 12.5px; line-height: 1.55; }
body.ws-app #kartu > button em { margin-top: auto; padding-top: 8px; color: var(--c, #0e6b6f) !important; font-size: 12.5px; font-style: normal; font-weight: 700; }
.ws-kode { display: grid; width: 42px; height: 42px; margin-bottom: 6px; place-items: center; border-radius: 12px; background: var(--c, #0e6b6f); color: #ffffff !important; font-size: 14px; font-style: normal; font-weight: 800; }
.ws-nomor { position: absolute; top: 14px; right: 16px; color: #93a5a2 !important; font-size: 10px; font-weight: 800; letter-spacing: 0.8px; }
.ws-io { display: block; margin-top: 6px; padding-top: 10px; border-top: 1px dashed #dde7e6; color: #587270 !important; font-size: 11.5px; line-height: 1.7; }
.ws-io b { color: #16413f; }

/* ================= HALAMAN SATU AGENT ================= */
body.ws-app #kembali { display: none !important; }
#ws-crumb { margin-bottom: 6px; color: #7a908d; font-size: 12px; }
body.ws-app #judul { margin: 0 !important; color: #16413f !important; font-size: 22px !important; }
body.ws-app #deskripsi { margin: 3px 0 16px !important; color: #6a807d !important; font-size: 13px !important; }
body.ws-app #workspace { display: grid !important; grid-template-columns: 340px minmax(0, 1fr) !important; gap: 18px !important; align-items: start; }
body.ws-app #form-card, body.ws-app #chat-card { min-width: 0; padding: 18px !important; border: 0 !important; border-radius: 16px !important; background: #ffffff !important; box-shadow: 0 4px 18px rgba(30, 60, 60, 0.07) !important; }
body.ws-app #chat-card .chat-heading, body.ws-app #agent-tabs { display: none !important; }

.ws-toggle { display: none; width: max-content; max-width: 100%; margin: 0 0 14px; padding: 4px; gap: 6px; border-radius: 12px; background: #eef3f3; }
body.ws-app .ws-toggle { display: flex; }
.ws-toggle div { padding: 7px 14px; border-radius: 9px; color: #5d7370; font-size: 12px; font-weight: 700; cursor: pointer; user-select: none; }
.ws-toggle div.on { background: #ffffff; box-shadow: 0 1px 4px rgba(0, 0, 0, 0.08); color: #16413f; }

@media (max-width: 1100px) {
  body.ws-app #workspace { grid-template-columns: minmax(0, 1fr) !important; }
}

@media (max-width: 860px) {
  body.ws-app #ws-shell { grid-template-columns: minmax(0, 1fr); }
  body.ws-app #ws-sidebar { position: static; height: auto; }
  body.ws-app main { padding: 18px 16px 40px !important; }
  .ws-landing-bar { padding: 18px 20px; }
  body.ws-landing-mode main { padding: 0 16px 30px !important; }
  .ws-hero h2 { font-size: 26px; }
}
`;

    document.head.appendChild(gaya);
  }


  /* ---------- Util ---------- */

  function sembunyi(elemen, nilai) {
    if (elemen) {
      elemen.classList.toggle("ws-sembunyi", Boolean(nilai));
    }
  }

  function ambilKode() {
    try {
      return sessionStorage.getItem(KUNCI_SIMPAN) || "";
    } catch (e) {
      return "";
    }
  }

  function simpanKode(kode) {
    try {
      if (kode) {
        sessionStorage.setItem(KUNCI_SIMPAN, kode);
      } else {
        sessionStorage.removeItem(KUNCI_SIMPAN);
      }
    } catch (e) {
      /* sessionStorage tidak tersedia: peran tidak diingat. */
    }
  }

  function peranAktif() {
    return PERAN[ambilKode()] || null;
  }

  function namaTampil(peran, agent) {
    return (
      (peran.nama_agent && peran.nama_agent[agent.kunci]) ||
      agent.nama.replace(/ Agent$/, "")
    );
  }

  /* Elemen yang bisa ditekan tanpa memakai <button> (hindari aturan button di style.css). */
  function jadikanTombol(elemen, aksi) {
    elemen.addEventListener("click", aksi);

    elemen.addEventListener("keydown", event => {
      if (event.key === "Enter" || event.key === " ") {
        event.preventDefault();
        aksi();
      }
    });
  }

  let agentKunci = "";


  /* ---------- Ringkasan agent (kartu) ---------- */

  function terapkanKartu(peran) {
    const kartu = $("kartu");

    kartu.querySelectorAll(".ws-blok, .ws-tambahan").forEach(el => el.remove());

    const kepala = document.createElement("div");
    kepala.className = "ws-kepala-ringkas ws-blok";

    const judul = document.createElement("h2");
    judul.textContent = peran.judulRingkas;

    const desk = document.createElement("p");
    desk.textContent = peran.deskRingkas;

    kepala.append(judul, desk);
    kartu.insertBefore(kepala, kartu.firstChild);

    if (peran.tampil_io) {
      const alur = document.createElement("div");

      alur.id = "ws-alur";
      alur.className = "ws-blok";

      [
        "Customer Support",
        "Recruitment",
        "Scheduling",
        "Assessment",
        "Payroll",
        "Performance"
      ].forEach((nama, i) => {
        if (i) {
          const panah = document.createElement("b");
          panah.textContent = "\u2192";
          alur.appendChild(panah);
        }

        const span = document.createElement("span");
        span.textContent = nama;
        alur.appendChild(span);
      });

      kepala.after(alur);
    }

    [...kartu.querySelectorAll(":scope > button")].forEach((tombol, i) => {
      const agent = AGEN[i];

      if (!agent) {
        return;
      }

      const boleh = peran.agent.includes(agent.kunci);

      sembunyi(tombol, !boleh);

      const nama = tombol.querySelector("strong");
      const teks = tombol.querySelector("span");
      const ujung = tombol.querySelector("em");

      /* Simpan teks asli sekali agar bisa dipulihkan. */
      if (teks && !tombol.dataset.deskAsli) {
        tombol.dataset.deskAsli = teks.textContent;
      }

      if (!boleh) {
        return;
      }

      if (nama) {
        nama.textContent = namaTampil(peran, agent);
      }

      if (teks) {
        teks.textContent =
          (peran.deskripsi && peran.deskripsi[agent.kunci]) ||
          tombol.dataset.deskAsli;
      }

      if (ujung) {
        ujung.textContent = "Buka agent \u2192";
      }

      const kode = document.createElement("i");
      kode.className = "ws-kode ws-tambahan";
      kode.textContent = KODE[agent.kunci] || "AG";
      tombol.insertBefore(kode, tombol.firstChild);

      if (peran.tampil_io && IO[agent.kunci]) {
        const nomor = document.createElement("small");
        nomor.className = "ws-nomor ws-tambahan";
        nomor.textContent = "AGENT " + (i + 1);
        tombol.appendChild(nomor);

        const io = document.createElement("small");
        io.className = "ws-io ws-tambahan";

        const masuk = document.createElement("b");
        masuk.textContent = "Input: ";
        const keluar = document.createElement("b");
        keluar.textContent = "Output: ";

        io.append(
          masuk,
          IO[agent.kunci][0],
          document.createElement("br"),
          keluar,
          IO[agent.kunci][1]
        );

        tombol.insertBefore(io, ujung);
      }
    });
  }


  /* ---------- Sidebar ---------- */

  function itemNav(label, kode, warna, kunci, aksi) {
    const item = document.createElement("div");

    item.className = "ws-nav-item";
    item.dataset.nav = kunci;
    item.setAttribute("role", "button");
    item.tabIndex = 0;
    item.style.setProperty("--c", warna || "#0e6b6f");

    const ikon = document.createElement("i");
    ikon.textContent = kode;

    const teks = document.createElement("span");
    teks.textContent = label;

    item.append(ikon, teks);
    jadikanTombol(item, aksi);

    return item;
  }

  function bangunNav(peran) {
    const nav = $("ws-nav");

    nav.textContent = "";

    nav.appendChild(
      itemNav(peran.labelRingkas, "\u25A3", "#0e6b6f", "ringkasan", () => {
        beranda();
        segarkan();
      })
    );

    peran.grup.forEach(grup => {
      const judul = document.createElement("h6");
      judul.textContent = grup.judul;
      nav.appendChild(judul);

      grup.isi.forEach(kunci => {
        const agent = AGEN.find(a => a.kunci === kunci);

        if (!agent || !peran.agent.includes(kunci)) {
          return;
        }

        nav.appendChild(
          itemNav(
            namaTampil(peran, agent),
            KODE[kunci] || "AG",
            agent.warna,
            kunci,
            () => window.bukaAgen(agent, agent.kunci)
          )
        );
      });
    });
  }

  function namaGrup(peran, kunci) {
    const grup = peran.grup.find(g => g.isi.includes(kunci));

    return grup ? grup.judul : "Agent";
  }


  /* ---------- Keadaan aktif (sidebar dan tombol hasil/chat) ---------- */

  function segarkan() {
    const dalamPanel = !$("panel").hidden;

    document.querySelectorAll("#ws-nav .ws-nav-item").forEach(item => {
      const kunci = item.dataset.nav;

      item.classList.toggle(
        "on",
        kunci === "ringkasan"
          ? !dalamPanel
          : dalamPanel && kunci === agentKunci
      );
    });

    const aktif = document.querySelector(".tab-agent.aktif");
    const chat = Boolean(aktif && aktif.dataset.tab === "chat");

    document.querySelectorAll("#ws-toggle > div").forEach(item => {
      item.classList.toggle("on", (item.dataset.t === "chat") === chat);
    });
  }

  function pasangToggleDanCrumb() {
    if (!$("ws-toggle")) {
      const toggle = document.createElement("div");

      toggle.id = "ws-toggle";
      toggle.className = "ws-toggle";

      [["hasil", "Hasil agent"], ["chat", "Asisten Chat"]].forEach(
        ([kode, label]) => {
          const item = document.createElement("div");

          item.dataset.t = kode;
          item.textContent = label;
          item.setAttribute("role", "button");
          item.tabIndex = 0;

          jadikanTombol(item, () => {
            if (kode === "chat") {
              bukaTabAgent("chat");
            } else if (agentKunci) {
              bukaTabAgent(agentKunci);
            }

            segarkan();
          });

          toggle.appendChild(item);
        }
      );

      $("agent-tabs").after(toggle);
    }

    if (!$("ws-crumb")) {
      const crumb = document.createElement("div");

      crumb.id = "ws-crumb";
      $("judul").before(crumb);
    }

    const pengamat = new MutationObserver(segarkan);

    pengamat.observe($("agent-tabs"), {
      attributes: true,
      subtree: true,
      attributeFilter: ["class"]
    });

    pengamat.observe($("panel"), {
      attributes: true,
      attributeFilter: ["hidden"]
    });
  }


  /* ---------- Terapkan peran ---------- */

  function terapkan() {
    const peran = peranAktif();
    const landing = $("ws-landing");

    if (!peran) {
      document.body.classList.add("ws-landing-mode");
      document.body.classList.remove("ws-app");

      landing.hidden = false;
      $("kartu").hidden = true;
      $("panel").hidden = true;

      sembunyi($("btn-data"), true);

      agentKunci = "";

      return;
    }

    document.body.classList.add("ws-app");
    document.body.classList.remove("ws-landing-mode");

    landing.hidden = true;

    /* Muat ulang halaman: daftar agent awalnya tersembunyi. */
    if ($("panel").hidden) {
      $("kartu").hidden = false;
    }

    terapkanKartu(peran);
    bangunNav(peran);

    $("ws-peran").textContent = peran.nama;
    sembunyi($("btn-data"), !peran.boleh_data);

    segarkan();
  }

  function pilihPeran(kode) {
    if (!PERAN[kode]) {
      return;
    }

    simpanKode(kode);
    beranda();
    terapkan();
  }

  function gantiPeran() {
    simpanKode("");
    beranda();
    terapkan();
  }


  /* ---------- Buka agent: tampilkan HASIL agent, bukan chat ---------- */

  const bukaAgenAsli = window.bukaAgen;

  window.bukaAgen = async function (agent, tab) {
    const peran = peranAktif();

    /* Dari kartu, app.js meminta tab "chat". Ganti ke tab agent. */
    const tujuan = !tab || tab === "chat" ? agent.kunci : tab;

    await bukaAgenAsli(agent, tujuan);

    agentKunci = agent.kunci;

    if (!peran) {
      segarkan();
      return;
    }

    $("ws-crumb").textContent =
      peran.nama + " \u203A " +
      namaGrup(peran, agent.kunci) + " \u203A " +
      namaTampil(peran, agent);

    $("judul").textContent = namaTampil(peran, agent);

    $("deskripsi").textContent =
      (peran.deskripsi && peran.deskripsi[agent.kunci]) || agent.info;

    /* Menu formulir: pencari kerja hanya melihat formulir miliknya. */
    const menu = $("menu");
    const indeks = peran.form ? peran.form[agent.kunci] : undefined;

    if (indeks === undefined) {
      sembunyi(menu, false);
      [...menu.children].forEach(b => sembunyi(b, false));
    } else {
      if (indeks !== 0 && typeof bukaForm === "function") {
        await bukaForm(agent, indeks);
      }

      sembunyi(menu, true);
    }

    segarkan();
  };


  /* ---------- Pasang ---------- */

  pasangGaya();
  pasangToggleDanCrumb();

  document.querySelectorAll(".ws-peran-kartu").forEach(kartu => {
    jadikanTombol(kartu, () => pilihPeran(kartu.dataset.peran));
  });

  jadikanTombol($("ws-ganti"), gantiPeran);

  terapkan();
})();
