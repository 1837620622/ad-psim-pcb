# AD-PSIM-PCB

**简体中文** · [English](README.en.md)

[更新记录](CHANGELOG.md) · [发布版本](https://github.com/1837620622/ad-psim-pcb/releases) · [实测记录](docs/VALIDATION.md) · [兼容说明](COMPATIBILITY.md)

[![checks](https://github.com/1837620622/ad-psim-pcb/actions/workflows/checks.yml/badge.svg)](https://github.com/1837620622/ad-psim-pcb/actions/workflows/checks.yml)
[![Release](https://img.shields.io/github/v/release/1837620622/ad-psim-pcb)](https://github.com/1837620622/ad-psim-pcb/releases/latest)
[![License: Proprietary](https://img.shields.io/badge/license-proprietary-c0392b)](LICENSE)
![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-3776ab)
![Altium Designer | KiCad 6-9 | PSIM](https://img.shields.io/badge/EDA-AD%20%7C%20KiCad%206--9%20%7C%20PSIM-2c3e50)
![Agent Skills](https://img.shields.io/badge/Agent%20Skills-3%20skills-6f42c1)
![CLI-First](https://img.shields.io/badge/mode-CLI--first%20%2B%2048%20optional%20MCP-0a7ea4)

给 AI 编程助手（Claude Code、Codex、Cursor 等）用的一个插件、三项电力电子工程技能：

- **`ad-schematic`**：Altium Designer / KiCad 6–9 原理图建模、电气审图与 BOM；
- **`ad-pcb`**：高压电源 PCB 的载流计算、板厂规则导出、12 项审板与审板预览图；
- **`psim-simulation`**：PSIM 建模、模型与波形自动审阅、36 工况热损扫描。

回归测试工程是一台 **7kW SiC 直流充电模块**：AC220V±20% 输入、DC200~750V / 20A 输出，图腾柱无桥 PFC 60~120kHz + 隔离 CLLC 80kHz，12 颗 1200V SiC MOSFET，11 页层次原理图共 172 个器件、579 个引脚。

默认走 **CLI-First**：每条命令都是一次无状态的 Python 调用，执行完就退出，不留后台常驻进程，也不额外占上下文 token。客户端只认 MCP 时，再按需启动 48 个 stdio 工具，可以按技能裁剪。

> **专有商业授权，不是开源项目。** 使用、修改和集成需要书面授权，见 [LICENSE](LICENSE)。联系邮箱：**<chuankangkk1@gmail.com>**。

## 为什么要有这套东西

一台 7kW 高压电源的图纸是这样堆出来的：在 AD 里一页页摆元件、连网络、对位号，用眼睛查悬空脚和跨隔离直连；PCB 线宽过孔按 IPC-2152 手工查表；PSIM 里改一个参数就要重跑、重读波形、再抄进 Excel。11 页 579 个引脚，任何一处改错都得从头对一遍。

这套技能把其中能算的部分交给脚本，把只有原生软件能做的部分交给 Windows 真机，中间每一步都可以复算：

- 输入是结构化的 `plan.json`（也直接读 KiCad 6–9 工程、PCB dump、PnP CSV），不是随手一句提示词；
- 布局预检、审图、12 项审板、IPC-2152 载流计算、`.SchDoc`/`.PrjPcb` 生成、`.kicad_dru` 导出、SVG 预览、离线线性预仿真、热损扫描、XLSX/DOCX 报告，在 Windows、macOS、Linux 上只用 Python 标准库就能跑；
- AD 编译出图、PSIM 建模求解要回到装了软件的 Windows 机器，用 `handoff` / `receive`（或 `package` / `build.bat`）交接，回来再逐引脚、逐文字、逐波形核对，最后 `deliver --clean` 只把工程模型、图纸、BOM 和仿真结果交给客户。

动手之前先看边界：

- 编译 0 error、预检 0 error、审图 `must_fix: 0` 或 PCB DRC 通过，**都不等于**可以直接下单制板或通过安规认证。爬电距离、电气间隙、EMC、热设计和安规测试必须由工程师按 IEC 61851 / GB/T 18487 / IEC 60664 等标准最终确认。
- 热损扫描与离线预仿真属于解析估算（结果里标 `estimated`），不是 PSIM 原生求解；交付的波形必须来自真实 PSIM 求解器。
- 哪些在真机上跑过、哪些没有，单独列在下文「验证状态与已知限制」里，没有含糊过去的地方。

## 工作流程

```mermaid
flowchart TB
    U["工程师的一句话或一份 plan.json<br/>例：按 7kW 参数生成 11 页层次原理图并审图"] --> S["AI 助手读取 SKILL.md<br/>ad-schematic · ad-pcb · psim-simulation"]
    S --> E["无状态 CLI（推荐）<br/>npx … ad / pcb / psim 子命令<br/>或按需启用 48 个 stdio MCP 工具"]
    E --> A["ad-schematic<br/>plan.json → .SchDoc / .PrjPcb<br/>KiCad 6–9 读入 · 电气审图 · BOM"]
    E --> B["ad-pcb<br/>IPC-2152 载流 · 规则 JSON / .kicad_dru<br/>12 项高压审板 · 预览图"]
    E --> C["psim-simulation<br/>plan.json 校验 · 模型与波形审阅<br/>36 工况热损扫描 · DFT / ZVS"]
    A --> V["离线回读校验<br/>check_layout · design_ingest · preflight · review"]
    B --> V
    C --> V
    V -->|不需要原生软件| R["deliver --clean<br/>只有工程模型、图纸、BOM 与仿真结果"]
    V -->|需要 AD 26 / PSIM 2026 原生执行，Windows 宿主| N["handoff → run.bat → receive<br/>package → build.bat → receive"]
    N --> W["verify 逐引脚对账 · text_review 检查图面文字<br/>compare 逐点比较波形"]
    W --> R
```

离线预检通过之后才进到 Windows 原生那一步；原生执行回来的结果如果不一致（引脚、文字或波形），`verify` / `text_review` / `compare` 会报错并把差异列出来，而不是当成通过。

## 实机样张

### 7kW SiC 直流充电模块（v2.7.3 · AD 26.4.1 / PSIM 2026 原生导出）

以下全是 **Altium Designer 26.4.1** 和 **PSIM 2026.0.0.7209** 原生导出的白底图，没有用 Python 画示意图：

- AD 26.4.1 实机编译：`0 Error + 0 Warning`，`579/579` 引脚 100% 一致（0 漏 / 0 多 / 0 差异），`0 ERC`；
- 离线 `design_ingest.py` 对 AD 26 的 `verify/nets.txt` 与 `export-project`：`579/579` 引脚 100% 一致；
- 单次会话批量导出 `native_ad.py export Charger_7kW_Module.PrjPcb out/sheets --dpi 35`：`11/11 text_review: passed`（0 重叠 / 0 越界 / 0 压线）。

| AD26 原生导出 · 11 页顶层总览（`text_review: passed`） | AD26 原生导出 · 4 管图腾柱 PFC（`text_review: passed`） |
| --- | --- |
| ![AD26 7kW 11 页顶层总览](docs/images/ad-7kw-top.png) | ![AD26 7kW 4 管图腾柱 PFC](docs/images/ad-7kw-pfc.png) |

| AD26 原生导出 · 全桥 CLLC 原边（`text_review: passed`） | AD26 原生导出 · 4 管 SiC 同步整流副边（`text_review: passed`） |
| --- | --- |
| ![AD26 7kW CLLC 原边](docs/images/ad-7kw-cllc-pri.png) | ![AD26 7kW CLLC 副边同步整流](docs/images/ad-7kw-cllc-sec.png) |

| AD26 原生导出 · 4 路完整 SiC 隔离驱动（`UCC21750`） | AD26 原生导出 · 双绕组反激辅助电源 + 双 LDO |
| --- | --- |
| ![AD26 7kW SiC 隔离驱动](docs/images/ad-7kw-driver.png) | ![AD26 7kW 辅助电源](docs/images/ad-7kw-auxpsu.png) |

| PSIM 2026 原生导出 · CLLC 谐振级（`text_review: passed`） | 交付边界说明 |
| --- | --- |
| ![PSIM 2026 7kW CLLC 谐振级](docs/images/psim-7kw-cllc.png) | `charger-7kw-plan.json` 是简化的谐振级参考模型（半桥 SiC + 副边续流二极管整流），用于校准与回归测试，不替代全桥 12 管满载热仿真。PCB 审板与 36 工况扫描输出 JSON / XLSX / DOCX 结构化报告，可导入原生软件核验。 |

### 没装 AD / PSIM 时的离线渲染

| | AD 示例 | PSIM 示例 |
| --- | --- | --- |
| Windows 原生导出 | ![AD 原生导出](docs/images/ad-native-rc.png) | ![PSIM 原生导出](docs/images/psim-native-rc.png) |
| Mac/Linux 渲染（没装 AD/PSIM） | ![AD 渲染](docs/images/ad-rc-render.png) | ![PSIM 渲染](docs/images/psim-rc-render.png) |

第二行由本包在没装 AD、PSIM 的 Linux 上生成。与第一行的 Windows 原生导出逐像素比较：图像尺寸相同；只看线条和文字（不算白底），AD 有 97.8%、PSIM 有 97.0% 的像素在 1 像素内对齐。比较方法见 [docs/VALIDATION.md](docs/VALIDATION.md)。

## 三项技能概览

| 维度 | `ad-schematic`（AD / KiCad 原理图） | `ad-pcb`（AD / KiCad PCB） | `psim-simulation`（PSIM 仿真） |
| --- | --- | --- | --- |
| 建模与兼容 | 多页层次 `.SchDoc`/`.PrjPcb`（跨系统字节一致）；10 类电力电子符号与 6 套子电路模板；原生库优先；零依赖读取 **KiCad 6–9** `.kicad_sch`/`.kicad_pro`/`.net` | 离线读取 JSON / dump / PnP CSV 及零依赖 **KiCad 6–9** `.kicad_pcb`（含 `Edge.Cuts` 铣槽）；IPC-2152 载流线宽与过孔计算 | 24 类经 **PSIM 2026** 实机校准的元件（含 `XFLIP`/`LABEL` 连通）；Windows 构建包与原生 API 建模求解 |
| 规则与审查 | 电气审图（悬空/单脚/去耦/相近网名、电压域降额、跨隔离直连、Y 电容、SiC 负压/米勒钳位/开尔文源、保护链、MCU/CAN、BOM、参数一致性） | PCB 检查 12 项（双向一致性、隔离铣槽/间距、隔离底 Keepout、载流过孔、SiC 驱动环路、分压下禁铜、热过孔、碰撞/出框、板边距、DFM、锐角、人工签署） | 自动审模型（开关方向、死区重叠、参数数量级、步长合理性、悬空短接）与波形审阅；DFT 2–40 次谐波 `THDi`/`DPF`、纹波、逐开关 `ZVS` |
| 板厂与规则 | 高压网络与 net class 清单（爬电由 PCB 工程师按标准定） | 4 套板厂预设（`hv-industrial-2oz` / `jlcpcb-4l-2oz` / `jlcpcb-2l` / `pcbway-2oz`）与 KiCad 9+ 高压 `.kicad_dru` | 36 工况批量扫描（176/220/264V × 200/350/500/750V × 20/50/100%）与解析热损估算 |
| 报告与交付 | JSON / XLSX / DOCX 审图报告、`.xlsx` BOM、`.SchDoc` 副本 `RECORD=209` Note 批注、干净交付目录 | JSON / XLSX / DOCX 审板报告、白底工程图风格 SVG/PNG 审板预览图、干净交付目录 | 多工作表波形/谐波/ZVS Excel、36 工况 `sweep_summary.xlsx`、曲线 PNG、干净交付目录 |

## 快速开始

### 1. 安装

先装好 [Node.js](https://nodejs.org/) 18+、[Git](https://git-scm.com/) 和 [Python](https://www.python.org/downloads/) 3.10+：

```bash
npx -y github:1837620622/ad-psim-pcb
```

安装器会：

1. 把 `ad-schematic`、`ad-pcb`、`psim-simulation` 三项技能装到 `~/.agents/skills` 与 `~/.claude/skills`（检测到 `~/.zcode` 时一并安装）；
2. 检查 Python，并自动补齐可选 Pillow（Python 3.11+，用于高清 PNG 预览和波形曲线；没有 Pillow 时用 resvg-py 或标准库 SVG）；
3. 探测本机的 Altium Designer、PSIM 和可选 `kicad-cli`。

其他安装命令：

```bash
npx -y github:1837620622/ad-psim-pcb install --all       # 装到全部已知 Agent 目录
npx -y github:1837620622/ad-psim-pcb check               # 检查已装技能是否为最新
npx -y github:1837620622/ad-psim-pcb doctor              # 检查 Python、Pillow、AD、PSIM、kicad-cli
npx -y github:1837620622/ad-psim-pcb uninstall           # 卸载由本安装器创建的目录
npx -y github:1837620622/ad-psim-pcb --version           # 输出版本 JSON（与 package.json 一致）
python scripts/install_skills.py --all --link            # 克隆后以软链接方式安装
```

### 2. CLI-First 调用（推荐）

每条命令直接透传执行对应技能，不需要启动后台常驻 MCP 进程：

```bash
# 通过 npx 透传（或直接用 python skills/<技能>/scripts/native_*.py）
npx -y github:1837620622/ad-psim-pcb ad env
npx -y github:1837620622/ad-psim-pcb pcb env
npx -y github:1837620622/ad-psim-pcb psim env

# AD / KiCad 原理图：7kW 11 页预检、审图、BOM、计算书、单源参数同步与单次会话批量出图
python skills/ad-schematic/scripts/native_ad.py preflight skills/ad-schematic/assets/charger-7kw/good-plan.json work/ad-pre --require-bom
python skills/ad-schematic/scripts/native_ad.py review skills/ad-schematic/assets/charger-7kw/good-plan.json work/ad-rev --params skills/ad-schematic/assets/charger-7kw/params-7kw.json
python skills/ad-schematic/scripts/native_ad.py review skills/ad-schematic/assets/charger-7kw/charger-7kw-sample.kicad_sch work/kicad-rev
python skills/ad-schematic/scripts/native_ad.py calc work/calc --spec skills/ad-schematic/assets/charger-7kw/params-7kw.json
python skills/ad-schematic/scripts/native_ad.py sync-params skills/ad-schematic/assets/charger-7kw/params-7kw.json --psim-out work/synced/params.txt --simulink-out work/synced/params.m
python skills/ad-schematic/scripts/native_ad.py export proj/Charger_7kW_Module.PrjPcb out/sheets --dpi 35  # Windows + AD 单次会话批量导出全部页

# AD / KiCad PCB：载流与安规计算、规则 JSON（rules 的参数是输出路径）与 KiCad 9+ .kicad_dru 导出、审板
python skills/ad-pcb/scripts/native_pcb.py rules work/rules.json --copper-oz 2.0 --kicad-dru work/hv.kicad_dru
python skills/ad-pcb/scripts/native_pcb.py review skills/ad-pcb/assets/charger-7kw/pcb-good.json work/pcb-rev --fab jlcpcb-4l-2oz --sch-ir skills/ad-schematic/assets/charger-7kw/good-plan.json
python skills/ad-pcb/scripts/native_pcb.py review skills/ad-pcb/assets/charger-7kw/charger-7kw-sample.kicad_pcb work/kpcb-rev --sch-ir skills/ad-schematic/assets/charger-7kw/charger-7kw-sample.kicad_sch

# PSIM：严格预检、自动审模型、36 工况扫描与波形分析
python skills/psim-simulation/scripts/check_layout.py skills/psim-simulation/assets/charger-7kw/charger-7kw-plan.json --strict
python skills/psim-simulation/scripts/native_psim.py review skills/psim-simulation/assets/charger-7kw/charger-7kw-plan.json work/psim-rev
python skills/psim-simulation/scripts/native_psim.py sweep work/sweep --count 36
python skills/psim-simulation/scripts/analyze_waveform.py result/native.csv --signal V_OUT --signal V_SW --xlsx result/waveforms.xlsx
```

离线 PNG 预览（原理图 `preflight` 的 `*.preview.png`、PCB `review`/`render`、PSIM `waveforms`/`sweep`）都支持三个只影响 PNG 的参数：`--scale <倍数>`（相对默认像素尺寸，默认 1，0–20）、`--4k`（输出宽 3840 像素、高按原比例）和 `--dpi <72–600>`（默认 96，写入 PNG 的 pHYs 分辨率元数据）；`--scale` 与 `--4k` 互斥。不指定时输出像素尺寸与之前相同（如波形 1600 宽、效率图 1000×640、审板图 1872×1281），SVG 输出与这三个参数无关。例：

```bash
python skills/psim-simulation/scripts/native_psim.py sweep work/sweep --count 36 --4k --dpi 300
python skills/ad-pcb/scripts/native_pcb.py review skills/ad-pcb/assets/charger-7kw/pcb-good.json work/pcb-rev --fab jlcpcb-4l-2oz --scale 2 --dpi 300
```

### 中文字体

- 三个技能共用仓库里唯一一份内置字体 **Source Han Sans SC Regular**（思源黑体简体，SIL OFL 1.1）：`skills/ad-schematic/assets/fonts/SourceHanSansSC-Regular.otf`（16,529,832 字节 ≈ 15.8 MB，SHA-256 `f1d86111…a5637256`），许可全文 `assets/fonts/LICENSE.txt`，来源与覆盖统计见 [assets/fonts/README.md](skills/ad-schematic/assets/fonts/README.md)。来源为 Adobe 官方 Release `2.005R` 的 `09_SourceHanSansSC.zip`（官方 SHA-256 `ef7364f7…b032ff1`）。
- **没装任何中文字体的机器也能出中文图**：Pillow 路径（`pil_font`、`Raster`、仿原生 `Gdi`、PCB 审板预览、效率曲线、波形图）与 resvg 后端在文本含 CJK 字符时优先用内置字体，失败才回退原有系统字体候选链；纯拉丁文本仍用原来的 Arial / Liberation / Times / DejaVu，英文图输出保持不变。
- **实测覆盖**：GB2312 全部 **6763 / 6763** 个汉字（一级 3755、二级 3008）、ASCII 95 / 95、常用符号 `− – — ± × ÷ ≥ ≤ ° ％ ‰ · … “ ” ‘ ’ （ ） 【 】 《 》 、 。 ， ； ： ？ ！ ￥ √ ✓ ｜ η Ω μ` 全含；三个技能内全部中文文案（汉字、中文标点（U+3000–303F）与全角字符（U+FF00–FFEF）合计 1125 个不同 CJK 字符，去重共 1250 个不同字符）缺字 0。
- **逐字符缺字报警**：渲染前按 Pillow 字形掩码与 `.notdef` 比对逐字检查，内置字体也没有的字（例如 CJK 扩展 B 的 `𠀀`）会在 stderr 列出（`字体缺少以下字形，这些字符无法渲染: …`），并写入该命令 JSON 输出的 `glyph_coverage`（`missing_chars`、`missing_count`、`warning`、`font_source`、`bundled_font`），不再静默画方块。
- **SVG 文本依赖查看器字体**：SVG 导出的 `font-family` 回退链已含 `Source Han Sans SC` 和各平台中文字体，但文件不内嵌字形，打开它的机器需要有对应字体；SVG 不做缺字检查。

三段 `native_*.py` 各自带哪些子命令：

| 入口 | 子命令 |
| --- | --- |
| `ad-schematic` | `env` `check` `preflight` `create` `import` `edit` `open` `render` `screenshot` `export` `export-project` `review` `bom` `calc` `sync-params` `handoff` `receive` `verify` `compare` `deliver` `run-script` |
| `ad-pcb` | `env` `calc` `rules` `ingest` `review` `render` `export-pcb` `deliver` |
| `psim-simulation` | `env` `version` `check` `preflight` `create` `inspect` `edit` `plan-edit` `render` `screenshot` `simulate` `presim` `package` `handoff` `receive` `waveforms` `review` `sweep` `calc` `compare` `sync-params` `to-python` `export` `build` `open` `deliver` |

```bash
python skills/psim-simulation/scripts/native_psim.py --help
```

### 3. 可选：按需 stdio MCP 模式（48 个工具）

客户端不支持技能目录、只认 MCP 协议时再启用（可按技能裁剪，减少工具列表的 token 开销）：

```bash
claude mcp add ad-psim-pcb -- npx -y github:1837620622/ad-psim-pcb mcp               # 全套件 48 个工具
claude mcp add ad-pcb -- npx -y github:1837620622/ad-psim-pcb mcp --pcb-only         # 仅 PCB 7 个工具
```

<details>
<summary>48 个可选 MCP 工具一览</summary>

| 技能 | 工具数 | 工具名 |
| --- | --- | --- |
| `ad-schematic` | 19 | `ad_env`, `ad_check`, `ad_preflight`, `ad_create`, `ad_import`, `ad_edit`, `ad_render`, `ad_screenshot`, `ad_verify`, `ad_export`, `ad_export_project`, `ad_review`, `ad_bom`, `ad_calc`, `ad_sync_params`, `ad_deliver`, `ad_handoff`, `ad_receive`, `ad_compare` |
| `ad-pcb` | 7 | `pcb_env`, `pcb_calc`, `pcb_rules`, `pcb_review`, `pcb_render`, `pcb_export`, `pcb_deliver` |
| `psim-simulation` | 22 | `psim_env`, `psim_check`, `psim_preflight`, `psim_presim`, `psim_plan_edit`, `psim_inspect`, `psim_edit`, `psim_create`, `psim_package`, `psim_render`, `psim_screenshot`, `psim_simulate`, `psim_measure`, `psim_waveforms`, `psim_review`, `psim_sweep`, `psim_calc`, `psim_export`, `psim_deliver`, `psim_handoff`, `psim_receive`, `psim_compare` |

</details>

## 目录结构

```text
ad-psim-pcb/
├── skills/
│   ├── ad-schematic/      # AD & KiCad 原理图建模、多页层次、BOM 与电气审图
│   ├── ad-pcb/            # AD & KiCad 高压 PCB 规划、IPC-2152、PCB 检查与预览
│   └── psim-simulation/   # PSIM 2026 标定建模、自动审阅、热损扫频与仿真
├── bin/cli.mjs            # npx 入口：安装 + CLI-First 透传（ad/pcb/psim）+ 可选 mcp
├── scripts/               # Python 安装器（install_skills.py）
├── tests/                 # 可移植自动化测试（含 7kW 与 KiCad 回归）
└── docs/                  # 验证记录、预览后端对比与示例图
```

- **跨系统**：上表离线能力在 Windows、macOS、Linux 用 Python 标准库完成（PNG 可选 Pillow 或 resvg-py）。AD 编译/出图与 PSIM `.psimsch` 建模/求解在 Windows 上通过 `handoff` / `run.bat` / `receive` 或 `package` / `build.bat` 完成。
- **干净交付**：`deliver --clean` 输出的客户目录只含工程模型、正式图纸、`.xlsx` BOM（如有）、仿真结果（`.smv`/`.csv`/`.xlsx`）和波形曲线，自动拦截 JSON、脚本、批处理、日志和压缩包，不打压缩包。

## 验证状态与已知限制

- 当前版本 **v2.7.3**（2027-01-02）：第四轮深审边界修复：`pcb_review` 解除顶层网与 KiCad 层次同名网共存时的短路漏检（`AC_L_IN` 与 `/Sub/AC_L_IN` 逐一受检），换层过孔对齐保留层次子路径（`/A/VOUT_P` 不再误借 `/B/VOUT_P` 或顶层过孔），层次前缀网名（如 `/AC_L_EMI`）正常触发 `PCB_HIGH_CURRENT_NET_UNMATCHED` 提示，覆铜内含重叠定位点指向入内对象中心，维 11 锐角分桶封顶步数并防护非有限坐标；`merge_sch_net_zones` 与 `review_pcb` 的 `net_zones` 匹配改为大小写无关且不插重复键；三份 `params_sync.parse_si` 支持紧贴 `AC220V`/`DC750V`/`AC/DC100V` 前缀；`376` 项单元测试全过，`npm pack` 约 150 个成员（压缩后约 14.3–15.0 MB / 解压后约 19.1–19.9 MB，仅含一份内置字体）；三份 `SKILL.md` 的 `npx` 固定 tag 更新为 `#v2.7.3`。完整说明见 [CHANGELOG.md](CHANGELOG.md)。
- v2.7.2（2027-01-02）：第三轮独立复核修复：大电流网别名共存时逐个命中网检查载流（`AC_L_IN` 与 `AC_L_FUSED` 同板时后者过细不再漏检，换层过孔也按各自网名统计）；`DRV_<位号>_*` 回填收紧为只对功率开关位号（`Q*`/`M*`/`SW*`/`IGBT*`/`FET*`/`MOS*`/`MOSFET*`）生效，且要求该位号除 DRV 外的全部引脚网络均已入表并同属唯一一个 PCB 域（有未入表或未连线引脚就跳过不猜）；`pcb_review`、三份 `reference_designs` 与 `review_engine` 其余 `.get('params', {}).get(` 写法统一改为 `(… or {})`，`params: null` 不再崩；`366` 项单元测试全过，`npm pack` 约 150 个成员（压缩后约 15.0 MB / 解压后约 19.9 MB，仅含一份内置字体）；三份 `SKILL.md` 的 `npx` 固定 tag 更新为 `#v2.7.2`。完整说明见 [CHANGELOG.md](CHANGELOG.md)。
- v2.7.1（2027-01-02）：第二轮深审修复：隔离间距检查加空间剪枝与覆铜内含缓存（800 顶点覆铜 + 3120 段合成板由分钟级降到约 0.5 s，结果与旧版逐条一致）；同网锐角检查改 0.5mm 网格索引（4000 段单网 < 0.1 s）；Pillow 4K 高页面按最终尺寸判限（A4 竖版 3840×5811、A3 默认都能出图，A4 横版保留 2× 超采样），resvg 与 PCB 出图补像素上限，删 `_fourk_scene` 死代码；大电流网名支持 `AC_L`→`AC_L_IN` 别名并对未匹配前缀网发提示，`--sch-ir` 读计划 JSON 时回填 `net_zones`（`pcb-good.json` 补 `VCC_5V_ISO: PRI_HV`）；KiCad 旋转封装 NPTH 椭圆槽角度按板坐标绝对角修正；`merge_reports` 保留 `checked`；覆铜板边距按多边形真实顶点计算；安装器复制模式替换失败可回滚旧目录；`params_sync` 修 `params: null`、`AC/DC 100V` 与非有限值解析；`351` 项单元测试全过，`npm pack` 约 150 个成员（压缩后约 15.0 MB / 解压后约 19.9 MB，仅含一份内置字体）；三份 `SKILL.md` 的 `npx` 固定 tag 更新为 `#v2.7.1`。完整说明见 [CHANGELOG.md](CHANGELOG.md)。
- v2.7.0（2027-01-02）：第六轮全仓深度审计修复：覆盖字体/缺字审计与渲染安全、交付禁打包与草稿拦截、参数同步 SI/匝比解析、AD 原理图与 7kW 样例/DelphiScript（`ExportProject.pas` 新增 579/579 `PIN|` 行并在 AD 26.4.1 11 秒实机验证）、KiCad/AD PCB 覆铜分离/最小槽宽/毫欧与分压链/Keepout/4K 一致性、PSIM 短接检测/DFT 整周期/Fortran 指数/扫参校验、CLI/安装器原子更新与流式校验、48 MCP 工具参数对齐及 CI/Release 门禁强化；`336` 项单元测试全过，`npm pack` 约 150 个成员（约 14.99 MB / 解压后约 19.94 MB，仅含一份内置字体）；三份 `SKILL.md` 的 `npx` 固定 tag 更新为 `#v2.7.0`。完整说明见 [CHANGELOG.md](CHANGELOG.md)。
- v2.6.3（2027-01-02）：文档口径修正：`CHANGELOG.md` 2.6.2 节与 `docs/VALIDATION.md` v2.6.2 节里写死的 `npm pack` 精确字节数（定稿提交后重测不再一致，属自指漂移）改为约数表述（150 个成员，压缩后约 14.96 MB、解压后约 19.82 MB，仅含一份字体）；三份 `SKILL.md` 的 `npx` 固定 tag 更新为 `#v2.6.3`。完整说明见 [CHANGELOG.md](CHANGELOG.md)。
- v2.6.2（2027-01-02）：文档口径修正：`skills/ad-pcb`、`skills/ad-schematic` 的 `THIRD_PARTY_NOTICES.md` 末尾补回 `[参考来源](references/sources-and-lessons.md)` 链接；`CHANGELOG.md` 2.6.1 节与 `docs/VALIDATION.md` v2.6.1 节更正为准确表述（v2.6.1 未改动逻辑代码，三份 `mcp_server.py` 仅更新版本号字符串）；中英文 README 的字符计数更新为实测值（1125 个不同 CJK 字符，去重共 1250 个不同字符，缺字 0）；三份 `SKILL.md` 的 `npx` 固定 tag 更新为 `#v2.6.2`。完整说明见 [CHANGELOG.md](CHANGELOG.md)。
- v2.6.1（2027-01-02）：补齐第三方声明：`THIRD_PARTY_NOTICES.md` 与三份 `skills/*/THIRD_PARTY_NOTICES.md` 登记内置的 Source Han Sans SC Regular（SIL OFL 1.1），并更正「仓库不包含任何字体文件」的过时陈述；`AGENTS.md` 的「严禁修改」规则补充只允许追加条目或更正与事实矛盾的陈述；`npm pack` 字节数改为约数并注明口径；中英文 README 写明 1124 个 CJK 字符的统计口径（汉字、中文标点与全角字符合计；共 1249 个不同字符，缺字 0）；三份 `SKILL.md` 的 `npx` 固定 tag 更新为 `#v2.6.1`。完整说明见 [CHANGELOG.md](CHANGELOG.md)。
- v2.6.0（2027-01-02）：三个技能共用一份内置思源黑体（Source Han Sans SC Regular，SIL OFL 1.1），无中文字体的机器上 Pillow 预览、PCB 审板图、效率曲线、波形图与 resvg 后端都优先用它出中文；新增三份同步的 `font_support.py` 做逐字符缺字检查并把 `glyph_coverage` 写入 JSON 输出；中英文 README 增加「中文字体」一节；三份 `SKILL.md` 的 `npx` 固定 tag 更新为 `#v2.6.0`。完整说明见 [CHANGELOG.md](CHANGELOG.md)。
- v2.5.1（2027-01-02）：SVG 预览字族回退链补齐 `Source Han Sans SC`（三份同步的 `canvas.py` 的 `sans`/`cjk` 链）；`waveforms.py` 的 `SVG_FONTS` 补齐 `Hiragino Sans GB`、`Noto Sans CJK KR`、`Source Han Sans SC`、`WenQuanYi Zen Hei`、`SimSun`，与 `canvas.py` 的 `sans` 链一致；三份 `SKILL.md` 的 `npx` 固定 tag 更新为 `#v2.5.1`。完整修复见 [CHANGELOG.md](CHANGELOG.md)。
- v2.5.0（2027-01-01）：离线 PNG 预览（原理图 `preflight`、PCB `review`/`render`、PSIM `waveforms`/`sweep`）新增 `--scale <倍数>`、`--4k`（宽 3840 像素）和 `--dpi <72–600>`（默认 96，写入 PNG 的 pHYs 元数据），默认参数下输出尺寸不变；`--version` 在 `bin/cli.mjs` 与三个 `native_*.py` 统一输出与 `package.json` 一致的版本 JSON；三份 `SKILL.md` 的 `npx` 固定 tag 更新为 `#v2.5.0`。完整修复见 [CHANGELOG.md](CHANGELOG.md)。
- v2.4.2（2027-01-01）：修正本文件中「只用 Python 标准库就能跑」清单的预览项，把「SVG/PNG 预览」改为「SVG 预览」；PNG 预览仍需可选的 Pillow 或 resvg-py（同文件「跨系统」一节与三份 `SKILL.md` 的 `compatibility` 原本即如此说明）；三份 `SKILL.md` 的 `npx` 固定 tag 更新为 `#v2.4.2`。
- v2.4.1（2027-01-01）：修复 `npx … install` 未自动识别 `~/.zcode` 导致随后 `check` 失败的问题；三份 `SKILL.md` 示例统一为在技能目录下执行 `python scripts/native_*.py` 并补充 `Use when` 触发语，`npx` 示例固定到 tag `#v2.4.1`；npm 包补入 `.claude-plugin/plugin.json`（许可证写作 SPDX `LicenseRef-Proprietary`）。
- 已在 AD26.4.1 上实机跑通：`ExportProject.pas` 与整工程单次会话批量 `export`（RC 与 11 页 172 器件 7kW 工程），`0 Error + 0 Warning`、`579/579` 引脚 100% 一致、`11/11 text_review: passed`。
- **尚未验证**：`ExportPcb.pas` / `ApplyPcbRules.pas` 在真实客户 `.PcbDoc` 上的运行；`DEVICE_MOSFET1` 原生热模块结温仿真；在没有 KiCad 宿主机的条件下联调 `kicad-cli`（只验证了零依赖离线解析与 `.kicad_dru` 导出）。逐项证据见 [docs/VALIDATION.md](docs/VALIDATION.md)。
- 可移植测试：`python -m unittest discover -s tests -v`，不需要 AD 或 PSIM。

## 授权与联系

本项目公开源码但**不是开源软件**，没有默认的免费使用或试用许可。使用、修改、集成和再分发需要书面授权，见 [LICENSE](LICENSE)。

- 邮箱：**<chuankangkk1@gmail.com>**，仅用于商业授权、合作与技术咨询。
- 问题反馈：[提交 Issue](https://github.com/1837620622/ad-psim-pcb/issues/new/choose)，请勿上传账号凭据或客户保密工程。
- 第三方产品名称仅用于说明兼容对象，不代表官方关联或背书，见 [第三方声明](THIRD_PARTY_NOTICES.md)。
