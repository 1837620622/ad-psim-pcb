# AD-PSIM-PCB

**简体中文** · [English](README.en.md)

[更新记录](CHANGELOG.md) · [发布版本](https://github.com/1837620622/ad-psim-pcb/releases) · [实测记录](docs/VALIDATION.md)

[![Release](https://img.shields.io/github/v/release/1837620622/ad-psim-pcb)](https://github.com/1837620622/ad-psim-pcb/releases/latest)
[![License: Proprietary](https://img.shields.io/badge/license-proprietary-c0392b)](LICENSE)
![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-3776ab)
![Altium Designer | KiCad 6-9 | PSIM](https://img.shields.io/badge/EDA-AD%20%7C%20KiCad%206--9%20%7C%20PSIM-2c3e50)
![Agent Skills](https://img.shields.io/badge/Agent%20Skills-3%20skills-6f42c1)
![CLI-First](https://img.shields.io/badge/mode-CLI--first%20%2B%2048%20optional%20MCP-0a7ea4)

面向电力电子工程师与 AI 编程助手的三项技能：**Altium Designer / KiCad 6–9 原理图建模与审图（`ad-schematic`）**、**高压电源 PCB 规划与审板（`ad-pcb`）**、**PSIM 建模、自动审阅与热损扫频仿真（`psim-simulation`）**。回归测试工程为 **7kW SiC 直流充电模块**（输入 AC220V±20%、输出 DC200~750V 最大 20A、图腾柱无桥 PFC 60~120kHz + 隔离 CLLC 80kHz、1200V SiC MOSFET）。

**默认使用 CLI-First 方式**：每条命令都是无状态的 Python 调用，执行完即退出，不留后台常驻进程，也不额外占用上下文 token。需要时也可按需启动 48 个 stdio MCP 工具，供特定客户端选用。

> **专有商业授权，不是开源项目。** 使用、修改和集成需要书面授权，见 [LICENSE](LICENSE)。联系邮箱：**<chuankangkk1@gmail.com>**。
>
> **工程边界说明**：编译 0 error、预检 0 error、审图 `must_fix: 0` 或 PCB DRC 通过**均不等于**可直接下单制板或通过安规认证。实际爬电/电气间隙、EMC、热设计与安规测试须由工程师最终确认。

| | AD 示例 | PSIM 示例 |
| --- | --- | --- |
| Windows 原生导出 | ![AD 原生导出](docs/images/ad-native-rc.png) | ![PSIM 原生导出](docs/images/psim-native-rc.png) |
| Mac/Linux 渲染（没装 AD/PSIM） | ![AD 渲染](docs/images/ad-rc-render.png) | ![PSIM 渲染](docs/images/psim-rc-render.png) |

第二行由本包在没装 AD、PSIM 的 Linux 上生成。和第一行的 Windows 原生导出逐像素比较：图像尺寸相同；只看线条和文字（不算白底），AD 有 97.8%、PSIM 有 97.0% 的像素在 1 像素内对齐。比较方法见 [docs/VALIDATION.md](docs/VALIDATION.md)。

## 7kW SiC 直流充电模块示例图（v2.4.1 · 软件原生导出）

回归测试工程包含 **12 颗 1200V SiC MOSFET**（图腾柱 PFC 4 管 + 全桥 CLLC 原边 4 管 + 副边同步整流 4 管）、**11 页层次原理图（172 器件、141 网、579 引脚）** 与 **PSIM 2026 谐振级模型**。以下图片均为 **Altium Designer 26.4.1** 与 **PSIM 2026.0.0.7209** 原生导出的白底图，没有用 Python 绘制的示意图：

- AD26.4.1 实机编译：`0 Error + 0 Warning`、`579/579` 引脚 100% 一致（0 漏 / 0 多 / 0 差异）、`0 ERC`；
- 离线 `design_ingest.py` vs AD26 `verify/nets.txt` 与 `export-project`：`579/579` 引脚 100% 一致；
- 单次会话批量导出：`native_ad.py export Charger_7kW_Module.PrjPcb out/sheets --dpi 35`，**`11/11 text_review: passed`**（0 重叠 / 0 越界 / 0 压线）。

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
| ![PSIM 2026 7kW CLLC 谐振级](docs/images/psim-7kw-cllc.png) | `charger-7kw-plan.json` 是简化的谐振级参考模型（半桥 SiC + 副边续流二极管整流，用于校准与回归测试，不替代全桥 12 管满载热仿真）。PCB 审板与 36 工况扫描输出 JSON / XLSX / DOCX 结构化报告，可导入原生软件核验。 |

## 三项技能概览

| 维度 | `ad-schematic`（AD / KiCad 原理图） | `ad-pcb`（AD / KiCad PCB） | `psim-simulation`（PSIM 仿真） |
| --- | --- | --- | --- |
| 建模与兼容 | 多页层次 `.SchDoc`/`.PrjPcb`（跨系统字节一致）；10 类电力电子符号与 6 套子电路模板；原生库优先；零依赖读取 **KiCad 6–9** `.kicad_sch`/`.kicad_pro`/`.net` | 离线读取 JSON / dump / PnP CSV 及零依赖 **KiCad 6–9** `.kicad_pcb`（含 `Edge.Cuts` 铣槽）；IPC-2152 载流线宽与过孔计算 | 24 类经 **PSIM 2026** 实机校准的元件（含 `XFLIP`/`LABEL` 连通）；Windows 构建包与原生 API 建模求解 |
| 规则与审查 | 电气审图（悬空/单脚/去耦/相近网名、电压域降额、跨隔离直连、Y 电容、SiC 负压/米勒钳位/开尔文源、保护链、MCU/CAN、BOM、参数一致性） | PCB 检查 12 项（双向一致性、隔离铣槽/间距、隔离底 Keepout、载流过孔、SiC 驱动环路、分压下禁铜、热过孔、碰撞/出框、板边距、DFM、锐角、人工签署） | 自动审模型（开关方向、死区重叠、参数数量级、步长合理性、悬空短接）与波形审阅；DFT 2–40 次谐波 `THDi`/`DPF`、纹波、逐开关 `ZVS` |
| 板厂与规则 | 高压网络与 net class 清单（爬电由 PCB 工程师按标准定） | 4 套板厂预设（`hv-industrial-2oz` / `jlcpcb-4l-2oz` / `jlcpcb-2l` / `pcbway-2oz`）与 KiCad 9+ 高压 `.kicad_dru` | 36 工况批量扫描（176/220/264V × 200/350/500/750V × 20/50/100%）与解析热损估算 |
| 报告与交付 | JSON / XLSX / DOCX 审图报告、`.xlsx` BOM、`.SchDoc` 副本 `RECORD=209` Note 批注、干净交付目录 | JSON / XLSX / DOCX 审板报告、白底工程图风格 SVG/PNG 审板预览图、干净交付目录 | 多工作表波形/谐波/ZVS Excel、36 工况 `sweep_summary.xlsx`、曲线 PNG、干净交付目录 |

## 快速开始

### 1. 安装（推荐）

先装好 [Node.js](https://nodejs.org/) 18+、[Git](https://git-scm.com/) 和 [Python](https://www.python.org/downloads/) 3.10+：

```bash
npx -y github:1837620622/ad-psim-pcb
```

安装器会：

1. 将三项技能（`ad-schematic`、`ad-pcb`、`psim-simulation`）安装到 `~/.agents/skills` 与 `~/.claude/skills`（检测到 `~/.zcode` 时一并安装）；
2. 检查 Python 并自动补齐可选 Pillow（Python 3.11+，用于高清 PNG 预览和波形曲线；未安装时可用 resvg-py 或标准库 SVG）；
3. 探测本机 Altium Designer、PSIM 与可选 `kicad-cli`。

其他安装命令：

```bash
npx -y github:1837620622/ad-psim-pcb install --all       # 装到全部已知 Agent 目录
npx -y github:1837620622/ad-psim-pcb check               # 检查已装技能是否为最新
npx -y github:1837620622/ad-psim-pcb doctor              # 检查 Python、Pillow、AD、PSIM、kicad-cli
npx -y github:1837620622/ad-psim-pcb uninstall           # 卸载由本安装器创建的目录
python scripts/install_skills.py --all --link            # 克隆后以软链接方式安装
```

### 2. CLI-First 无状态调用（推荐）

直接透传执行对应技能命令，不需要启动后台常驻 MCP 进程：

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

### 3. 可选：按需 stdio MCP 模式（48 个工具）

当客户端不支持技能目录或明确需要 MCP 工具协议时，可按需启动（支持单技能裁剪以降低工具列表 token 开销）：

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

## 跨系统与交付规范

- **Windows / macOS / Linux**：规划、预检、审图、审板、KiCad 解析、`.SchDoc`/`.PrjPcb` 生成、`.kicad_dru` 导出、SVG/PNG 渲染、离线预仿真、热损扫描、Excel/Word 报告与交付在全平台均只用 Python 标准库完成（PNG 可选 Pillow 或 resvg-py）。AD 编译/出图与 PSIM `.psimsch` 建模/求解在 Windows 上通过 `handoff` / `run.bat` / `receive` 或 `package` / `build.bat` 完成。
- **干净交付**：`deliver --clean` 输出的客户目录只包含工程模型、正式图纸、`.xlsx` BOM（如有）、仿真结果（`.smv`/`.csv`/`.xlsx`）和波形曲线，自动拦截所有 JSON、脚本、批处理、日志和压缩包，不打压缩包。

## 目录结构

```text
ad-psim-pcb/
├── skills/
│   ├── ad-schematic/      # AD & KiCad 原理图建模、多页层次、BOM 与电气审图
│   ├── ad-pcb/            # AD & KiCad 高压 PCB 规划、IPC-2152、PCB 检查与预览
│   └── psim-simulation/   # PSIM 2026 标定建模、自动审阅、热损扫频与仿真
├── bin/cli.mjs            # npx 入口：安装 + CLI-First 透传（ad/pcb/psim）+ 可选 mcp
├── scripts/               # Python 安装器（install_skills.py）
├── tests/                 # 可移植自动化测试套件（含 7kW 与 KiCad 回归）
└── docs/                  # 验证记录、预览后端对比与示例图
```

## 验证状态

- 当前版本 **v2.4.1**（2027-01-01）：修复 `npx … install` 未自动识别 `~/.zcode` 导致随后 `check` 失败的问题；三份 `SKILL.md` 示例统一为在技能目录下执行 `python scripts/native_*.py` 并补充 `Use when` 触发语，`npx` 示例固定到 tag `#v2.4.1`；npm 包补入 `.claude-plugin/plugin.json`（许可证写作 SPDX `LicenseRef-Proprietary`）。完整修复见 [CHANGELOG.md](CHANGELOG.md)。
- 完整验证证据与**未验证项**（`ExportProject.pas` 与整工程单次会话批量 `export` 已在 AD26.4.1 上对 RC 及 11 页 172 器件 7kW 工程实机跑通：`0 Error + 0 Warning`、`579/579` 引脚 100% 一致、`11/11 text_review: passed`；仍未验证：`ExportPcb.pas`/`ApplyPcbRules.pas` 在真实客户 `.PcbDoc` 上运行、`DEVICE_MOSFET1` 原生热模块、无 KiCad 宿主机的 `kicad-cli`）见 [docs/VALIDATION.md](docs/VALIDATION.md)。
- 可移植测试命令：`python -m unittest discover -s tests -v`。

## 授权与联系

本项目公开源码但**不是开源软件**，没有默认的免费使用或试用许可。使用、修改、集成和再分发需要书面授权，见 [LICENSE](LICENSE)。

- 邮箱：**<chuankangkk1@gmail.com>**，仅用于商业授权、合作与技术咨询。
- 问题反馈：[提交 Issue](https://github.com/1837620622/ad-psim-pcb/issues/new/choose)，请勿上传账号凭据或客户保密工程。
- 第三方产品名称仅用于说明兼容对象，不代表官方关联或背书，见 [第三方声明](THIRD_PARTY_NOTICES.md)。
