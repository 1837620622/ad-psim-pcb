# AD-PSIM-PCB

[简体中文](README.md) · **English**

[Changelog](CHANGELOG.md) · [Releases](https://github.com/1837620622/ad-psim-pcb/releases) · [Validation](docs/VALIDATION.md)

[![Release](https://img.shields.io/github/v/release/1837620622/ad-psim-pcb)](https://github.com/1837620622/ad-psim-pcb/releases/latest)
[![License: Proprietary](https://img.shields.io/badge/license-proprietary-c0392b)](LICENSE)
![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-3776ab)
![Altium Designer | KiCad 6-9 | PSIM](https://img.shields.io/badge/EDA-AD%20%7C%20KiCad%206--9%20%7C%20PSIM-2c3e50)
![Agent Skills](https://img.shields.io/badge/Agent%20Skills-3%20skills-6f42c1)
![CLI-First](https://img.shields.io/badge/mode-CLI--first%20%2B%2048%20optional%20MCP-0a7ea4)

Three skills for power electronics engineers and AI coding agents: **Altium Designer / KiCad 6–9 schematic authoring and electrical review (`ad-schematic`)**, **high-voltage PCB planning and review (`ad-pcb`)**, and **PSIM modeling, automated review and thermal sweep simulation (`psim-simulation`)**. The regression project is a **7kW SiC DC charger** (AC220V±20% input, DC200–750V / 20A max output, totem-pole bridgeless PFC 60–120kHz + isolated CLLC 80kHz, 1200V SiC MOSFETs).

**CLI-First by default**: each command is a stateless Python subcommand that exits when done, with no daemon process and no extra context tokens. 48 optional stdio MCP tools are available on demand for clients that need them.

> **Proprietary commercial project, not open source.** Use, modification and integration require written authorization; see [LICENSE](LICENSE). Email: **<chuankangkk1@gmail.com>**.
>
> **Engineering boundary**: 0 compile errors, 0 layout errors, `must_fix: 0` schematic/PCB review, or clean DRC **never** guarantees a board is ready to fabricate or safety-certified. Creepage/clearance, EMC, thermal tests and certification must be signed off by qualified engineers.

| | AD example | PSIM example |
| --- | --- | --- |
| Windows native export | ![AD native export](docs/images/ad-native-rc.png) | ![PSIM native export](docs/images/psim-native-rc.png) |
| Mac/Linux render (no AD/PSIM) | ![AD render](docs/images/ad-rc-render.png) | ![PSIM render](docs/images/psim-rc-render.png) |

The second row was produced on Linux without AD or PSIM. Compared pixel by pixel with the Windows native exports, dimensions match and 97.8% (AD) / 97.0% (PSIM) of non-background pixels line up within one pixel. See [docs/VALIDATION.md](docs/VALIDATION.md).

## 7kW SiC DC Charger Examples (v2.4.1 · Native EDA Exports)

The regression project has **12 × 1200V SiC MOSFETs** (4 totem-pole PFC + 4 CLLC primary + 4 secondary SR), an **11-sheet hierarchical schematic (172 parts, 141 nets, 579 pins)**, and a **PSIM 2026 resonant-stage model**. Every figure below is a native white-background export from **Altium Designer 26.4.1** or **PSIM 2026.0.0.7209**, not a Python-drawn stand-in:

- AD 26.4.1 live compile: **`0 Error + 0 Warning`**, **`579/579` pins 100% identical**, **`0 ERC`**;
- Offline `design_ingest.py` vs AD 26 `verify/nets.txt` and `export-project`: **`579/579` pins 100% match**;
- Single-session batch export: `native_ad.py export Charger_7kW_Module.PrjPcb out/sheets --dpi 35` → **`11/11 text_review: passed`** (0 overlaps, 0 outside, 0 text-line conflicts).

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
| ![PSIM 2026 7kW CLLC tank](docs/images/psim-7kw-cllc.png) | `charger-7kw-plan.json` is a simplified resonant-stage reference model (half-bridge SiC + secondary freewheeling diode rectifier for calibration and regression, not a full 12-SiC thermal simulation). PCB reviews and 36-point sweeps emit structured JSON / XLSX / DOCX reports that can be imported into the native tools for verification. |

## Three-Skill Overview

| Area | `ad-schematic` (AD / KiCad Schematics) | `ad-pcb` (AD / KiCad PCB) | `psim-simulation` (PSIM Simulation) |
| --- | --- | --- | --- |
| Modeling & Compat | Multi-sheet `.SchDoc`/`.PrjPcb` (byte-identical across OSes); 10 power-electronics symbols & 6 subcircuit templates; native library priority; zero-dep **KiCad 6–9** `.kicad_sch`/`.kicad_pro`/`.net` | Offline JSON / dump / PnP CSV & zero-dep **KiCad 6–9** `.kicad_pcb` (with `Edge.Cuts` slots); IPC-2152 trace width & via sizing | 24 elements calibrated on **PSIM 2026** (`XFLIP` & `LABEL` connectivity); Windows build kits & native API simulation |
| Rules & Review | Electrical review (dangling/single-pin/decoupling/typo nets, voltage derating, cross-isolation shorts, Y-cap totals, SiC negative turn-off / Miller clamp / Kelvin source, protection chain, MCU/CAN, BOM, params sync) | 12 PCB checks (sch↔PCB diff, isolation slots/clearance, keepout under isolators, IPC-2152/vias, gate loop, HV divider void, thermal vias, collisions, board-edge, DFM, acute angles, manual sign-off) | Automated pre-save model review (switch polarity, deadtime overlap, parameter magnitude, timestep, dangling/short) & waveform review; DFT 2–40th `THDi`/`DPF`, ripple, per-switch `ZVS` |
| Fab & Rules | HV net & net class summary (creepage set by PCB engineer per standards) | 4 fab presets (`hv-industrial-2oz` / `jlcpcb-4l-2oz` / `jlcpcb-2l` / `pcbway-2oz`) & KiCad 9+ HV `.kicad_dru` export | 36-point matrix sweep (176/220/264V × 200/350/500/750V × 20/50/100%) with analytical SiC loss estimation |
| Reports & Delivery | JSON / XLSX / DOCX review reports, `.xlsx` BOM, `RECORD=209` Note-annotated `.SchDoc` copies, clean delivery | JSON / XLSX / DOCX review reports, engineering-drawing-style SVG/PNG review previews, clean delivery | Multi-sheet waveform/harmonics/ZVS Excel, 36-point `sweep_summary.xlsx`, curves PNG, clean delivery |

## Quick Start

### 1. Install (recommended)

Requires [Node.js](https://nodejs.org/) 18+, [Git](https://git-scm.com/) and [Python](https://www.python.org/downloads/) 3.10+:

```bash
npx -y github:1837620622/ad-psim-pcb
```

It installs all three skills (`ad-schematic`, `ad-pcb`, `psim-simulation`) into `~/.agents/skills` and `~/.claude/skills` (plus `~/.zcode/skills` when present), checks Python/Pillow, and detects Altium Designer, PSIM and optional `kicad-cli`.

```bash
npx -y github:1837620622/ad-psim-pcb install --all       # install into all known agent directories
npx -y github:1837620622/ad-psim-pcb check               # verify installed copies match this release
npx -y github:1837620622/ad-psim-pcb doctor              # inspect Python, Pillow, AD, PSIM, kicad-cli
npx -y github:1837620622/ad-psim-pcb uninstall           # remove directories created by this installer
python scripts/install_skills.py --all --link            # symlink install from a local clone
```

### 2. CLI-First stateless invocation (recommended)

```bash
npx -y github:1837620622/ad-psim-pcb ad env
npx -y github:1837620622/ad-psim-pcb pcb env
npx -y github:1837620622/ad-psim-pcb psim env

python skills/ad-schematic/scripts/native_ad.py preflight skills/ad-schematic/assets/charger-7kw/good-plan.json work/ad-pre --require-bom
python skills/ad-schematic/scripts/native_ad.py review skills/ad-schematic/assets/charger-7kw/good-plan.json work/ad-rev --params skills/ad-schematic/assets/charger-7kw/params-7kw.json
python skills/ad-schematic/scripts/native_ad.py review skills/ad-schematic/assets/charger-7kw/charger-7kw-sample.kicad_sch work/kicad-rev
python skills/ad-schematic/scripts/native_ad.py calc work/calc --spec skills/ad-schematic/assets/charger-7kw/params-7kw.json
python skills/ad-schematic/scripts/native_ad.py sync-params skills/ad-schematic/assets/charger-7kw/params-7kw.json --psim-out work/synced/params.txt --simulink-out work/synced/params.m
python skills/ad-schematic/scripts/native_ad.py export proj/Charger_7kW_Module.PrjPcb out/sheets --dpi 35  # Windows + AD single-session batch export
python skills/ad-pcb/scripts/native_pcb.py rules work/rules.json --copper-oz 2.0 --kicad-dru work/hv.kicad_dru
python skills/ad-pcb/scripts/native_pcb.py review skills/ad-pcb/assets/charger-7kw/pcb-good.json work/pcb-rev --fab jlcpcb-4l-2oz --sch-ir skills/ad-schematic/assets/charger-7kw/good-plan.json
python skills/ad-pcb/scripts/native_pcb.py review skills/ad-pcb/assets/charger-7kw/charger-7kw-sample.kicad_pcb work/kpcb-rev --sch-ir skills/ad-schematic/assets/charger-7kw/charger-7kw-sample.kicad_sch
python skills/psim-simulation/scripts/check_layout.py skills/psim-simulation/assets/charger-7kw/charger-7kw-plan.json --strict
python skills/psim-simulation/scripts/native_psim.py review skills/psim-simulation/assets/charger-7kw/charger-7kw-plan.json work/psim-rev
python skills/psim-simulation/scripts/native_psim.py sweep work/sweep --count 36
python skills/psim-simulation/scripts/analyze_waveform.py result/native.csv --signal V_OUT --signal V_SW --xlsx result/waveforms.xlsx
```

### 3. Optional stdio MCP mode (48 tools)

```bash
claude mcp add ad-psim-pcb -- npx -y github:1837620622/ad-psim-pcb mcp
claude mcp add ad-pcb -- npx -y github:1837620622/ad-psim-pcb mcp --pcb-only
```

## Cross-OS & Delivery

- Planning, checks, schematic/PCB review, KiCad ingestion, `.SchDoc`/`.PrjPcb` creation, `.kicad_dru` export, SVG/PNG previews, offline linear pre-simulation, sweep matrices and XLSX/DOCX reports run on Windows, macOS and Linux using only the Python standard library (Pillow or resvg-py optional for PNG). Native AD/PSIM execution runs on Windows via `handoff`/`run.bat`/`receive` or `package`/`build.bat`.
- `deliver --clean` copies only project models, native drawings, BOM `.xlsx` (if any), simulation results and waveform curves into the customer folder—never JSON, scripts, batch files, logs or archives.

## Repository Layout

```text
ad-psim-pcb/
├── skills/
│   ├── ad-schematic/      # AD & KiCad schematics, hierarchy, BOM & electrical review
│   ├── ad-pcb/            # AD & KiCad HV PCB planning, IPC-2152, PCB checks & previews
│   └── psim-simulation/   # PSIM 2026-calibrated models, review, thermal sweep & sim
├── bin/cli.mjs            # npx entry: setup + CLI-first passthrough (ad/pcb/psim) + optional mcp
├── scripts/               # Python installer (install_skills.py)
├── tests/                 # Portable automated tests (incl. 7kW & KiCad regressions)
└── docs/                  # Validation records, preview benchmarks & sample images
```

## Validation & License

- Current release **v2.4.1** (2027-01-01): fixes `npx … install` not auto-detecting `~/.zcode`, which made the following `check` fail; aligns all three `SKILL.md` examples to run `python scripts/native_*.py` from the skill directory, adds `Use when` triggers and pins the `npx` examples to `#v2.4.1`; ships `.claude-plugin/plugin.json` in the npm package with SPDX `LicenseRef-Proprietary`. Full list in [CHANGELOG.md](CHANGELOG.md).

See [docs/VALIDATION.md](docs/VALIDATION.md) for verified native evidence (`ExportProject.pas` and single-session batch `export` verified live on AD 26.4.1 against both `RC_Filter` and the 11-sheet 172-part 7kW project: `0 Error + 0 Warning`, `579/579` pins match, `11/11 text_review: passed`) and the items not yet verified (`ExportPcb.pas`/`ApplyPcbRules.pas` not yet tested on customer `.PcbDoc` files, native `DEVICE_MOSFET1` thermal module not yet run, `kicad-cli` not present on the validation host). Run `python -m unittest discover -s tests -v` for portable verification.

Proprietary commercial license; see [LICENSE](LICENSE). Contact: **<chuankangkk1@gmail.com>**. Product names indicate compatibility targets only; see [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
