#!/usr/bin/env python3
"""Generate the four pure-CSS @keyframes / static SVGs for SphereClimate-10.

Design guarantees (per github-and-website-craft.md):
1. Single CSS clock (`Timeline`) per animated SVG — zero SMIL (`<animate>`), zero `<script>`.
2. Light/dark adaptive via `:root` and `@media (prefers-color-scheme: dark)` CSS variables.
3. Colorblind-safe palette (cobalt blue, vermilion/crimson, teal, neutral slate).
4. All numbers trace directly to `main.tex` and `global_2020_9models_nmae_summary.json`.
"""
from __future__ import annotations

from pathlib import Path
import xml.etree.ElementTree as ET


ASSETS_DIR = Path(__file__).resolve().parent / "docs" / "assets"


class Timeline:
    """Compile all animation keyframes onto one shared cycle duration."""

    def __init__(self, cycle_s: float, prefix: str) -> None:
        self.cycle_s = cycle_s
        self.prefix = prefix
        self.rules: list[str] = []

    def fade_window(self, name: str, start: float, end: float, peak: float = 1.0, base: float = 0.28) -> str:
        anim = f"{self.prefix}-{name}"
        s0 = max(0.0, start - 2.0)
        e0 = min(100.0, end + 2.0)
        self.rules.append(
            f"@keyframes {anim} {{"
            f"0%, {s0:.2f}% {{ opacity: {base:.2f}; }}"
            f"{start:.2f}%, {end:.2f}% {{ opacity: {peak:.2f}; }}"
            f"{e0:.2f}%, 100% {{ opacity: {base:.2f}; }}"
            f"}}"
        )
        return f"animation: {anim} {self.cycle_s:.1f}s linear infinite;"

    def stroke_draw(self, name: str, length: float, start: float, end: float, hold_end: float = 92.0) -> str:
        anim = f"{self.prefix}-{name}"
        self.rules.append(
            f"@keyframes {anim} {{"
            f"0%, {start:.2f}% {{ stroke-dashoffset: {length:.1f}; opacity: 0.0; }}"
            f"{start + 1.5:.2f}% {{ opacity: 1.0; }}"
            f"{end:.2f}%, {hold_end:.2f}% {{ stroke-dashoffset: 0; opacity: 1.0; }}"
            f"97%, 100% {{ stroke-dashoffset: 0; opacity: 0.0; }}"
            f"}}"
        )
        return (
            f"stroke-dasharray: {length:.1f}; stroke-dashoffset: {length:.1f}; "
            f"animation: {anim} {self.cycle_s:.1f}s ease-out infinite;"
        )

    def translate_x(self, name: str, x0: float, x1: float, start: float, end: float) -> str:
        anim = f"{self.prefix}-{name}"
        dx = x1 - x0
        self.rules.append(
            f"@keyframes {anim} {{"
            f"0%, {start:.2f}% {{ transform: translateX(0px); opacity: 0.0; }}"
            f"{start + 2.0:.2f}% {{ opacity: 1.0; }}"
            f"{end:.2f}% {{ transform: translateX({dx:.1f}px); opacity: 1.0; }}"
            f"{min(99.0, end + 4.0):.2f}%, 100% {{ transform: translateX({dx:.1f}px); opacity: 0.0; }}"
            f"}}"
        )
        return f"animation: {anim} {self.cycle_s:.1f}s linear infinite;"

    def bar_grow(self, name: str, start: float, end: float, hold_end: float = 92.0) -> str:
        anim = f"{self.prefix}-{name}"
        self.rules.append(
            f"@keyframes {anim} {{"
            f"0%, {start:.2f}% {{ transform: scaleX(0.02); opacity: 0.25; }}"
            f"{end:.2f}%, {hold_end:.2f}% {{ transform: scaleX(1); opacity: 1; }}"
            f"97%, 100% {{ transform: scaleX(0.02); opacity: 0.25; }}"
            f"}}"
        )
        return f"transform-box: fill-box; transform-origin: left center; animation: {anim} {self.cycle_s:.1f}s ease-out infinite;"

    def bar_grow_up(self, name: str, start: float, end: float, hold_end: float = 92.0) -> str:
        anim = f"{self.prefix}-{name}"
        self.rules.append(
            f"@keyframes {anim} {{"
            f"0%, {start:.2f}% {{ transform: scaleY(0.02); opacity: 0.25; }}"
            f"{end:.2f}%, {hold_end:.2f}% {{ transform: scaleY(1); opacity: 1; }}"
            f"97%, 100% {{ transform: scaleY(0.02); opacity: 0.25; }}"
            f"}}"
        )
        return f"transform-box: fill-box; transform-origin: center bottom; animation: {anim} {self.cycle_s:.1f}s ease-out infinite;"

    def pulse(self, name: str, start: float, end: float) -> str:
        anim = f"{self.prefix}-{name}"
        mid = 0.5 * (start + end)
        self.rules.append(
            f"@keyframes {anim} {{"
            f"0%, {start:.2f}% {{ stroke-width: 1.5; opacity: 0.45; }}"
            f"{mid:.2f}% {{ stroke-width: 2.8; opacity: 1.0; }}"
            f"{end:.2f}%, 100% {{ stroke-width: 1.5; opacity: 0.45; }}"
            f"}}"
        )
        return f"animation: {anim} {self.cycle_s:.1f}s ease-in-out infinite;"


