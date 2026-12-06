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
    const prefersDark = window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches;
    applyTheme(saved || (prefersDark ? "dark" : "light"));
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
      showToast("Copy unavailable in this browser");
    }
    document.body.removeChild(ta);
  }

  // =========================================================================
  // 2. L2 Interactive 10-Minute Downscaling Playground
  // =========================================================================
  const PRESETS = [
    {
      id: "tibet",
      name: "Tibetan Plateau",
      coords: "32.5°N, 82.5°E",
      climate: "Alpine ET · 4,620 m",
      elevM: 4620,
      tempC: 4.5,
      solarAnchors: [560, 790, 965, 810, 1020, 740],
      solarNightAnchors: [680, 510, 290, 45, 0, 0],
      windAnchors: [4.8, 6.2, 8.9, 7.1, 9.6, 6.8],
      prompt:
        "High-altitude Tibetan Plateau alpine tundra (Koppen ET, 4620 m, relief P90-P10 612 m). Thin optical air mass, rapid cumulus cloud-edge irradiance plunges, and strong afternoon valley gust transitions."
    },
    {
      id: "atlantic",
      name: "North Atlantic",
      coords: "42.5°N, 42.5°W",
      climate: "Marine Buoy · Open Ocean",
      elevM: 0,
      tempC: 12.0,
      solarAnchors: [240, 390, 310, 480, 415, 290],
      solarNightAnchors: [340, 260, 140, 20, 0, 0],
      windAnchors: [9.4, 11.2, 13.8, 12.1, 14.6, 11.5],
      prompt:
        "North Atlantic open-ocean marine boundary layer (0 m, offshore storm track). Low surface roughness drag, persistent baroclinic gale gusts, and broken marine stratocumulus."
    },
    {
      id: "africa",
      name: "Africa Savanna",
      coords: "12.5°S, 27.5°E",
      climate: "Tropical Aw · Plateau",
      elevM: 1250,
      tempC: 27.0,
      solarAnchors: [610, 820, 940, 760, 885, 670],
      solarNightAnchors: [720, 520, 250, 35, 0, 0],
      windAnchors: [2.4, 3.3, 4.1, 3.6, 5.2, 3.8],
      prompt:
        "Sub-Saharan tropical savanna plateau (Koppen Aw, 1250 m, relief 145 m). High solar elevation, afternoon convective cumulus towers, and dry-season thermal boundary mixing."
    },
    {
      id: "east_asia",
      name: "East Asia",
      coords: "35.5°N, 139.5°E",
      climate: "Monsoon Coastal Cfa",
      elevM: 45,
      tempC: 21.5,
      solarAnchors: [420, 650, 510, 770, 620, 440],
      solarNightAnchors: [510, 360, 180, 22, 0, 0],
      windAnchors: [3.2, 4.6, 6.4, 5.1, 7.3, 4.9],
      prompt:
        "East Asia coastal humid subtropical monsoon regime (Koppen Cfa, 45 m, urban-coastal interface). Frequent frontal cloud passages, sea-breeze shear, and convective gust spikes."
    },
    {
      id: "europe",
      name: "Europe",
      coords: "50.5°N, 8.5°E",
      climate: "Temperate Cfb",
      elevM: 180,
      tempC: 15.0,
      solarAnchors: [310, 470, 580, 420, 535, 360],
      solarNightAnchors: [410, 290, 150, 18, 0, 0],
      windAnchors: [3.5, 4.2, 5.4, 4.8, 5.9, 4.1],
      prompt:
        "Central European temperate oceanic plain (Koppen Cfb, 180 m, relief 110 m). Moderate synoptic westerlies, scattered boundary-layer cumulus, and smooth diurnal transitions."
    },
    {
      id: "north_america",
      name: "North America",
      coords: "39.5°N, 105.5°W",
      climate: "Semi-Arid BSk · Foothills",
      elevM: 1650,
      tempC: 18.0,
      solarAnchors: [590, 780, 895, 920, 845, 680],
      solarNightAnchors: [640, 460, 210, 28, 0, 0],
      windAnchors: [3.8, 5.5, 7.8, 6.9, 8.4, 5.7],
      prompt:
        "Western North America semi-arid steppe foothills (Koppen BSk, 1650 m, relief 540 m). High clear-sky irradiance with intermittent orographic downslope wind gusts."
    }
  ];

  const pgState = {
    channel: "solar",
    presetId: "tibet",
    nightDemo: false,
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
    const tags = [];
    let e = [0.25, 0.25, 0.25, 0.25];

    if (/(cumulus|convect|broken|cloud)/.test(s)) {
      vol += 0.34;
      tail += 0.42;
      e[0] += 0.16;
      tags.push("cumulus (+volatility)");
    }
    if (/(gust|storm|gale|front|shear|typhoon)/.test(s)) {
      vol += 0.38;
      tail += 0.45;
      e[1] += 0.18;
      tags.push("gust/storm (+tail)");
    }
    if (/(alpine|plateau|tibet|mountain|orographic|relief)/.test(s)) {
      vol += 0.20;
      tail += 0.22;
      e[2] += 0.16;
      tags.push("alpine/relief");
    }
    if (/(offshore|marine|ocean|buoy|atlantic)/.test(s)) {
      vol += 0.14;
      tail += 0.18;
      e[3] += 0.18;
      tags.push("marine boundary");
    }
    if (/(clear-sky|clear sky|calm|smooth|stable)/.test(s)) {
      vol *= 0.56;
      tail *= 0.62;
      tags.push("clear-sky/calm (damped)");
    }

    const sumE = e.reduce((a, b) => a + b, 0);
    e = e.map((v) => v / sumE);
    return {
      volMult: Math.max(0.35, Math.min(2.15, vol)),
      tailMult: Math.max(0.4, Math.min(2.2, tail)),
      experts: e,
      tags: tags.length ? tags : ["neutral baseline regime"]
    };
  }

  function getClearEnvelope(preset, stepIdx, nightDemo) {
    // 31 steps across 5 hours (0..30, 10-min intervals).
    const hourFrac = stepIdx / 6.0;
    const altBoost = 1 + 0.14 * Math.min(1, preset.elevM / 4500);
    if (nightDemo) {
      // Sunset curve: crosses astronomical twilight boundary around step 19 (3.17h).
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
    const totalSteps = 31; // 6 hourly anchors => 5 intervals * 6 + 1 = 31 points (10-min steps)
    const K = 16;

    // Linear B0 interpolation + analytical clear-sky bridge baseline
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

    // Generate 16 coherent trajectories via Brownian bridge + Heun flow modulation
    const trajectories = [];
    for (let k = 0; k < K; k++) {
      const rng = mulberry32(pgState.seed * 97 + k * 7919 + (isSolar ? 11 : 53));
      const traj = new Array(totalSteps).fill(0);
      for (let h = 0; h < 5; h++) {
        const idx0 = h * 6;
        const idx1 = (h + 1) * 6;
        const localDiff = Math.abs(anchors[h + 1] - anchors[h]);
        const localLevel = 0.5 * (anchors[h] + anchors[h + 1]);
        // AR(1) correlated interior Brownian bridge noise
        let ar = 0;
        const interior = [];
        for (let sub = 1; sub <= 5; sub++) {
          const alpha = sub / 6;
          const bbEnv = 4 * alpha * (1 - alpha); // peaks at 1.0 in center, 0 at endpoints
          const g = gaussian(rng);
          const spike = Math.abs(g) > 1.35 ? Math.sign(g) * (Math.abs(g) - 0.5) * 0.65 * mod.tailMult : 0;
          ar = 0.42 * ar + 0.85 * (g + spike);
          interior.push(ar * bbEnv);
        }
        // Recenter slightly so median stays anchored around bridge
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
            const baseScale = (0.13 * Math.min(clearEnv[s], Math.max(localLevel, 140)) + 0.32 * localDiff) * mod.volMult;
            val = bridge[s] + interior[sub - 1] * baseScale;
            const upper = Math.min(1361, 1.5 * Math.max(clearEnv[s], localLevel));
            val = Math.max(0, Math.min(upper, val));
          } else {
            const baseScale = (0.11 * Math.max(localLevel, 2.0) + 0.35 * localDiff) * mod.volMult;
            val = bridge[s] + interior[sub - 1] * baseScale;
            val = Math.max(0, Math.min(40, val));
          }
          traj[s] = val;
        }
        traj[idx1] = anchors[h + 1];
      }
      // Enforce exact endpoint lock even in nightDemo if slider > 0 at boundary
      for (let h = 0; h < 6; h++) {
        traj[h * 6] = anchors[h];
      }
      trajectories.push(traj);
    }

    // Compute P10, P50, P90 across 16 members
    const p10 = new Array(totalSteps).fill(0);
    const p50 = new Array(totalSteps).fill(0);
    const p90 = new Array(totalSteps).fill(0);
    for (let s = 0; s < totalSteps; s++) {
      const col = trajectories.map((t) => t[s]).sort((a, b) => a - b);
      p10[s] = col[1]; // ~10th percentile of 16
      p50[s] = 0.5 * (col[7] + col[8]);
      p90[s] = col[14]; // ~90th percentile of 16
    }

    // 10-min ramps (all 30 steps)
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

    // Nocturnal leakage check
    let maxNightLeak = 0;
    for (let s = 0; s < totalSteps; s++) {
      if (s % 6 !== 0 && isSolar && cosArr[s] <= -0.02) {
        for (let k = 0; k < K; k++) maxNightLeak = Math.max(maxNightLeak, trajectories[k][s]);
      }
    }

    // Downstream power conversion
    const conv = isSolar ? (v) => pvPowerPU(v, preset.tempC) : (v) => windPowerPU(v);
    const linPow = linear.map(conv);
    const pwrTraj = trajectories.map((t) => t.map(conv));
    const pwrP10 = new Array(totalSteps).fill(0);
    const pwrP50 = new Array(totalSteps).fill(0);
    const pwrP90 = new Array(totalSteps).fill(0);
    let linPeakRamp = 0;
    let scPeakRamp = 0;
    for (let s = 0; s < totalSteps; s++) {
      const col = pwrTraj.map((t) => t[s]).sort((a, b) => a - b);
      pwrP10[s] = col[1];
      pwrP50[s] = 0.5 * (col[7] + col[8]);
      pwrP90[s] = col[14];
      if (s < totalSteps - 1) {
        linPeakRamp = Math.max(linPeakRamp, Math.abs(linPow[s + 1] - linPow[s]));
        for (let k = 0; k < K; k++) {
          scPeakRamp = Math.max(scPeakRamp, Math.abs(pwrTraj[k][s + 1] - pwrTraj[k][s]));
        }
      }
    }

    return {
      preset,
      mod,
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
      pwrP90,
      linPeakRamp,
      scPeakRamp
    };
  }

  function renderPlayground() {
    const sim = simulatePlayground();
    const isSolar = sim.isSolar;
    const unit = isSolar ? "W m⁻²" : "m s⁻¹";
    const startHour = isSolar && pgState.nightDemo ? 15 : 8;

    // 1. Render main trajectory SVG
    const svg = document.getElementById("pgMainSvg");
    const W = 760;
    const H = 320;
    const pad = { l: 58, r: 22, t: 22, b: 36 };
    const pw = W - pad.l - pad.r;
    const ph = H - pad.t - pad.b;

    const allVals = [
      ...sim.p90,
      ...sim.linear,
      ...sim.anchors,
      ...(isSolar ? [100] : [5])
    ];
    const maxY = isSolar
      ? Math.min(1361, Math.max(300, Math.ceil(Math.max(...allVals) / 100) * 100 + 80))
      : Math.max(8, Math.ceil(Math.max(...allVals) / 2) * 2 + 2);

    const sx = (s) => pad.l + (s / 30) * pw;
    const sy = (v) => pad.t + ph - (Math.max(0, Math.min(maxY, v)) / maxY) * ph;

    const parts = [];
    // Night shading if any cosZ <= -0.02
    if (isSolar) {
      const firstNight = sim.cosArr.findIndex((c) => c <= -0.02);
      if (firstNight >= 0) {
        const nx = sx(firstNight);
        parts.push(`<rect x="${nx.toFixed(1)}" y="${pad.t}" width="${(W - pad.r - nx).toFixed(1)}" height="${ph}" fill="var(--night-bg)"/>`);
        parts.push(`<text x="${(nx + 8).toFixed(1)}" y="${pad.t + 16}" font-size="11" font-weight="700" fill="var(--teal)">Nighttime (cos θz ≤ 0): 0.00 W m⁻²</text>`);
      }
    }

    // Horizontal grid
    const ticks = 4;
    for (let i = 0; i <= ticks; i++) {
      const val = (maxY / ticks) * i;
      const y = sy(val);
      parts.push(`<line x1="${pad.l}" y1="${y.toFixed(1)}" x2="${W - pad.r}" y2="${y.toFixed(1)}" stroke="var(--border)" stroke-width="1"/>`);
      parts.push(`<text x="${pad.l - 8}" y="${(y + 4).toFixed(1)}" text-anchor="end" font-size="11" fill="var(--fg-subtle)" font-family="var(--font-mono)">${Math.round(val)}</text>`);
    }

    // Vertical hourly grid & labels
    for (let h = 0; h < 6; h++) {
      const x = sx(h * 6);
      parts.push(`<line x1="${x.toFixed(1)}" y1="${pad.t}" x2="${x.toFixed(1)}" y2="${pad.t + ph}" stroke="var(--border)" stroke-dasharray="3 3"/>`);
      const hh = String((startHour + h) % 24).padStart(2, "0");
      parts.push(`<text x="${x.toFixed(1)}" y="${H - 12}" text-anchor="middle" font-size="11" font-weight="600" fill="var(--fg-muted)" font-family="var(--font-mono)">${hh}:00</text>`);
    }

    // P10-P90 polygon
    const polyTop = sim.p90.map((v, s) => `${sx(s).toFixed(1)},${sy(v).toFixed(1)}`);
    const polyBot = sim.p10.map((v, s) => `${sx(s).toFixed(1)},${sy(v).toFixed(1)}`).reverse();
    parts.push(`<polygon points="${polyTop.concat(polyBot).join(" ")}" fill="var(--primary)" fill-opacity="0.14"/>`);

    // 16 Trajectories
    sim.trajectories.forEach((traj) => {
      const pts = traj.map((v, s) => `${sx(s).toFixed(1)},${sy(v).toFixed(1)}`).join(" ");
      parts.push(`<polyline points="${pts}" fill="none" stroke="var(--teal)" stroke-opacity="0.34" stroke-width="1.25"/>`);
    });

    // Linear B0
    const linPts = sim.linear.map((v, s) => `${sx(s).toFixed(1)},${sy(v).toFixed(1)}`).join(" ");
    parts.push(`<polyline points="${linPts}" fill="none" stroke="var(--neutral-line)" stroke-width="2.1" stroke-dasharray="6 4"/>`);

    // P50 median
    const p50Pts = sim.p50.map((v, s) => `${sx(s).toFixed(1)},${sy(v).toFixed(1)}`).join(" ");
    parts.push(`<polyline points="${p50Pts}" fill="none" stroke="var(--accent)" stroke-width="2.6"/>`);

    // Hourly Anchor Dots
    for (let h = 0; h < 6; h++) {
      const cx = sx(h * 6);
      const cy = sy(sim.anchors[h]);
      parts.push(`<circle cx="${cx.toFixed(1)}" cy="${cy.toFixed(1)}" r="4.5" fill="var(--fg)" stroke="var(--bg)" stroke-width="1.5"/>`);
    }

    // Hover marker
    if (pgState.hoverStep !== null) {
      const hs = pgState.hoverStep;
      const hx = sx(hs);
      parts.push(`<line x1="${hx.toFixed(1)}" y1="${pad.t}" x2="${hx.toFixed(1)}" y2="${pad.t + ph}" stroke="var(--primary)" stroke-width="1.4"/>`);
      parts.push(`<circle cx="${hx.toFixed(1)}" cy="${sy(sim.p50[hs]).toFixed(1)}" r="4.5" fill="var(--accent)"/>`);
    }

    // Y-axis unit label
    parts.push(`<text x="14" y="${pad.t + ph / 2}" transform="rotate(-90 14 ${pad.t + ph / 2})" text-anchor="middle" font-size="11" font-weight="700" fill="var(--fg-muted)">${isSolar ? "GHI (W m⁻²)" : "Wind Speed (m s⁻¹)"}</text>`);

    svg.innerHTML = parts.join("");

    // 2. Render downstream Power SVG
    const pSvg = document.getElementById("pgPowerSvg");
    const PH = 155;
    const ppad = { l: 58, r: 22, t: 24, b: 24 };
    const pph = PH - ppad.t - ppad.b;
    const psy = (v) => ppad.t + pph - Math.max(0, Math.min(1, v)) * pph;
    const pParts = [];

    pParts.push(`<text x="${ppad.l}" y="15" font-size="11" font-weight="700" fill="var(--fg-muted)">Downstream ${isSolar ? "Solar PV" : "100 m Hub-Height Wind"} Per-Unit Power (kW / kW nameplate)</text>`);
    [0, 0.5, 1.0].forEach((val) => {
      const y = psy(val);
      pParts.push(`<line x1="${ppad.l}" y1="${y.toFixed(1)}" x2="${W - ppad.r}" y2="${y.toFixed(1)}" stroke="var(--border)"/>`);
      pParts.push(`<text x="${ppad.l - 8}" y="${(y + 4).toFixed(1)}" text-anchor="end" font-size="10" fill="var(--fg-subtle)" font-family="var(--font-mono)">${val.toFixed(1)}</text>`);
    });
    const pTop = sim.pwrP90.map((v, s) => `${sx(s).toFixed(1)},${psy(v).toFixed(1)}`);
    const pBot = sim.pwrP10.map((v, s) => `${sx(s).toFixed(1)},${psy(v).toFixed(1)}`).reverse();
    pParts.push(`<polygon points="${pTop.concat(pBot).join(" ")}" fill="var(--teal)" fill-opacity="0.22"/>`);
    pParts.push(`<polyline points="${sim.linPow.map((v, s) => `${sx(s).toFixed(1)},${psy(v).toFixed(1)}`).join(" ")}" fill="none" stroke="var(--neutral-line)" stroke-width="1.8" stroke-dasharray="5 4"/>`);
    pParts.push(`<polyline points="${sim.pwrP50.map((v, s) => `${sx(s).toFixed(1)},${psy(v).toFixed(1)}`).join(" ")}" fill="none" stroke="var(--teal)" stroke-width="2.4"/>`);
    if (pgState.hoverStep !== null) {
      const hx = sx(pgState.hoverStep);
      pParts.push(`<line x1="${hx.toFixed(1)}" y1="${ppad.t}" x2="${hx.toFixed(1)}" y2="${ppad.t + pph}" stroke="var(--primary)" stroke-width="1.4"/>`);
    }
    pSvg.innerHTML = pParts.join("");

    // 3. Semantic Conditioning Readout & KPIs
    const semBar = document.getElementById("semanticBar");
    semBar.innerHTML = `
      <span><b>Bi-FiLM Conditioning:</b> σ-scale <code>${sim.mod.volMult.toFixed(2)}×</code> · tail <code>${sim.mod.tailMult.toFixed(2)}×</code> · active tags: <i>${sim.mod.tags.join(", ")}</i></span>
      <span style="font-family:var(--font-mono);font-size:0.75rem;">MoE Routing E1–E4: ${sim.mod.experts.map((v) => (v * 100).toFixed(0) + "%").join(" / ")}</span>
    `;

    const ratio = sim.linQ99 > 1e-6 ? sim.scQ99 / sim.linQ99 : 1;
    document.getElementById("kpiRampQ99").textContent = `${sim.scQ99.toFixed(isSolar ? 1 : 2)} ${unit}`;
    document.getElementById("kpiRampSub").textContent = `Linear: ${sim.linQ99.toFixed(isSolar ? 1 : 2)} (${ratio.toFixed(2)}× recovery)`;

    document.getElementById("kpiGuardTitle").textContent = isSolar ? "Nocturnal Leakage" : "Hourly Anchor Error";
    document.getElementById("kpiGuardVal").textContent = isSolar ? `${sim.maxNightLeak.toFixed(2)} W m⁻²` : "0.000 m s⁻¹";
    document.getElementById("kpiGuardSub").textContent = "Exact hourly endpoint lock = 0.000";

    const meanPwr = sim.pwrP50.reduce((a, b) => a + b, 0) / sim.pwrP50.length;
    const meanSpread = sim.pwrP90.reduce((a, b, i) => a + (b - sim.pwrP10[i]), 0) / sim.pwrP90.length;
    document.getElementById("kpiPowerTitle").textContent = isSolar ? "PV Power Mean (P50)" : "100m Wind Power Mean";
    document.getElementById("kpiPowerVal").textContent = `${(meanPwr * 100).toFixed(1)}% cap`;
    document.getElementById("kpiPowerSub").textContent = `Mean P10–P90 spread: ${(meanSpread * 100).toFixed(1)}%`;

    document.getElementById("kpiPowerRampVal").textContent = `${(sim.scPeakRamp * 100).toFixed(1)}% / 10m`;
    document.getElementById("kpiPowerRampSub").textContent = `Linear peak: ${(sim.linPeakRamp * 100).toFixed(1)}% / 10m`;

    // Update hover pill if active
    const pill = document.getElementById("hoverPill");
    if (pgState.hoverStep !== null) {
      const hs = pgState.hoverStep;
      const totMin = startHour * 60 + hs * 10;
      const hh = String(Math.floor(totMin / 60) % 24).padStart(2, "0");
      const mm = String(totMin % 60).padStart(2, "0");
      pill.textContent = `${hh}:${mm} · P50 ${sim.p50[hs].toFixed(isSolar ? 0 : 2)} [${sim.p10[hs].toFixed(isSolar ? 0 : 2)}–${sim.p90[hs].toFixed(isSolar ? 0 : 2)}] ${unit} · Lin ${sim.linear[hs].toFixed(isSolar ? 0 : 2)}`;
    }
  }

  function renderPresetButtons() {
    const grid = document.getElementById("presetGrid");
    grid.innerHTML = PRESETS.map(
      (p) => `
      <button type="button" class="preset-btn ${p.id === pgState.presetId ? "active" : ""}" data-preset="${p.id}">
        ${p.name}
        <small>${p.coords} · ${p.climate}</small>
      </button>`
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
    document.getElementById("anchorUnitLabel").textContent = isSolar ? "W m⁻²" : "m s⁻¹";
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
        document.getElementById("btnNightDemo").style.display = pgState.channel === "solar" ? "inline-block" : "none";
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

    // Hover handler on both SVGs
    [document.getElementById("pgMainSvg"), document.getElementById("pgPowerSvg")].forEach((el) => {
      el.addEventListener("mousemove", (ev) => {
        const rect = el.getBoundingClientRect();
        const xSvg = ((ev.clientX - rect.left) / rect.width) * 760;
        const step = Math.round(((xSvg - 58) / (760 - 58 - 22)) * 30);
        pgState.hoverStep = Math.max(0, Math.min(30, step));
        renderPlayground();
      });
      el.addEventListener("mouseleave", () => {
        pgState.hoverStep = null;
        document.getElementById("hoverPill").textContent = "Hover chart for 10-min telemetry";
        renderPlayground();
      });
    });
  }

  // =========================================================================
  // 3. L3 Interactive Benchmark Explorer (Exact Manuscript Numbers)
  // =========================================================================
  const ERA5_MODELS = [
    { model: "SphereClimate-10", macro: 0.02050, temp: 0.1242, rh: 0.4980, press: 0.1643, wind: 0.1142, ghi: 7.9112, andes: 0.03061, kalahari: 0.03379, tibet: 0.03430, se_asia: 0.02505, winner: true },
    { model: "PatchTST", macro: 0.02241, temp: 0.1532, rh: 0.5780, press: 0.1659, wind: 0.1154, ghi: 8.5636, andes: 0.03225, kalahari: 0.03747, tibet: 0.04453, se_asia: 0.02773 },
    { model: "iTransformer", macro: 0.02263, temp: 0.1543, rh: 0.5806, press: 0.1802, wind: 0.1154, ghi: 8.7413, andes: 0.03260, kalahari: 0.03746, tibet: 0.04488, se_asia: 0.02825 },
    { model: "MLP", macro: 0.02291, temp: 0.1487, rh: 0.5732, press: 0.1711, wind: 0.1139, ghi: 9.3932, andes: 0.03326, kalahari: 0.03826, tibet: 0.04299, se_asia: 0.02864 },
    { model: "TimesNet", macro: 0.02377, temp: 0.1520, rh: 0.5847, press: 0.1778, wind: 0.1152, ghi: 10.1184, andes: 0.03430, kalahari: 0.04033, tibet: 0.04559, se_asia: 0.03029 },
    { model: "DLinear", macro: 0.02384, temp: 0.1587, rh: 0.5881, press: 0.1628, wind: 0.1142, ghi: 10.1817, andes: 0.03451, kalahari: 0.04053, tibet: 0.04681, se_asia: 0.03120 },
    { model: "Cubic", macro: 0.02422, temp: 0.1580, rh: 0.6040, press: 0.1632, wind: 0.1161, ghi: 10.2787, andes: 0.03539, kalahari: 0.04110, tibet: 0.04920, se_asia: 0.03174 },
    { model: "SAITS", macro: 0.02426, temp: 0.1560, rh: 0.5966, press: 0.1949, wind: 0.1160, ghi: 10.3996, andes: 0.03511, kalahari: 0.04100, tibet: 0.04856, se_asia: 0.03143 },
    { model: "Linear", macro: 0.02764, temp: 0.1596, rh: 0.6262, press: 0.1728, wind: 0.1306, ghi: 13.1361, andes: 0.03960, kalahari: 0.04757, tibet: 0.05229, se_asia: 0.03506 }
  ];

  const STATION_COHORTS = {
    bsrn_ghi: {
      label: "BSRN Solar GHI (36 stn · 633,780 pts)",
      unit: "W m⁻²",
      rows: [
        { method: "SphereClimate-10 (RV-Cal)", mae: 39.8315, rmse: 79.7791, ramp_mae: 35.5828, crps: 29.6258, scrps: 33.5700, energy: 89.8400, q95: 194.1800, q99: 357.4000, winner: true },
        { method: "SphereClimate-10 (Global Scalar)", mae: 39.8315, rmse: 79.7791, ramp_mae: 35.5828, crps: 29.6258, scrps: 38.0743, energy: 98.4302, q95: 270.8713, q99: 492.4538 },
        { method: "Prob-B1 (Empirical Residual)", mae: 40.9074, rmse: 82.1908, ramp_mae: 35.8203, crps: 34.0375, scrps: 33.6484, energy: 93.6580, q95: 176.4815, q99: 338.2025 },
        { method: "B1 (Clear-Sky Ratio Bridge)", mae: 40.9099, rmse: 82.1949, ramp_mae: 35.8192, crps: 40.9099, scrps: null, energy: 113.5287, q95: 56.5926, q99: 91.7478 },
        { method: "DLinear", mae: 41.3572, rmse: 82.4400, ramp_mae: 36.2994, crps: 41.3572, scrps: null, energy: 114.8073, q95: 57.2263, q99: 93.0457 },
        { method: "PatchTST", mae: 41.3808, rmse: 81.7184, ramp_mae: 36.3856, crps: 41.3808, scrps: null, energy: 115.0515, q95: 56.9298, q99: 93.4336 },
        { method: "B0 (Linear Interpolation)", mae: 41.5898, rmse: 82.3689, ramp_mae: 36.0597, crps: 41.5898, scrps: null, energy: 114.0012, q95: 56.1500, q99: 90.3666 },
        { method: "B2 (Cubic Spline)", mae: 43.5108, rmse: 87.2305, ramp_mae: 36.8163, crps: 43.5108, scrps: null, energy: 116.5812, q95: 59.5551, q99: 97.4593 },
        { method: "CSDI", mae: 44.8358, rmse: 83.1066, ramp_mae: 39.3379, crps: 37.0290, scrps: 34.8724, energy: 96.0247, q95: 151.1975, q99: 306.9678 },
        { method: "SAITS", mae: 70.5533, rmse: 103.5365, ramp_mae: 52.6093, crps: 70.5533, scrps: null, energy: 166.9750, q95: 133.3636, q99: 232.3808 },
        { method: "TimesNet", mae: 135.5407, rmse: 204.5983, ramp_mae: 124.4570, crps: 135.5407, scrps: null, energy: 424.8634, q95: 444.6969, q99: 774.2575 },
        { method: "Instrumental Observation", mae: null, rmse: null, ramp_mae: null, crps: null, scrps: null, energy: null, q95: 175.1000, q99: 346.7770, obs: true }
      ]
    },
    bsrn_dni: {
      label: "BSRN Solar DNI (36 stn · 574,442 pts)",
      unit: "W m⁻²",
      rows: [
        { method: "SphereClimate-10", mae: 61.8200, rmse: 126.8344, ramp_mae: 51.2174, crps: 47.0836, scrps: 47.2519, energy: 127.1734, q95: 294.2641, q99: 520.1153, winner: true },
        { method: "PatchTST", mae: 60.9425, rmse: 122.4573, ramp_mae: 51.1356, crps: 60.9425, scrps: null, energy: 160.6283, q95: 95.4260, q99: 144.1807 },
        { method: "B0 / B1", mae: 61.3578, rmse: 122.3657, ramp_mae: 50.5782, crps: 61.3578, scrps: null, energy: 158.6681, q95: 95.1667, q99: 133.8334 },
        { method: "Prob-B1", mae: 61.4729, rmse: 122.3379, ramp_mae: 50.6427, crps: 53.7616, scrps: 52.5141, energy: 136.5773, q95: 237.3016, q99: 424.8900 },
        { method: "CSDI", mae: 63.9510, rmse: 122.3894, ramp_mae: 53.7476, crps: 55.3655, scrps: 52.5797, energy: 136.3617, q95: 174.2578, q99: 328.8773 },
        { method: "Instrumental Observation", mae: null, rmse: null, ramp_mae: null, crps: null, scrps: null, energy: null, q95: 273.2000, q99: 488.1000, obs: true }
      ]
    },
    bsrn_dhi: {
      label: "BSRN Solar DHI (36 stn · 586,543 pts)",
      unit: "W m⁻²",
      rows: [
        { method: "SphereClimate-10", mae: 22.4469, rmse: 41.3742, ramp_mae: 18.0740, crps: 18.1289, scrps: 19.0604, energy: 46.8857, q95: 74.4954, q99: 124.0699, winner: true },
        { method: "Prob-B1", mae: 22.2243, rmse: 41.4398, ramp_mae: 17.9776, crps: 18.1643, scrps: 17.9397, energy: 45.2866, q95: 74.9000, q99: 130.3167 },
        { method: "B0 / B1", mae: 22.2257, rmse: 41.4374, ramp_mae: 17.9766, crps: 22.2257, scrps: null, energy: 55.8163, q95: 30.5667, q99: 49.4167 },
        { method: "PatchTST", mae: 22.6037, rmse: 41.8143, ramp_mae: 18.2734, crps: 22.6037, scrps: null, energy: 56.7410, q95: 31.5962, q99: 53.0505 },
        { method: "CSDI", mae: 23.4963, rmse: 42.8114, ramp_mae: 19.2128, crps: 19.1864, scrps: 18.0732, energy: 44.9908, q95: 69.5348, q99: 145.7129 },
        { method: "Instrumental Observation", mae: null, rmse: null, ramp_mae: null, crps: null, scrps: null, energy: null, q95: 81.6000, q99: 151.2000, obs: true }
      ]
    },
    jma_wind: {
      label: "JMA Land Wind (22 stn · 71,680 pts)",
      unit: "m s⁻¹",
      rows: [
        { method: "SphereClimate-10", mae: 0.5062, rmse: 0.6969, ramp_mae: 0.4703, crps: 0.3668, scrps: 0.3652, energy: 0.9946, q95: 1.4026, q99: 2.2029, winner: true },
        { method: "PatchTST", mae: 0.5129, rmse: 0.7053, ramp_mae: 0.4731, crps: 0.5129, scrps: null, energy: 1.3837, q95: 0.4165, q99: 0.6914 },
        { method: "DLinear", mae: 0.5144, rmse: 0.7055, ramp_mae: 0.4750, crps: 0.5144, scrps: null, energy: 1.3883, q95: 0.4402, q99: 0.7452 },
        { method: "Prob-B1", mae: 0.5146, rmse: 0.7068, ramp_mae: 0.4728, crps: 0.3821, scrps: 0.3773, energy: 1.0115, q95: 1.2500, q99: 1.9934 },
        { method: "B0 / B1", mae: 0.5150, rmse: 0.7075, ramp_mae: 0.4730, crps: 0.5150, scrps: null, energy: 1.3829, q95: 0.4167, q99: 0.6667 },
        { method: "CSDI", mae: 0.5181, rmse: 0.7094, ramp_mae: 0.4785, crps: 0.4156, scrps: 0.3900, energy: 1.0469, q95: 1.0833, q99: 2.2401 },
        { method: "SAITS", mae: 0.5349, rmse: 0.7320, ramp_mae: 0.4924, crps: 0.5349, scrps: null, energy: 1.4395, q95: 0.6730, q99: 1.2972 },
        { method: "B2 (Cubic Spline)", mae: 0.5443, rmse: 0.7476, ramp_mae: 0.4836, crps: 0.5443, scrps: null, energy: 1.4137, q95: 0.4471, q99: 0.7292 },
        { method: "TimesNet", mae: 0.8967, rmse: 1.4459, ramp_mae: 0.9231, crps: 0.8967, scrps: null, energy: 2.9144, q95: 3.0029, q99: 5.3443 },
        { method: "Instrumental Observation", mae: null, rmse: null, ramp_mae: null, crps: null, scrps: null, energy: null, q95: 1.4000, q99: 2.2000, obs: true }
      ]
    },
    ndbc_wind: {
      label: "NDBC Ocean Wind (32 buoys ≥100 km · 1,062,218 pts)",
      unit: "m s⁻¹",
      rows: [
        { method: "SphereClimate-10 (Land–Ocean)", mae: 0.4878, rmse: 0.7123, ramp_mae: 0.4123, crps: 0.3587, scrps: 0.3589, energy: 0.8994, q95: 1.4199, q99: 2.4080, winner: true },
        { method: "B0 (Linear Interpolation)", mae: 0.4894, rmse: 0.7141, ramp_mae: 0.4126, crps: 0.4894, scrps: null, energy: 1.2138, q95: 0.4833, q99: 0.8000 },
        { method: "Prob-B1", mae: 0.4899, rmse: 0.7143, ramp_mae: 0.4128, crps: 0.3685, scrps: 0.3658, energy: 0.9081, q95: 1.4733, q99: 2.3603 },
        { method: "PatchTST", mae: 0.5046, rmse: 0.7575, ramp_mae: 0.4191, crps: 0.5046, scrps: null, energy: 1.2351, q95: 0.5089, q99: 0.8896 },
        { method: "CSDI", mae: 0.5101, rmse: 0.7334, ramp_mae: 0.4338, crps: 0.4087, scrps: 0.3850, energy: 0.9406, q95: 1.2085, q99: 2.5631 },
        { method: "Land-Only Zero-Shot Replay", mae: 0.5180, rmse: 0.7441, ramp_mae: 0.4228, crps: 0.3923, scrps: 0.4774, energy: 1.1990, q95: 2.9495, q99: 4.4967 },
        { method: "Instrumental Observation", mae: null, rmse: null, ramp_mae: null, crps: null, scrps: null, energy: null, q95: 1.3000, q99: 2.2000, obs: true }
      ]
    }
  };

  const ABLATIONS = [
    { suite: "Panel A · Window & Fusion", variant: "48h / Bi-FiLM (Selected Winner)", ghi_mae: 39.9572, ghi_crps: 29.4229, ghi_energy: 87.1103, ghi_q99: 319.6211, dni_mae: 65.5018, dhi_mae: 21.5794, wind_mae: 0.3494, winner: true },
    { suite: "Panel A · Window & Fusion", variant: "14h / Bi-FiLM (Stage 1 ref.)", ghi_mae: 40.7518, ghi_crps: 30.8292, ghi_energy: 93.6937, ghi_q99: 354.1170, dni_mae: 66.0521, dhi_mae: 21.5415, wind_mae: 0.3495 },
    { suite: "Panel A · Window & Fusion", variant: "48h / AdaLN-Zero", ghi_mae: 40.4797, ghi_crps: 29.7574, ghi_energy: 89.0956, ghi_q99: 362.2671, dni_mae: 65.1089, dhi_mae: 21.5804, wind_mae: 0.3496 },
    { suite: "Panel A · Window & Fusion", variant: "48h / Cross-Attention", ghi_mae: 40.7610, ghi_crps: 30.6939, ghi_energy: 90.2008, ghi_q99: 327.7498, dni_mae: 65.4754, dhi_mae: 21.5741, wind_mae: 0.3499 },
    { suite: "Panel B · Leave-One-Out", variant: "Full SphereClimate-10 Model", ghi_mae: 40.2302, ghi_crps: 29.8574, ghi_energy: 86.4250, ghi_q99: 249.8625, dni_mae: 65.1217, dhi_mae: 21.4239, wind_mae: 0.3501, winner: true },
    { suite: "Panel B · Leave-One-Out", variant: "w/o Clear-Sky Residual Bridge", ghi_mae: 41.1157, ghi_crps: 33.3533, ghi_energy: 95.4280, ghi_q99: 169.0356, dni_mae: 122.4361, dhi_mae: 63.8414, wind_mae: 0.3498 },
    { suite: "Panel B · Leave-One-Out", variant: "w/o 2-Step Heun Flow Head", ghi_mae: 40.2302, ghi_crps: 40.2302, ghi_energy: 114.3662, ghi_q99: 82.9000, dni_mae: 65.1217, dhi_mae: 21.4239, wind_mae: 0.3501 },
    { suite: "Panel B · Leave-One-Out", variant: "w/o Regime Variance Calibration", ghi_mae: 40.2302, ghi_crps: 29.8574, ghi_energy: 105.1438, ghi_q99: 568.9264, dni_mae: 65.1217, dhi_mae: 21.4239, wind_mae: 0.3501 },
    { suite: "Panel C · Semantic Guidance", variant: "Pure-TS + Rich-Text (Country/Relief/KG)", ghi_mae: 40.1583, ghi_crps: 29.7985, ghi_energy: 97.2275, ghi_q99: 474.6461, dni_mae: 65.1462, dhi_mae: 21.4214, wind_mae: 0.3503 },
    { suite: "Panel C · Semantic Guidance", variant: "Pure-TS (No Geo / Sea-Level)", ghi_mae: 40.2456, ghi_crps: 29.9467, ghi_energy: 96.5608, ghi_q99: 474.7695, dni_mae: 65.4224, dhi_mae: 21.4333, wind_mae: 0.3504 }
  ];

  const benchState = {
    tab: "era5",
    era5View: "global", // global | regions
    stationCohort: "bsrn_ghi",
    sortKey: null,
    sortAsc: true
  };

  function barCell(val, maxVal, digits) {
    if (val === null || val === undefined) return "—";
    const pct = Math.max(4, Math.min(100, (val / maxVal) * 100));
    return `
      <span class="bar-cell">
        <span>${val.toFixed(digits)}</span>
        <span class="inline-bar-bg"><span class="inline-bar-fill" style="width:${pct.toFixed(1)}%"></span></span>
      </span>`;
  }

  function renderBenchmarks() {
    const filterRow = document.getElementById("benchFilterRow");
    const table = document.getElementById("benchTable");
    const footnote = document.getElementById("benchFootnote");

    if (benchState.tab === "era5") {
      filterRow.innerHTML = `
        <div class="pill-group">
          <button type="button" class="pill ${benchState.era5View === "global" ? "active" : ""}" data-ev="global">5-Var Global NMAE &amp; MAE</button>
          <button type="button" class="pill ${benchState.era5View === "regions" ? "active" : ""}" data-ev="regions">4 Extreme Domains</button>
        </div>
        <span style="font-size:0.82rem;color:var(--fg-subtle);">Evaluated in strict FP32 on 58,320 blind 1° × 1° cells (420 even UTC hours/cell)</span>`;
      filterRow.querySelectorAll("[data-ev]").forEach((b) =>
        b.addEventListener("click", () => {
          benchState.era5View = b.dataset.ev;
          benchState.sortKey = null;
          renderBenchmarks();
        })
      );

      const cols =
        benchState.era5View === "global"
          ? [
              { k: "model", label: "Model", text: true },
              { k: "macro", label: "Macro NMAE", d: 5 },
              { k: "temp", label: "Temp (°C)", d: 4 },
              { k: "rh", label: "RH (%)", d: 4 },
              { k: "press", label: "Press (hPa)", d: 4 },
              { k: "wind", label: "Wind (m/s)", d: 4 },
              { k: "ghi", label: "GHI (W/m²)", d: 4 }
            ]
          : [
              { k: "model", label: "Model", text: true },
              { k: "macro", label: "Global Macro", d: 5 },
              { k: "tibet", label: "Tibetan Plateau", d: 5 },
              { k: "andes", label: "Andes", d: 5 },
              { k: "kalahari", label: "Kalahari & S. Africa", d: 5 },
              { k: "se_asia", label: "SE Asia", d: 5 }
            ];

      const rows = [...ERA5_MODELS];
      if (benchState.sortKey) {
        const k = benchState.sortKey;
        rows.sort((a, b) => (benchState.sortAsc ? 1 : -1) * (typeof a[k] === "string" ? a[k].localeCompare(b[k]) : a[k] - b[k]));
      }
      const maxes = {};
      cols.filter((c) => !c.text).forEach((c) => (maxes[c.k] = Math.max(...rows.map((r) => r[c.k]))));

      table.innerHTML = `
        <thead><tr>${cols.map((c) => `<th data-sort="${c.k}">${c.label}${benchState.sortKey === c.k ? (benchState.sortAsc ? " ▲" : " ▼") : ""}</th>`).join("")}</tr></thead>
        <tbody>${rows
          .map(
            (r) =>
              `<tr class="${r.winner ? "winner-row" : ""}">${cols
                .map((c) => (c.text ? `<td>${r[c.k]}</td>` : `<td>${barCell(r[c.k], maxes[c.k], c.d)}</td>`))
                .join("")}</tr>`
          )
          .join("")}</tbody>`;
      footnote.textContent = "Macro-NMAE is normalized by training-cell standard deviations (20.75 °C, 15.54%, 94.42 hPa, 3.73 m s⁻¹, 246.21 W m⁻²).";
    } else if (benchState.tab === "station") {
      const cohort = STATION_COHORTS[benchState.stationCohort];
      filterRow.innerHTML = `
        <div class="pill-group">
          ${Object.entries(STATION_COHORTS)
            .map(([k, v]) => `<button type="button" class="pill ${benchState.stationCohort === k ? "active" : ""}" data-cohort="${k}">${v.label.split(" (")[0]}</button>`)
            .join("")}
        </div>
        <span style="font-size:0.82rem;color:var(--fg-subtle);">${cohort.label} · ${cohort.unit}</span>`;
      filterRow.querySelectorAll("[data-cohort]").forEach((b) =>
        b.addEventListener("click", () => {
          benchState.stationCohort = b.dataset.cohort;
          benchState.sortKey = null;
          renderBenchmarks();
        })
      );

      const cols = [
        { k: "method", label: "Method / Paradigm", text: true },
        { k: "mae", label: "MAE", d: 4 },
        { k: "rmse", label: "RMSE", d: 4 },
        { k: "ramp_mae", label: "Ramp MAE", d: 4 },
        { k: "crps", label: "CRPS", d: 4 },
        { k: "scrps", label: "Samp. CRPS", d: 4 },
        { k: "energy", label: "Energy", d: 4 },
        { k: "q95", label: "Ramp Q95", d: 4 },
        { k: "q99", label: "Ramp Q99", d: 4 }
      ];
      const obsRows = cohort.rows.filter((r) => r.obs);
      const modelRows = cohort.rows.filter((r) => !r.obs);
      if (benchState.sortKey) {
        const k = benchState.sortKey;
        modelRows.sort((a, b) => {
          if (typeof a[k] === "string") return (benchState.sortAsc ? 1 : -1) * a[k].localeCompare(b[k]);
          const av = a[k] ?? 1e9;
          const bv = b[k] ?? 1e9;
          return (benchState.sortAsc ? 1 : -1) * (av - bv);
        });
      }
      const allRows = [...modelRows, ...obsRows];
      const maxes = {};
      cols.filter((c) => !c.text).forEach((c) => {
        const vals = allRows.map((r) => r[c.k]).filter((v) => v !== null && v !== undefined);
        maxes[c.k] = vals.length ? Math.max(...vals) : 1;
      });

      table.innerHTML = `
        <thead><tr>${cols.map((c) => `<th data-sort="${c.k}">${c.label}${benchState.sortKey === c.k ? (benchState.sortAsc ? " ▲" : " ▼") : ""}</th>`).join("")}</tr></thead>
        <tbody>${allRows
          .map(
            (r) =>
              `<tr class="${r.winner ? "winner-row" : r.obs ? "obs-row" : ""}">${cols
                .map((c) => (c.text ? `<td>${r[c.k]}</td>` : `<td>${barCell(r[c.k], maxes[c.k], c.d)}</td>`))
                .join("")}</tr>`
          )
          .join("")}</tbody>`;
      footnote.textContent = "All methods share identical target support hashes, FP32 precision, and physical projection bounds. Probabilistic trajectories draw K = 16 realizations.";
    } else {
      filterRow.innerHTML = `<span style="font-size:0.84rem;color:var(--fg-muted);">Development-fold ablations (Panel A/B/C) evaluated in strict FP32 on identical target support hashes.</span>`;
      const cols = [
        { k: "suite", label: "Ablation Suite", text: true },
        { k: "variant", label: "Configuration / Variant", text: true },
        { k: "ghi_mae", label: "GHI MAE", d: 4 },
        { k: "ghi_crps", label: "GHI CRPS", d: 4 },
        { k: "ghi_energy", label: "GHI Energy", d: 4 },
        { k: "ghi_q99", label: "GHI Q99", d: 2 },
        { k: "dni_mae", label: "DNI MAE", d: 4 },
        { k: "dhi_mae", label: "DHI MAE", d: 4 },
        { k: "wind_mae", label: "Wind MAE", d: 4 }
      ];
      table.innerHTML = `
        <thead><tr>${cols.map((c) => `<th>${c.label}</th>`).join("")}</tr></thead>
        <tbody>${ABLATIONS.map(
          (r) =>
            `<tr class="${r.winner ? "winner-row" : ""}">${cols
              .map((c) => `<td>${c.text ? r[c.k] : r[c.k].toFixed(c.d)}</td>`)
              .join("")}</tr>`
        ).join("")}</tbody>`;
      footnote.textContent = "Across 27,040 complete station-days (15,954 PV + 11,086 wind), SphereClimate-10 raises daily PICP90 from 0.0%–3.4% (B0) to 68.3%–77.7% (PV) and 45.0%–63.9% (Wind).";
    }

    table.querySelectorAll("th[data-sort]").forEach((th) => {
      th.addEventListener("click", () => {
        const k = th.dataset.sort;
        if (benchState.sortKey === k) benchState.sortAsc = !benchState.sortAsc;
        else {
          benchState.sortKey = k;
          benchState.sortAsc = true;
        }
        renderBenchmarks();
      });
    });
  }

  function initBenchmarks() {
    document.querySelectorAll("[data-bench-tab]").forEach((btn) => {
      btn.addEventListener("click", () => {
        benchState.tab = btn.dataset.benchTab;
        benchState.sortKey = null;
        document.querySelectorAll("[data-bench-tab]").forEach((b) => b.classList.toggle("active", b === btn));
        renderBenchmarks();
      });
    });
    renderBenchmarks();
  }

  // =========================================================================
  // 4. L4 Figure Gallery & Lightbox
  // =========================================================================
  const FIGURES = [
    {
      tag: "Figure 1 · Framework",
      title: "GlobalMet-10-Obs, SphereClimate-10 & GlobalMet-10-Rec Pipeline",
      src: "assets/figs/fig1_framework.png",
      caption: "Five-stage architecture uniting 477-station CF-1.8 curation, frozen BGE-M3 Bi-FiLM + icosahedral spherical GNN conditioning, analytical clear-sky Brownian bridge + 2-step Heun flow, 14-parameter RV-Cal, and 64,800-cell NOAA GFS operational downscaling."
    },
    {
      tag: "Figure 2 · Global Spatial Generalization",
      title: "2020 ARCO-ERA5 58,320-Cell Blind Grid Coverage (NMAE 0.02050)",
      src: "assets/figs/fig2_locked.png",
      caption: "Global Robinson map, zonal/meridional profiles, extreme-region zoom-ins (Andes, Kalahari, Tibetan Plateau, SE Asia), and physical-unit MAE ridgeline distributions across 58,320 held-out 1° × 1° cells."
    },
    {
      tag: "Figure 3 · 9-Model Benchmark",
      title: "Nine-Model Global Spatial Leaderboard & Per-Variable Error Distributions",
      src: "assets/figs/fig3_locked.png",
      caption: "Direct comparison of Linear (0.02764), Cubic (0.02422), MLP (0.02291), DLinear (0.02384), PatchTST (0.02241), TimesNet (0.02377), iTransformer (0.02263), SAITS (0.02426), and SphereClimate-10 (#1, 0.02050)."
    },
    {
      tag: "Figure 4 · Renewable Energy Ramps",
      title: "Global 10-Minute Solar PV & Wind Power Ramping & Yield Geography",
      src: "assets/figs/fig4_locked.png",
      caption: "Global 64,800-cell 10-minute PV and 100 m wind power ramp Q95/Q99, capacity factor, and daily specific yield derived from the 96-hour GlobalMet-10-Rec operational archive."
    },
    {
      tag: "Figure 5 · Native 10-Min Blind Stations",
      title: "200,000-Point Native 10-Min Scatter, 477-Station Network & Spread Maps",
      src: "assets/figs/fig5_locked.png",
      caption: "Polar radar Energy Score (+16.0% to +28.1%) & MAE gains, 40,000-point hexbin scatter plots (BSRN GHI/DNI/DHI, JMA wind, NDBC buoys), residual histograms, and global 477-station coverage."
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
    const grid = document.getElementById("figGrid");
    grid.innerHTML = FIGURES.map(
      (f, idx) => `
      <article class="fig-card" data-fig="${idx}" tabindex="0" role="button" aria-label="Zoom ${f.title}">
        <img class="fig-thumb" src="${f.src}" alt="${f.title}" loading="lazy" />
        <div class="fig-body">
          <div class="fig-tag">${f.tag}</div>
          <h3 class="fig-title">${f.title}</h3>
          <p class="fig-cap">${f.caption}</p>
        </div>
      </article>`
    ).join("");

    grid.querySelectorAll(".fig-card").forEach((card) => {
      const idx = Number(card.dataset.fig);
      card.addEventListener("click", () => openLightbox(idx));
      card.addEventListener("keydown", (e) => {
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
  // 5. L5 Copy Buttons & Init
  // =========================================================================
  function initCopyButtons() {
    const bib = document.getElementById("bibtexCode").textContent;
    const qs = document.getElementById("quickstartCode").textContent;
    document.getElementById("copyBibtex").addEventListener("click", () => copyText(bib, "BibTeX"));
    document.getElementById("heroCopyBibtex").addEventListener("click", () => copyText(bib, "BibTeX"));
    document.getElementById("copyQuickstart").addEventListener("click", () => copyText(qs, "Quickstart"));
  }

  // =========================================================================
  // 2.5 Historical Extreme-Weather Multi-Model Comparison Showcase (#cases)
  // =========================================================================
  const CASE_STUDIES = {
    bsrn_plunge: {
      type: "timeseries",
      title: "BSRN Broken-Cloud Solar Plunge (>300 W m⁻² 10-Min Drop) + Sunset Zeroing",
      unit: "W m⁻²",
      yMax: 1080,
      nightStartStep: 24,
      labels: ["14:00", "15:00", "16:00", "17:00", "18:00", "19:00"],
      note: "Observed BSRN 36-station GHI 10-min ramp Q99 = 346.78 W m⁻². Linear (90.37, -73.9%) and PatchTST (93.43) erase extreme plunges; TimesNet overshoots (Q99 = 774.26 W m⁻², MAE = 135.54) and rings at night; SphereClimate-10 (RV-Cal) recovers Q99 = 357.40 (+3.1%) with 0.00 W m⁻² nocturnal leakage and Energy Score 89.84.",
      series: [
        {
          id: "obs",
          name: "Observed Truth",
          color: "var(--fg)",
          width: 2.6,
          dash: "",
          deltaText: "Reference Q99",
          deltaKind: "",
          metrics: "Q99: 346.78 · Night leak: 0.00",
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
          name: "SphereClimate-10 (RV-Cal)",
          color: "#dc2626",
          width: 2.8,
          dash: "",
          deltaText: "+3.1% Q99 · #1",
          deltaKind: "good",
          metrics: "Q99: 357.40 · MAE: 39.83 · ES: 89.84 · Night: 0.00",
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
          name: "Linear (B0)",
          color: "#64748b",
          width: 2.1,
          dash: "6 4",
          deltaText: "-73.9% Q99",
          deltaKind: "bad",
          metrics: "Q99: 90.37 · MAE: 41.59 · ES: 114.00",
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
          color: "#2563eb",
          width: 2.0,
          dash: "",
          deltaText: "-73.1% Q99",
          deltaKind: "bad",
          metrics: "Q99: 93.43 · MAE: 41.38 · ES: 115.05",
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
          width: 2.0,
          dash: "3 3",
          deltaText: "-11.5% Q99",
          deltaKind: "",
          metrics: "Q99: 306.97 · MAE: 44.84 · ES: 96.02",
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
          width: 1.9,
          dash: "",
          deltaText: "+123% Q99 overshoot",
          deltaKind: "bad",
          metrics: "Q99: 774.26 · MAE: 135.54 · ES: 424.86",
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
      title: "JMA Land Wind-Gust Ramp Across 2–10 m s⁻¹ Cubic Turbine Power Zone",
      unit: "m s⁻¹",
      yMax: 12.5,
      turbineBand: [2.0, 10.0],
      labels: ["06:00", "07:00", "08:00", "09:00", "10:00", "11:00"],
      note: "Observed JMA 22-station land wind 10-min ramp Q99 = 2.2000 m s⁻¹. Deterministic methods collapse (Linear 0.6667, -69.7%; PatchTST 0.6914); SAITS recovers partial variance (1.2972) with higher MAE (0.5349); SphereClimate-10 matches observed Q99 within 0.13% (2.2029 m s⁻¹) while ranking #1 in MAE (0.5062) and Energy Score (0.9946).",
      series: [
        {
          id: "obs",
          name: "Observed Truth",
          color: "var(--fg)",
          width: 2.6,
          dash: "",
          deltaText: "Reference Q99",
          deltaKind: "",
          metrics: "Q99: 2.2000 m/s · Q95: 1.4000 m/s",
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
          color: "#dc2626",
          width: 2.8,
          dash: "",
          deltaText: "0.13% Q99 err · #1",
          deltaKind: "good",
          metrics: "Q99: 2.2029 · MAE: 0.5062 · ES: 0.9946",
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
          name: "Linear (B0)",
          color: "#64748b",
          width: 2.1,
          dash: "6 4",
          deltaText: "-69.7% Q99",
          deltaKind: "bad",
          metrics: "Q99: 0.6667 · MAE: 0.5150 · ES: 1.3829",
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
          color: "#2563eb",
          width: 2.0,
          dash: "",
          deltaText: "-68.6% Q99",
          deltaKind: "bad",
          metrics: "Q99: 0.6914 · MAE: 0.5129 · ES: 1.3837",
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
          width: 2.0,
          dash: "4 2",
          deltaText: "-41.0% Q99",
          deltaKind: "",
          metrics: "Q99: 1.2972 · MAE: 0.5349 · ES: 1.4395",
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
      title: "Tibetan Plateau & 4 Extreme Domains (58,320 Blind Cells) + North Atlantic Buoy Transfer",
      note: "Left: 2020 ARCO-ERA5 58,320-cell blind NMAE across four extreme topographic/climatic regions (Tibetan Plateau -34.4% vs Linear: 0.03430 vs 0.05229). Right: 32-buoy NDBC open-ocean wind transfer (≥100 km spatial block), where Land-Only Zero-Shot overshoots Q99 to 4.50 m s⁻¹ while Land–Ocean SphereClimate-10 ranks #1 in MAE (0.4878) and Energy Score (0.8994).",
      domains: ["Tibetan Plateau", "Kalahari", "Andes", "SE Asia"],
      era5Series: [
        { id: "sc10", name: "SphereClimate-10", color: "#dc2626", vals: [0.03430, 0.03379, 0.03061, 0.02505], deltaText: "#1 All 4 Domains", deltaKind: "good", metrics: "Global: 0.02050 · Tibet: 0.03430 · Andes: 0.03061" },
        { id: "patchtst", name: "PatchTST", color: "#2563eb", vals: [0.04453, 0.03747, 0.03225, 0.02773], deltaText: "+29.8% Tibet err", deltaKind: "", metrics: "Global: 0.02241 · Tibet: 0.04453 · Andes: 0.03225" },
        { id: "itransformer", name: "iTransformer", color: "#0284c7", vals: [0.04488, 0.03746, 0.03260, 0.02825], deltaText: "+30.9% Tibet err", deltaKind: "", metrics: "Global: 0.02263 · Tibet: 0.04488 · Kalahari: 0.03746" },
        { id: "saits", name: "SAITS", color: "#7c3aed", vals: [0.04856, 0.04100, 0.03511, 0.03143], deltaText: "+41.6% Tibet err", deltaKind: "bad", metrics: "Global: 0.02426 · Tibet: 0.04856 · SE Asia: 0.03143" },
        { id: "linear", name: "Linear (B0)", color: "#64748b", vals: [0.05229, 0.04757, 0.03960, 0.03506], deltaText: "+52.5% Tibet err", deltaKind: "bad", metrics: "Global: 0.02764 · Tibet: 0.05229 · Kalahari: 0.04757" }
      ],
      ndbcBars: [
        { id: "sc10", name: "SphereClimate-10 (Land–Ocean)", mae: 0.4878, energy: 0.8994, q99: 2.4080, color: "#dc2626" },
        { id: "linear", name: "Linear (B0)", mae: 0.4894, energy: 1.2138, q99: 0.8000, color: "#64748b" },
        { id: "patchtst", name: "PatchTST", mae: 0.5046, energy: 1.2351, q99: 0.8896, color: "#2563eb" },
        { id: "csdi", name: "CSDI", mae: 0.5101, energy: 0.9406, q99: 2.5631, color: "#0d9488" },
        { id: "zeroshot", name: "Land-Only Zero-Shot", mae: 0.5180, energy: 1.1990, q99: 4.4967, color: "#475569" }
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
      itransformer: true,
      zeroshot: true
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
    const badgesEl = document.getElementById("caseBadges");
    const noteEl = document.getElementById("caseSummaryNote");
    const hoverPill = document.getElementById("caseHoverPill");
    noteEl.textContent = c.note;

    const W = 920;
    const H = 340;
    const parts = [];

    if (c.type === "timeseries") {
      const pad = { l: 60, r: 24, t: 32, b: 36 };
      const pw = W - pad.l - pad.r;
      const ph = H - pad.t - pad.b;
      const sx = (s) => pad.l + (s / 30) * pw;
      const sy = (v) => pad.t + ph - (Math.max(0, Math.min(c.yMax, v)) / c.yMax) * ph;

      parts.push(`<text x="${pad.l}" y="20" font-size="12" font-weight="700" fill="var(--fg)">${c.title}</text>`);

      if (c.nightStartStep !== undefined) {
        const nx = sx(c.nightStartStep);
        parts.push(`<rect x="${nx.toFixed(1)}" y="${pad.t}" width="${(W - pad.r - nx).toFixed(1)}" height="${ph}" fill="var(--night-bg)"/>`);
        parts.push(`<text x="${(nx + 8).toFixed(1)}" y="${pad.t + 18}" font-size="11" font-weight="700" fill="var(--teal)">Night (cos θz ≤ 0): 0.00 W m⁻²</text>`);
      }
      if (c.turbineBand) {
        const yTop = sy(c.turbineBand[1]);
        const yBot = sy(c.turbineBand[0]);
        parts.push(`<rect x="${pad.l}" y="${yTop.toFixed(1)}" width="${pw}" height="${(yBot - yTop).toFixed(1)}" fill="var(--primary)" fill-opacity="0.06"/>`);
        parts.push(`<text x="${W - pad.r - 6}" y="${(yTop + 16).toFixed(1)}" text-anchor="end" font-size="11" font-weight="700" fill="var(--primary)">2–10 m s⁻¹ Cubic Power Zone</text>`);
      }

      for (let i = 0; i <= 4; i++) {
        const val = (c.yMax / 4) * i;
        const y = sy(val);
        parts.push(`<line x1="${pad.l}" y1="${y.toFixed(1)}" x2="${W - pad.r}" y2="${y.toFixed(1)}" stroke="var(--border)"/>`);
        parts.push(`<text x="${pad.l - 8}" y="${(y + 4).toFixed(1)}" text-anchor="end" font-size="11" fill="var(--fg-subtle)" font-family="var(--font-mono)">${c.yMax > 50 ? Math.round(val) : val.toFixed(1)}</text>`);
      }
      c.labels.forEach((lbl, h) => {
        const x = sx(h * 6);
        parts.push(`<line x1="${x.toFixed(1)}" y1="${pad.t}" x2="${x.toFixed(1)}" y2="${pad.t + ph}" stroke="var(--border)" stroke-dasharray="3 3"/>`);
        parts.push(`<text x="${x.toFixed(1)}" y="${H - 12}" text-anchor="middle" font-size="11" font-weight="600" fill="var(--fg-muted)" font-family="var(--font-mono)">${lbl}</text>`);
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
        parts.push(`<circle cx="${cx.toFixed(1)}" cy="${cy.toFixed(1)}" r="4.5" fill="var(--fg)" stroke="var(--bg)" stroke-width="1.5"/>`);
      }

      if (caseState.hoverIdx !== null) {
        const hx = sx(caseState.hoverIdx);
        parts.push(`<line x1="${hx.toFixed(1)}" y1="${pad.t}" x2="${hx.toFixed(1)}" y2="${pad.t + ph}" stroke="var(--primary)" stroke-width="1.4"/>`);
        activeSeries.forEach((s) => {
          parts.push(`<circle cx="${hx.toFixed(1)}" cy="${sy(s.pts[caseState.hoverIdx]).toFixed(1)}" r="4" fill="${s.color}" stroke="var(--bg)" stroke-width="1.2"/>`);
        });
        const baseHour = c.labels[0].startsWith("14") ? 14 : 6;
        const totMin = baseHour * 60 + caseState.hoverIdx * 10;
        const hh = String(Math.floor(totMin / 60)).padStart(2, "0");
        const mm = String(totMin % 60).padStart(2, "0");
        const dec = c.yMax > 50 ? 0 : 2;
        hoverPill.textContent = `${hh}:${mm} · ` + activeSeries.map((s) => `${s.name.split(" ")[0]} ${s.pts[caseState.hoverIdx].toFixed(dec)}`).join(" | ");
      } else {
        hoverPill.textContent = "Toggle models or hover chart for 10-min values";
      }

      badgesEl.innerHTML = activeSeries
        .map(
          (s) => `
          <div class="case-badge" style="border-left-color:${s.color};">
            <div class="case-badge-head">
              <span>${s.name}</span>
              <span class="case-delta ${s.deltaKind}">${s.deltaText}</span>
            </div>
            <div class="case-badge-metrics">${s.metrics}</div>
          </div>`
        )
        .join("");
    } else {
      parts.push(`<text x="52" y="20" font-size="12" font-weight="700" fill="var(--fg)">ARCO-ERA5 58,320 Blind-Cell NMAE Across 4 Extreme Regions</text>`);
      parts.push(`<text x="545" y="20" font-size="12" font-weight="700" fill="var(--fg)">NDBC Ocean Buoy Transfer (≥100 km) Energy Score</text>`);

      const L = { x0: 52, x1: 500, y0: 40, y1: 292 };
      const maxNmae = 0.056;
      const ly = (v) => L.y1 - (v / maxNmae) * (L.y1 - L.y0);
      [0, 0.02, 0.04, 0.055].forEach((val) => {
        const y = ly(val);
        parts.push(`<line x1="${L.x0}" y1="${y.toFixed(1)}" x2="${L.x1}" y2="${y.toFixed(1)}" stroke="var(--border)"/>`);
        parts.push(`<text x="${L.x0 - 6}" y="${(y + 4).toFixed(1)}" text-anchor="end" font-size="10" fill="var(--fg-subtle)" font-family="var(--font-mono)">${val.toFixed(3)}</text>`);
      });

      const activeEra5 = c.era5Series.filter((s) => caseState.enabled[s.id] !== false);
      const grpW = (L.x1 - L.x0) / c.domains.length;
      const barW = activeEra5.length ? Math.min(18, (grpW - 18) / activeEra5.length) : 14;
      c.domains.forEach((dom, dIdx) => {
        const gx = L.x0 + dIdx * grpW + grpW / 2;
        const startX = gx - (activeEra5.length * (barW + 2)) / 2;
        activeEra5.forEach((m, mIdx) => {
          const v = m.vals[dIdx];
          const bx = startX + mIdx * (barW + 2);
          const by = ly(v);
          const bh = L.y1 - by;
          parts.push(`<rect x="${bx.toFixed(1)}" y="${by.toFixed(1)}" width="${barW.toFixed(1)}" height="${bh.toFixed(1)}" rx="2" fill="${m.color}"/>`);
        });
        parts.push(`<text x="${gx.toFixed(1)}" y="${L.y1 + 18}" text-anchor="middle" font-size="11" font-weight="600" fill="var(--fg-muted)">${dom}</text>`);
      });

      const R = { x0: 545, x1: 890, y0: 46, y1: 292 };
      const maxEs = 1.4;
      c.ndbcBars.forEach((b, idx) => {
        const y = R.y0 + idx * 48;
        const w = (b.energy / maxEs) * 195;
        parts.push(`<text x="${R.x0}" y="${y + 12}" font-size="11" font-weight="600" fill="var(--fg)">${b.name}</text>`);
        parts.push(`<rect x="${R.x0}" y="${y + 18}" width="${w.toFixed(1)}" height="14" rx="3" fill="${b.color}"/>`);
        parts.push(`<text x="${(R.x0 + w + 8).toFixed(1)}" y="${y + 29}" font-size="10.5" font-weight="700" fill="var(--fg-muted)" font-family="var(--font-mono)">ES ${b.energy.toFixed(4)} · Q99 ${b.q99.toFixed(2)}</text>`);
      });

      hoverPill.textContent = "Tibetan Plateau: SphereClimate-10 0.03430 vs Linear 0.05229 (-34.4%)";
      badgesEl.innerHTML = activeEra5
        .map(
          (m) => `
          <div class="case-badge" style="border-left-color:${m.color};">
            <div class="case-badge-head">
              <span>${m.name}</span>
              <span class="case-delta ${m.deltaKind}">${m.deltaText}</span>
            </div>
            <div class="case-badge-metrics">${m.metrics}</div>
          </div>`
        )
        .join("");
    }

    svg.innerHTML = parts.join("");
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
      const step = Math.round(((xSvg - 60) / (920 - 60 - 24)) * 30);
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

  initPlayground();
  initCases();
  initBenchmarks();
  initGallery();
  initCopyButtons();
})();
