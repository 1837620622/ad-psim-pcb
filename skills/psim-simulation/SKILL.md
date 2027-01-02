---
name: psim-simulation
description: Build, lay out, electrically review and simulate editable PSIM circuits from natural language (including 7kW SiC PFC + CLLC DC chargers). Includes 24 elements calibrated against PSIM 2026.0.0.7209, XFLIP/LABEL net checks, automated pre-save model & waveform review, analytical SiC thermal loss estimation, 36-point operating-matrix sweep to Excel, DFT/THDi/DPF/ripple/ZVS waveform analysis, Windows build kits and native solver execution. CLI-first with zero idle memory; optional MCP tools available. Use when the task involves PSIM schematic plans, layout checks, model or waveform review, thermal loss or efficiency sweeps, THDi/ZVS waveform measurement, or building and running PSIM models on Windows.
license: Proprietary commercial authorization required. See LICENSE.
compatibility: Python 3.10+ (standard library) for planning, layout check, model/waveform review, thermal loss, sweep planning, offline linear pre-simulation, SVG rendering and XLSX/DOCX reports on any OS. PNG rendering uses Pillow or resvg-py. Native .psimsch creation and solving require Windows with PSIM and its Python API.
---

# PSIM 建模、排版、自动审阅与工业级仿真

把电力电子变换器或控制需求做成**可编辑、经布局与电气双审、由真实 PSIM 求解器计算**的模型，并输出功率、效率、THDi、纹波、逐开关 ZVS、热损与工况矩阵报表。

> **核心底线**：排版预检 0 error、离线线性预仿真通过、审模型 `must_fix: 0` **均不等于**真实硬件或 PSIM 原生求解验收通过。交付的波形必须来自 PSIM 真实求解器；解析热损与离线预仿真必须显式区分。

## 推荐调用方式：CLI-First（零常驻内存）

优先直接调用命令行，执行即退出、无后台常驻进程、不占用额外上下文 token。以下命令在技能目录（本 `SKILL.md` 所在目录，例如安装后的 `~/.claude/skills/psim-simulation/`）下执行：

```bash
python scripts/native_psim.py env
python scripts/native_psim.py check <plan.json> --strict
python scripts/native_psim.py review <plan.json> review_out/ [--waveforms native.csv]
python scripts/native_psim.py preflight <plan.json> preflight/
python scripts/native_psim.py render <plan.json> preview.png
python scripts/native_psim.py sweep sweep_out/ --count 36
python scripts/native_psim.py calc calc_out/ --spec <params.json>
python scripts/native_psim.py sync-params <params.json> --psim-out synced/params.txt --simulink-out synced/params.m
python scripts/analyze_waveform.py native.csv --signal V_OUT --signal V_SW --xlsx wave.xlsx
```

通过 `npx` 同样可以无状态透传（示例固定到发布 tag `v2.7.0`，跟随 `main` 最新版可去掉 `#v2.7.0`）：

```bash
npx -y github:1837620622/ad-psim-pcb#v2.7.0 psim review <plan.json> review_out/
```

如宿主偏好工具协议，也可按需启动 stdio MCP：`npx -y github:1837620622/ad-psim-pcb#v2.7.0 mcp --psim-only`（含 22 个 PSIM 工具；全套件 48 个）。

## 本地脚本已证明 vs PSIM 客户端与工程师必须复核

| 本地脚本已证明（工具输出可复核） | PSIM 客户端与工程师必须复核 |
| --- | --- |
| 24 类元件（PSIM 2026 标定）端口偏移、`XFLIP`、正交连线与 `LABEL` 同名网络连通 | 真实 `.psimsch` 私有二进制读写、未标定器件或自定义 DLL 子电路 |
| 自动审模型：开关方向、驱动重叠死区、参数数量级、步长合理性、悬空与短接 | 非线性磁饱和、寄生电感电容、实际开关瞬态振荡与数值收敛性 |
| 纯标准库 DFT（2~40 次谐波 THDi）、DPF、纹波、逐开关 ZVS 判定与 Excel 逐格核对 | 原生求解器内部步长验证、`DEVICE_MOSFET1` 热模块实测与硬件温升/EMI |
| 7kW 36 工况扫描矩阵规划、解析开关/导通损耗估算与单一参数源同步 | 实机效率曲线、满载稳态长期可靠性与安规保护触发实验 |