BASE_THEME_CSS = """
:root {
  --bg: #ffffff;
  --card: #f8fafc;
  --card-2: #f1f5f9;
  --border: #cbd5e1;
  --fg: #0f172a;
  --muted: #475569;
  --subtle: #64748b;
  --grid: #e2e8f0;
  --primary: #1d4ed8;
  --primary-soft: rgba(29, 78, 216, 0.14);
  --accent: #dc2626;
  --accent-soft: rgba(220, 38, 38, 0.14);
  --teal: #0f766e;
  --teal-soft: rgba(15, 118, 110, 0.14);
  --amber: #b45309;
  --other: #94a3b8;
  --night: #e2e8f0;
}
@media (prefers-color-scheme: dark) {
  :root {
    --bg: #0d1117;
    --card: #161b22;
    --card-2: #1f2937;
    --border: #30363d;
    --fg: #f0f6fc;
    --muted: #9ca3af;
    --subtle: #8b949e;
    --grid: #21262d;
    --primary: #60a5fa;
    --primary-soft: rgba(96, 165, 250, 0.18);
    --accent: #f87171;
    --accent-soft: rgba(248, 113, 113, 0.18);
    --teal: #2dd4bf;
    --teal-soft: rgba(45, 212, 191, 0.16);
    --amber: #fbbf24;
    --other: #6e7681;
    --night: #1f242d;
  }
}
text {
  font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Helvetica, Arial, sans-serif;
  fill: var(--fg);
}
.muted { fill: var(--muted); }
.subtle { fill: var(--subtle); }
.title { font-size: 16px; font-weight: 700; letter-spacing: -0.01em; }
.subtitle { font-size: 11.5px; fill: var(--muted); }
.h3 { font-size: 13px; font-weight: 700; }
.label { font-size: 11px; font-weight: 600; }
.small { font-size: 10px; fill: var(--muted); }
.mono { font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace; }
"""


def svg_wrap(width: int, height: int, css: str, body: str, desc: str) -> str:
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" '
        f'width="100%" role="img" aria-label="{desc}">\n'
        f"<title>{desc}</title>\n"
        f"<style>\n{BASE_THEME_CSS}\n{css}\n</style>\n"
        f'<rect x="0" y="0" width="{width}" height="{height}" rx="14" fill="var(--bg)" stroke="var(--border)" stroke-width="1"/>\n'
        f"{body}\n"
        f"</svg>\n"
    )


