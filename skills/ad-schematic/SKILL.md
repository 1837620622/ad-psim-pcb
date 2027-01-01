---
name: ad-schematic
description: Create, edit, lay out and electrically review editable Altium Designer schematics (SchDoc/PrjPcb) and KiCad 6-9 schematics (.kicad_sch/.kicad_pro/.net) for power electronics such as 7kW SiC totem-pole PFC + CLLC DC chargers. Supports native libraries, 10 power-electronics symbols, multi-sheet hierarchy, BOM export, parameter sync, HV isolation & SiC gate-driver review, annotated SchDoc copies, XLSX/DOCX reports and Windows native compile/export. CLI-first with zero idle memory; optional MCP tools available. Use when the task involves creating, editing, layout-checking or reviewing Altium Designer or KiCad schematics, merging/exporting a BOM, or syncing schematic parameters to PSIM or Simulink.
license: Proprietary commercial authorization required. See LICENSE.
compatibility: Python 3.10+ (standard library) for planning, creation, editing, KiCad ingestion, electrical review, BOM export, SVG rendering and XLSX/DOCX reports on any OS. PNG rendering uses Pillow or resvg-py. Native AD compile/export requires Windows with Altium Designer.
---

# AD / KiCad 原理图建模、排版与工业级审图

把自然语言要求或他人工程做成**可编辑、层次清晰、经排版与电气规则双审**的 Altium Designer 原理图（同时零依赖兼容 KiCad 6/7/8/9 `.kicad_sch` / `.kicad_pro` / `.net` 审图）。

> **核心底线**：编译 0 error、排版预检 0 error、审图 `must_fix: 0` **均不等于**可直接下单制板。`verify` 和 `text_review` 只核对连接一致与图面文字，**不算电气审查**；爬电/电气间隙、EMC、热设计与安规认证须由专业工程师复核。

## 推荐调用方式：CLI-First（零常驻内存）

优先直接调用命令行，执行即退出、无后台常驻进程、不占用额外上下文 token。以下命令在技能目录（本 `SKILL.md` 所在目录，例如安装后的 `~/.claude/skills/ad-schematic/`）下执行：

```bash
python scripts/native_ad.py env
python scripts/native_ad.py check <plan.json> --preview draft.png
python scripts/native_ad.py preflight <plan.json> preflight/ --require-bom
python scripts/native_ad.py create <plan.json> out/
python scripts/native_ad.py export <project.PrjPcb|sheet.SchDoc> sheets_out/ --dpi 35
python scripts/native_ad.py review <plan.json|SchDoc|net|.kicad_sch> review_out/ --params <params.json> --annotate-dir annotated/
python scripts/native_ad.py bom <plan.json|SchDoc> bom.xlsx
python scripts/native_ad.py calc calc_out/ --spec <params.json>
python scripts/native_ad.py sync-params <params.json> --psim-out synced/params.txt --simulink-out synced/params.m
```

通过 `npx` 同样可以无状态透传（示例固定到发布 tag `v2.5.0`，跟随 `main` 最新版可去掉 `#v2.5.0`）：

```bash
npx -y github:1837620622/ad-psim-pcb#v2.5.0 ad review <plan.json|.kicad_sch> review_out/
```

如宿主偏好工具协议，也可按需启动 stdio MCP：`npx -y github:1837620622/ad-psim-pcb#v2.5.0 mcp --ad-only`（含 19 个 AD 工具；全套件 48 个）。

## 本地脚本已证明 vs 客户端/人工必须复核

| 本地脚本已证明（工具输出可复核） | AD / KiCad 客户端与工程师必须复核 |
| --- | --- |
| 10mil 栅格对齐、悬空线、隐式短路、跨页端口/SheetEntry 配对、文字重叠与压线 | AD 原生编译、真实库符号封装映射、多通道/差分对约束 |
| 电压域耐压降额、跨隔离域直连、Y 电容总量、SiC 负压/米勒钳位/开尔文源、去耦与保护链 | 实际爬电间隙（IEC 61851 / GB/T 18487 / IEC 60664）、CTI 与安规测试 |
| 仿真参数单一源（`params.json`）偏差核对、BOM 缺料号/封装、重复位号与同值多料号核查（`dnp: true` 器件免 MPN 且不计数量） | 元器件真实采购替代、降额曲线、EMC 与热仿真/温升实测 |
| `.SchDoc` 字节确定性生成、副本 `RECORD=209` Note 批注（不改原文件） | 原生导出图面人工终审、客户签字与打样放行 |

## 核心能力与工作流程

