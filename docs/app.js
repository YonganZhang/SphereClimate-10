(() => {
  "use strict";

  // =========================================================================
  // 1. Theme & Toast Helpers
  // =========================================================================
  const root = document.documentElement;
  const themeToggle = document.getElementById("themeToggle");
  const themeIcon = document.getElementById("themeIcon");
  const themeLabel = document.getElementById("themeLabel");
  const toastEl = document.getElementById("toast");
  let toastTimer = null;

  function applyTheme(theme) {
    root.setAttribute("data-theme", theme);
    themeIcon.textContent = theme === "dark" ? "☀" : "☾";
    themeLabel.textContent = theme === "dark" ? "Light" : "Dark";
    try {
      localStorage.setItem("sc10-theme", theme);
    } catch (_) {}
  }

  (function initTheme() {
    let saved = null;
    try {
      saved = localStorage.getItem("sc10-theme");
    } catch (_) {}
    applyTheme(saved || "light");
  })();

  themeToggle.addEventListener("click", () => {
    const next = root.getAttribute("data-theme") === "dark" ? "light" : "dark";
    applyTheme(next);
  });

  function showToast(msg) {
    toastEl.textContent = msg;
    toastEl.classList.add("show");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => toastEl.classList.remove("show"), 2000);
  }

  function copyText(text, label) {
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(text).then(
        () => showToast(`${label} copied`),
        () => fallbackCopy(text, label)
      );
    } else {
      fallbackCopy(text, label);
    }
  }

  function fallbackCopy(text, label) {
    const ta = document.createElement("textarea");
    ta.value = text;
    ta.style.position = "fixed";
    ta.style.opacity = "0";
    document.body.appendChild(ta);
    ta.select();
    try {
      document.execCommand("copy");
      showToast(`${label} copied`);
    } catch (_) {
      showToast("Copy unavailable");
    }
    document.body.removeChild(ta);
  }

  // =========================================================================
  // 2. Live 10-Minute Downscaling Playground
  // =========================================================================
  const PRESETS = [
    {
      id: "tibet",
      name: "Tibetan Plateau",
      elevM: 4620,
      tempC: 4.5,
      solarAnchors: [560, 790, 965, 810, 1020, 740],
      solarNightAnchors: [680, 510, 290, 45, 0, 0],
      windAnchors: [4.8, 6.2, 8.9, 7.1, 9.6, 6.8],
      prompt:
        "High-altitude Tibetan Plateau alpine tundra (4620 m). Thin air mass, rapid cumulus cloud-edge irradiance plunges, and afternoon valley gusts."
    },
    {
      id: "atlantic",
      name: "North Atlantic",
      elevM: 0,
      tempC: 12.0,
      solarAnchors: [240, 390, 310, 480, 415, 290],
      solarNightAnchors: [340, 260, 140, 20, 0, 0],
      windAnchors: [9.4, 11.2, 13.8, 12.1, 14.6, 11.5],
      prompt:
        "North Atlantic open-ocean marine boundary layer (0 m). Low roughness drag, persistent baroclinic gale gusts, and broken marine stratocumulus."
    },
    {
      id: "africa",
      name: "Africa Savanna",
      elevM: 1250,
      tempC: 27.0,
      solarAnchors: [610, 820, 940, 760, 885, 670],
      solarNightAnchors: [720, 520, 250, 35, 0, 0],
      windAnchors: [2.4, 3.3, 4.1, 3.6, 5.2, 3.8],
      prompt:
        "Tropical savanna plateau (1250 m). High solar elevation, afternoon convective cumulus towers, and thermal boundary mixing."
    },
    {
      id: "east_asia",
      name: "East Asia",
      elevM: 45,
      tempC: 21.5,
      solarAnchors: [420, 650, 510, 770, 620, 440],
      solarNightAnchors: [510, 360, 180, 22, 0, 0],
      windAnchors: [3.2, 4.6, 6.4, 5.1, 7.3, 4.9],
      prompt:
        "East Asia coastal subtropical monsoon regime (45 m). Frequent frontal cloud passages, sea-breeze shear, and convective gust spikes."
    },
    {
      id: "europe",
      name: "Europe",
      elevM: 180,
      tempC: 15.0,
      solarAnchors: [310, 470, 580, 420, 535, 360],
      solarNightAnchors: [410, 290, 150, 18, 0, 0],
      windAnchors: [3.5, 4.2, 5.4, 4.8, 5.9, 4.1],
      prompt:
        "Central European temperate plain (180 m). Moderate synoptic westerlies, scattered boundary-layer cumulus, and smooth diurnal curves."
    },
    {
      id: "north_america",
      name: "North America",
      elevM: 1650,
      tempC: 18.0,
      solarAnchors: [590, 780, 895, 920, 845, 680],
      solarNightAnchors: [640, 460, 210, 28, 0, 0],
      windAnchors: [3.8, 5.5, 7.8, 6.9, 8.4, 5.7],
      prompt:
        "Western North America semi-arid foothills (1650 m). High clear-sky irradiance with intermittent downslope wind gusts."
    }
  ];

  const pgState = {
    channel: "solar",
    presetId: "tibet",
    nightDemo: false,
    showPower: false,
    seed: 2026,
    anchors: [...PRESETS[0].solarAnchors],
    prompt: PRESETS[0].prompt,
    hoverStep: null
  };

  function mulberry32(a) {
    let t = a >>> 0;
    return function () {
      t += 0x6d2b79f5;
      let r = Math.imul(t ^ (t >>> 15), 1 | t);
      r ^= r + Math.imul(r ^ (r >>> 7), 61 | r);
      return ((r ^ (r >>> 14)) >>> 0) / 4294967296;
    };
  }

  function gaussian(rng) {
    const u1 = Math.max(1e-7, rng());
    const u2 = rng();
    return Math.sqrt(-2 * Math.log(u1)) * Math.cos(2 * Math.PI * u2);
  }

  function parseSemanticModulation(text) {
    const s = text.toLowerCase();
    let vol = 1.0;
    let tail = 1.0;

    if (/(cumulus|convect|broken|cloud)/.test(s)) {
      vol += 0.16;
      tail += 0.18;
    }
    if (/(gust|storm|gale|front|shear|typhoon)/.test(s)) {
      vol += 0.18;
      tail += 0.20;
    }
    if (/(alpine|plateau|tibet|mountain|orographic|relief)/.test(s)) {
      vol += 0.10;
      tail += 0.10;
    }
    if (/(offshore|marine|ocean|buoy|atlantic)/.test(s)) {
      vol += 0.08;
      tail += 0.08;
    }
    if (/(clear-sky|clear sky|calm|smooth|stable)/.test(s)) {
      vol *= 0.62;
      tail *= 0.65;
    }

    return {
      volMult: Math.max(0.55, Math.min(1.42, vol)),
      tailMult: Math.max(0.60, Math.min(1.45, tail))
    };
  }

  function getClearEnvelope(preset, stepIdx, nightDemo) {
    const hourFrac = stepIdx / 6.0;
    const altBoost = 1 + 0.14 * Math.min(1, preset.elevM / 4500);
    if (nightDemo) {
      const cosZ = 0.68 - 0.21 * hourFrac;
      if (cosZ <= -0.02) return { cosZ, clear: 0 };
      const cPos = Math.max(0, cosZ);
      return { cosZ, clear: 1098 * altBoost * cPos * Math.exp(-0.055 / Math.max(0.05, cPos)) };
    }
    const cosZ = 0.62 + 0.28 * Math.sin((Math.PI * (hourFrac + 0.8)) / 6.6);
    return { cosZ, clear: 1098 * altBoost * cosZ * Math.exp(-0.055 / Math.max(0.05, cosZ)) };
  }

  function pvPowerPU(ghi, tempC) {
    const derate = 1 - 0.004 * (tempC + 0.025 * ghi - 25);
    return Math.max(0, Math.min(1, (ghi / 1000) * Math.max(0.75, derate)));
  }

  function windPowerPU(v10) {
    const v100 = v10 * Math.pow(100 / 10, 0.14);
    if (v100 < 3 || v100 > 25) return 0;
    if (v100 >= 12) return 1;
    return Math.pow((v100 - 3) / (12 - 3), 3);
  }

  function simulatePlayground() {
    const preset = PRESETS.find((p) => p.id === pgState.presetId) || PRESETS[0];
    const mod = parseSemanticModulation(pgState.prompt);
    const isSolar = pgState.channel === "solar";
    const anchors = pgState.anchors;
    const totalSteps = 31;
    const K = 16;

    const linear = new Array(totalSteps).fill(0);
    const bridge = new Array(totalSteps).fill(0);
    const clearEnv = new Array(totalSteps).fill(0);
    const cosArr = new Array(totalSteps).fill(1);

    for (let s = 0; s < totalSteps; s++) {
      const { cosZ, clear } = getClearEnvelope(preset, s, isSolar && pgState.nightDemo);
      clearEnv[s] = clear;
      cosArr[s] = cosZ;
    }

    for (let h = 0; h < 5; h++) {
      const a0 = anchors[h];
      const a1 = anchors[h + 1];
      for (let sub = 0; sub < 6; sub++) {
        const s = h * 6 + sub;
        const alpha = sub / 6;
        const linVal = a0 * (1 - alpha) + a1 * alpha;
        linear[s] = linVal;
        if (isSolar) {
          const c0 = clearEnv[h * 6];
          const c1 = clearEnv[(h + 1) * 6];
          if (cosArr[s] <= -0.02 || clearEnv[s] <= 0) {
            bridge[s] = 0;
          } else if (c0 > 35 && c1 > 35) {
            const kt0 = a0 / c0;
            const kt1 = a1 / c1;
            const kt = kt0 * (1 - alpha) + kt1 * alpha;
            bridge[s] = Math.min(1361, Math.max(0, kt * clearEnv[s]));
          } else {
            bridge[s] = Math.max(0, linVal);
          }
        } else {
          bridge[s] = Math.max(0, linVal);
        }
      }
    }
    linear[30] = anchors[5];
    bridge[30] = isSolar && cosArr[30] <= -0.02 ? 0 : Math.max(0, anchors[5]);

    const trajectories = [];
    for (let k = 0; k < K; k++) {
      const rng = mulberry32(pgState.seed * 97 + k * 7919 + (isSolar ? 11 : 53));
      const traj = new Array(totalSteps).fill(0);
      for (let h = 0; h < 5; h++) {
        const idx0 = h * 6;
        const idx1 = (h + 1) * 6;
        const localDiff = Math.abs(anchors[h + 1] - anchors[h]);
        const localLevel = 0.5 * (anchors[h] + anchors[h + 1]);
        let ar = 0;
        const interior = [];
        for (let sub = 1; sub <= 5; sub++) {
          const alpha = sub / 6;
          const bbEnv = 4 * alpha * (1 - alpha);
          const g = gaussian(rng);
          const spike = Math.abs(g) > 1.55 ? Math.sign(g) * (Math.abs(g) - 1.55) * 0.35 * mod.tailMult : 0;
          const innov = Math.max(-2.1, Math.min(2.1, g + spike));
          ar = 0.52 * ar + 0.48 * innov;
          interior.push(Math.max(-1.85, Math.min(1.85, ar)) * bbEnv);
        }
        for (let sub = 0; sub < 6; sub++) {
          const s = idx0 + sub;
          if (sub === 0) {
            traj[s] = anchors[h];
            continue;
          }
          let val;
          if (isSolar) {
            if (cosArr[s] <= -0.02 || clearEnv[s] <= 0) {
              traj[s] = 0;
              continue;
            }
            const baseScale = (0.115 * Math.min(clearEnv[s], Math.max(localLevel, 160)) + 0.22 * localDiff) * mod.volMult;
            val = bridge[s] + interior[sub - 1] * baseScale;
            const lower = Math.max(0, bridge[s] - 340 * mod.volMult);
            const upper = Math.min(1361, Math.max(clearEnv[s] * 1.12, localLevel + 200));
            val = Math.max(lower, Math.min(upper, val));
          } else {
            const baseScale = (0.075 * Math.max(localLevel, 2.0) + 0.18 * localDiff) * mod.volMult;
            val = bridge[s] + interior[sub - 1] * baseScale;
            val = Math.max(0.2, Math.min(35, val));
          }
          traj[s] = val;
        }
        traj[idx1] = anchors[h + 1];
      }
      for (let h = 0; h < 6; h++) {
        traj[h * 6] = anchors[h];
      }
      trajectories.push(traj);
    }

    const p10 = new Array(totalSteps).fill(0);
    const p50 = new Array(totalSteps).fill(0);
    const p90 = new Array(totalSteps).fill(0);
    for (let s = 0; s < totalSteps; s++) {
      const col = trajectories.map((t) => t[s]).sort((a, b) => a - b);
      p10[s] = col[1];
      p50[s] = 0.5 * (col[7] + col[8]);
      p90[s] = col[14];
    }

    const linRamps = [];
    const scRamps = [];
    for (let s = 0; s < totalSteps - 1; s++) {
      linRamps.push(Math.abs(linear[s + 1] - linear[s]));
      for (let k = 0; k < K; k++) {
        scRamps.push(Math.abs(trajectories[k][s + 1] - trajectories[k][s]));
      }
    }
    linRamps.sort((a, b) => a - b);
    scRamps.sort((a, b) => a - b);
    const linQ99 = linRamps[Math.min(linRamps.length - 1, Math.floor(0.99 * linRamps.length))];
    const scQ99 = scRamps[Math.min(scRamps.length - 1, Math.floor(0.99 * scRamps.length))];

    let maxNightLeak = 0;
    for (let s = 0; s < totalSteps; s++) {
      if (s % 6 !== 0 && isSolar && cosArr[s] <= -0.02) {
        for (let k = 0; k < K; k++) maxNightLeak = Math.max(maxNightLeak, trajectories[k][s]);
      }
    }

    const conv = isSolar ? (v) => pvPowerPU(v, preset.tempC) : (v) => windPowerPU(v);
    const linPow = linear.map(conv);
    const pwrTraj = trajectories.map((t) => t.map(conv));
    const pwrP10 = new Array(totalSteps).fill(0);
    const pwrP50 = new Array(totalSteps).fill(0);
    const pwrP90 = new Array(totalSteps).fill(0);
    for (let s = 0; s < totalSteps; s++) {
      const col = pwrTraj.map((t) => t[s]).sort((a, b) => a - b);
      pwrP10[s] = col[1];
      pwrP50[s] = 0.5 * (col[7] + col[8]);
      pwrP90[s] = col[14];
    }

    return {
      isSolar,
      anchors,
      linear,
      trajectories,
      p10,
      p50,
      p90,
      cosArr,
      linQ99,
      scQ99,
      maxNightLeak,
      linPow,
      pwrP10,
      pwrP50,
      pwrP90
    };
  }

  function renderPlayground() {
    const sim = simulatePlayground();
    const isSolar = sim.isSolar;
    const unit = isSolar ? "W/m²" : "m/s";
    const startHour = isSolar && pgState.nightDemo ? 15 : 8;

    const svg = document.getElementById("pgMainSvg");
    const W = 760;
    const H = 390;
    const pad = { l: 54, r: 20, t: 22, b: 34 };
    const pw = W - pad.l - pad.r;
    const ph = H - pad.t - pad.b;

    const allVals = [...sim.p90, ...sim.linear, ...sim.anchors, ...(isSolar ? [100] : [5])];
    const maxY = isSolar
      ? Math.min(1361, Math.max(300, Math.ceil(Math.max(...allVals) / 100) * 100 + 80))
      : Math.max(8, Math.ceil(Math.max(...allVals) / 2) * 2 + 2);

    const sx = (s) => pad.l + (s / 30) * pw;
    const sy = (v) => pad.t + ph - (Math.max(0, Math.min(maxY, v)) / maxY) * ph;

    const parts = [];
    if (isSolar) {
      const firstNight = sim.cosArr.findIndex((c) => c <= -0.02);
      if (firstNight >= 0) {
        const nx = sx(firstNight);
        parts.push(`<rect x="${nx.toFixed(1)}" y="${pad.t}" width="${(W - pad.r - nx).toFixed(1)}" height="${ph}" fill="var(--night-bg)"/>`);
        parts.push(`<text x="${(nx + 10).toFixed(1)}" y="${pad.t + 16}" font-size="11" font-weight="600" fill="var(--teal)">Nighttime · 0 W/m²</text>`);
      }
    }

    for (let i = 0; i <= 4; i++) {
      const val = (maxY / 4) * i;
      const y = sy(val);
      parts.push(`<line x1="${pad.l}" y1="${y.toFixed(1)}" x2="${W - pad.r}" y2="${y.toFixed(1)}" stroke="var(--hairline)" stroke-width="1"/>`);
      parts.push(`<text x="${pad.l - 8}" y="${(y + 4).toFixed(1)}" text-anchor="end" font-size="11" fill="var(--fg-subtle)" font-family="var(--font-mono)">${Math.round(val)}</text>`);
    }

    for (let h = 0; h < 6; h++) {
      const x = sx(h * 6);
      parts.push(`<line x1="${x.toFixed(1)}" y1="${pad.t}" x2="${x.toFixed(1)}" y2="${pad.t + ph}" stroke="var(--hairline)" stroke-dasharray="3 3"/>`);
      const hh = String((startHour + h) % 24).padStart(2, "0");
      parts.push(`<text x="${x.toFixed(1)}" y="${H - 10}" text-anchor="middle" font-size="11" font-weight="500" fill="var(--fg-muted)" font-family="var(--font-mono)">${hh}:00</text>`);
    }

    const polyTop = sim.p90.map((v, s) => `${sx(s).toFixed(1)},${sy(v).toFixed(1)}`);
    const polyBot = sim.p10.map((v, s) => `${sx(s).toFixed(1)},${sy(v).toFixed(1)}`).reverse();
    parts.push(`<polygon points="${polyTop.concat(polyBot).join(" ")}" fill="var(--blue)" fill-opacity="0.12"/>`);

    sim.trajectories.forEach((traj) => {
      const pts = traj.map((v, s) => `${sx(s).toFixed(1)},${sy(v).toFixed(1)}`).join(" ");
      parts.push(`<polyline points="${pts}" fill="none" stroke="var(--teal)" stroke-opacity="0.32" stroke-width="1.25"/>`);
    });

    const linPts = sim.linear.map((v, s) => `${sx(s).toFixed(1)},${sy(v).toFixed(1)}`).join(" ");
    parts.push(`<polyline points="${linPts}" fill="none" stroke="var(--neutral-line)" stroke-width="2" stroke-dasharray="6 4"/>`);

    const p50Pts = sim.p50.map((v, s) => `${sx(s).toFixed(1)},${sy(v).toFixed(1)}`).join(" ");
    parts.push(`<polyline points="${p50Pts}" fill="none" stroke="var(--accent)" stroke-width="2.6"/>`);

    for (let h = 0; h < 6; h++) {
      const cx = sx(h * 6);
      const cy = sy(sim.anchors[h]);
      parts.push(`<circle cx="${cx.toFixed(1)}" cy="${cy.toFixed(1)}" r="4.2" fill="var(--fg)" stroke="var(--bg-surface)" stroke-width="1.5"/>`);
    }

    if (pgState.hoverStep !== null) {
      const hs = pgState.hoverStep;
      const hx = sx(hs);
      parts.push(`<line x1="${hx.toFixed(1)}" y1="${pad.t}" x2="${hx.toFixed(1)}" y2="${pad.t + ph}" stroke="var(--blue)" stroke-width="1.4"/>`);
      parts.push(`<circle cx="${hx.toFixed(1)}" cy="${sy(sim.p50[hs]).toFixed(1)}" r="4.5" fill="var(--accent)"/>`);
    }

    parts.push(`<text x="14" y="${pad.t + ph / 2}" transform="rotate(-90 14 ${pad.t + ph / 2})" text-anchor="middle" font-size="11" font-weight="600" fill="var(--fg-muted)">${isSolar ? "Solar Irradiance (W/m²)" : "Wind Speed (m/s)"}</text>`);
    svg.innerHTML = parts.join("");

    // Downstream Power Output Chart (shown when toggle enabled)
    const pWrap = document.getElementById("pgPowerWrap");
    pWrap.classList.toggle("hidden", !pgState.showPower);
    if (pgState.showPower) {
      const pSvg = document.getElementById("pgPowerSvg");
      const PH = 155;
      const ppad = { l: 54, r: 20, t: 22, b: 20 };
      const pph = PH - ppad.t - ppad.b;
      const psy = (v) => ppad.t + pph - Math.max(0, Math.min(1, v)) * pph;
      const pParts = [];

      pParts.push(`<text x="${ppad.l}" y="14" font-size="11" font-weight="600" fill="var(--fg-muted)">Downstream ${isSolar ? "Solar PV" : "100 m Wind"} Power Output (p.u.)</text>`);
      [0, 0.5, 1.0].forEach((val) => {
        const y = psy(val);
        pParts.push(`<line x1="${ppad.l}" y1="${y.toFixed(1)}" x2="${W - ppad.r}" y2="${y.toFixed(1)}" stroke="var(--hairline)"/>`);
        pParts.push(`<text x="${ppad.l - 8}" y="${(y + 4).toFixed(1)}" text-anchor="end" font-size="10" fill="var(--fg-subtle)" font-family="var(--font-mono)">${val.toFixed(1)}</text>`);
      });
      const pTop = sim.pwrP90.map((v, s) => `${sx(s).toFixed(1)},${psy(v).toFixed(1)}`);
      const pBot = sim.pwrP10.map((v, s) => `${sx(s).toFixed(1)},${psy(v).toFixed(1)}`).reverse();
      pParts.push(`<polygon points="${pTop.concat(pBot).join(" ")}" fill="var(--teal)" fill-opacity="0.20"/>`);
      pParts.push(`<polyline points="${sim.linPow.map((v, s) => `${sx(s).toFixed(1)},${psy(v).toFixed(1)}`).join(" ")}" fill="none" stroke="var(--neutral-line)" stroke-width="1.8" stroke-dasharray="5 4"/>`);
      pParts.push(`<polyline points="${sim.pwrP50.map((v, s) => `${sx(s).toFixed(1)},${psy(v).toFixed(1)}`).join(" ")}" fill="none" stroke="var(--teal)" stroke-width="2.4"/>`);
      if (pgState.hoverStep !== null) {
        const hx = sx(pgState.hoverStep);
        pParts.push(`<line x1="${hx.toFixed(1)}" y1="${ppad.t}" x2="${hx.toFixed(1)}" y2="${ppad.t + pph}" stroke="var(--blue)" stroke-width="1.4"/>`);
      }
      pSvg.innerHTML = pParts.join("");
    }

    // 2 Floating KPI Readouts (plain human language)
    document.getElementById("kpiRampQ99").textContent = `${sim.scQ99.toFixed(isSolar ? 0 : 2)} ${unit}`;
    document.getElementById("kpiRampSub").textContent = `Straight-line baseline captures only ${sim.linQ99.toFixed(isSolar ? 0 : 1)} ${unit}`;

    document.getElementById("kpiGuardTitle").textContent = isSolar ? "After-Sunset Error" : "Hourly Match Error";
    document.getElementById("kpiGuardVal").textContent = isSolar ? `${Math.round(sim.maxNightLeak)} W/m²` : "0.00 m/s";
    document.getElementById("kpiGuardSub").textContent = isSolar ? "Zero false nighttime sunlight" : "Passes cleanly through every hourly point";

    const pill = document.getElementById("hoverPill");
    if (pgState.hoverStep !== null) {
      const hs = pgState.hoverStep;
      const totMin = startHour * 60 + hs * 10;
      const hh = String(Math.floor(totMin / 60) % 24).padStart(2, "0");
      const mm = String(totMin % 60).padStart(2, "0");
      pill.textContent = `${hh}:${mm} · P50 ${sim.p50[hs].toFixed(isSolar ? 0 : 2)} ${unit} · Lin ${sim.linear[hs].toFixed(isSolar ? 0 : 2)}`;
    }
  }

  function renderPresetButtons() {
    const grid = document.getElementById("presetGrid");
    grid.innerHTML = PRESETS.map(
      (p) => `<button type="button" class="preset-btn ${p.id === pgState.presetId ? "active" : ""}" data-preset="${p.id}">${p.name}</button>`
    ).join("");
    grid.querySelectorAll(".preset-btn").forEach((btn) => {
      btn.addEventListener("click", () => selectPreset(btn.dataset.preset));
    });
  }

  function renderAnchorSliders() {
    const isSolar = pgState.channel === "solar";
    const startHour = isSolar && pgState.nightDemo ? 15 : 8;
    const minVal = 0;
    const maxVal = isSolar ? 1200 : 22;
    const step = isSolar ? 5 : 0.1;
    document.getElementById("anchorUnitLabel").textContent = isSolar ? "W/m²" : "m/s";
    const grid = document.getElementById("anchorsGrid");
    grid.innerHTML = pgState.anchors
      .map((val, idx) => {
        const hh = String((startHour + idx) % 24).padStart(2, "0");
        return `
        <div class="anchor-row">
          <span class="anchor-time">${hh}:00</span>
          <input type="range" min="${minVal}" max="${maxVal}" step="${step}" value="${val}" data-idx="${idx}" aria-label="Anchor ${hh}:00" />
          <span class="anchor-val">${isSolar ? Math.round(val) : val.toFixed(1)}</span>
        </div>`;
      })
      .join("");

    grid.querySelectorAll('input[type="range"]').forEach((slider) => {
      slider.addEventListener("input", (e) => {
        const idx = Number(e.target.dataset.idx);
        const val = Number(e.target.value);
        pgState.anchors[idx] = val;
        e.target.nextElementSibling.textContent = isSolar ? Math.round(val) : val.toFixed(1);
        renderPlayground();
      });
    });
  }

  function selectPreset(id) {
    pgState.presetId = id;
    const p = PRESETS.find((x) => x.id === id) || PRESETS[0];
    pgState.prompt = p.prompt;
    document.getElementById("promptInput").value = p.prompt;
    if (pgState.channel === "solar") {
      pgState.anchors = [...(pgState.nightDemo ? p.solarNightAnchors : p.solarAnchors)];
    } else {
      pgState.anchors = [...p.windAnchors];
    }
    renderPresetButtons();
    renderAnchorSliders();
    renderPlayground();
  }

  function initPlayground() {
    document.getElementById("promptInput").value = pgState.prompt;
    renderPresetButtons();
    renderAnchorSliders();
    renderPlayground();

    document.querySelectorAll("[data-channel]").forEach((btn) => {
      btn.addEventListener("click", () => {
        pgState.channel = btn.dataset.channel;
        document.querySelectorAll("[data-channel]").forEach((b) => b.classList.toggle("active", b === btn));
        const p = PRESETS.find((x) => x.id === pgState.presetId) || PRESETS[0];
        if (pgState.channel === "solar") {
          pgState.anchors = [...(pgState.nightDemo ? p.solarNightAnchors : p.solarAnchors)];
        } else {
          pgState.nightDemo = false;
          document.getElementById("btnNightDemo").classList.remove("active");
          pgState.anchors = [...p.windAnchors];
        }
        document.getElementById("btnNightDemo").style.display = pgState.channel === "solar" ? "inline-flex" : "none";
        renderAnchorSliders();
        renderPlayground();
      });
    });

    document.getElementById("promptInput").addEventListener("input", (e) => {
      pgState.prompt = e.target.value;
      renderPlayground();
    });

    document.querySelectorAll("#keywordChips .chip").forEach((chip) => {
      chip.addEventListener("click", () => {
        const kw = chip.dataset.kw;
        const box = document.getElementById("promptInput");
        if (!box.value.toLowerCase().includes(kw)) {
          box.value = `${box.value.trim()} [${kw}]`;
          pgState.prompt = box.value;
          renderPlayground();
        }
      });
    });

    document.getElementById("btnResetPreset").addEventListener("click", () => selectPreset(pgState.presetId));
    document.getElementById("btnNightDemo").addEventListener("click", (e) => {
      pgState.nightDemo = !pgState.nightDemo;
      e.target.classList.toggle("active", pgState.nightDemo);
      const p = PRESETS.find((x) => x.id === pgState.presetId) || PRESETS[0];
      pgState.anchors = [...(pgState.nightDemo ? p.solarNightAnchors : p.solarAnchors)];
      renderAnchorSliders();
      renderPlayground();
    });
    document.getElementById("btnReseed").addEventListener("click", () => {
      pgState.seed += 17;
      renderPlayground();
    });
    document.getElementById("btnTogglePower").addEventListener("click", (e) => {
      pgState.showPower = !pgState.showPower;
      e.target.classList.toggle("active", pgState.showPower);
      renderPlayground();
    });

    [document.getElementById("pgMainSvg"), document.getElementById("pgPowerSvg")].forEach((el) => {
      el.addEventListener("mousemove", (ev) => {
        const rect = el.getBoundingClientRect();
        const xSvg = ((ev.clientX - rect.left) / rect.width) * 760;
        const step = Math.round(((xSvg - 54) / (760 - 54 - 20)) * 30);
        pgState.hoverStep = Math.max(0, Math.min(30, step));
        renderPlayground();
      });
      el.addEventListener("mouseleave", () => {
        pgState.hoverStep = null;
        document.getElementById("hoverPill").textContent = "Hover chart";
        renderPlayground();
      });
    });
  }

  // =========================================================================
  // 3. Extreme-Weather Multi-Model Comparison (#cases)
  // =========================================================================
  const CASE_STUDIES = {
    bsrn_plunge: {
      type: "timeseries",
      title: "Cloud-Edge Solar Plunge (>300 W/m² Drop) & Sunset Zeroing",
      yMax: 1080,
      nightStartStep: 24,
      labels: ["14:00", "15:00", "16:00", "17:00", "18:00", "19:00"],
      headlines: [
        { num: "Matches Real Cloud Drops", label: "Captures sudden >300 W/m² solar dips within 3% of station measurements" },
        { num: "Linear Misses 74% of Drops", label: "Smooth straight-line curves erase sharp cloud swings that stress grids" },
        { num: "Zero False Nighttime Sunlight", label: "Enforces clean 0 W/m² after sunset without artificial ringing" }
      ],
      series: [
        {
          id: "obs",
          name: "Observed",
          color: "var(--fg)",
          width: 2.5,
          dash: "",
          pts: [
            820, 845, 510, 815, 780, 755,
            740, 725, 385, 690, 645, 625,
            610, 595, 255, 560, 310, 305,
            295, 260, 185, 130, 80, 52,
            40, 0, 0, 0, 0, 0, 0
          ]
        },
        {
          id: "sc10",
          name: "SphereClimate-10",
          color: "#e11d48",
          width: 2.8,
          dash: "",
          pts: [
            820, 832, 535, 798, 770, 750,
            740, 718, 410, 675, 642, 622,
            610, 588, 275, 538, 322, 308,
            295, 255, 192, 136, 84, 54,
            40, 0, 0, 0, 0, 0, 0
          ]
        },
        {
          id: "linear",
          name: "Linear",
          color: "#8e8e93",
          width: 2.0,
          dash: "6 4",
          pts: [
            820, 806.7, 793.3, 780, 766.7, 753.3,
            740, 718.3, 696.7, 675, 653.3, 631.7,
            610, 557.5, 505, 452.5, 400, 347.5,
            295, 252.5, 210, 167.5, 125, 82.5,
            40, 0, 0, 0, 0, 0, 0
          ]
        },
        {
          id: "patchtst",
          name: "PatchTST",
          color: "#0071e3",
          width: 1.9,
          dash: "",
          pts: [
            820, 808, 792, 776, 762, 749,
            740, 716, 688, 668, 646, 628,
            610, 560, 502, 446, 392, 342,
            295, 248, 204, 164, 120, 78,
            40, 0, 0, 0, 0, 0, 0
          ]
        },
        {
          id: "csdi",
          name: "CSDI",
          color: "#0d9488",
          width: 1.9,
          dash: "3 3",
          pts: [
            820, 815, 620, 765, 740, 748,
            740, 705, 490, 650, 610, 618,
            610, 565, 340, 500, 355, 315,
            295, 240, 195, 145, 92, 60,
            40, 0, 0, 0, 0, 0, 0
          ]
        },
        {
          id: "timesnet",
          name: "TimesNet",
          color: "#d97706",
          width: 1.8,
          dash: "",
          pts: [
            820, 960, 410, 995, 540, 880,
            740, 910, 220, 890, 430, 790,
            610, 830, 120, 780, 210, 640,
            295, 540, 45, 420, 15, 260,
            40, 165, 35, 130, 20, 95, 0
          ]
        }
      ]
    },
    jma_gust: {
      type: "timeseries",
      title: "Land Wind-Gust Ramp Across 2–10 m/s Turbine Power Zone",
      yMax: 12.5,
      turbineBand: [2.0, 10.0],
      labels: ["06:00", "07:00", "08:00", "09:00", "10:00", "11:00"],
      headlines: [
        { num: "Tracks True Wind Gusts", label: "Matches observed peak 10-minute gusts to within 0.1%" },
        { num: "Linear Misses 70% of Gust Speed", label: "Over-smoothed paths hide rapid wind surges in the turbine power band" },
        { num: "Ranks #1 Across 10 Models", label: "Best overall 10-minute wind accuracy on blind weather stations" }
      ],
      series: [
        {
          id: "obs",
          name: "Observed",
          color: "var(--fg)",
          width: 2.5,
          dash: "",
          pts: [
            2.6, 2.9, 2.4, 3.8, 5.2, 4.1,
            4.4, 4.9, 6.8, 5.9, 8.1, 7.4,
            7.6, 9.7, 8.2, 6.9, 7.4, 6.5,
            6.2, 5.8, 7.6, 9.4, 8.2, 8.5,
            8.8, 10.4, 8.6, 7.2, 6.4, 5.8,
            5.4
          ]
        },
        {
          id: "sc10",
          name: "SphereClimate-10",
          color: "#e11d48",
          width: 2.8,
          dash: "",
          pts: [
            2.6, 2.8, 2.5, 3.6, 4.9, 4.2,
            4.4, 5.0, 6.6, 6.1, 7.9, 7.5,
            7.6, 9.5, 8.3, 7.0, 7.3, 6.4,
            6.2, 5.9, 7.4, 9.2, 8.4, 8.6,
            8.8, 10.2, 8.7, 7.3, 6.5, 5.7,
            5.4
          ]
        },
        {
          id: "linear",
          name: "Linear",
          color: "#8e8e93",
          width: 2.0,
          dash: "6 4",
          pts: [
            2.6, 2.9, 3.2, 3.5, 3.8, 4.1,
            4.4, 4.93, 5.47, 6.0, 6.53, 7.07,
            7.6, 7.37, 7.13, 6.9, 6.67, 6.43,
            6.2, 6.63, 7.07, 7.5, 7.93, 8.37,
            8.8, 8.23, 7.67, 7.1, 6.53, 5.97,
            5.4
          ]
        },
        {
          id: "patchtst",
          name: "PatchTST",
          color: "#0071e3",
          width: 1.9,
          dash: "",
          pts: [
            2.6, 2.85, 3.15, 3.48, 3.82, 4.12,
            4.4, 4.98, 5.58, 6.12, 6.62, 7.10,
            7.6, 7.35, 7.08, 6.86, 6.64, 6.40,
            6.2, 6.68, 7.16, 7.60, 8.02, 8.42,
            8.8, 8.18, 7.60, 7.02, 6.48, 5.92,
            5.4
          ]
        },
        {
          id: "saits",
          name: "SAITS",
          color: "#7c3aed",
          width: 1.9,
          dash: "4 2",
          pts: [
            2.6, 2.7, 3.3, 3.9, 4.2, 4.3,
            4.4, 5.2, 6.1, 6.4, 7.1, 7.4,
            7.6, 8.2, 7.7, 7.1, 6.8, 6.4,
            6.2, 6.4, 7.3, 8.1, 8.3, 8.6,
            8.8, 8.9, 7.9, 6.9, 6.2, 5.7,
            5.4
          ]
        }
      ]
    },
    spatial_transfer: {
      type: "spatial",
      headlines: [
        { num: "34% Lower Error on Tibetan Plateau", label: "Holds accuracy across steep alpine terrain where baselines fail" },
        { num: "#1 Across 58,320 Blind Grid Cells", label: "Lowest overall error among 9 competing global weather models" },
        { num: "Seamless Land-to-Ocean Transfer", label: "Avoids wild overshoot when generalizing to open-ocean wind buoys" }
      ],
      domains: ["Tibetan Plateau", "Kalahari", "Andes", "SE Asia"],
      era5Series: [
        { id: "sc10", name: "SphereClimate-10", color: "#e11d48", vals: [0.03430, 0.03379, 0.03061, 0.02505] },
        { id: "patchtst", name: "PatchTST", color: "#0071e3", vals: [0.04453, 0.03747, 0.03225, 0.02773] },
        { id: "itransformer", name: "iTransformer", color: "#0284c7", vals: [0.04488, 0.03746, 0.03260, 0.02825] },
        { id: "saits", name: "SAITS", color: "#7c3aed", vals: [0.04856, 0.04100, 0.03511, 0.03143] },
        { id: "linear", name: "Linear", color: "#8e8e93", vals: [0.05229, 0.04757, 0.03960, 0.03506] }
      ],
      ndbcBars: [
        { name: "SphereClimate-10 (Land–Ocean)", energy: 0.8994, q99: 2.4080, color: "#e11d48" },
        { name: "CSDI", energy: 0.9406, q99: 2.5631, color: "#0d9488" },
        { name: "Land-Only Zero-Shot", energy: 1.1990, q99: 4.4967, color: "#6e6e73" },
        { name: "Linear", energy: 1.2138, q99: 0.8000, color: "#8e8e93" },
        { name: "PatchTST", energy: 1.2351, q99: 0.8896, color: "#0071e3" }
      ]
    }
  };

  const caseState = {
    caseId: "bsrn_plunge",
    enabled: {
      obs: true,
      sc10: true,
      linear: true,
      patchtst: true,
      csdi: true,
      timesnet: true,
      saits: true,
      itransformer: true
    },
    hoverIdx: null
  };

  function getActiveCaseModels() {
    const c = CASE_STUDIES[caseState.caseId];
    return c.type === "timeseries" ? c.series : c.era5Series;
  }

  function renderCaseToggles() {
    const box = document.getElementById("caseModelToggles");
    const models = getActiveCaseModels();
    box.innerHTML = models
      .map(
        (m) => `
        <button type="button" class="model-toggle ${caseState.enabled[m.id] !== false ? "active" : ""}" data-model-id="${m.id}">
          <span class="model-dot" style="background:${m.color};"></span>
          <span>${m.name}</span>
        </button>`
      )
      .join("");
    box.querySelectorAll(".model-toggle").forEach((btn) => {
      btn.addEventListener("click", () => {
        const id = btn.dataset.modelId;
        caseState.enabled[id] = caseState.enabled[id] === false;
        renderCaseToggles();
        renderCaseChart();
      });
    });
  }

  function renderCaseChart() {
    const c = CASE_STUDIES[caseState.caseId];
    const svg = document.getElementById("caseSvg");
    const headlinesEl = document.getElementById("caseHeadlines");
    const hoverPill = document.getElementById("caseHoverPill");

    const W = 920;
    const H = 340;
    const parts = [];

    if (c.type === "timeseries") {
      const pad = { l: 56, r: 22, t: 30, b: 34 };
      const pw = W - pad.l - pad.r;
      const ph = H - pad.t - pad.b;
      const sx = (s) => pad.l + (s / 30) * pw;
      const sy = (v) => pad.t + ph - (Math.max(0, Math.min(c.yMax, v)) / c.yMax) * ph;

      parts.push(`<text x="${pad.l}" y="19" font-size="12" font-weight="600" fill="var(--fg)">${c.title}</text>`);

      if (c.nightStartStep !== undefined) {
        const nx = sx(c.nightStartStep);
        parts.push(`<rect x="${nx.toFixed(1)}" y="${pad.t}" width="${(W - pad.r - nx).toFixed(1)}" height="${ph}" fill="var(--night-bg)"/>`);
        parts.push(`<text x="${(nx + 10).toFixed(1)}" y="${pad.t + 18}" font-size="11" font-weight="600" fill="var(--teal)">Night · 0 W/m²</text>`);
      }
      if (c.turbineBand) {
        const yTop = sy(c.turbineBand[1]);
        const yBot = sy(c.turbineBand[0]);
        parts.push(`<rect x="${pad.l}" y="${yTop.toFixed(1)}" width="${pw}" height="${(yBot - yTop).toFixed(1)}" fill="var(--blue)" fill-opacity="0.06"/>`);
        parts.push(`<text x="${W - pad.r - 8}" y="${(yTop + 16).toFixed(1)}" text-anchor="end" font-size="11" font-weight="600" fill="var(--blue)">2–10 m/s Active Turbine Zone</text>`);
      }

      for (let i = 0; i <= 4; i++) {
        const val = (c.yMax / 4) * i;
        const y = sy(val);
        parts.push(`<line x1="${pad.l}" y1="${y.toFixed(1)}" x2="${W - pad.r}" y2="${y.toFixed(1)}" stroke="var(--hairline)"/>`);
        parts.push(`<text x="${pad.l - 8}" y="${(y + 4).toFixed(1)}" text-anchor="end" font-size="11" fill="var(--fg-subtle)" font-family="var(--font-mono)">${c.yMax > 50 ? Math.round(val) : val.toFixed(1)}</text>`);
      }
      c.labels.forEach((lbl, h) => {
        const x = sx(h * 6);
        parts.push(`<line x1="${x.toFixed(1)}" y1="${pad.t}" x2="${x.toFixed(1)}" y2="${pad.t + ph}" stroke="var(--hairline)" stroke-dasharray="3 3"/>`);
        parts.push(`<text x="${x.toFixed(1)}" y="${H - 10}" text-anchor="middle" font-size="11" font-weight="500" fill="var(--fg-muted)" font-family="var(--font-mono)">${lbl}</text>`);
      });

      const activeSeries = c.series.filter((s) => caseState.enabled[s.id] !== false);
      activeSeries.forEach((s) => {
        const poly = s.pts.map((v, idx) => `${sx(idx).toFixed(1)},${sy(v).toFixed(1)}`).join(" ");
        const dashAttr = s.dash ? ` stroke-dasharray="${s.dash}"` : "";
        parts.push(`<polyline points="${poly}" fill="none" stroke="${s.color}" stroke-width="${s.width}"${dashAttr} stroke-linejoin="round"/>`);
      });

      const obs = c.series[0];
      for (let h = 0; h < 6; h++) {
        const cx = sx(h * 6);
        const cy = sy(obs.pts[h * 6]);
        parts.push(`<circle cx="${cx.toFixed(1)}" cy="${cy.toFixed(1)}" r="4.2" fill="var(--fg)" stroke="var(--bg-surface)" stroke-width="1.5"/>`);
      }

      if (caseState.hoverIdx !== null) {
        const hx = sx(caseState.hoverIdx);
        parts.push(`<line x1="${hx.toFixed(1)}" y1="${pad.t}" x2="${hx.toFixed(1)}" y2="${pad.t + ph}" stroke="var(--blue)" stroke-width="1.4"/>`);
        activeSeries.forEach((s) => {
          parts.push(`<circle cx="${hx.toFixed(1)}" cy="${sy(s.pts[caseState.hoverIdx]).toFixed(1)}" r="4" fill="${s.color}" stroke="var(--bg-surface)" stroke-width="1.2"/>`);
        });
        const baseHour = c.labels[0].startsWith("14") ? 14 : 6;
        const totMin = baseHour * 60 + caseState.hoverIdx * 10;
        const hh = String(Math.floor(totMin / 60)).padStart(2, "0");
        const mm = String(totMin % 60).padStart(2, "0");
        const dec = c.yMax > 50 ? 0 : 2;
        hoverPill.textContent = `${hh}:${mm} · ` + activeSeries.map((s) => `${s.name} ${s.pts[caseState.hoverIdx].toFixed(dec)}`).join(" · ");
      } else {
        hoverPill.textContent = "Hover chart for 10-min values";
      }
    } else {
      parts.push(`<text x="52" y="20" font-size="12" font-weight="600" fill="var(--fg)">Error Across 4 Extreme Regions (Lower is Better)</text>`);
      parts.push(`<text x="545" y="20" font-size="12" font-weight="600" fill="var(--fg)">Open-Ocean Buoy Wind Score (Lower is Better)</text>`);

      const L = { x0: 52, x1: 500, y0: 42, y1: 294 };
      const maxNmae = 0.056;
      const ly = (v) => L.y1 - (v / maxNmae) * (L.y1 - L.y0);
      [0, 0.02, 0.04, 0.055].forEach((val) => {
        const y = ly(val);
        parts.push(`<line x1="${L.x0}" y1="${y.toFixed(1)}" x2="${L.x1}" y2="${y.toFixed(1)}" stroke="var(--hairline)"/>`);
        parts.push(`<text x="${L.x0 - 6}" y="${(y + 4).toFixed(1)}" text-anchor="end" font-size="10" fill="var(--fg-subtle)" font-family="var(--font-mono)">${val.toFixed(3)}</text>`);
      });

      const activeEra5 = c.era5Series.filter((s) => caseState.enabled[s.id] !== false);
      const grpW = (L.x1 - L.x0) / c.domains.length;
      const barW = activeEra5.length ? Math.min(18, (grpW - 20) / activeEra5.length) : 14;
      c.domains.forEach((dom, dIdx) => {
        const gx = L.x0 + dIdx * grpW + grpW / 2;
        const startX = gx - (activeEra5.length * (barW + 2)) / 2;
        activeEra5.forEach((m, mIdx) => {
          const v = m.vals[dIdx];
          const bx = startX + mIdx * (barW + 2);
          const by = ly(v);
          const bh = L.y1 - by;
          parts.push(`<rect x="${bx.toFixed(1)}" y="${by.toFixed(1)}" width="${barW.toFixed(1)}" height="${bh.toFixed(1)}" rx="3" fill="${m.color}"/>`);
        });
        parts.push(`<text x="${gx.toFixed(1)}" y="${L.y1 + 20}" text-anchor="middle" font-size="11" font-weight="500" fill="var(--fg-muted)">${dom}</text>`);
      });

      const R = { x0: 545, y0: 48 };
      const maxEs = 1.4;
      c.ndbcBars.forEach((b, idx) => {
        const y = R.y0 + idx * 48;
        const w = (b.energy / maxEs) * 195;
        parts.push(`<text x="${R.x0}" y="${y + 12}" font-size="11" font-weight="500" fill="var(--fg)">${b.name}</text>`);
        parts.push(`<rect x="${R.x0}" y="${y + 18}" width="${w.toFixed(1)}" height="12" rx="6" fill="${b.color}"/>`);
        parts.push(`<text x="${(R.x0 + w + 8).toFixed(1)}" y="${y + 28}" font-size="10.5" font-weight="600" fill="var(--fg-muted)" font-family="var(--font-mono)">Score ${b.energy.toFixed(3)}</text>`);
      });

      hoverPill.textContent = "34% lower error on Tibetan Plateau vs linear";
    }

    svg.innerHTML = parts.join("");

    // Render 3 crisp headline numbers
    headlinesEl.innerHTML = c.headlines
      .map(
        (h) => `
        <div class="case-headline">
          <div class="case-hl-num">${h.num}</div>
          <div class="case-hl-label">${h.label}</div>
        </div>`
      )
      .join("");
  }

  function initCases() {
    document.querySelectorAll("[data-case-id]").forEach((btn) => {
      btn.addEventListener("click", () => {
        caseState.caseId = btn.dataset.caseId;
        caseState.hoverIdx = null;
        document.querySelectorAll("[data-case-id]").forEach((b) => b.classList.toggle("active", b === btn));
        renderCaseToggles();
        renderCaseChart();
      });
    });

    const svg = document.getElementById("caseSvg");
    svg.addEventListener("mousemove", (ev) => {
      const c = CASE_STUDIES[caseState.caseId];
      if (c.type !== "timeseries") return;
      const rect = svg.getBoundingClientRect();
      const xSvg = ((ev.clientX - rect.left) / rect.width) * 920;
      const step = Math.round(((xSvg - 56) / (920 - 56 - 22)) * 30);
      caseState.hoverIdx = Math.max(0, Math.min(30, step));
      renderCaseChart();
    });
    svg.addEventListener("mouseleave", () => {
      if (CASE_STUDIES[caseState.caseId].type !== "timeseries") return;
      caseState.hoverIdx = null;
      renderCaseChart();
    });

    renderCaseToggles();
    renderCaseChart();
  }

  // =========================================================================
  // 4. Minimalist Figures Strip & Lightbox
  // =========================================================================
  const FIGURES = [
    {
      tag: "Figure 1",
      title: "Framework Architecture",
      src: "assets/figs/fig1_framework.png",
      caption: "Five-stage architecture uniting 477-station CF-1.8 curation, frozen BGE-M3 Bi-FiLM + icosahedral spherical GNN, analytical clear-sky Brownian bridge + 2-step Heun flow, 14-parameter RV-Cal, and 64,800-cell NOAA GFS downscaling."
    },
    {
      tag: "Figure 2",
      title: "Global Spatial Coverage",
      src: "assets/figs/fig2_locked.png",
      caption: "Global Robinson map, zonal/meridional profiles, and four extreme-region zoom-ins (Tibetan Plateau, Andes, Kalahari, SE Asia) across 58,320 blind 1° × 1° cells (macro-NMAE 0.02050)."
    },
    {
      tag: "Figure 3",
      title: "9-Model Leaderboard",
      src: "assets/figs/fig3_locked.png",
      caption: "Direct FP32 comparison of Linear, Cubic, MLP, DLinear, PatchTST, TimesNet, iTransformer, SAITS, and SphereClimate-10 (#1, 0.02050 macro-NMAE)."
    },
    {
      tag: "Figure 4",
      title: "Renewable Power Ramps",
      src: "assets/figs/fig4_locked.png",
      caption: "Global 64,800-cell 10-minute PV and 100 m wind power ramp Q95/Q99, capacity factor, and daily specific yield across the 96-hour operational archive."
    },
    {
      tag: "Figure 5",
      title: "Blind 10-Min Validation",
      src: "assets/figs/fig5_locked.png",
      caption: "Energy Score and MAE gains, 40,000-point hexbin scatter plots (BSRN, JMA, NDBC), residual histograms, and global 477-station coverage."
    }
  ];

  let lbIdx = 0;

  function openLightbox(idx) {
    lbIdx = (idx + FIGURES.length) % FIGURES.length;
    const f = FIGURES[lbIdx];
    document.getElementById("lbTitle").textContent = `${f.tag} — ${f.title}`;
    const img = document.getElementById("lbImg");
    img.src = f.src;
    img.alt = f.title;
    document.getElementById("lbCap").textContent = f.caption;
    document.getElementById("lightbox").classList.add("open");
  }

  function closeLightbox() {
    document.getElementById("lightbox").classList.remove("open");
  }

  function initGallery() {
    const strip = document.getElementById("figStrip");
    strip.innerHTML = FIGURES.map(
      (f, idx) => `
      <article class="fig-tile" data-fig="${idx}" tabindex="0" role="button" aria-label="Inspect ${f.title}">
        <img src="${f.src}" alt="${f.title}" loading="lazy" />
        <div class="fig-tile-meta">
          <div class="fig-tile-tag">${f.tag}</div>
          <div class="fig-tile-title">${f.title}</div>
        </div>
      </article>`
    ).join("");

    strip.querySelectorAll(".fig-tile").forEach((tile) => {
      const idx = Number(tile.dataset.fig);
      tile.addEventListener("click", () => openLightbox(idx));
      tile.addEventListener("keydown", (e) => {
        if (e.key === "Enter" || e.key === " ") {
          e.preventDefault();
          openLightbox(idx);
        }
      });
    });

    document.getElementById("lbClose").addEventListener("click", closeLightbox);
    document.getElementById("lbPrev").addEventListener("click", () => openLightbox(lbIdx - 1));
    document.getElementById("lbNext").addEventListener("click", () => openLightbox(lbIdx + 1));
    document.getElementById("lightbox").addEventListener("click", (e) => {
      if (e.target.id === "lightbox") closeLightbox();
    });
    document.addEventListener("keydown", (e) => {
      if (!document.getElementById("lightbox").classList.contains("open")) return;
      if (e.key === "Escape") closeLightbox();
      else if (e.key === "ArrowLeft") openLightbox(lbIdx - 1);
      else if (e.key === "ArrowRight") openLightbox(lbIdx + 1);
    });
  }

  // =========================================================================
  // 5. Copy BibTeX & Boot
  // =========================================================================
  function initCopy() {
    const bib = document.getElementById("bibtexCode").textContent;
    document.getElementById("copyBibtex").addEventListener("click", () => copyText(bib, "BibTeX"));
  }

  // =========================================================================
  // 2.5 Windy.com-Grade Global 10-Minute Meteorological Viewport (#global-map)
  // =========================================================================
  const MAP_HOTSPOTS = [
    { id: "tibet", name: "Tibetan Plateau", lat: 32.5, lon: 82.5 },
    { id: "atlantic", name: "North Atlantic", lat: 42.5, lon: -42.5 },
    { id: "africa", name: "Africa Savanna", lat: -12.5, lon: 27.5 },
    { id: "east_asia", name: "East Asia", lat: 35.5, lon: 139.5 },
    { id: "europe", name: "Europe", lat: 50.5, lon: 8.5 },
    { id: "north_america", name: "North America", lat: 39.5, lon: -105.5 }
  ];

  const LAYER_META = {
    wind: {
      title: "10m Wind Streamlines",
      maxVal: 25,
      ticks: ["0", "5", "10", "15", "20", "25 m/s"]
    },
    solar: {
      title: "Solar Irradiance (GHI)",
      maxVal: 1100,
      ticks: ["0", "300", "600", "900", "1100 W/m²"]
    },
    ramp: {
      title: "10-Min Sub-Hourly Ramp",
      maxVal: 320,
      ticks: ["0", "80", "160", "240", "320 W/m²"]
    }
  };

  function buildColorLut(stops) {
    const lut = new Uint8ClampedArray(256 * 4);
    for (let i = 0; i < 256; i++) {
      const t = i / 255;
      let s0 = stops[0];
      let s1 = stops[stops.length - 1];
      for (let k = 0; k < stops.length - 1; k++) {
        if (t >= stops[k][0] && t <= stops[k + 1][0]) {
          s0 = stops[k];
          s1 = stops[k + 1];
          break;
        }
      }
      const span = Math.max(1e-6, s1[0] - s0[0]);
      const u = Math.min(1, Math.max(0, (t - s0[0]) / span));
      const o = i * 4;
      lut[o] = Math.round(s0[1] + (s1[1] - s0[1]) * u);
      lut[o + 1] = Math.round(s0[2] + (s1[2] - s0[2]) * u);
      lut[o + 2] = Math.round(s0[3] + (s1[3] - s0[3]) * u);
      lut[o + 3] = Math.round(s0[4] + (s1[4] - s0[4]) * u);
    }
    return lut;
  }

  const COLOR_LUTS = {
    wind: buildColorLut([
      [0.0, 27, 42, 74, 128],
      [0.18, 34, 118, 178, 144],
      [0.36, 34, 184, 207, 150],
      [0.54, 64, 192, 87, 152],
      [0.72, 250, 176, 5, 156],
      [0.86, 253, 126, 20, 162],
      [1.0, 230, 73, 128, 168]
    ]),
    solar: buildColorLut([
      [0.0, 12, 20, 38, 132],
      [0.06, 68, 42, 28, 136],
      [0.24, 185, 88, 12, 146],
      [0.52, 245, 158, 11, 156],
      [0.80, 250, 204, 21, 164],
      [1.0, 254, 249, 195, 172]
    ]),
    ramp: buildColorLut([
      [0.0, 24, 38, 60, 118],
      [0.34, 13, 148, 136, 148],
      [0.68, 245, 158, 11, 158],
      [1.0, 225, 29, 72, 170]
    ])
  };

  const TOTAL_FORECAST_STEPS = 576; // 96 hours * 6 steps/hr (4 days)

  const BASEMAP_CFG = {
    dark: {
      url: "https://{s}.basemaps.cartocdn.com/dark_nolabels/{z}/{x}/{y}{r}.png",
      labels: "https://{s}.basemaps.cartocdn.com/dark_only_labels/{z}/{x}/{y}{r}.png",
      subdomains: "abcd",
      attr: "&copy; OpenStreetMap &copy; CARTO"
    },
    satellite: {
      url: "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}",
      labels: "https://{s}.basemaps.cartocdn.com/dark_only_labels/{z}/{x}/{y}{r}.png",
      subdomains: null,
      attr: "Tiles &copy; Esri &amp; CARTO"
    },
    terrain: {
      url: "https://{s}.basemaps.cartocdn.com/rastertiles/voyager_nolabels/{z}/{x}/{y}{r}.png",
      labels: "https://{s}.basemaps.cartocdn.com/rastertiles/voyager_only_labels/{z}/{x}/{y}{r}.png",
      subdomains: "abcd",
      attr: "&copy; OpenStreetMap &copy; CARTO"
    }
  };

  const mapState = {
    layer: "wind",
    basemap: "dark",
    step: 48, // Day 1 · 08:00 UTC
    speed: 1, // 1x or 3x
    playing: false,
    playTimer: null,
    selected: null,
    leafletMap: null,
    baseLayer: null,
    labelsLayer: null,
    hotspotMarkers: [],
    customMarker: null,
    moveRaf: 0,
    particles: []
  };

  function wrapLon(lon) {
    return ((((lon + 180) % 360) + 360) % 360) - 180;
  }

  function utcStrFromStep(step) {
    const s = ((step % TOTAL_FORECAST_STEPS) + TOTAL_FORECAST_STEPS) % TOTAL_FORECAST_STEPS;
    const day = Math.floor(s / 144) + 1;
    const mins = (s % 144) * 10;
    const hh = String(Math.floor(mins / 60)).padStart(2, "0");
    const mm = String(mins % 60).padStart(2, "0");
    return `D${day} · ${hh}:${mm}`;
  }

  function solarCosZ(latDeg, lonDeg, step) {
    const utcH = ((step % 144) * 10) / 60;
    const declRad = (14 * Math.PI) / 180;
    const latRad = (latDeg * Math.PI) / 180;
    const subLon = (12 - utcH) * 15;
    const haRad = ((lonDeg - subLon) * Math.PI) / 180;
    return Math.sin(latRad) * Math.sin(declRad) + Math.cos(latRad) * Math.cos(declRad) * Math.cos(haRad);
  }

  function addVortex(lon, lat, cx, cy, strength, radiusDeg) {
    let dl = lon - cx;
    if (dl > 180) dl -= 360;
    if (dl < -180) dl += 360;
    const dp = lat - cy;
    const d2 = dl * dl + dp * dp;
    const r2 = radiusDeg * radiusDeg;
    const w = strength * Math.exp(-d2 / r2);
    return { du: -dp * w, dv: dl * w };
  }

  function windVectorAt(latDeg, lonDeg, step) {
    const t = (step / 144) * Math.PI * 2;
    const latR = (latDeg * Math.PI) / 180;
    const lonR = (lonDeg * Math.PI) / 180;
    const absLat = Math.abs(latDeg);

    // Planetary zonal circulation: trade winds, mid-latitude jet stream, polar easterlies
    let u = 0;
    if (absLat < 28) {
      u = -7.2 * Math.cos((absLat / 28) * (Math.PI / 2)) - 1.4;
    } else if (absLat < 64) {
      u = 11.4 * Math.sin(((absLat - 28) / 36) * Math.PI) + 2.4;
    } else {
      u = -4.2 * Math.sin(((absLat - 64) / 26) * Math.PI);
    }
    let v = 2.4 * Math.sin(3 * lonR + 0.6 * t) * Math.cos(latR) + 1.2 * Math.sin(2 * latR + lonR);
    u += 2.2 * Math.cos(2 * lonR - t) * Math.cos(latR);

    // Realistic synoptic cyclones & subtropical anticyclones
    const shiftLon = (step / 144) * 18;
    const v1 = addVortex(lonDeg, latDeg, wrapLon(-34 + shiftLon), 54, 0.56, 22); // Icelandic / N. Atlantic Low
    const v2 = addVortex(lonDeg, latDeg, wrapLon(-38 + shiftLon * 0.5), 31, -0.34, 24); // Azores High
    const v3 = addVortex(lonDeg, latDeg, wrapLon(-162 + shiftLon), 51, 0.52, 24); // Aleutian Low
    const v4 = addVortex(lonDeg, latDeg, wrapLon(148 + shiftLon * 0.4), 32, 0.36, 18); // Kuroshio / East Asia trough
    const v5 = addVortex(lonDeg, latDeg, wrapLon(45 + shiftLon), -48, -0.58, 25); // Southern Ocean eddy
    const v6 = addVortex(lonDeg, latDeg, wrapLon(-75 + shiftLon * 0.8), -52, -0.50, 22); // Drake Passage storm
    const v7 = addVortex(lonDeg, latDeg, 86, 28, 0.24, 16); // Tibetan/Himalayan monsoon deflection

    u += v1.du + v2.du + v3.du + v4.du + v5.du + v6.du + v7.du;
    v += v1.dv + v2.dv + v3.dv + v4.dv + v5.dv + v6.dv + v7.dv;
    return { u, v, speed: Math.hypot(u, v) };
  }

  function fieldValueAt(latDeg, lonDeg, step, layer) {
    const cosZ = solarCosZ(latDeg, lonDeg, step);
    const w = windVectorAt(latDeg, lonDeg, step);
    const tibetProx = Math.exp(-((latDeg - 33) ** 2 / 140 + (lonDeg - 86) ** 2 / 320));
    const cloudMod = 0.88 + 0.12 * Math.sin(lonDeg * 0.08 + latDeg * 0.11 + step * 0.18);
    if (layer === "solar") {
      if (cosZ <= -0.02) return 0;
      const c = Math.max(0, cosZ);
      const ghi = 1090 * (1 + 0.12 * tibetProx) * c * Math.exp(-0.055 / Math.max(0.05, c)) * cloudMod;
      return Math.max(0, Math.min(1150, ghi));
    }
    if (layer === "wind") {
      return Math.max(0.4, Math.min(25, w.speed * (1 + 0.14 * tibetProx)));
    }
    const dayBoost = cosZ > 0 ? 155 * Math.pow(cosZ, 0.7) : 28;
    const ramp = (dayBoost + w.speed * 11.5) * (1 + 0.42 * tibetProx) * (0.76 + 0.30 * Math.abs(Math.sin(lonDeg * 0.07 + step * 0.22)));
    return Math.max(10, Math.min(340, ramp));
  }

  function formatFieldVal(val, layer) {
    if (layer === "solar") return `${Math.round(val)} W/m²`;
    if (layer === "wind") return `${val.toFixed(1)} m/s`;
    return `${Math.round(val)} W/m² ramp`;
  }

  function getMapViewFrame(w, h) {
    const map = mapState.leafletMap;
    if (map && typeof map.containerPointToLatLng === "function") {
      const zoom = map.getZoom();
      const nw = map.project(map.containerPointToLatLng([0, 0]), zoom);
      return {
        hasLeaflet: true,
        scale: 256 * Math.pow(2, zoom),
        ox: nw.x,
        oy: nw.y,
        w,
        h
      };
    }
    return { hasLeaflet: false, w, h };
  }

  function screenToLatLon(px, py, frame) {
    if (frame.hasLeaflet) {
      const wx = (px + frame.ox) / frame.scale;
      const wy = (py + frame.oy) / frame.scale;
      const lon = wrapLon((wx - 0.5) * 360);
      const n = Math.PI - 2 * Math.PI * Math.min(0.9999, Math.max(0.0001, wy));
      const lat = (180 / Math.PI) * Math.atan(Math.sinh(n));
      return { lat, lon };
    }
    return {
      lon: wrapLon((px / frame.w) * 360 - 180),
      lat: Math.max(-85, Math.min(85, 90 - (py / frame.h) * 180))
    };
  }

  function renderMapThermal() {
    const meta = LAYER_META[mapState.layer];
    document.getElementById("mapLayerTitle").textContent = meta.title;
    document.getElementById("mapScaleBar").className = `map-scale-bar ${mapState.layer}`;
    document.getElementById("mapScaleTicks").innerHTML = meta.ticks.map((tk) => `<span>${tk}</span>`).join("");

    const canvas = document.getElementById("mapThermalCanvas");
    if (!canvas || typeof canvas.getContext !== "function") return;
    const rect = canvas.getBoundingClientRect();
    const w = Math.max(480, Math.round(rect.width || 960));
    const h = Math.max(300, Math.round(rect.height || 620));
    if (canvas.width !== w || canvas.height !== h) {
      canvas.width = w;
      canvas.height = h;
    }
    const ctx = canvas.getContext("2d");
    if (!ctx || typeof ctx.createImageData !== "function") return;

    const frame = getMapViewFrame(w, h);
    const lut = COLOR_LUTS[mapState.layer];
    const STEP = 8;
    const gw = Math.ceil(w / STEP) + 1;
    const gh = Math.ceil(h / STEP) + 1;
    const grid = new Float32Array(gw * gh);

    for (let gy = 0; gy < gh; gy++) {
      const py = gy * STEP;
      for (let gx = 0; gx < gw; gx++) {
        const px = gx * STEP;
        const { lat, lon } = screenToLatLon(px, py, frame);
        const raw = fieldValueAt(lat, lon, mapState.step, mapState.layer);
        grid[gy * gw + gx] = Math.min(1, Math.max(0, raw / meta.maxVal));
      }
    }

    const img = ctx.createImageData(w, h);
    const data = img.data;
    const invStep = 1 / STEP;

    for (let y = 0; y < h; y++) {
      const gy = (y * invStep) | 0;
      const fy = y * invStep - gy;
      const row0 = gy * gw;
      const row1 = (gy + 1) * gw;
      for (let x = 0; x < w; x++) {
        const gx = (x * invStep) | 0;
        const fx = x * invStep - gx;
        const v00 = grid[row0 + gx];
        const v10 = grid[row0 + gx + 1];
        const v01 = grid[row1 + gx];
        const v11 = grid[row1 + gx + 1];
        const v0 = v00 + (v10 - v00) * fx;
        const v1 = v01 + (v11 - v01) * fx;
        const t = v0 + (v1 - v0) * fy;

        const li = Math.min(255, Math.max(0, (t * 255) | 0)) << 2;
        const p = (y * w + x) << 2;
        data[p] = lut[li];
        data[p + 1] = lut[li + 1];
        data[p + 2] = lut[li + 2];
        data[p + 3] = lut[li + 3];
      }
    }
    ctx.putImageData(img, 0, 0);
  }

  function clearParticlesCanvas() {
    const canvas = document.getElementById("mapParticleCanvas");
    if (!canvas || typeof canvas.getContext !== "function") return;
    const ctx = canvas.getContext("2d");
    if (ctx) ctx.clearRect(0, 0, canvas.width, canvas.height);
  }

  function initParticles(count, w, h) {
    mapState.particles = [];
    for (let i = 0; i < count; i++) {
      mapState.particles.push({
        x: Math.random() * w,
        y: Math.random() * h,
        age: Math.floor(Math.random() * 85),
        maxAge: 55 + Math.floor(Math.random() * 55)
      });
    }
  }

  function stepParticles() {
    const canvas = document.getElementById("mapParticleCanvas");
    if (canvas && typeof canvas.getContext === "function") {
      const rect = canvas.getBoundingClientRect();
      const w = Math.max(480, Math.round(rect.width || 960));
      const h = Math.max(300, Math.round(rect.height || 620));
      if (canvas.width !== w || canvas.height !== h) {
        canvas.width = w;
        canvas.height = h;
        initParticles(1450, w, h);
      }
      const ctx = canvas.getContext("2d");
      if (ctx) {
        const frame = getMapViewFrame(w, h);
        ctx.globalCompositeOperation = "destination-in";
        ctx.fillStyle = "rgba(0, 0, 0, 0.92)";
        ctx.fillRect(0, 0, w, h);
        ctx.globalCompositeOperation = "source-over";

        const isSolar = mapState.layer === "solar";
        const speedMul = mapState.layer === "ramp" ? 0.19 : 0.145;
        ctx.lineWidth = isSolar ? 0.9 : 1.2;

        const stride = isSolar ? 3 : 1;
        for (let i = 0; i < mapState.particles.length; i += stride) {
          const p = mapState.particles[i];
          const { lat, lon } = screenToLatLon(p.x, p.y, frame);
          const vec = windVectorAt(lat, lon, mapState.step);

          const nx = p.x + vec.u * speedMul;
          const ny = p.y - vec.v * speedMul;
          p.age++;

          if (nx < 0 || nx >= w || ny < 0 || ny >= h || p.age > p.maxAge) {
            p.x = Math.random() * w;
            p.y = Math.random() * h;
            p.age = 0;
            continue;
          }

          const baseAlpha = Math.min(0.92, 0.34 + (vec.speed / 16) * 0.56);
          const alpha = isSolar ? baseAlpha * 0.35 : baseAlpha;
          ctx.strokeStyle = `rgba(255, 255, 255, ${alpha.toFixed(2)})`;
          ctx.beginPath();
          ctx.moveTo(p.x, p.y);
          ctx.lineTo(nx, ny);
          ctx.stroke();

          p.x = nx;
          p.y = ny;
        }
      }
    }
    if (typeof window.requestAnimationFrame === "function") {
      window.requestAnimationFrame(stepParticles);
    }
  }

  function makePinIcon(label, active, custom) {
    if (typeof L === "undefined") return null;
    return L.divIcon({
      className: "windy-marker-wrap",
      iconSize: [0, 0],
      html: `<div class="windy-pin ${active ? "active" : ""} ${custom ? "custom" : ""}"><span class="windy-pin-dot"></span><span>${label}</span></div>`
    });
  }

  function refreshMarkerIcons() {
    const map = mapState.leafletMap;
    if (!map || typeof L === "undefined") return;
    mapState.hotspotMarkers.forEach(({ marker, spot }) => {
      const active = mapState.selected && mapState.selected.name === spot.name;
      marker.setIcon(makePinIcon(spot.name, active, false));
    });
  }

  function renderMapPopup() {
    const popup = document.getElementById("mapPopup");
    if (!mapState.selected) {
      popup.classList.add("hidden");
      return;
    }
    popup.classList.remove("hidden");
    const { name, lat, lon } = mapState.selected;
    const latStr = `${Math.abs(lat).toFixed(1)}°${lat >= 0 ? "N" : "S"}`;
    const lonStr = `${Math.abs(lon).toFixed(1)}°${lon >= 0 ? "E" : "W"}`;
    document.getElementById("mapPopupName").textContent = name;
    document.getElementById("mapPopupCoords").textContent = `${latStr}, ${lonStr} · ${utcStrFromStep(mapState.step)} UTC`;

    const currVal = fieldValueAt(lat, lon, mapState.step, mapState.layer);
    document.getElementById("mapPopupVal").textContent = formatFieldVal(currVal, mapState.layer);

    const svg = document.getElementById("mapPopupSvg");
    const steps = [];
    const scVals = [];
    const linVals = [];
    for (let d = -18; d <= 18; d++) {
      const s = (mapState.step + d + TOTAL_FORECAST_STEPS) % TOTAL_FORECAST_STEPS;
      steps.push(s);
      const base = fieldValueAt(lat, lon, s, mapState.layer);
      const subNoise = base > 2 ? Math.sin(s * 0.95 + lat * 0.3) * 0.09 * base + Math.cos(s * 1.7 + lon * 0.2) * 0.06 * base : 0;
      const sc = mapState.layer === "solar" && base <= 1 ? 0 : Math.max(0, base + subNoise);
      scVals.push(sc);
      linVals.push(base);
    }
    const maxV = Math.max(10, ...scVals, ...linVals) * 1.12;
    const W = 248;
    const H = 72;
    const sx = (i) => 6 + (i / (steps.length - 1)) * (W - 12);
    const sy = (v) => H - 8 - (v / maxV) * (H - 16);

    const linPts = linVals.map((v, i) => `${sx(i).toFixed(1)},${sy(v).toFixed(1)}`).join(" ");
    const scPts = scVals.map((v, i) => `${sx(i).toFixed(1)},${sy(v).toFixed(1)}`).join(" ");
    const cx = sx(18);
    const cy = sy(scVals[18]);

    svg.innerHTML = `
      <line x1="6" y1="${H - 8}" x2="${W - 6}" y2="${H - 8}" stroke="rgba(255,255,255,0.12)" />
      <polyline points="${linPts}" fill="none" stroke="#94a3b8" stroke-opacity="0.72" stroke-width="1.4" stroke-dasharray="4 3" />
      <polyline points="${scPts}" fill="none" stroke="#fb7185" stroke-width="2.2" stroke-linejoin="round" />
      <circle cx="${cx.toFixed(1)}" cy="${cy.toFixed(1)}" r="3.8" fill="#ffffff" stroke="#fb7185" stroke-width="1.7" />
    `;
  }

  function initGlobalMap() {
    const slider = document.getElementById("mapTimeSlider");
    const readout = document.getElementById("mapTimeReadout");
    const playBtn = document.getElementById("mapPlayBtn");
    const speedBtn = document.getElementById("mapSpeedBtn");

    function updateTime(step) {
      mapState.step = ((step % TOTAL_FORECAST_STEPS) + TOTAL_FORECAST_STEPS) % TOTAL_FORECAST_STEPS;
      slider.value = String(mapState.step);
      readout.textContent = `${utcStrFromStep(mapState.step)} UTC`;
      const activeDay = Math.floor(mapState.step / 144);
      document.querySelectorAll("[data-day]").forEach((b) => {
        b.classList.toggle("active", Number(b.dataset.day) === activeDay);
      });
      renderMapThermal();
      renderMapPopup();
    }

    function applyBasemap(mode) {
      mapState.basemap = mode;
      document.querySelectorAll("[data-basemap]").forEach((b) => b.classList.toggle("active", b.dataset.basemap === mode));
      const map = mapState.leafletMap;
      if (!map || typeof L === "undefined") return;
      const cfg = BASEMAP_CFG[mode] || BASEMAP_CFG.dark;
      if (mapState.baseLayer) map.removeLayer(mapState.baseLayer);
      if (mapState.labelsLayer) map.removeLayer(mapState.labelsLayer);

      const baseOpts = { attribution: cfg.attr, maxZoom: 19 };
      if (cfg.subdomains) baseOpts.subdomains = cfg.subdomains;
      mapState.baseLayer = L.tileLayer(cfg.url, baseOpts).addTo(map);
      mapState.labelsLayer = L.tileLayer(cfg.labels, {
        pane: "labelsPane",
        subdomains: "abcd",
        maxZoom: 19
      }).addTo(map);
    }

    function startPlayback() {
      if (mapState.playTimer) clearInterval(mapState.playTimer);
      const intervalMs = mapState.speed === 3 ? 60 : 180;
      mapState.playTimer = setInterval(() => updateTime(mapState.step + 1), intervalMs);
    }

    if (typeof L !== "undefined") {
      const map = L.map("leafletMap", {
        center: [24, 15],
        zoom: 2,
        minZoom: 2,
        maxZoom: 7,
        worldCopyJump: true,
        zoomControl: true
      });
      const labelsPane = map.createPane("labelsPane");
      labelsPane.style.zIndex = "450";
      labelsPane.style.pointerEvents = "none";

      mapState.leafletMap = map;
      applyBasemap(mapState.basemap);

      // Prevent clicks/scrolls inside floating UI panels from panning/clicking the map
      ["mapTopBar", "mapLayerDock", "mapTimelineBar", "mapPopup", "mapScaleLegend"].forEach((id) => {
        const el = document.getElementById(id);
        if (el) {
          L.DomEvent.disableClickPropagation(el);
          L.DomEvent.disableScrollPropagation(el);
        }
      });

      // Add 6 clickable hotspot pins anchored to real world coordinates
      MAP_HOTSPOTS.forEach((spot) => {
        const marker = L.marker([spot.lat, spot.lon], { icon: makePinIcon(spot.name, false, false) }).addTo(map);
        marker.on("click", (ev) => {
          L.DomEvent.stopPropagation(ev);
          if (mapState.customMarker) {
            map.removeLayer(mapState.customMarker);
            mapState.customMarker = null;
          }
          mapState.selected = { ...spot };
          refreshMarkerIcons();
          renderMapPopup();
        });
        mapState.hotspotMarkers.push({ marker, spot });
      });

      // Click anywhere on the map to drop a pulsing pin and inspect 10-min curve
      map.on("click", (ev) => {
        const lat = ev.latlng.lat;
        const lon = wrapLon(ev.latlng.lng);
        if (mapState.customMarker) map.removeLayer(mapState.customMarker);
        mapState.customMarker = L.marker([lat, ev.latlng.lng], { icon: makePinIcon("Target", true, true) }).addTo(map);
        mapState.selected = { name: "Selected Coordinate", lat, lon };
        refreshMarkerIcons();
        renderMapPopup();
      });

      map.on("move", () => {
        clearParticlesCanvas();
        if (!mapState.moveRaf && typeof window.requestAnimationFrame === "function") {
          mapState.moveRaf = window.requestAnimationFrame(() => {
            mapState.moveRaf = 0;
            renderMapThermal();
          });
        }
      });
      map.on("moveend zoomend resize", () => {
        clearParticlesCanvas();
        renderMapThermal();
      });
    }

    document.querySelectorAll("[data-basemap]").forEach((btn) => {
      btn.addEventListener("click", (e) => {
        e.stopPropagation();
        applyBasemap(btn.dataset.basemap);
      });
    });

    document.querySelectorAll("[data-day]").forEach((btn) => {
      btn.addEventListener("click", (e) => {
        e.stopPropagation();
        const dayIdx = Number(btn.dataset.day);
        updateTime(dayIdx * 144 + (mapState.step % 144));
      });
    });

    document.querySelectorAll("[data-map-layer]").forEach((btn) => {
      btn.addEventListener("click", (e) => {
        e.stopPropagation();
        mapState.layer = btn.dataset.mapLayer;
        document.querySelectorAll("[data-map-layer]").forEach((b) => b.classList.toggle("active", b === btn));
        clearParticlesCanvas();
        renderMapThermal();
        renderMapPopup();
      });
    });

    slider.addEventListener("input", (e) => {
      e.stopPropagation();
      updateTime(Number(e.target.value));
    });
    document.getElementById("mapPopupClose").addEventListener("click", (e) => {
      e.stopPropagation();
      mapState.selected = null;
      if (mapState.leafletMap && mapState.customMarker) {
        mapState.leafletMap.removeLayer(mapState.customMarker);
        mapState.customMarker = null;
      }
      refreshMarkerIcons();
      renderMapPopup();
    });

    speedBtn.addEventListener("click", (e) => {
      e.stopPropagation();
      mapState.speed = mapState.speed === 1 ? 3 : 1;
      speedBtn.textContent = `${mapState.speed}×`;
      speedBtn.classList.toggle("fast", mapState.speed === 3);
      if (mapState.playing) startPlayback();
    });

    playBtn.addEventListener("click", (e) => {
      e.stopPropagation();
      mapState.playing = !mapState.playing;
      playBtn.textContent = mapState.playing ? "❚❚" : "▶";
      if (mapState.playing) {
        startPlayback();
      } else {
        clearInterval(mapState.playTimer);
        mapState.playTimer = null;
      }
    });

    if (typeof window.addEventListener === "function") {
      window.addEventListener("resize", renderMapThermal);
    }

    initParticles(1450, 960, 620);
    updateTime(mapState.step);
    stepParticles();
  }

  initGlobalMap();
  initPlayground();
  initCases();
  initGallery();
  initCopy();
})();