def build_overview_svg() -> str:
    tl = Timeline(12.0, "ov")
    s1_anim = tl.fade_window("s1", 2, 24, peak=1.0, base=0.55)
    s2_anim = tl.fade_window("s2", 25, 48, peak=1.0, base=0.55)
    s3_anim = tl.fade_window("s3", 49, 72, peak=1.0, base=0.55)
    s4_anim = tl.fade_window("s4", 73, 94, peak=1.0, base=0.55)
    flow_1 = tl.translate_x("f1", 215, 255, 16, 28)
    flow_2 = tl.translate_x("f2", 470, 510, 40, 52)
    flow_3 = tl.translate_x("f3", 735, 775, 64, 76)
    traj_a = tl.stroke_draw("ta", 190, 74, 88)
    traj_b = tl.stroke_draw("tb", 190, 76, 90)
    traj_c = tl.stroke_draw("tc", 190, 78, 91)
    pulse_b = tl.pulse("pb", 50, 72)

    css = "\n".join(tl.rules) + f"""
.s1 {{ {s1_anim} }}
.s2 {{ {s2_anim} }}
.s3 {{ {s3_anim} }}
.s4 {{ {s4_anim} }}
.f1 {{ {flow_1} }}
.f2 {{ {flow_2} }}
.f3 {{ {flow_3} }}
.ta {{ {traj_a} }}
.tb {{ {traj_b} }}
.tc {{ {traj_c} }}
.pb {{ {pulse_b} }}
"""

    body = """
  <text x="24" y="30" class="title">SphereClimate-10: Closed-Loop Spherical Physics-Informed 10-Minute Generative Downscaling</text>
  <text x="24" y="48" class="subtitle">Zero target leakage: non-hourly slots masked prior to inference · Exact hourly conservation · 0.00 W m⁻² nocturnal leakage · 16 coherent trajectories / hour</text>

  <!-- Stage 1 -->
  <g class="s1">
    <rect x="24" y="68" width="190" height="218" rx="10" fill="var(--card)" stroke="var(--primary)" stroke-width="1.5"/>
    <rect x="34" y="78" width="56" height="18" rx="4" fill="var(--primary-soft)"/>
    <text x="62" y="90" text-anchor="middle" class="small" style="fill:var(--primary);font-weight:700;">STAGE 1</text>
    <text x="34" y="114" class="h3">Hourly Anchors</text>
    <text x="34" y="130" class="small">60-min inputs (14h–48h)</text>
    <line x1="38" y1="215" x2="200" y2="215" stroke="var(--border)" stroke-width="1"/>
    <circle cx="46" cy="185" r="4.5" fill="var(--primary)"/>
    <circle cx="96" cy="162" r="4.5" fill="var(--primary)"/>
    <circle cx="146" cy="196" r="4.5" fill="var(--primary)"/>
    <circle cx="192" cy="170" r="4.5" fill="var(--primary)"/>
    <rect x="104" y="152" width="34" height="60" rx="4" fill="var(--accent-soft)" stroke="var(--accent)" stroke-dasharray="3 2"/>
    <text x="121" y="229" text-anchor="middle" class="small" style="fill:var(--accent);font-weight:600;">5 masked slots</text>
    <text x="34" y="252" class="small">477 stations · ERA5 · GFS</text>
    <text x="34" y="268" class="small mono">10, 20, 30, 40, 50 min = 0</text>
  </g>

  <!-- Connector 1->2 -->
  <line x1="216" y1="176" x2="254" y2="176" stroke="var(--border)" stroke-width="2" stroke-dasharray="4 3"/>
  <polygon points="252,171 260,176 252,181" fill="var(--primary)"/>
  <circle cx="220" cy="176" r="4" fill="var(--primary)" class="f1"/>

  <!-- Stage 2 -->
  <g class="s2">
    <rect x="262" y="68" width="208" height="218" rx="10" fill="var(--card)" stroke="var(--teal)" stroke-width="1.5"/>
    <rect x="272" y="78" width="56" height="18" rx="4" fill="var(--teal-soft)"/>
    <text x="300" y="90" text-anchor="middle" class="small" style="fill:var(--teal);font-weight:700;">STAGE 2</text>
    <text x="272" y="114" class="h3">Geo-Climate Priors</text>
    <rect x="274" y="128" width="184" height="64" rx="7" fill="var(--card-2)" stroke="var(--border)"/>
    <text x="284" y="146" class="label" style="fill:var(--teal);">Icosahedral Spherical GNN</text>
    <text x="284" y="162" class="small">Pole-free S² mesh + latitudinal</text>
    <text x="284" y="176" class="small">attention (land ↔ ocean transfer)</text>
    <rect x="274" y="200" width="184" height="72" rx="7" fill="var(--card-2)" stroke="var(--border)"/>
    <text x="284" y="218" class="label" style="fill:var(--primary);">Frozen BGE-M3 Bi-FiLM</text>
    <text x="284" y="234" class="small">Köppen-Geiger + relief P90−P10</text>
    <text x="284" y="248" class="small">Zero-init gated modulation</text>
    <text x="284" y="262" class="small mono">g_c = 0 safe residual init</text>
  </g>

  <!-- Connector 2->3 -->
  <line x1="472" y1="176" x2="508" y2="176" stroke="var(--border)" stroke-width="2" stroke-dasharray="4 3"/>
  <polygon points="506,171 514,176 506,181" fill="var(--teal)"/>
  <circle cx="476" cy="176" r="4" fill="var(--teal)" class="f2"/>

  <!-- Stage 3 -->
  <g class="s3">
    <rect x="516" y="68" width="218" height="218" rx="10" fill="var(--card)" stroke="var(--primary)" stroke-width="1.5" class="pb"/>
    <rect x="526" y="78" width="56" height="18" rx="4" fill="var(--primary-soft)"/>
    <text x="554" y="90" text-anchor="middle" class="small" style="fill:var(--primary);font-weight:700;">STAGE 3</text>
    <text x="526" y="114" class="h3">Physics Bridge + Flow</text>
    <rect x="528" y="128" width="194" height="72" rx="7" fill="var(--card-2)" stroke="var(--border)"/>
    <text x="538" y="146" class="label">Analytical Clear-Sky Bridge</text>
    <text x="538" y="162" class="small">Exact hourly endpoint lock</text>
    <text x="538" y="176" class="small">Night = 0.00 · Solar ≤ 1361 W m⁻²</text>
    <text x="538" y="190" class="small">Monotonic P10 ≤ P50 ≤ P90</text>
    <rect x="528" y="208" width="194" height="64" rx="7" fill="var(--card-2)" stroke="var(--border)"/>
    <text x="538" y="226" class="label" style="fill:var(--accent);">2-Step Heun Flow + RV-Cal</text>
    <text x="538" y="242" class="small">14-param EB variance calibration</text>
    <text x="538" y="256" class="small">0.030 ms / 256 windows on CPU</text>
  </g>

  <!-- Connector 3->4 -->
  <line x1="736" y1="176" x2="772" y2="176" stroke="var(--border)" stroke-width="2" stroke-dasharray="4 3"/>
  <polygon points="770,171 778,176 770,181" fill="var(--accent)"/>
  <circle cx="740" cy="176" r="4" fill="var(--accent)" class="f3"/>

  <!-- Stage 4 -->
  <g class="s4">
    <rect x="780" y="68" width="196" height="218" rx="10" fill="var(--card)" stroke="var(--accent)" stroke-width="1.5"/>
    <rect x="790" y="78" width="56" height="18" rx="4" fill="var(--accent-soft)"/>
    <text x="818" y="90" text-anchor="middle" class="small" style="fill:var(--accent);font-weight:700;">STAGE 4</text>
    <text x="790" y="114" class="h3">16 Trajectories &amp; Energy</text>
    <line x1="794" y1="200" x2="962" y2="200" stroke="var(--grid)" stroke-width="1"/>
    <!-- Linear collapse baseline -->
    <line x1="798" y1="184" x2="958" y2="146" stroke="var(--other)" stroke-width="1.6" stroke-dasharray="4 3"/>
    <!-- 3 animated trajectory paths -->
    <path d="M 798 184 L 825 162 L 852 178 L 878 136 L 905 160 L 932 141 L 958 146" fill="none" stroke="var(--primary)" stroke-width="1.6" opacity="0.65" class="ta"/>
    <path d="M 798 184 L 825 180 L 852 152 L 878 168 L 905 130 L 932 155 L 958 146" fill="none" stroke="var(--teal)" stroke-width="1.6" opacity="0.65" class="tb"/>
    <path d="M 798 184 L 825 170 L 852 165 L 878 153 L 905 148 L 932 148 L 958 146" fill="none" stroke="var(--accent)" stroke-width="2.2" class="tc"/>
    <circle cx="798" cy="184" r="4" fill="var(--fg)"/>
    <circle cx="958" cy="146" r="4" fill="var(--fg)"/>
    <text x="790" y="220" class="small" style="font-weight:700;">• BSRN GHI Q99: 3.1% error</text>
    <text x="790" y="236" class="small" style="font-weight:700;">• JMA Wind Q99: 0.13% error</text>
    <text x="790" y="252" class="small" style="font-weight:700;">• PV PICP₉₀: 68.3–77.7%</text>
    <text x="790" y="268" class="small">GlobalMet-10-Rec (64,800 cells)</text>
  </g>
"""
    return svg_wrap(1000, 310, css, body, "SphereClimate-10 Closed-Loop Architecture")


