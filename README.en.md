# AD-PSIM-PCB

[简体中文](README.md) · **English**

[Changelog](CHANGELOG.md) · [Releases](https://github.com/1837620622/ad-psim-pcb/releases) · [Validation](docs/VALIDATION.md) · [Compatibility](COMPATIBILITY.md)

[![checks](https://github.com/1837620622/ad-psim-pcb/actions/workflows/checks.yml/badge.svg)](https://github.com/1837620622/ad-psim-pcb/actions/workflows/checks.yml)
[![Release](https://img.shields.io/github/v/release/1837620622/ad-psim-pcb)](https://github.com/1837620622/ad-psim-pcb/releases/latest)
[![License: Proprietary](https://img.shields.io/badge/license-proprietary-c0392b)](LICENSE)
![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-3776ab)
![Altium Designer | KiCad 6-9 | PSIM](https://img.shields.io/badge/EDA-AD%20%7C%20KiCad%206--9%20%7C%20PSIM-2c3e50)
![Agent Skills](https://img.shields.io/badge/Agent%20Skills-3%20skills-6f42c1)
![CLI-First](https://img.shields.io/badge/mode-CLI--first%20%2B%2048%20optional%20MCP-0a7ea4)

One plugin for AI coding agents (Claude Code, Codex, Cursor and others) containing three power-electronics engineering skills:

- **`ad-schematic`**: Altium Designer / KiCad 6–9 schematic authoring, electrical review and BOM;
- **`ad-pcb`**: high-voltage PCB current-capacity calculations, fab rule export, 12-dimension PCB review and review previews;
- **`psim-simulation`**: PSIM modeling, automated model and waveform review, and a 36-point thermal-loss sweep.

The regression project is a **7kW SiC DC charger module**: AC220V±20% input, DC200–750V / 20A output, totem-pole bridgeless PFC at 60–120kHz plus isolated CLLC at 80kHz, 12 × 1200V SiC MOSFETs, and an 11-sheet hierarchical schematic with 172 parts and 579 pins.

**CLI-First by default**: every command is a stateless Python call that exits when done — no daemon, no extra context tokens. Clients that only speak MCP can start 48 stdio tools on demand, trimmed per skill.

> **Proprietary commercial license, not open source.** Use, modification and integration require written authorization; see [LICENSE](LICENSE). Email: **<chuankangkk1@gmail.com>**.

## Why this exists

A 7kW high-voltage supply drawing is built the slow way: place parts, wire nets and fix designators sheet by sheet in AD, eyeball dangling pins and cross-isolation shorts; size PCB traces and vias against IPC-2152 by hand; change one parameter in PSIM and re-run, re-read the waveforms, then copy numbers into Excel. Eleven sheets and 579 pins mean one wrong edit restarts the whole check.

These skills hand the computable part to scripts and the native-only part to a Windows machine, and every step in between can be recomputed:

- The input is a structured `plan.json` (KiCad 6–9 projects, PCB dumps and PnP CSVs are read directly too), not an off-the-cuff prompt;
- Layout pre-checks, schematic review, the 12-dimension PCB review, IPC-2152 sizing, `.SchDoc`/`.PrjPcb` generation, `.kicad_dru` export, SVG previews, offline linear pre-simulation, the loss sweep and XLSX/DOCX reports run on Windows, macOS and Linux with only the Python standard library;
- AD compile/export and PSIM modeling/solving go back to the Windows machine that has the software, handled through `handoff` / `receive` (or `package` / `build.bat`), and the results are checked pin by pin, text by text and sample by sample. `deliver --clean` then hands the customer only project models, drawings, BOM and simulation results.

Read this before starting:

- 0 compile errors, 0 pre-check errors, `must_fix: 0` review or a clean PCB DRC **never** means a board is ready to fabricate or safety-certified. Creepage, clearance, EMC, thermal design and safety testing must be signed off by engineers against IEC 61851 / GB/T 18487 / IEC 60664 or the applicable standards.
- The loss sweep and offline pre-simulation are analytical estimates (flagged `estimated` in the output), not native PSIM solves; delivered waveforms must come from the real PSIM solver.
- What has and has not run on real software is listed under "Validation status and known limits" below.

## Workflow

```mermaid
flowchart TB
    U["A request or a plan.json<br/>e.g. build the 11-sheet 7kW hierarchical schematic and review it"] --> S["Agent reads SKILL.md<br/>ad-schematic · ad-pcb · psim-simulation"]
    S --> E["Stateless CLI (recommended)<br/>npx … ad / pcb / psim subcommands<br/>or 48 optional stdio MCP tools"]
    E --> A["ad-schematic<br/>plan.json → .SchDoc / .PrjPcb<br/>KiCad 6–9 ingestion · electrical review · BOM"]
    E --> B["ad-pcb<br/>IPC-2152 sizing · rule JSON / .kicad_dru<br/>12-dimension HV PCB review · previews"]
    E --> C["psim-simulation<br/>plan.json checks · model and waveform review<br/>36-point loss sweep · DFT / ZVS"]
    A --> V["Offline read-back checks<br/>check_layout · design_ingest · preflight · review"]
    B --> V
    C --> V
    V -->|No native software needed| R["deliver --clean<br/>project models, drawings, BOM and results only"]
    V -->|AD 26 / PSIM 2026 native run required, Windows host| N["handoff → run.bat → receive<br/>package → build.bat → receive"]
    N --> W["verify pin-by-pin · text_review on drawing text<br/>compare sample-by-sample on waveforms"]
    W --> R
```

The Windows native step comes after the offline pre-checks pass. When native results come back inconsistent (pins, drawing text or waveforms), `verify` / `text_review` / `compare` report the differences instead of passing them.

## Real outputs

### 7kW SiC DC charger (v2.7.3 · native AD 26.4.1 / PSIM 2026 exports)

Everything below is a native white-background export from **Altium Designer 26.4.1** or **PSIM 2026.0.0.7209**, not a Python-drawn stand-in:

- AD 26.4.1 live compile: `0 Error + 0 Warning`, `579/579` pins 100% identical (0 missing / 0 extra / 0 different), `0 ERC`;
- Offline `design_ingest.py` against AD 26 `verify/nets.txt` and `export-project`: `579/579` pins 100% match;
- Single-session batch export `native_ad.py export Charger_7kW_Module.PrjPcb out/sheets --dpi 35`: `11/11 text_review: passed` (0 overlaps / 0 out of bounds / 0 text-line conflicts).

| AD26 native export · 11-sheet top overview (`text_review: passed`) | AD26 native export · 4-switch totem-pole PFC (`text_review: passed`) |
| --- | --- |
| ![AD26 7kW 11-sheet overview](docs/images/ad-7kw-top.png) | ![AD26 7kW 4-switch totem-pole PFC](docs/images/ad-7kw-pfc.png) |

| AD26 native export · Full-bridge CLLC primary (`text_review: passed`) | AD26 native export · 4-switch SiC SR secondary (`text_review: passed`) |
| --- | --- |
| ![AD26 7kW CLLC primary](docs/images/ad-7kw-cllc-pri.png) | ![AD26 7kW CLLC secondary SR](docs/images/ad-7kw-cllc-sec.png) |

| AD26 native export · 4-ch isolated SiC driver (`UCC21750`) | AD26 native export · Dual-winding flyback AuxPSU + dual LDOs |
| --- | --- |
| ![AD26 7kW isolated SiC driver](docs/images/ad-7kw-driver.png) | ![AD26 7kW AuxPSU](docs/images/ad-7kw-auxpsu.png) |

| PSIM 2026 native export · CLLC resonant tank (`text_review: passed`) | Delivery boundary |
| --- | --- |
| ![PSIM 2026 7kW CLLC tank](docs/images/psim-7kw-cllc.png) | `charger-7kw-plan.json` is a simplified resonant-stage reference model (half-bridge SiC + secondary freewheeling diode rectifier) used for calibration and regression, not a full 12-SiC thermal simulation. PCB reviews and 36-point sweeps emit structured JSON / XLSX / DOCX reports that can be imported into the native tools for verification. |

### Offline rendering without AD / PSIM

| | AD example | PSIM example |
| --- | --- | --- |
| Windows native export | ![AD native export](docs/images/ad-native-rc.png) | ![PSIM native export](docs/images/psim-native-rc.png) |
| Mac/Linux render (no AD/PSIM) | ![AD render](docs/images/ad-rc-render.png) | ![PSIM render](docs/images/psim-rc-render.png) |

The second row was produced by this package on Linux without AD or PSIM. Compared pixel by pixel with the Windows native exports, image dimensions match, and counting only lines and text (not white background) 97.8% (AD) and 97.0% (PSIM) of pixels align within one pixel. Method in [docs/VALIDATION.md](docs/VALIDATION.md).

## Three-skill overview

| Area | `ad-schematic` (AD / KiCad schematics) | `ad-pcb` (AD / KiCad PCB) | `psim-simulation` (PSIM simulation) |
| --- | --- | --- | --- |
| Modeling & compatibility | Multi-sheet `.SchDoc`/`.PrjPcb` (byte-identical across OSes); 10 power-electronics symbols and 6 subcircuit templates; native library priority; zero-dependency **KiCad 6–9** `.kicad_sch`/`.kicad_pro`/`.net` | Reads JSON / dump / PnP CSV and zero-dependency **KiCad 6–9** `.kicad_pcb` (including `Edge.Cuts` slots); IPC-2152 trace width and via sizing | 24 elements calibrated on **PSIM 2026** (`XFLIP` & `LABEL` connectivity); Windows build kits and native API modeling/solving |
| Rules & review | Electrical review (dangling/single-pin/decoupling/similar net names, voltage-derating, cross-isolation shorts, Y-cap totals, SiC negative turn-off / Miller clamp / Kelvin source, protection chain, MCU/CAN, BOM, parameter consistency) | 12 PCB checks (sch↔PCB consistency, isolation slots/clearance, keepout under isolators, current-carrying vias, SiC gate loop, no copper under HV dividers, thermal vias, collisions/out-of-board, board edge, DFM, acute angles, manual sign-off) | Automated model review (switch polarity, dead-time overlap, parameter magnitude, timestep, dangling/short) and waveform review; DFT 2–40th `THDi`/`DPF`, ripple, per-switch `ZVS` |
| Fab & rules | HV net and net-class list (creepage set by the PCB engineer against standards) | 4 fab presets (`hv-industrial-2oz` / `jlcpcb-4l-2oz` / `jlcpcb-2l` / `pcbway-2oz`) and KiCad 9+ HV `.kicad_dru` export | 36-point matrix sweep (176/220/264V × 200/350/500/750V × 20/50/100%) with analytical SiC loss estimation |
| Reports & delivery | JSON / XLSX / DOCX review reports, `.xlsx` BOM, `RECORD=209` Note-annotated `.SchDoc` copies, clean delivery folder | JSON / XLSX / DOCX review reports, engineering-drawing-style white-background SVG/PNG review previews, clean delivery folder | Multi-sheet waveform/harmonics/ZVS Excel, 36-point `sweep_summary.xlsx`, curve PNGs, clean delivery folder |

## Quick start

### 1. Install

Requires [Node.js](https://nodejs.org/) 18+, [Git](https://git-scm.com/) and [Python](https://www.python.org/downloads/) 3.10+:

```bash
npx -y github:1837620622/ad-psim-pcb
```

The installer will:

1. Install `ad-schematic`, `ad-pcb` and `psim-simulation` into `~/.agents/skills` and `~/.claude/skills` (plus `~/.zcode/skills` when present);
2. Check Python and add the optional Pillow (Python 3.11+, used for high-resolution PNG previews and waveform curves; without it the renderer falls back to resvg-py or standard-library SVG);
3. Detect the local Altium Designer, PSIM and optional `kicad-cli`.

Other install commands:

```bash
npx -y github:1837620622/ad-psim-pcb install --all       # install into all known agent directories
npx -y github:1837620622/ad-psim-pcb check               # verify installed copies match this release
npx -y github:1837620622/ad-psim-pcb doctor              # inspect Python, Pillow, AD, PSIM, kicad-cli
npx -y github:1837620622/ad-psim-pcb uninstall           # remove directories created by this installer
npx -y github:1837620622/ad-psim-pcb --version           # print the version JSON (same as package.json)
python scripts/install_skills.py --all --link            # symlink install from a local clone
```

### 2. CLI-First invocation (recommended)

Each command passes straight through to the matching skill; no background MCP process is started:

```bash
# Through npx (or call python skills/<skill>/scripts/native_*.py directly)
npx -y github:1837620622/ad-psim-pcb ad env
npx -y github:1837620622/ad-psim-pcb pcb env
npx -y github:1837620622/ad-psim-pcb psim env

# AD / KiCad schematics: 7kW 11-sheet preflight, review, BOM, calc sheet, parameter sync and single-session batch export
python skills/ad-schematic/scripts/native_ad.py preflight skills/ad-schematic/assets/charger-7kw/good-plan.json work/ad-pre --require-bom
python skills/ad-schematic/scripts/native_ad.py review skills/ad-schematic/assets/charger-7kw/good-plan.json work/ad-rev --params skills/ad-schematic/assets/charger-7kw/params-7kw.json
python skills/ad-schematic/scripts/native_ad.py review skills/ad-schematic/assets/charger-7kw/charger-7kw-sample.kicad_sch work/kicad-rev
python skills/ad-schematic/scripts/native_ad.py calc work/calc --spec skills/ad-schematic/assets/charger-7kw/params-7kw.json
python skills/ad-schematic/scripts/native_ad.py sync-params skills/ad-schematic/assets/charger-7kw/params-7kw.json --psim-out work/synced/params.txt --simulink-out work/synced/params.m
python skills/ad-schematic/scripts/native_ad.py export proj/Charger_7kW_Module.PrjPcb out/sheets --dpi 35  # Windows + AD single-session batch export

# AD / KiCad PCB: current-capacity and safety calculations, rule JSON (the positional argument is the output path) and KiCad 9+ .kicad_dru export, PCB review
python skills/ad-pcb/scripts/native_pcb.py rules work/rules.json --copper-oz 2.0 --kicad-dru work/hv.kicad_dru
python skills/ad-pcb/scripts/native_pcb.py review skills/ad-pcb/assets/charger-7kw/pcb-good.json work/pcb-rev --fab jlcpcb-4l-2oz --sch-ir skills/ad-schematic/assets/charger-7kw/good-plan.json
python skills/ad-pcb/scripts/native_pcb.py review skills/ad-pcb/assets/charger-7kw/charger-7kw-sample.kicad_pcb work/kpcb-rev --sch-ir skills/ad-schematic/assets/charger-7kw/charger-7kw-sample.kicad_sch

# PSIM: strict layout check, automated model review, 36-point sweep and waveform analysis
python skills/psim-simulation/scripts/check_layout.py skills/psim-simulation/assets/charger-7kw/charger-7kw-plan.json --strict
python skills/psim-simulation/scripts/native_psim.py review skills/psim-simulation/assets/charger-7kw/charger-7kw-plan.json work/psim-rev
python skills/psim-simulation/scripts/native_psim.py sweep work/sweep --count 36
python skills/psim-simulation/scripts/analyze_waveform.py result/native.csv --signal V_OUT --signal V_SW --xlsx result/waveforms.xlsx
```

Offline PNG previews (the `*.preview.png` files from schematic `preflight`, PCB `review`/`render`, and PSIM `waveforms`/`sweep`) accept three PNG-only options: `--scale <factor>` (relative to the default pixel size, default 1, 0–20), `--4k` (3840 px wide, height by the original aspect ratio) and `--dpi <72–600>` (default 96, written into the PNG pHYs chunk). `--scale` and `--4k` are mutually exclusive. With no option the pixel size is unchanged (e.g. waveforms 1600 px wide, efficiency plot 1000×640, PCB review preview 1872×1281); SVG output ignores all three. Example:

```bash
python skills/psim-simulation/scripts/native_psim.py sweep work/sweep --count 36 --4k --dpi 300
python skills/ad-pcb/scripts/native_pcb.py review skills/ad-pcb/assets/charger-7kw/pcb-good.json work/pcb-rev --fab jlcpcb-4l-2oz --scale 2 --dpi 300
```

### Chinese fonts

- The three skills share one bundled font, **Source Han Sans SC Regular** (Simplified Chinese sans-serif with Latin glyphs, SIL OFL 1.1), at `skills/ad-schematic/assets/fonts/SourceHanSansSC-Regular.otf` (16,529,832 bytes ≈ 15.8 MB, SHA-256 `f1d86111…a5637256`); the full licence is `assets/fonts/LICENSE.txt` and provenance and coverage figures are in [assets/fonts/README.md](skills/ad-schematic/assets/fonts/README.md). It comes from Adobe's official release `2.005R`, asset `09_SourceHanSansSC.zip` (official SHA-256 `ef7364f7…b032ff1`).
- **Chinese renders without any installed Chinese font**: on the Pillow paths (`pil_font`, `Raster`, GDI-look `Gdi`, PCB review previews, efficiency plots, waveform plots) and the resvg backend, text containing CJK characters uses the bundled font first and only falls back to the existing system font candidates if it is missing or fails to load. Pure Latin text keeps the original Arial / Liberation / Times / DejaVu order, so English outputs are unchanged.
- **Measured coverage**: all **6763 / 6763** GB2312 hanzi (level 1: 3755, level 2: 3008), ASCII 95 / 95, and the symbols `− – — ± × ÷ ≥ ≤ ° ％ ‰ · … “ ” ‘ ’ （ ） 【 】 《 》 、 。 ， ； ： ？ ！ ￥ √ ✓ ｜ η Ω μ`; all Chinese copy inside the three skills (1125 distinct CJK characters, counting hanzi, CJK punctuation U+3000–303F and fullwidth forms U+FF00–FFEF together; 1250 distinct characters overall) has 0 missing glyphs.
- **Per-character missing-glyph warning**: before drawing, each character is checked by comparing its Pillow glyph mask with `.notdef`. A character the bundled font also lacks (for example CJK Extension B `𠀀`) is listed on stderr (`字体缺少以下字形，这些字符无法渲染: …`) and recorded in the command's JSON output under `glyph_coverage` (`missing_chars`, `missing_count`, `warning`, `font_source`, `bundled_font`), never silently drawn as a box.
- **SVG text depends on the viewer's fonts**: the SVG `font-family` fallback chain includes `Source Han Sans SC` and platform CJK fonts, but glyphs are not embedded, so the machine opening the SVG needs a matching font; SVG output is not glyph-checked.

Subcommands of the three `native_*.py` entry points:

| Entry point | Subcommands |
| --- | --- |
| `ad-schematic` | `env` `check` `preflight` `create` `import` `edit` `open` `render` `screenshot` `export` `export-project` `review` `bom` `calc` `sync-params` `handoff` `receive` `verify` `compare` `deliver` `run-script` |
| `ad-pcb` | `env` `calc` `rules` `ingest` `review` `render` `export-pcb` `deliver` |
| `psim-simulation` | `env` `version` `check` `preflight` `create` `inspect` `edit` `plan-edit` `render` `screenshot` `simulate` `presim` `package` `handoff` `receive` `waveforms` `review` `sweep` `calc` `compare` `sync-params` `to-python` `export` `build` `open` `deliver` |

```bash
python skills/psim-simulation/scripts/native_psim.py --help
```

### 3. Optional: on-demand stdio MCP mode (48 tools)

Enable this only when the client cannot read a skill directory and needs the MCP protocol (trim by skill to shrink the tool list):

```bash
claude mcp add ad-psim-pcb -- npx -y github:1837620622/ad-psim-pcb mcp               # full suite, 48 tools
claude mcp add ad-pcb -- npx -y github:1837620622/ad-psim-pcb mcp --pcb-only         # PCB only, 7 tools
```

<details>
<summary>All 48 optional MCP tools</summary>

| Skill | Tools | Names |
| --- | --- | --- |
| `ad-schematic` | 19 | `ad_env`, `ad_check`, `ad_preflight`, `ad_create`, `ad_import`, `ad_edit`, `ad_render`, `ad_screenshot`, `ad_verify`, `ad_export`, `ad_export_project`, `ad_review`, `ad_bom`, `ad_calc`, `ad_sync_params`, `ad_deliver`, `ad_handoff`, `ad_receive`, `ad_compare` |
| `ad-pcb` | 7 | `pcb_env`, `pcb_calc`, `pcb_rules`, `pcb_review`, `pcb_render`, `pcb_export`, `pcb_deliver` |
| `psim-simulation` | 22 | `psim_env`, `psim_check`, `psim_preflight`, `psim_presim`, `psim_plan_edit`, `psim_inspect`, `psim_edit`, `psim_create`, `psim_package`, `psim_render`, `psim_screenshot`, `psim_simulate`, `psim_measure`, `psim_waveforms`, `psim_review`, `psim_sweep`, `psim_calc`, `psim_export`, `psim_deliver`, `psim_handoff`, `psim_receive`, `psim_compare` |

</details>

## Repository layout

```text
ad-psim-pcb/
├── skills/
│   ├── ad-schematic/      # AD & KiCad schematics, hierarchy, BOM & electrical review
│   ├── ad-pcb/            # AD & KiCad HV PCB planning, IPC-2152, PCB checks & previews
│   └── psim-simulation/   # PSIM 2026-calibrated models, review, thermal sweep & simulation
├── bin/cli.mjs            # npx entry: installer + CLI-first passthrough (ad/pcb/psim) + optional mcp
├── scripts/               # Python installer (install_skills.py)
├── tests/                 # Portable automated tests (incl. 7kW & KiCad regressions)
└── docs/                  # Validation records, preview benchmarks & sample images
```

- **Cross-OS**: the offline capabilities above run on Windows, macOS and Linux with the Python standard library (Pillow or resvg-py optional for PNG). AD compile/export and PSIM `.psimsch` modeling/solving run on Windows through `handoff` / `run.bat` / `receive` or `package` / `build.bat`.
- **Clean delivery**: `deliver --clean` puts only project models, final drawings, `.xlsx` BOM (if any), simulation results (`.smv`/`.csv`/`.xlsx`) and waveform curves into the customer folder. JSON, scripts, batch files, logs and archives are blocked; nothing is zipped.

## Validation status and known limits

- Current release **v2.7.3** (2027-01-02): fourth-round deep-audit edge fixes: `pcb_review` removes exact-match short-circuiting when a top-level net coexists with a same-leaf KiCad hierarchical net (both `AC_L_IN` and `/Sub/AC_L_IN` are checked), preserves hierarchical subpaths when matching layer-change vias so `/A/VOUT_P` never borrows vias from `/B/VOUT_P` or top-level `VOUT_P`, matches hierarchical-prefixed nets (e.g. `/AC_L_EMI`) for `PCB_HIGH_CURRENT_NET_UNMATCHED` hints, places zone-containment 0 mm overlap `location` at the enclosed object center, caps acute-angle bucketing steps and guards non-finite coordinates; `merge_sch_net_zones` and `review_pcb` match `net_zones` case-insensitively without inserting duplicate keys; all three synced `params_sync.parse_si` copies accept tight prefixes such as `AC220V`, `DC750V` and `AC/DC100V`; `376` unit tests pass, `npm pack` ships 150 members (about 14.3–15.0 MB packed / 19.1–19.9 MB unpacked, one bundled font only); the pinned `npx` tag in the three `SKILL.md` examples is updated to `#v2.7.3`. Details in [CHANGELOG.md](CHANGELOG.md).
- v2.7.2 (2027-01-02): third-round independent-review fixes: every matched high-current alias net is now checked for current capacity (when `AC_L_IN` and `AC_L_FUSED` coexist on a board, an undersized `AC_L_FUSED` is no longer silently skipped, and layer-change vias are counted per net name); the `DRV_<ref>_*` backfill is restricted to power-switch designators (`Q*`/`M*`/`SW*`/`IGBT*`/`FET*`/`MOS*`/`MOSFET*`) and requires every other pin net of that part to be listed in the domain table and to fall in a single PCB domain (any unlisted or unconnected pin -> skipped, not guessed); the remaining `.get('params', {}).get(` calls in `pcb_review`, the three `reference_designs` copies and `review_engine` are rewritten to `(… or {})` so `params: null` no longer crashes; `366` unit tests pass, `npm pack` ships 150 members (about 15.0 MB packed / 19.9 MB unpacked, one bundled font only); the pinned `npx` tag in the three `SKILL.md` examples is updated to `#v2.7.2`. Details in [CHANGELOG.md](CHANGELOG.md).
- v2.7.1 (2027-01-02): second-round deep audit fixes: spatial pruning and a cached zone-containment check in the isolation spacing scan (an 800-vertex copper zone plus 3120 synthetic tracks drops from minutes to about 0.5 s with identical findings); a 0.5 mm grid index for the same-net acute-angle check (4000 segments under 0.1 s); Pillow 4K tall pages are limited by final output size (A4 portrait 3840×5811 and default A3 now render; A4 landscape keeps 2× supersampling), pixel guards added to resvg and PCB PNG output, dead `_fourk_scene` removed; high-current net aliases (`AC_L` → `AC_L_IN`) with an informational hint when a configured net is unmatched, `--sch-ir` backfills `net_zones` from plan JSON (`pcb-good.json` gains `VCC_5V_ISO: PRI_HV`); KiCad rotated-footprint NPTH oval slots use the absolute board-frame pad angle; `merge_reports` keeps `checked`; copper-zone edge distance uses real polygon vertices; copy-mode installer rolls back on failed replace; `params_sync` handles `params: null`, `AC/DC 100V` and non-finite floats; `351` unit tests pass, `npm pack` ships 150 members (about 15.0 MB packed / 19.9 MB unpacked, one bundled font only); the pinned `npx` tag in the three `SKILL.md` examples is updated to `#v2.7.1`. Details in [CHANGELOG.md](CHANGELOG.md).
- v2.7.0 (2027-01-02): sixth-round full-repo deep audit fixes across font/glyph audit and render guards, delivery archive/draft blocking, `params_sync` SI and turns-ratio parsing, AD schematic/7kW assets/DelphiScript (`ExportProject.pas` adds 579/579 `PIN|` rows, verified live in AD 26.4.1 in 11 s), KiCad/AD PCB copper-zone separation, minimum slot width, milliohm/divider chain checks, Keepout and 4K parity, PSIM shorted-element detection, full-cycle DFT, Fortran exponent handling and sweep validation, atomic CLI/installer updates with streaming SHA-256 checks, 48 MCP tool parameter alignment and CI/release gate hardening; `336` unit tests pass, `npm pack` ships 150 members (about 14.99 MB packed / 19.94 MB unpacked, one bundled font only); the pinned `npx` tag in the three `SKILL.md` examples is updated to `#v2.7.0`. Details in [CHANGELOG.md](CHANGELOG.md).
- v2.6.3 (2027-01-02): documentation wording fixes: the `npm pack` exact byte counts hard-coded in the 2.6.2 sections of `CHANGELOG.md` and `docs/VALIDATION.md` no longer matched after the final commit (a self-referential drift) and are replaced with approximations (150 members, about 14.96 MB packed and about 19.82 MB unpacked, one bundled font only); the pinned `npx` tag in the three `SKILL.md` examples is updated to `#v2.6.3`. Details in [CHANGELOG.md](CHANGELOG.md).
- v2.6.2 (2027-01-02): documentation wording fixes: the `THIRD_PARTY_NOTICES.md` files under `skills/ad-pcb` and `skills/ad-schematic` regain the `[参考来源](references/sources-and-lessons.md)` link at the end; the 2.6.1 sections of `CHANGELOG.md` and `docs/VALIDATION.md` are corrected (v2.6.1 changed no logic code; the three `mcp_server.py` files only updated their version string); the README character counts are updated to the measured values (1125 distinct CJK characters, 1250 distinct characters overall, 0 missing); the pinned `npx` tag in the three `SKILL.md` examples is updated to `#v2.6.2`. Details in [CHANGELOG.md](CHANGELOG.md).
- v2.6.1 (2027-01-02): third-party notices completed: `THIRD_PARTY_NOTICES.md` and the three `skills/*/THIRD_PARTY_NOTICES.md` register the bundled Source Han Sans SC Regular (SIL OFL 1.1) and replace the outdated "no font files are distributed" statement; the `AGENTS.md` no-modify rule gains a narrow allowance for appending entries or correcting statements that contradict the repository; `npm pack` sizes are given as approximations with measurement scope; both READMEs state that the 1124 CJK characters count hanzi, CJK punctuation and fullwidth forms together (1249 distinct characters, 0 missing); the pinned `npx` tag in the three `SKILL.md` examples is updated to `#v2.6.1`. Details in [CHANGELOG.md](CHANGELOG.md).
- v2.6.0 (2027-01-02): the three skills share one bundled Source Han Sans SC Regular file (SIL OFL 1.1); on machines without Chinese fonts, Pillow previews, PCB review drawings, efficiency plots, waveform plots and the resvg backend use it first for Chinese text; three synced `font_support.py` copies add per-character missing-glyph checks and write `glyph_coverage` into the JSON outputs; both READMEs gain a Chinese-fonts section; the pinned `npx` tag in the three `SKILL.md` examples is updated to `#v2.6.0`. Details in [CHANGELOG.md](CHANGELOG.md).
- v2.5.1 (2027-01-02): the SVG preview font fallback chain adds `Source Han Sans SC` (the `sans`/`cjk` chains in the three synced `canvas.py` copies); `waveforms.py`'s `SVG_FONTS` adds `Hiragino Sans GB`, `Noto Sans CJK KR`, `Source Han Sans SC`, `WenQuanYi Zen Hei` and `SimSun`, matching the canvas `sans` chain; the pinned `npx` tag in the three `SKILL.md` examples is updated to `#v2.5.1`. Full list in [CHANGELOG.md](CHANGELOG.md).
- v2.5.0 (2027-01-01): offline PNG previews (schematic `preflight`, PCB `review`/`render`, PSIM `waveforms`/`sweep`) gain `--scale <factor>`, `--4k` (3840 px wide) and `--dpi <72–600>` (default 96, written into the PNG pHYs chunk), with default output sizes unchanged; `--version` prints the same version JSON as `package.json` in `bin/cli.mjs` and all three `native_*.py`; the pinned `npx` tag in the three `SKILL.md` examples is updated to `#v2.5.0`. Full list in [CHANGELOG.md](CHANGELOG.md).
- v2.4.2 (2027-01-01): corrects the preview item in the "only the Python standard library" capability list from `SVG/PNG previews` to `SVG previews`; PNG previews still need the optional Pillow or resvg-py, as the Cross-OS bullet in this file and the `compatibility` field of all three `SKILL.md` files already state; the pinned `npx` tag in the three `SKILL.md` examples is updated to `#v2.4.2`.
- v2.4.1 (2027-01-01): fixes `npx … install` not auto-detecting `~/.zcode`, which made the following `check` fail; aligns all three `SKILL.md` examples to run `python scripts/native_*.py` from the skill directory, adds `Use when` triggers and pins the `npx` examples to tag `#v2.4.1`; ships `.claude-plugin/plugin.json` in the npm package with SPDX `LicenseRef-Proprietary`.
- Verified live on AD 26.4.1: `ExportProject.pas` and whole-project single-session batch `export` (RC and the 11-sheet, 172-part 7kW project) — `0 Error + 0 Warning`, `579/579` pins match, `11/11 text_review: passed`.
- **Not yet verified**: `ExportPcb.pas` / `ApplyPcbRules.pas` on real customer `.PcbDoc` files; the native `DEVICE_MOSFET1` thermal module; `kicad-cli` integration on a machine with KiCad installed (only the zero-dependency offline parser and `.kicad_dru` export were verified). Per-item evidence in [docs/VALIDATION.md](docs/VALIDATION.md).
- Portable tests: `python -m unittest discover -s tests -v`; no AD or PSIM needed.

## License and contact

This project is public but **not open source**; there is no default free-use or trial license. Use, modification, integration and redistribution require written authorization; see [LICENSE](LICENSE).

- Email: **<chuankangkk1@gmail.com>** for commercial licensing, cooperation and technical consulting only.
- Feedback: [open an issue](https://github.com/1837620622/ad-psim-pcb/issues/new/choose). Do not upload account credentials or confidential customer projects.
- Third-party product names indicate compatibility targets only and imply no affiliation or endorsement; see [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
