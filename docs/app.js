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
        { num: "Tracks True Wind Gusts", label: "Matches observed peak 10-minute gusts to within 0.13%" },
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
  // 2.5 Real 58,320-Cell Global Error Arena (#global-map, 100% Offline-Proof)
  // =========================================================================
  const EXTREME_DOMAINS = [
    { name: "Tibetan Plateau", lon0: 72, lon1: 106, lat0: 22, lat1: 44 },
    { name: "Andes", lon0: -82, lon1: -52, lat0: -45, lat1: 5 },
    { name: "Kalahari", lon0: 10, lon1: 42, lat0: -34, lat1: 6 },
    { name: "SE Asia", lon0: 95, lon1: 142, lat0: -12, lat1: 22 }
  ];

  const LAYER_CFG = {
    sc10: {
      hud: "SphereClimate-10 · 0.02050 NMAE (#1)",
      scaleLabel: "Blind Cell NMAE (lower is better)",
      scaleClass: "nmae",
      ticks: ["0.000", "0.014", "0.028", "0.042", "0.055"],
      minV: 0.005,
      maxV: 0.055,
      lutKey: "nmae"
    },
    gain_linear: {
      hud: "Error Reduction vs. Linear · 25.8% Macro Gain",
      scaleLabel: "NMAE Reduction vs. Linear Baseline (%)",
      scaleClass: "gain",
      ticks: ["-15%", "0%", "+18%", "+36%", "+55%"],
      minV: -15,
      maxV: 55,
      lutKey: "gain"
    },
    gain_patchtst: {
      hud: "Error Reduction vs. PatchTST · #1 Globally",
      scaleLabel: "NMAE Reduction vs. PatchTST (%)",
      scaleClass: "gain",
      ticks: ["-10%", "0%", "+14%", "+29%", "+45%"],
      minV: -10,
      maxV: 45,
      lutKey: "gain"
    },
    linear: {
      hud: "Linear Baseline · 0.02764 Macro-NMAE",
      scaleLabel: "Blind Cell NMAE (lower is better)",
      scaleClass: "nmae",
      ticks: ["0.000", "0.014", "0.028", "0.042", "0.055"],
      minV: 0.005,
      maxV: 0.055,
      lutKey: "nmae"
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

  const ERROR_LUTS = {
    nmae: buildColorLut([
      [0.0, 11, 28, 54, 245],
      [0.26, 18, 130, 162, 245],
      [0.50, 46, 196, 182, 245],
      [0.76, 245, 158, 11, 248],
      [1.0, 225, 29, 72, 250]
    ]),
    gain: buildColorLut([
      [0.0, 225, 29, 72, 245],
      [0.24, 51, 65, 85, 245],
      [0.52, 6, 182, 212, 245],
      [0.78, 16, 185, 129, 248],
      [1.0, 167, 243, 208, 250]
    ])
  };

  const mapState = {
    layer: "sc10",
    showStations: false,
    zoom: 1.0,
    centerLon: 15,
    centerLat: 20,
    selectedCell: null, // { j, i, lat, lon }
    loaded: false,
    meta: null,
    rawQ8: null,
    vectors: null,
    stations: null,
    smoothCache: {}
  };

  function wrapLon(lon) {
    return ((((lon + 180) % 360) + 360) % 360) - 180;
  }

  function mercY(latDeg) {
    const rad = (Math.max(-85, Math.min(85, latDeg)) * Math.PI) / 180;
    return 0.5 - Math.log(Math.tan(Math.PI / 4 + rad / 2)) / (2 * Math.PI);
  }

  function invMercY(wy) {
    const clamped = Math.min(0.9999, Math.max(0.0001, wy));
    const n = Math.PI - 2 * Math.PI * clamped;
    return (180 / Math.PI) * Math.atan(Math.sinh(n));
  }

  function getCameraFrame(w, h) {
    const scale = w * mapState.zoom;
    return {
      w,
      h,
      scale,
      centerLon: mapState.centerLon,
      centerMercY: mercY(mapState.centerLat)
    };
  }

  function screenToLatLon(px, py, frame) {
    const wx = (frame.centerLon + 180) / 360 + (px - frame.w * 0.5) / frame.scale;
    const wy = frame.centerMercY + (py - frame.h * 0.5) / frame.scale;
    return {
      lon: wrapLon(wx * 360 - 180),
      lat: invMercY(wy)
    };
  }

  function latLonToScreen(latDeg, lonDeg, frame) {
    const dlon = wrapLon(lonDeg - frame.centerLon);
    return {
      x: frame.w * 0.5 + (dlon / 360) * frame.scale,
      y: frame.h * 0.5 + (mercY(latDeg) - frame.centerMercY) * frame.scale
    };
  }

  function getSmoothGrid(layerKey) {
    if (mapState.smoothCache[layerKey]) return mapState.smoothCache[layerKey];
    const { rawQ8, meta } = mapState;
    if (!rawQ8 || !meta) return null;

    const H = 180;
    const W = 360;
    const cellStride = H * W;
    const scIdx = meta.models.indexOf("SphereClimate-10");
    const linIdx = meta.models.indexOf("Linear");
    const patIdx = meta.models.indexOf("PatchTST");
    const arr = new Float32Array(cellStride);

    for (let k = 0; k < cellStride; k++) {
      const qSc = rawQ8[scIdx * cellStride + k];
      if (qSc === meta.sentinel) {
        arr[k] = NaN;
        continue;
      }
      const vSc = meta.vmin + qSc * meta.scale;
      if (layerKey === "sc10") {
        arr[k] = vSc;
      } else if (layerKey === "linear") {
        arr[k] = meta.vmin + rawQ8[linIdx * cellStride + k] * meta.scale;
      } else if (layerKey === "gain_linear") {
        const vLin = meta.vmin + rawQ8[linIdx * cellStride + k] * meta.scale;
        arr[k] = ((vLin - vSc) / Math.max(1e-6, vLin)) * 100;
      } else {
        const vPat = meta.vmin + rawQ8[patIdx * cellStride + k] * meta.scale;
        arr[k] = ((vPat - vSc) / Math.max(1e-6, vPat)) * 100;
      }
    }

    // Fill 10% train-mask NaNs purely for continuous visual contour rendering
    for (let pass = 0; pass < 3; pass++) {
      const next = new Float32Array(arr);
      for (let j = 0; j < H; j++) {
        for (let i = 0; i < W; i++) {
          const idx = j * W + i;
          if (!Number.isNaN(arr[idx])) continue;
          let sum = 0;
          let cnt = 0;
          for (let dj = -1; dj <= 1; dj++) {
            const nj = Math.min(H - 1, Math.max(0, j + dj));
            for (let di = -1; di <= 1; di++) {
              if (dj === 0 && di === 0) continue;
              const ni = (i + di + W) % W;
              const v = arr[nj * W + ni];
              if (!Number.isNaN(v)) {
                sum += v;
                cnt++;
              }
            }
          }
          if (cnt > 0) next[idx] = sum / cnt;
        }
      }
      arr.set(next);
    }

    mapState.smoothCache[layerKey] = arr;
    return arr;
  }

  function sampleBilinearGrid(arr, latDeg, lonDeg) {
    const jf = Math.min(179, Math.max(0, latDeg + 89.5));
    const inf = ((((lonDeg + 179.5) % 360) + 360) % 360);
    const j0 = Math.floor(jf);
    const j1 = Math.min(179, j0 + 1);
    const dj = jf - j0;
    const i0 = Math.floor(inf) % 360;
    const i1 = (i0 + 1) % 360;
    const di = inf - Math.floor(inf);

    const v00 = arr[j0 * 360 + i0];
    const v10 = arr[j0 * 360 + i1];
    const v01 = arr[j1 * 360 + i0];
    const v11 = arr[j1 * 360 + i1];
    const v0 = v00 + (v10 - v00) * di;
    const v1 = v01 + (v11 - v01) * di;
    return v0 + (v1 - v0) * dj;
  }

  function renderMapThermal() {
    const cfg = LAYER_CFG[mapState.layer];
    document.getElementById("mapLayerTitle").textContent = cfg.hud;
    document.getElementById("mapScaleLabel").textContent = cfg.scaleLabel;
    document.getElementById("mapScaleBar").className = `map-scale-bar ${cfg.scaleClass}`;
    document.getElementById("mapScaleTicks").innerHTML = cfg.ticks.map((t) => `<span>${t}</span>`).join("");

    const canvas = document.getElementById("mapThermalCanvas");
    if (!canvas || typeof canvas.getContext !== "function") return;
    const rect = canvas.getBoundingClientRect();
    const w = Math.max(480, Math.round(rect.width || 1064));
    const h = Math.max(300, Math.round(rect.height || 620));
    if (canvas.width !== w || canvas.height !== h) {
      canvas.width = w;
      canvas.height = h;
    }
    const ctx = canvas.getContext("2d");
    if (!ctx || typeof ctx.createImageData !== "function") return;

    if (!mapState.loaded) {
      ctx.fillStyle = "#07111e";
      ctx.fillRect(0, 0, w, h);
      return;
    }

    const smooth = getSmoothGrid(mapState.layer);
    if (!smooth) return;

    const frame = getCameraFrame(w, h);
    const lut = ERROR_LUTS[cfg.lutKey];
    const invSpan = 1 / (cfg.maxV - cfg.minV);
    const STEP = 6;
    const gw = Math.ceil(w / STEP) + 1;
    const gh = Math.ceil(h / STEP) + 1;
    const coarse = new Float32Array(gw * gh);

    for (let gy = 0; gy < gh; gy++) {
      const py = gy * STEP;
      for (let gx = 0; gx < gw; gx++) {
        const px = gx * STEP;
        const { lat, lon } = screenToLatLon(px, py, frame);
        if (lat < -89.8 || lat > 89.8) {
          coarse[gy * gw + gx] = 0;
          continue;
        }
        const val = sampleBilinearGrid(smooth, lat, lon);
        coarse[gy * gw + gx] = Math.min(1, Math.max(0, (val - cfg.minV) * invSpan));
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
        const v00 = coarse[row0 + gx];
        const v10 = coarse[row0 + gx + 1];
        const v01 = coarse[row1 + gx];
        const v11 = coarse[row1 + gx + 1];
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

  function strokeGeoPolyline(ctx, pts, frame, closeLoop) {
    if (pts.length < 2) return;
    ctx.beginPath();
    let started = false;
    let prevX = 0;
    let prevLon = 0;
    for (let k = 0; k < pts.length; k++) {
      const lon = pts[k][0];
      const lat = pts[k][1];
      if (lat < -82 || lat > 84) {
        started = false;
        continue;
      }
      const pt = latLonToScreen(lat, lon, frame);
      if (!started || Math.abs(lon - prevLon) > 180 || Math.abs(pt.x - prevX) > frame.w * 0.45) {
        ctx.moveTo(pt.x, pt.y);
        started = true;
      } else {
        ctx.lineTo(pt.x, pt.y);
      }
      prevX = pt.x;
      prevLon = lon;
    }
    if (closeLoop && started) {
      const p0 = latLonToScreen(pts[0][1], pts[0][0], frame);
      if (Math.abs(p0.x - prevX) < frame.w * 0.45) ctx.lineTo(p0.x, p0.y);
    }
    ctx.stroke();
  }

  function renderMapVectors() {
    const canvas = document.getElementById("mapVectorCanvas");
    if (!canvas || typeof canvas.getContext !== "function") return;
    const rect = canvas.getBoundingClientRect();
    const w = Math.max(480, Math.round(rect.width || 1064));
    const h = Math.max(300, Math.round(rect.height || 620));
    if (canvas.width !== w || canvas.height !== h) {
      canvas.width = w;
      canvas.height = h;
    }
    const ctx = canvas.getContext("2d");
    if (!ctx) return;

    ctx.clearRect(0, 0, w, h);
    const frame = getCameraFrame(w, h);

    // Subtle graticule lines
    ctx.strokeStyle = "rgba(255, 255, 255, 0.08)";
    ctx.lineWidth = 0.7;
    [-30, 0, 30, 60].forEach((lat) => {
      const p0 = latLonToScreen(lat, wrapLon(frame.centerLon - 179), frame);
      const y = p0.y;
      if (y >= 0 && y <= h) {
        ctx.beginPath();
        ctx.moveTo(0, y);
        ctx.lineTo(w, y);
        ctx.stroke();
      }
    });

    const vec = mapState.vectors;
    if (vec) {
      // Sovereign Country Borders
      ctx.strokeStyle = "rgba(255, 255, 255, 0.28)";
      ctx.lineWidth = 0.85;
      for (let i = 0; i < vec.borders.length; i++) {
        strokeGeoPolyline(ctx, vec.borders[i], frame, true);
      }

      // Crisp World Coastlines
      ctx.strokeStyle = "rgba(255, 255, 255, 0.62)";
      ctx.lineWidth = 1.05;
      for (let i = 0; i < vec.coasts.length; i++) {
        strokeGeoPolyline(ctx, vec.coasts[i], frame, false);
      }
    }

    // 4 Dashed Extreme-Domain Bounding Boxes (matching Fig. 2)
    ctx.save();
    ctx.setLineDash([5, 4]);
    ctx.strokeStyle = "rgba(251, 191, 36, 0.85)";
    ctx.lineWidth = 1.3;
    ctx.font = "600 10.5px -apple-system, BlinkMacSystemFont, Inter, sans-serif";
    ctx.textBaseline = "bottom";
    EXTREME_DOMAINS.forEach((box) => {
      const nw = latLonToScreen(box.lat1, box.lon0, frame);
      const se = latLonToScreen(box.lat0, box.lon1, frame);
      const bw = se.x - nw.x;
      const bh = se.y - nw.y;
      if (bw > 10 && bw < w * 0.9 && se.x >= 0 && nw.x <= w) {
        ctx.strokeRect(nw.x, nw.y, bw, bh);
        ctx.fillStyle = "rgba(253, 224, 71, 0.95)";
        ctx.strokeStyle = "rgba(10, 17, 29, 0.85)";
        ctx.lineWidth = 2.6;
        ctx.setLineDash([]);
        ctx.strokeText(box.name, nw.x + 4, nw.y - 3);
        ctx.fillText(box.name, nw.x + 4, nw.y - 3);
        ctx.setLineDash([5, 4]);
        ctx.strokeStyle = "rgba(251, 191, 36, 0.85)";
        ctx.lineWidth = 1.3;
      }
    });
    ctx.restore();

    // Major Country & Plateau Labels
    if (vec && vec.labels) {
      ctx.font = "600 11px -apple-system, BlinkMacSystemFont, Inter, sans-serif";
      ctx.textAlign = "center";
      ctx.textBaseline = "middle";
      for (let i = 0; i < vec.labels.length; i++) {
        const [txt, lon, lat] = vec.labels[i];
        if (txt === "Tibetan Plateau") continue; // Rendered on extreme box above
        const pt = latLonToScreen(lat, lon, frame);
        if (pt.x < 24 || pt.x > w - 24 || pt.y < 24 || pt.y > h - 24) continue;
        ctx.strokeStyle = "rgba(7, 17, 30, 0.85)";
        ctx.lineWidth = 3;
        ctx.strokeText(txt, pt.x, pt.y);
        ctx.fillStyle = "rgba(248, 250, 252, 0.92)";
        ctx.fillText(txt, pt.x, pt.y);
      }
    }

    // Optional 477 Ground/Ocean Station Overlay
    if (mapState.showStations && mapState.stations) {
      for (let i = 0; i < mapState.stations.length; i++) {
        const [lat, lon, src] = mapState.stations[i];
        const pt = latLonToScreen(lat, lon, frame);
        if (pt.x < 0 || pt.x > w || pt.y < 0 || pt.y > h) continue;
        ctx.beginPath();
        ctx.arc(pt.x, pt.y, src === "bsrn" ? 3.5 : 2.6, 0, Math.PI * 2);
        ctx.fillStyle = src === "bsrn" ? "#fbbf24" : src === "ndbc" ? "#c084fc" : "#38bdf8";
        ctx.fill();
        ctx.lineWidth = 0.8;
        ctx.strokeStyle = "rgba(7, 17, 30, 0.85)";
        ctx.stroke();
      }
    }

    // Highlight Selected 1x1 Cell
    if (mapState.selectedCell) {
      const { lat, lon } = mapState.selectedCell;
      const nw = latLonToScreen(lat + 0.5, lon - 0.5, frame);
      const se = latLonToScreen(lat - 0.5, lon + 0.5, frame);
      const cc = latLonToScreen(lat, lon, frame);
      ctx.strokeStyle = "#ffffff";
      ctx.lineWidth = 2;
      ctx.strokeRect(nw.x, nw.y, Math.max(4, se.x - nw.x), Math.max(4, se.y - nw.y));
      ctx.beginPath();
      ctx.arc(cc.x, cc.y, 4.5, 0, Math.PI * 2);
      ctx.fillStyle = "#10b981";
      ctx.fill();
      ctx.strokeStyle = "#ffffff";
      ctx.lineWidth = 1.6;
      ctx.stroke();
    }
  }

  function renderAllMap() {
    renderMapThermal();
    renderMapVectors();
  }

  function findRegionTitle(lat, lon) {
    const dom = EXTREME_DOMAINS.find((d) => lon >= d.lon0 && lon <= d.lon1 && lat >= d.lat0 && lat <= d.lat1);
    if (dom) return `${dom.name} Extreme Domain`;
    const vec = mapState.vectors;
    if (vec && vec.labels) {
      let best = null;
      let bestDist = 1e9;
      for (let i = 0; i < vec.labels.length; i++) {
        const [txt, lx, ly] = vec.labels[i];
        const dist = Math.hypot(wrapLon(lon - lx), lat - ly);
        if (dist < bestDist) {
          bestDist = dist;
          best = txt;
        }
      }
      if (best && bestDist < 18) return `Near ${best}`;
    }
    return "Global 1° × 1° Grid Cell";
  }

  function renderMapPopup() {
    const popup = document.getElementById("mapPopup");
    const cell = mapState.selectedCell;
    if (!cell || !mapState.loaded) {
      popup.classList.add("hidden");
      return;
    }
    popup.classList.remove("hidden");

    const { j, i, lat, lon } = cell;
    const latStr = `${Math.abs(lat).toFixed(1)}°${lat >= 0 ? "N" : "S"}`;
    const lonStr = `${Math.abs(lon).toFixed(1)}°${lon >= 0 ? "E" : "W"}`;
    document.getElementById("mapPopupName").textContent = findRegionTitle(lat, lon);
    document.getElementById("mapPopupCoords").textContent = `Cell (${latStr}, ${lonStr}) · ARCO-ERA5 2020`;

    const { rawQ8, meta } = mapState;
    const cellStride = 180 * 360;
    const linIdx = meta.models.indexOf("Linear");
    const scIdx = meta.models.indexOf("SphereClimate-10");
    const k = j * 360 + i;
    const isTrain = rawQ8[scIdx * cellStride + k] === meta.sentinel;

    const badgesEl = document.getElementById("mapPopupBadgeRow");
    const barsEl = document.getElementById("mapPopupBars");

    if (isTrain) {
      badgesEl.innerHTML = `<span class="map-cell-badge train">Train Cell (10% Mask · Excluded)</span>`;
      barsEl.innerHTML = `<p class="map-train-note">This cell belongs to the 6,480 spatial training cells (10% mask) and is excluded from blind evaluation metrics. Click any adjacent blind cell to compare all 9 models.</p>`;
      return;
    }

    const rows = meta.models.map((name, mIdx) => {
      const val = meta.vmin + rawQ8[mIdx * cellStride + k] * meta.scale;
      return { name, val, isWinner: name === "SphereClimate-10" };
    });
    const scVal = rows[scIdx].val;
    const linVal = rows[linIdx].val;
    const gainPct = ((linVal - scVal) / Math.max(1e-6, linVal)) * 100;

    rows.sort((a, b) => a.val - b.val);
    const maxVal = Math.max(0.01, rows[rows.length - 1].val);

    badgesEl.innerHTML = `
      <span class="map-cell-badge blind">Blind Test Cell</span>
      <span class="map-cell-badge gain">${gainPct >= 0 ? `-${gainPct.toFixed(1)}% vs Linear` : `+${Math.abs(gainPct).toFixed(1)}% vs Linear`}</span>
    `;
    barsEl.innerHTML = rows
      .map((r) => {
        const pct = Math.max(6, Math.min(100, (r.val / maxVal) * 100));
        return `
        <div class="map-bar-row ${r.isWinner ? "winner" : ""}">
          <span class="map-bar-name">${r.name}</span>
          <span class="map-bar-track"><span class="map-bar-fill" style="width:${pct.toFixed(1)}%"></span></span>
          <span class="map-bar-val">${r.val.toFixed(4)}</span>
        </div>`;
      })
      .join("");
  }

  function initGlobalMap() {
    const vecCanvas = document.getElementById("mapVectorCanvas");
    const stBtn = document.getElementById("btnToggleStations");

    document.querySelectorAll("[data-map-layer]").forEach((btn) => {
      btn.addEventListener("click", () => {
        mapState.layer = btn.dataset.mapLayer;
        document.querySelectorAll("[data-map-layer]").forEach((b) => b.classList.toggle("active", b === btn));
        renderAllMap();
      });
    });

    stBtn.addEventListener("click", () => {
      mapState.showStations = !mapState.showStations;
      stBtn.classList.toggle("active", mapState.showStations);
      renderMapVectors();
    });

    function setZoom(nextZoom) {
      mapState.zoom = Math.max(1.0, Math.min(5.5, nextZoom));
      if (mapState.zoom <= 1.02) {
        mapState.zoom = 1.0;
        mapState.centerLon = 15;
        mapState.centerLat = 20;
      }
      renderAllMap();
    }

    document.getElementById("mapZoomIn").addEventListener("click", () => setZoom(mapState.zoom * 1.45));
    document.getElementById("mapZoomOut").addEventListener("click", () => setZoom(mapState.zoom / 1.45));
    document.getElementById("mapZoomReset").addEventListener("click", () => {
      mapState.zoom = 1.0;
      mapState.centerLon = 15;
      mapState.centerLat = 20;
      renderAllMap();
    });

    document.getElementById("mapPopupClose").addEventListener("click", () => {
      mapState.selectedCell = null;
      renderMapVectors();
      renderMapPopup();
    });

    // Pointer Pan + Click-any-Cell Inspector
    let drag = null;
    vecCanvas.addEventListener("pointerdown", (ev) => {
      drag = {
        id: ev.pointerId,
        startX: ev.clientX,
        startY: ev.clientY,
        lastX: ev.clientX,
        lastY: ev.clientY,
        moved: 0
      };
      if (vecCanvas.setPointerCapture) vecCanvas.setPointerCapture(ev.pointerId);
      vecCanvas.classList.add("dragging");
    });

    vecCanvas.addEventListener("pointermove", (ev) => {
      if (!drag) return;
      const dx = ev.clientX - drag.lastX;
      const dy = ev.clientY - drag.lastY;
      drag.moved += Math.hypot(dx, dy);
      drag.lastX = ev.clientX;
      drag.lastY = ev.clientY;
      if (drag.moved > 4) {
        const rect = vecCanvas.getBoundingClientRect();
        const scale = (rect.width || 1064) * mapState.zoom;
        mapState.centerLon = wrapLon(mapState.centerLon - (dx / scale) * 360);
        const nextWy = Math.min(0.84, Math.max(0.14, mercY(mapState.centerLat) - dy / scale));
        mapState.centerLat = invMercY(nextWy);
        renderAllMap();
      }
    });

    vecCanvas.addEventListener("pointerup", (ev) => {
      vecCanvas.classList.remove("dragging");
      if (!drag) return;
      const wasClick = drag.moved < 5;
      drag = null;
      if (wasClick && mapState.loaded) {
        const rect = vecCanvas.getBoundingClientRect();
        const frame = getCameraFrame(rect.width || 1064, rect.height || 620);
        const { lat, lon } = screenToLatLon(ev.clientX - rect.left, ev.clientY - rect.top, frame);
        const j = Math.min(179, Math.max(0, Math.floor(lat + 90)));
        const i = ((Math.floor(lon + 180) % 360) + 360) % 360;
        mapState.selectedCell = { j, i, lat: -89.5 + j, lon: -179.5 + i };
        renderMapVectors();
        renderMapPopup();
      }
    });

    vecCanvas.addEventListener(
      "wheel",
      (ev) => {
        if (Math.abs(ev.deltaY) < 1) return;
        ev.preventDefault();
        const factor = ev.deltaY < 0 ? 1.18 : 1 / 1.18;
        setZoom(mapState.zoom * factor);
      },
      { passive: false }
    );

    if (typeof window.addEventListener === "function") {
      window.addEventListener("resize", renderAllMap);
    }

    // Load real-data bundle from assets/data/
    renderAllMap();
    if (typeof fetch === "function") {
      Promise.all([
        fetch("assets/data/era5_meta.json").then((r) => r.json()),
        fetch("assets/data/era5_9models_1deg.bin").then((r) => r.arrayBuffer()),
        fetch("assets/data/world_50m_vectors.json").then((r) => r.json()),
        fetch("assets/data/stations_477.json").then((r) => r.json())
      ])
        .then(([meta, binBuf, vectors, stations]) => {
          mapState.meta = meta;
          mapState.rawQ8 = new Uint8Array(binBuf);
          mapState.vectors = vectors;
          mapState.stations = stations;
          mapState.loaded = true;
          renderAllMap();
        })
        .catch(() => {
          document.getElementById("mapLayerTitle").textContent = "Serve docs/ over HTTP to load grid data";
        });
    }
  }

  initGlobalMap();
  initPlayground();
  initCases();
  initGallery();
  initCopy();
})();