def build_discovery_svg() -> str:
    tl = Timeline(12.0, "disc")
    lin_draw = tl.stroke_draw("lin", 430, 5, 34)
    tra_1 = tl.stroke_draw("tr1", 490, 26, 62)
    tra_2 = tl.stroke_draw("tr2", 490, 30, 66)
    tra_3 = tl.stroke_draw("tr3", 490, 34, 70)
    playhead = tl.translate_x("ph", 52, 466, 6, 74)
    w_lin = tl.stroke_draw("wlin", 410, 8, 36)
    w_tra = tl.stroke_draw("wtra", 480, 28, 68)
    b_bar1 = tl.bar_grow("bb1", 52, 78)
    b_bar2 = tl.bar_grow("bb2", 58, 84)
    badge = tl.fade_window("bdg", 62, 92, peak=1.0, base=0.35)

    css = "\n".join(tl.rules) + f"""
.lin {{ {lin_draw} }}
.tr1 {{ {tra_1} }}
.tr2 {{ {tra_2} }}
.tr3 {{ {tra_3} }}
.ph  {{ {playhead} }}
.wlin {{ {w_lin} }}
.wtra {{ {w_tra} }}
.bb1 {{ {b_bar1} }}
.bb2 {{ {b_bar2} }}
.bdg {{ {badge} }}
"""

    body = """
  <text x="24" y="30" class="title">Physical Discovery: Resolving the &gt;70% Deterministic 10-Min Ramp Collapse with Zero Nocturnal Leakage</text>
  <text x="24" y="48" class="subtitle">Left: Cumulus cloud-edge solar plunge (&gt;300 W m⁻²) &amp; strict sunset zeroing · Right: JMA wind gust &amp; Q99 ramp-tail parity (2.2029 vs 2.2000 m s⁻¹)</text>

  <!-- Left Panel: Solar GHI -->
  <rect x="24" y="66" width="468" height="270" rx="10" fill="var(--card)" stroke="var(--border)"/>
  <text x="40" y="88" class="h3">BSRN Solar GHI (36 Stations): Cloud-Edge Plunge &amp; Night Zero</text>
  <text x="40" y="104" class="small">Observed Q99 = 346.78 W m⁻² · Linear = 90.37 (-73.9%) · SphereClimate-10 = 357.40 (+3.1%)</text>

  <!-- Night zone shading -->
  <rect x="372" y="116" width="102" height="148" rx="4" fill="var(--night)"/>
  <text x="423" y="133" text-anchor="middle" class="small" style="font-weight:700;">Night (cos θz ≤ 0)</text>
  <text x="423" y="147" text-anchor="middle" class="small" style="fill:var(--teal);font-weight:700;">0.00 W m⁻² leak</text>

  <!-- Gridlines -->
  <line x1="52" y1="120" x2="474" y2="120" stroke="var(--grid)"/>
  <line x1="52" y1="168" x2="474" y2="168" stroke="var(--grid)"/>
  <line x1="52" y1="216" x2="474" y2="216" stroke="var(--grid)"/>
  <line x1="52" y1="264" x2="474" y2="264" stroke="var(--border)"/>

  <!-- Playhead -->
  <line x1="52" y1="116" x2="52" y2="266" stroke="var(--primary)" stroke-width="1.5" stroke-dasharray="3 2" class="ph"/>

  <!-- Linear baseline (mean collapse) -->
  <polyline points="56,162 130,140 204,194 278,186 352,256 426,264 466,264"
            fill="none" stroke="var(--other)" stroke-width="2.2" stroke-dasharray="5 4" class="lin"/>

  <!-- 16-trajectory envelope & extreme cloud-edge plunges -->
  <polyline points="56,162 80,148 105,134 130,140 154,126 178,228 204,194 228,150 254,218 278,186 302,210 328,238 352,256 372,264 466,264"
            fill="none" stroke="var(--primary)" stroke-width="1.6" opacity="0.65" class="tr1"/>
  <polyline points="56,162 80,168 105,152 130,140 154,196 178,158 204,194 228,214 254,162 278,186 302,226 328,246 352,256 372,264 466,264"
            fill="none" stroke="var(--teal)" stroke-width="1.6" opacity="0.65" class="tr2"/>
  <polyline points="56,162 80,156 105,142 130,140 154,162 178,184 204,194 228,182 254,192 278,186 302,218 328,242 352,256 372,264 466,264"
            fill="none" stroke="var(--accent)" stroke-width="2.4" class="tr3"/>

  <!-- Observed Hourly Anchors -->
  <circle cx="56" cy="162" r="4.5" fill="var(--fg)"/>
  <circle cx="130" cy="140" r="4.5" fill="var(--fg)"/>
  <circle cx="204" cy="194" r="4.5" fill="var(--fg)"/>
  <circle cx="278" cy="186" r="4.5" fill="var(--fg)"/>
  <circle cx="352" cy="256" r="4.5" fill="var(--fg)"/>
  <circle cx="426" cy="264" r="4.5" fill="var(--fg)"/>

  <g class="bdg">
    <rect x="148" y="218" width="136" height="24" rx="5" fill="var(--accent-soft)" stroke="var(--accent)"/>
    <text x="216" y="234" text-anchor="middle" class="small" style="fill:var(--accent);font-weight:700;">Cloud plunge &gt;300 W m⁻²</text>
  </g>
  <text x="56" y="280" class="small">12:00</text>
  <text x="196" y="280" class="small">14:00</text>
  <text x="342" y="280" class="small">16:00</text>
  <text x="430" y="280" class="small">18:00+</text>

  <!-- Solar Q99 comparison bars -->
  <text x="40" y="303" class="small" style="font-weight:700;">Linear Q99 (90.4)</text>
  <rect x="170" y="294" width="68" height="10" rx="3" fill="var(--other)" class="bb1"/>
  <text x="40" y="322" class="small" style="font-weight:700;fill:var(--accent);">SphereClimate-10 (357.4)</text>
  <rect x="170" y="313" width="268" height="10" rx="3" fill="var(--accent)" class="bb2"/>
  <line x1="430" y1="291" x2="430" y2="326" stroke="var(--fg)" stroke-width="1.5" stroke-dasharray="2 2"/>
  <text x="442" y="312" class="small" style="font-weight:700;">Obs 346.8</text>

  <!-- Right Panel: JMA Wind -->
  <rect x="508" y="66" width="468" height="270" rx="10" fill="var(--card)" stroke="var(--border)"/>
  <text x="524" y="88" class="h3">JMA Land Wind (22 Stations): Gust Ramp Tail Parity</text>
  <text x="524" y="104" class="small">Observed Q99 = 2.2000 m s⁻¹ · Linear = 0.6667 (-69.7%) · SphereClimate-10 = 2.2029 (0.13% err)</text>

  <line x1="536" y1="120" x2="958" y2="120" stroke="var(--grid)"/>
  <line x1="536" y1="168" x2="958" y2="168" stroke="var(--grid)"/>
  <line x1="536" y1="216" x2="958" y2="216" stroke="var(--grid)"/>
  <line x1="536" y1="264" x2="958" y2="264" stroke="var(--border)"/>

  <!-- Wind Linear -->
  <polyline points="540,224 624,206 708,166 792,174 876,192 950,210"
            fill="none" stroke="var(--other)" stroke-width="2.2" stroke-dasharray="5 4" class="wlin"/>
  <!-- Wind SphereClimate-10 trajectory -->
  <polyline points="540,224 568,214 596,228 624,206 652,186 680,140 708,166 736,154 764,196 792,174 820,164 848,205 876,192 912,188 950,210"
            fill="none" stroke="var(--primary)" stroke-width="2.2" class="wtra"/>
  <polyline points="540,224 568,230 596,198 624,206 652,202 680,174 708,166 736,184 764,158 792,174 820,192 848,176 876,192 912,216 950,210"
            fill="none" stroke="var(--teal)" stroke-width="1.6" opacity="0.7" class="tr2"/>

  <circle cx="540" cy="224" r="4.5" fill="var(--fg)"/>
  <circle cx="624" cy="206" r="4.5" fill="var(--fg)"/>
  <circle cx="708" cy="166" r="4.5" fill="var(--fg)"/>
  <circle cx="792" cy="174" r="4.5" fill="var(--fg)"/>
  <circle cx="876" cy="192" r="4.5" fill="var(--fg)"/>
  <circle cx="950" cy="210" r="4.5" fill="var(--fg)"/>

  <g class="bdg">
    <rect x="650" y="122" width="160" height="22" rx="5" fill="var(--primary-soft)" stroke="var(--primary)"/>
    <text x="730" y="137" text-anchor="middle" class="small" style="fill:var(--primary);font-weight:700;">10-min Gust +2.20 m s⁻¹</text>
  </g>
  <text x="540" y="280" class="small">t0</text>
  <text x="698" y="280" class="small">t0+2h</text>
  <text x="866" y="280" class="small">t0+4h</text>
  <text x="932" y="280" class="small">t0+5h</text>

  <!-- Wind Q99 comparison bars -->
  <text x="524" y="303" class="small" style="font-weight:700;">Linear Q99 (0.67)</text>
  <rect x="654" y="294" width="80" height="10" rx="3" fill="var(--other)" class="bb1"/>
  <text x="524" y="322" class="small" style="font-weight:700;fill:var(--primary);">SphereClimate-10 (2.20)</text>
  <rect x="654" y="313" width="265" height="10" rx="3" fill="var(--primary)" class="bb2"/>
  <line x1="918" y1="291" x2="918" y2="326" stroke="var(--fg)" stroke-width="1.5" stroke-dasharray="2 2"/>
  <text x="926" y="312" class="small" style="font-weight:700;">Obs 2.20</text>
"""
    return svg_wrap(1000, 354, css, body, "10-Minute Ramp Recovery Discovery")