## 标准工作流

1. **检查环境 (`env`)**：识别操作系统、Python、Pillow、仿原生字体与本机 `PSIM`。
2. **设计与单源参数**：
   - 从 `assets/rc-filter-plan.json` 或 7kW 谐振级样例 `assets/charger-7kw/charger-7kw-plan.json` 起步；
   - `psim_plan.py` 已内置经 **PSIM 2026.0.0.7209 `PsimConvertToPython`** 精确标定的 **24 类元件**（无源件、MOSFET、二极管、理想/非理想变压器、GATING、PWM、比较器、PI、采样保持、探头、Label 等），**`attributes` 必须使用 PSIM 精确下划线键名**（如 `On_Resistance`、`Diode_Voltage_Drop`、`Np__primary_`）。
3. **预检与自动审模型**：`check --strict` 确认 0 error / 0 warning；`review` 检查死区重叠、参数数量级、悬空和步长合理性，输出 JSON/XLSX/DOCX。
4. **建模与仿真**：
   - 无 PSIM：`package` 生成 Windows 构建包（`build.bat`），或 `handoff` 跨系统交接；
   - 有 Windows + PSIM：`create` 生成 `.psimsch`，`simulate` 求解并自动输出 `waveforms.png` + `waveforms.xlsx`，`export` 输出原生 EMF/PNG + `text_review`。
5. **波形核验与热损扫工况**：用 `analyze_waveform.py` 计算功率、效率、THDi、DPF、输出纹波及逐开关 ZVS 判定（`--switch Name:gate:vds:id`），并支持 `--xlsx` 多页报表；用 `sweep` 生成 7kW 36 工况矩阵（Vin 176/220/264V × Vout 200/350/500/750V × 负载 20/50/100%）与解析损耗 Excel（估算非仿真）；原生出图后逐张目视审查压线与清晰度并按需迭代。
6. **交付 (`deliver --clean`)**：客户目录只放 `.psimsch`、原生图纸、`.smv`、`.csv`、`.xlsx` 和波形曲线 PNG，拦截所有 JSON、脚本、批处理、日志和预仿真中间文件。

## 内置样例

- 基础回归：`assets/rc-filter-plan.json`（10V/100Ω/1μF 零初值阶跃，已真机对照解析解）。
- 7kW 谐振 CLLC 级：`assets/charger-7kw/charger-7kw-plan.json`（简化谐振级参考模型：450V 半桥 SiC + `Lr1`/`Cr1` + `T1 4:5` + 副边 `D1/D2` 对称续流复位整流，`check --strict` 0/0，`review` 0 必改，PSIM 2026 真机 5ms 稳态输出 ~548.47V、纹波 0.51%；不替代全桥 12 管完整热仿真）。
- 埋错样例：`assets/charger-7kw/charger-7kw-faulty-plan.json`（6 项典型建模错误全中）。

## 参考资料

| 需要时读 | 文件 |
| --- | --- |
| 排版数字、去 AI 味检查单、闸门 | [drafting-rules.md](references/drafting-rules.md) |
| 全部命令、计划格式、构建包、审阅与 MCP | [commands.md](references/commands.md) |
| 模型层级、元件校准、保存前电气审阅 | [modeling.md](references/modeling.md) |
| 时间步长、状态续算、稳态 | [solver-and-timebase.md](references/solver-and-timebase.md) |
| 变压器折算、功率、效率、THDi/ZVS 测量 | [physics-and-measurement.md](references/physics-and-measurement.md) |
| 图纸审阅、波形风格与交付 | [delivery.md](references/delivery.md) |
| 官方参考与 PSIM 2026 标定坑位 | [sources-and-lessons.md](references/sources-and-lessons.md) |
| Mac/Linux 交接、原生预览与结果比较 | [handoff.md](references/handoff.md) |

本技能为专有商业授权，见 [LICENSE](LICENSE)；邮箱：<chuankangkk1@gmail.com>。
