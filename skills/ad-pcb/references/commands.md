# AD / KiCad PCB 命令与参数参考

## CLI 子命令（`native_pcb.py`）

| 命令 | 运行环境 | 说明 |
| --- | --- | --- |
| `env` | 全平台 | 报告操作系统、Python 版本、Altium Designer 与可选 `kicad-cli` 可用性 |
| `calc <output_dir> [--copper-oz 2.0] [--delta-t 20.0]` | 全平台 | 生成 IPC-2152 载流线宽、过孔数与安规参考间距计算书 |
| `rules <rules_out.json> [--copper-oz 2.0] [--kicad-dru <file.kicad_dru>]` | 全平台 | 导出（写出）7kW 高压电源 Net Class 规则 JSON 及可选 KiCad 9+ 高压 `.kicad_dru` |
| `ingest <input> <pcb-ir.json>` | 全平台 | 离线读取 PCB 计划 JSON、`pcb-dump.txt`、Pick&Place CSV 或 KiCad `.kicad_pcb` |
| `review <input> <out_dir> [--fab <preset>] [--sch-ir <sch>] [--config <cfg.json>] [--scale N \| --4k] [--dpi N]` | 全平台 | 执行 12 维审板与原理图↔PCB 一致性核查（`--sch-ir` 支持 AD 计划 JSON、`.kicad_sch`、`.net`），导出 JSON/XLSX/DOCX/SVG/PNG；`--scale`（相对默认 6 px/mm 的倍率）/`--4k`（宽 3840 像素）/`--dpi`（72–600，默认 96）只影响 PNG，SVG 不变 |
| `render <input> <out.png\|out.svg> [--review-json <report.json>] [--scale N \| --4k] [--dpi N]` | 全平台 | 生成工程图风格 PCB 布局预览（PNG 需 Pillow，缺省退回 SVG）；`--scale`（相对默认 5 px/mm 的 PNG 倍率）/`--4k`（宽 3840 像素）/`--dpi`（72–600，默认 96）只影响 PNG，SVG 不变 |
| `export-pcb <board.PcbDoc> <out_dir>` | Windows + AD | 通过 `ExportPcb.pas` 导出原生 `.PcbDoc` 为 `pcb-ir.json`（尚未在客户板实机跑通） |
| `deliver <work_dir> <out_dir> [--name <名>] [--include <通配符>] [--archive] [--dry-run] [--clean]` | 全平台 | 整理干净客户交付目录 |

支持的 `--fab` 工艺预设：`hv-industrial-2oz`（默认）、`jlcpcb-4l-2oz`、`jlcpcb-2l`、`pcbway-2oz`。

## 退出码

- `0`：执行成功（`review` 模式下表示 `must_fix == 0`）。
- `1`：执行失败，或 `review` 检测到「必改」项。

## MCP 工具（可选按需）

可通过 `npx -y github:1837620622/ad-psim-pcb mcp --pcb-only` 按需启动：

- `pcb_env`、`pcb_calc`、`pcb_rules`、`pcb_review`、`pcb_render`、`pcb_export`、`pcb_deliver`