def build_results_svg() -> str:
    tl = Timeline(12.0, "res")
    bars = []
    # 9 models on left panel
    models = [
        ("SphereClimate-10", 0.02050, "var(--accent)", True),
        ("PatchTST", 0.02241, "var(--primary)", False),
        ("iTransformer", 0.02263, "var(--teal)", False),
        ("MLP", 0.02291, "var(--other)", False),
        ("TimesNet", 0.02377, "var(--other)", False),
        ("DLinear", 0.02384, "var(--other)", False),
        ("Cubic", 0.02422, "var(--other)", False),
        ("SAITS", 0.02426, "var(--other)", False),
        ("Linear", 0.02764, "var(--other)", False),
    ]
    rules = []
    bar_svg = []
    for idx, (name, val, col, highlight) in enumerate(models):
        y = 114 + idx * 24
        w = (val / 0.030) * 230
        cls = f"mbar{idx}"
        anim = tl.bar_grow(cls, 4 + idx * 3.5, 24 + idx * 3.5)
        rules.append(f".{cls} {{ {anim} }}")
        weight = "700" if highlight else "500"
        tcol = col if highlight else "var(--fg)"
        bar_svg.append(
            f'<text x="40" y="{y + 11}" class="small" style="font-weight:{weight};fill:{tcol};">{name}</text>'
            f'<rect x="165" y="{y}" width="{w:.1f}" height="14" rx="3" fill="{col}" class="{cls}"/>'
            f'<text x="{172 + w:.1f}" y="{y + 11}" class="small mono" style="font-weight:{weight};fill:{tcol};">{val:.5f}</text>'
        )

    # Right panel: 4 seasons PICP_90 (B0 vs SphereClimate-10)
    seasons = [
        ("DJF", 3.4, 77.7, 12.4, 45.0),
        ("MAM", 0.0, 69.6, 7.9, 53.7),
        ("JJA", 0.0, 68.3, 14.1, 63.9),
        ("SON", 0.7, 76.3, 15.6, 54.2),
    ]
    picp_svg = []
    for idx, (s, pv0, pv1, w0, w1) in enumerate(seasons):
        gx = 548 + idx * 102
        h_pv0 = max(2.0, pv0 * 1.35)
        h_pv1 = pv1 * 1.35
        h_w0 = max(2.0, w0 * 1.35)
        h_w1 = w1 * 1.35
        cls_a = f"pa{idx}"
        cls_b = f"pb{idx}"
        rules.append(f".{cls_a} {{ {tl.bar_grow_up(cls_a, 35 + idx * 6, 62 + idx * 6)} }}")
        rules.append(f".{cls_b} {{ {tl.bar_grow_up(cls_b, 42 + idx * 6, 70 + idx * 6)} }}")
        base_y = 264
        picp_svg.append(
            f'<rect x="{gx}" y="{base_y - h_pv0:.1f}" width="16" height="{h_pv0:.1f}" rx="2" fill="var(--other)" class="{cls_a}"/>'
            f'<rect x="{gx + 18}" y="{base_y - h_pv1:.1f}" width="18" height="{h_pv1:.1f}" rx="2" fill="var(--accent)" class="{cls_b}"/>'
            f'<text x="{gx + 27}" y="{base_y - h_pv1 - 5:.1f}" text-anchor="middle" class="small" style="fill:var(--accent);font-weight:700;">{pv1:.1f}%</text>'
            f'<rect x="{gx + 44}" y="{base_y - h_w0:.1f}" width="16" height="{h_w0:.1f}" rx="2" fill="var(--other)" opacity="0.65" class="{cls_a}"/>'
            f'<rect x="{gx + 62}" y="{base_y - h_w1:.1f}" width="18" height="{h_w1:.1f}" rx="2" fill="var(--primary)" class="{cls_b}"/>'
            f'<text x="{gx + 71}" y="{base_y - h_w1 - 5:.1f}" text-anchor="middle" class="small" style="fill:var(--primary);font-weight:700;">{w1:.1f}%</text>'
            f'<text x="{gx + 40}" y="280" text-anchor="middle" class="label">{s}</text>'
        )

    css = "\n".join(tl.rules + rules)
    body = f"""
  <text x="24" y="30" class="title">Global Leaderboard (58,320 Blind Grid Cells) &amp; Downstream 27,040 Station-Day Calibration</text>
  <text x="24" y="48" class="subtitle">All evaluations run in strict FP32 on frozen splits · SphereClimate-10 ranks #1 across all 12 calendar months and all 4 extreme topographic domains</text>

  <!-- Left Panel -->
  <rect x="24" y="66" width="468" height="278" rx="10" fill="var(--card)" stroke="var(--border)"/>
  <text x="40" y="88" class="h3">ARCO-ERA5 Global 5-Var Macro-NMAE (Lower is Better)</text>
  <text x="40" y="103" class="small">Tibetan Plateau: 0.03430 vs Linear 0.05229 · Andes: 0.03061 · Kalahari: 0.03379</text>
  {"".join(bar_svg)}

  <!-- Right Panel -->
  <rect x="508" y="66" width="468" height="278" rx="10" fill="var(--card)" stroke="var(--border)"/>
  <text x="524" y="88" class="h3">27,040 Station-Day Daily Yield PICP₉₀ (Nominal 90%)</text>
  <text x="524" y="103" class="small">15,954 Solar PV days (crimson) · 11,086 Wind Power days (blue) vs Linear B0 (grey)</text>
  <line x1="532" y1="142.5" x2="958" y2="142.5" stroke="var(--teal)" stroke-width="1.2" stroke-dasharray="4 3"/>
  <text x="955" y="137" text-anchor="end" class="small" style="fill:var(--teal);font-weight:700;">Target 90% Interval</text>
  <line x1="532" y1="264" x2="958" y2="264" stroke="var(--border)"/>
  {"".join(picp_svg)}
  <rect x="528" y="298" width="428" height="32" rx="6" fill="var(--card-2)" stroke="var(--border)"/>
  <text x="742" y="318" text-anchor="middle" class="small" style="font-weight:600;">Linear B0: 0.0%–3.4% PV / 7.9%–15.6% Wind  →  SphereClimate-10: 68.3%–77.7% PV / 45.0%–63.9% Wind</text>
"""
    return svg_wrap(1000, 362, css, body, "Global Benchmark and Coverage Results")


