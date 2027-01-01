---
name: ad-pcb
description: Review and plan Altium Designer PCBs (.PcbDoc) and KiCad 6-9 PCBs (.kicad_pcb) for high-voltage power electronics (e.g. 7kW SiC PFC + CLLC DC chargers). Computes IPC-2152 trace widths and via arrays, exports Net Class JSON and KiCad 9+ .kicad_dru rules, supports 4 fab presets (hv-industrial-2oz, jlcpcb-4l-2oz, jlcpcb-2l, pcbway-2oz), compares schematic and PCB bidirectionally, runs 12-dimension HV isolation/Keepout/gate-loop/DFM checks, renders engineering-drawing-style SVG/PNG review previews (frame, zones, title block, board-size callouts, keepout bands and must-fix markers), and exports JSON/XLSX/DOCX reports. CLI-first with zero idle memory; optional MCP tools available. Use when the task involves sizing PCB traces or vias, exporting net-class or KiCad .kicad_dru rules, ingesting a PCB, checking schematic-to-PCB consistency, or running a 12-dimension HV PCB review.
license: Proprietary commercial authorization required. See LICENSE.
compatibility: Python 3.10+ (standard library) for calculations, offline AD/KiCad ingestion, 12-dimension PCB review, SVG rendering, .kicad_dru export and XLSX/DOCX reports on any OS. PNG rendering uses Pillow. Native .PcbDoc export requires Windows with Altium Designer.
---

# AD / KiCad PCB（工业级高压电源规划、12 维审板与预览）

> **核心底线**：审板通过、规则计算完成、或 AD / KiCad 原生 DRC 0 error **均不等于**可直接下单制板或通过安规认证。实际爬电/电气间隙必须由 PCB 工程师依据 IEC 61851 / GB/T 18487 / IEC 60664 标准、污染等级与材料 CTI 最终确定。

## 推荐调用方式：CLI-First（零常驻内存）

优先直接调用命令行，执行即退出、无后台常驻进程、不占用额外上下文 token。以下命令在技能目录（本 `SKILL.md` 所在目录，例如安装后的 `~/.claude/skills/ad-pcb/`）下执行：

```bash
python scripts/native_pcb.py env
python scripts/native_pcb.py calc <output_dir> --copper-oz 2.0 --delta-t 20.0
python scripts/native_pcb.py rules <rules_out.json> --copper-oz 2.0 --kicad-dru <project.kicad_dru>
python scripts/native_pcb.py ingest <board.json|dump.txt|pnp.csv|.kicad_pcb> <pcb-ir.json>
python scripts/native_pcb.py review <pcb.json|.kicad_pcb> <out_dir> --fab jlcpcb-4l-2oz --sch-ir <good-plan.json|.kicad_sch|.net>
python scripts/native_pcb.py render <pcb.json|.kicad_pcb> <preview.png|preview.svg> --review-json <pcb_review_report.json>
python scripts/native_pcb.py deliver <work_dir> <deliver_dir> --clean
```

在 Windows 且已安装 Altium Designer 时，可原生导出 `.PcbDoc`：

```bash
python scripts/native_pcb.py export-pcb <board.PcbDoc> <out_dir>
```

通过 `npx` 同样可以无状态透传调用（示例固定到发布 tag `v2.6.2`，跟随 `main` 最新版可去掉 `#v2.6.2`）：

```bash
npx -y github:1837620622/ad-psim-pcb#v2.6.2 pcb review <pcb.json|.kicad_pcb> <out_dir> --fab jlcpcb-4l-2oz --sch-ir <plan.json>
```

如宿主偏好工具调用，也可按需启动 stdio MCP：`npx -y github:1837620622/ad-psim-pcb#v2.6.2 mcp --pcb-only`（含 7 个 PCB 工具；全套件 48 个）。

## 本地脚本已证明 vs 客户端/板厂必须复核

| 本地脚本已证明（工具输出可复核） | AD / KiCad 客户端、板厂与安规实验室必须复核 |
| --- | --- |
| 原理图 ↔ PCB 位号与封装 1:1 双向核对（支持 AD 计划与 KiCad `.kicad_sch`/`.net`） | 原生 AD / KiCad DRC 全规则签核（差分等长、阻抗、铜皮避让、泪滴） |
| 跨隔离域二维走线投影间距、机械开槽、隔离器件底部 Keepout 与分压电阻下禁铜 | 实际铺铜填充质量、孤岛死铜、内层回流连续性与平面分割 |
| IPC-2152 近似载流线宽、换层过孔数、SiC 驱动环路长度、锐角 `<45°` 与器件碰撞 | 3D 机械结构干涉、散热器绝缘垫与螺钉间距、热仿真与温升实测 |
| 4 大板厂预设（`hv-industrial-2oz` / `jlcpcb-4l-2oz` / `jlcpcb-2l` / `pcbway-2oz`）基础 DFM 线宽/钻孔/焊环/板边距 | 板厂最新工艺能力确认、阻焊开窗、钢网与贴片坐标（CPL）打样核对 |

## 标准工作流

1. **检查环境 (`env`)**：识别本机 Altium Designer 与可选 `kicad-cli` 可用性。
2. **载流与规则导出 (`calc` / `rules`)**：生成 IPC-2152 载流表、Net Class 规则 JSON 与 KiCad 9+ 安全 `.kicad_dru`（**刻意不写**无条件通用 clearance 规则以免覆盖高压间距）。
3. **双轨读取 PCB**：支持 AD `ExportPcb.pas` dump、离线 JSON、Pick&Place CSV 及零依赖 **KiCad 6/7/8/9 `.kicad_pcb`**（含 `Edge.Cuts` 机械开槽）。
4. **12 维审板与核对 (`review`)**：按目标板厂预设（`--fab`）与原理图（`--sch-ir`）产出 `pcb_review_report.json`/`.xlsx`/`.docx` 与白底工程图风格 SVG/PNG 审板预览图（图框与分区参考、标题栏、板框尺寸线、隔离槽/Keepout 警示带与必改点红圈编号）。
5. **人工复核签署**：按 [DFM/DFA 人工复核清单](references/dfm-dfa-checklist.md) 逐条核验并签署。
6. **整理交付 (`deliver --clean`)**：输出干净客户目录。

## 内置 7kW 直流充电模块样例

- 正常 AD PCB 样例：`assets/charger-7kw/pcb-good.json`（280×160mm、4 层 2oz、172 器件与 12 颗 SiC MOSFET 1:1 对齐、顶边散热冷板对齐、全正交叠层母排、IEC 60664-1:2020 统一安规间距与隔离槽、4 大板厂预设均 0 必改 0 建议）。
- 埋错 AD PCB 样例：`assets/charger-7kw/pcb-faulty.json`（11 项必改 + 1 项建议）。
- KiCad 8/9 样例：`assets/charger-7kw/charger-7kw-sample.kicad_pcb`（零依赖解析、审板 0 必改 0 建议）。

## 参考文档

- 命令与参数详解：[references/commands.md](references/commands.md)
- 12 维高压审板规则与板厂预设：[references/pcb-rules.md](references/pcb-rules.md)
- DFM/DFA 人工复核清单与验证边界：[references/dfm-dfa-checklist.md](references/dfm-dfa-checklist.md)
- 官方参考设计出处与排线规范：[references/sources-and-lessons.md](references/sources-and-lessons.md)

本技能为专有商业授权，见 [LICENSE](LICENSE)；邮箱：<chuankangkk1@gmail.com>。