1. **检查环境 (`env`)**：识别操作系统、Python、Pillow、仿原生字体、`Altium Designer` 及可选 `kicad-cli`。
2. **设计与单源参数**：
   - 可从 6 套已验证子电路模板（`assets/templates/`：图腾柱 PFC、全桥 CLLC、隔离驱动、电压电流采样、辅助反激、预充继电器）或 7kW 11 页 12 管层次样例起步；
   - 支持优先引用原生库（`SchLib`、内嵌 zlib/未压缩库流的 `IntLib`、`PcbLib`），缺失时生成 10 类专业电力电子符号（含体二极管与四脚开尔文源 SiC MOSFET、多绕组变压器同名端、继电器/接触器、保险丝、压敏、霍尔传感器、隔离驱动、光耦）；
   - 用 `calc` 生成设计计算书，用 `sync-params` 从单一参数源同步输出 AD 器件值、PSIM 参数与 Simulink `.m` 文件。
3. **排版预检与离线预测**：`check` 修到 0 error（文字冲突用 `edit` 的 `place_text` 自动摆放）；`preflight --require-bom` 校验封装/MPN/厂家/耐压/电流功率与重复位号（`dnp: true` 器件免 MPN）并输出仿原生预览。
4. **生成与原生确认**：`create` 生成多页 `.SchDoc` + `.PrjPcb` + `.xlsx` BOM；在装有 AD 的 Windows 上运行 `verify --expected`（编译与逐引脚网表核对）和 `export <project.PrjPcb> <out> --dpi 35`（单次 AD 会话批量导出全部图纸 EMF/PNG + 逐页 `text_review` 与 `batch-export-report.json`），再按「批量出图 → 逐张看图自审 → 反馈迭代至 `0 Error / 0 Warning / 0 压线`」完成工业级定稿。
5. **工业级审图 (`review`)**：支持直接读取 AD 计划 JSON、离线 `.SchDoc`/`.PrjPcb`、Protel 网表、BOM CSV/XLSX、以及 **KiCad 6/7/8/9 `.kicad_sch` / `.kicad_pro` / `.net`**；输出 JSON / XLSX / DOCX 审图报告（标明“脚本判/人工判”、隔离与高压 net class 说明），可选 `--annotate-dir` 在 `.SchDoc` 副本写入 `RECORD=209` 批注而不修改原文件。
6. **交付 (`deliver --clean`)**：客户目录只放工程、BOM（如有）和原生正式图纸，自动拦截过程 JSON、脚本、批处理和日志，不打压缩包。

Mac/Linux 跨系统交接（`handoff` → Windows `run.bat` → `receive`）见 [交接与结果一致性](references/handoff.md)。

## 内置样例

- 基础回归：`assets/rc-filter-plan.json`（生成 `RC_Filter.SchDoc` SHA-256 跨系统固定）。
- 7kW 11 页直流充电模块：`assets/charger-7kw/good-plan.json`（`Top` + 10 子页、172 器件、12 颗 SiC MOSFET、0 单脚网络、`preflight --require-bom` 0/0、AD26 编译 `0 Error + 0 Warning`、`579/579` 引脚一致、`11/11 text_review: passed`、`review` 0 必改 0 建议）、`faulty-plan.json`（14 类 15 条必改全中）、`params-7kw.json`。
- KiCad 8/9 样例：`assets/charger-7kw/charger-7kw-sample.kicad_sch`（零依赖解析并审图通过）。
- 6 套子电路模板：`assets/templates/`。

## 底线

- 保留原有 `LICENSE` 与 `THIRD_PARTY_NOTICES.md`，不将第三方参考资料重新许可。
- 连接以原生网表为准，不靠文字挨着连线；改值后重新生成，不用静态文字覆盖旧值。
- 便携渲染仅用于调试，正式对外图纸用 AD 原生出图或真实窗口截图，并标明来源。
- 交付只走 `deliver`，禁止把脚本、JSON、日志、草图塞入客户目录。

## 参考资料

| 需要时读 | 文件 |
| --- | --- |
| 排版硬规则、栅格、比例、三道闸门 | [drafting-rules.md](references/drafting-rules.md) |
| 全部命令、计划格式、编辑操作、审图与 MCP | [commands.md](references/commands.md) |
| 原生 API、库器件、DelphiScript 与电气检查 | [native-and-electrical.md](references/native-and-electrical.md) |
| 网表比较、出图审查、交付规范 | [verification-and-delivery.md](references/verification-and-delivery.md) |
| TI/Wolfspeed 官方参考设计出处与 AD26 实测坑位 | [sources-and-lessons.md](references/sources-and-lessons.md) |
| Mac/Linux 交接、原生预览与结果比较 | [handoff.md](references/handoff.md) |

本技能为专有商业授权，见 [LICENSE](LICENSE)；邮箱：<chuankangkk1@gmail.com>。