def build_tasks_svg() -> str:
    networks = [
        ("DWD (Germany)", 147, "10 min · CC-BY-4.0", "var(--primary)"),
        ("USCRN (USA)", 122, "5 min · CC0-1.0", "var(--primary)"),
        ("ASOS (USA Airports)", 79, "5 min · CC0-1.0", "var(--primary)"),
        ("NDBC (Global Buoys)", 64, "10 min · CC0-1.0", "var(--teal)"),
        ("BSRN (Global Rad.)", 36, "1 min · PANGAEA DOI", "var(--accent)"),
        ("JMA (Japan)", 22, "10 min · PDL-1.0", "var(--teal)"),
        ("SURFRAD (USA Rad.)", 7, "1 min · CC0-1.0", "var(--primary)"),
    ]
    net_rows = []
    for idx, (name, count, meta, col) in enumerate(networks):
        y = 114 + idx * 29
        w = (count / 150.0) * 145.0
        net_rows.append(
            f'<text x="38" y="{y + 11}" class="small" style="font-weight:700;">{name}</text>'
            f'<rect x="160" y="{y + 1}" width="{w:.1f}" height="12" rx="3" fill="{col}"/>'
            f'<text x="{166 + w:.1f}" y="{y + 11}" class="small mono" style="font-weight:700;">{count}</text>'
            f'<text x="38" y="{y + 23}" class="small subtle">{meta}</text>'
        )

    variables = [
        ("ghi_wm2", "Global Horizontal Irrad. (W m⁻²)", "11.79M"),
        ("dni_wm2", "Direct Normal Irrad. (W m⁻²)", "0.12M + BSRN"),
        ("dhi_wm2", "Diffuse Horizontal Irrad. (W m⁻²)", "5.37M"),
        ("wind_speed_ms", "Wind Speed (m s⁻¹)", "18.17M"),
        ("wind_dir_deg", "Wind Dir. / (u, v) Vector", "11.50M"),
        ("temp_c", "Air Temperature (°C)", "15.56M"),
        ("rh_pct", "Relative Humidity (%)", "15.38M"),
        ("pressure_hpa", "Barometric Pressure (hPa)", "7.47M"),
    ]
    var_rows = []
    for idx, (key, label, obs) in enumerate(variables):
        y = 116 + idx * 25
        var_rows.append(
            f'<rect x="364" y="{y - 10}" width="302" height="20" rx="4" fill="var(--card-2)"/>'
            f'<text x="372" y="{y + 4}" class="small mono" style="fill:var(--primary);font-weight:700;">{key}</text>'
            f'<text x="468" y="{y + 4}" class="small">{label}</text>'
            f'<text x="658" y="{y + 4}" text-anchor="end" class="small mono">{obs}</text>'
        )

    body = f"""
  <text x="24" y="30" class="title">GlobalMet-10 Landscape: 477 Stations × 8 Variables × 3-Track Open-Science Architecture</text>
  <text x="24" y="48" class="subtitle">93.24M valid 2020 observations (441 Open-Core CF-1.8 NetCDF-4 + 36 WRMC BSRN fetch-only) · Zero CF-1.8 errors · 5-bit non-destructive QC</text>

  <!-- Col 1: Networks -->
  <rect x="24" y="66" width="312" height="268" rx="10" fill="var(--card)" stroke="var(--border)"/>
  <text x="38" y="88" class="h3">7 International Networks (477 Sites)</text>
  <text x="38" y="102" class="small">Min separation ≥ 6.18 km (sealed vs dev)</text>
  {"".join(net_rows)}

  <!-- Col 2: Variables -->
  <rect x="350" y="66" width="330" height="268" rx="10" fill="var(--card)" stroke="var(--border)"/>
  <text x="364" y="88" class="h3">8 Harmonized Variables + 5-Bit QC</text>
  <text x="364" y="102" class="small">Open-Core: 19,161,058 rows · 85,360,532 valid obs</text>
  {"".join(var_rows)}
  <text x="364" y="320" class="small">Bits: 1 Unsupported · 2 Missing · 4 Range · 8 Spike · 16 Spatial</text>

  <!-- Col 3: 3-Track Architecture -->
  <rect x="694" y="66" width="282" height="268" rx="10" fill="var(--card)" stroke="var(--border)"/>
  <text x="708" y="88" class="h3">3-Track FAIR Release</text>
  <text x="708" y="102" class="small">Cryptographically verified (SHA-256)</text>

  <rect x="708" y="114" width="254" height="64" rx="7" fill="var(--card-2)" stroke="var(--primary)"/>
  <text x="718" y="132" class="label" style="fill:var(--primary);">Track 1 · Figshare Permanent Deposit</text>
  <text x="718" y="148" class="small">DOI: 10.6084/m9.figshare.35232337</text>
  <text x="718" y="164" class="small">441-stn Obs + 96h 64,800-cell Rec + Receipts</text>

  <rect x="708" y="188" width="254" height="64" rx="7" fill="var(--card-2)" stroke="var(--teal)"/>
  <text x="718" y="206" class="label" style="fill:var(--teal);">Track 2 · 365-Day Rolling GFS Feed</text>
  <text x="718" y="222" class="small">Public-domain NOAA GFS 0.25° (CC0-1.0)</text>
  <text x="718" y="238" class="small">Daily 24h lead windows · Hash-chained ledger</text>

  <rect x="708" y="262" width="254" height="60" rx="7" fill="var(--card-2)" stroke="var(--accent)"/>
  <text x="718" y="280" class="label" style="fill:var(--accent);">Track 3 · Code Ocean &amp; GitHub</text>
  <text x="718" y="296" class="small">CPU-verified compute capsule + MIT repo</text>
  <text x="718" y="311" class="small">6-stn CF-1.8 sample &amp; 6-region trajectories</text>
"""
    return svg_wrap(1000, 352, "", body, "GlobalMet-10-Obs Network and Three-Track Landscape")


def main() -> None:
    ASSETS_DIR.mkdir(parents=True, exist_ok=True)
    outputs = {
        "overview.svg": build_overview_svg(),
        "discovery.svg": build_discovery_svg(),
        "results.svg": build_results_svg(),
        "tasks.svg": build_tasks_svg(),
    }
    for name, content in outputs.items():
        path = ASSETS_DIR / name
        path.write_text(content, encoding="utf-8")
        ET.fromstring(content)
        print(f"Wrote and validated XML: {path} ({len(content):,} bytes)")


if __name__ == "__main__":
    main()
