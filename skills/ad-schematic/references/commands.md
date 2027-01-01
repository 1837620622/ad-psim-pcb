# 命令与计划格式

在本技能目录下运行 `python scripts/native_ad.py <命令>`。结果以 JSON 打印到标准输出，失败时以 `{"error": ...}` 打印到标准错误并返回 1。全局参数 `--report 文件` 把结果另存一份；`--timeout 秒` 控制等待 AD 的时间（默认 180）。

## 命令

| 命令 | 作用 | 系统 |
| --- | --- | --- |
| `env` | 报告系统、Python、Pillow，以及是否找到 AD | 任何 |
| `check PLAN [--preview FILE] [--strict]` | 排版预检；`--strict` 时 warning 也算失败；草图 `.svg` 只需标准库，`.png` 需要 resvg-py 或 Pillow | 任何 |
| `create PLAN DIR [--allow-layout-errors]` | 写出 `名称.SchDoc`、`名称.PrjPcb`、`expected.json`、`layout-check.json`；`--allow-layout-errors` 仅调试用，预检有 error 仍写出 | 任何 |
| `import SCHDOC PLAN [--allow-partial]` | 现有 SchDoc 转计划；有无法表示的图元时默认不写出 | 任何 |
| `edit PLAN OPS PLAN_OUT` | 按操作清单修改计划并预检 | 任何 |
| `preflight PLAN DIR [--require-bom] [--scale N \| --4k] [--dpi N]` | 离线预测：排版预检、预测网表、预计的编译 warning（缺封装）、仿原生预览；`ready_for_windows` 为 false 时返回 1。预览 PNG 的 `--scale`（相对默认尺寸的倍数，默认 1）、`--4k`（宽 3840 像素）与 `--dpi`（72–600，默认 96，写入 pHYs）只影响 PNG，SVG 不变 | 任何 |
| `render SOURCE OUT [--scale N] [--renderer R]` | SchDoc 或计划渲染为 PNG/SVG；PNG 默认仿 Windows 原生出图 | 任何 |
| `screenshot SCHDOC OUT` | 有 AD：打开软件截取窗口；没有：改用仿原生渲染 | 任何 |
| `open PRJPCB/SCHDOC` | 用 AD 打开工程或图纸（不等待窗口关闭）；Mac/Linux 生成的文件拷过去即可直接打开 | Windows + AD |
| `verify PRJPCB DIR [--expected JSON]` | 在副本上原生编译，导出逐引脚网表并比较 | Windows + AD |
| `export SCHDOC/PRJPCB DIR [--dpi N]` | 原生导出单页 `.SchDoc` 或单次 AD 会话批量导出 `.PrjPcb` 全部图纸 EMF 与 PNG，附逐页文字审查 `text_review`（批量模式下写出 `batch-export-report.json`） | Windows + AD |
| `export-project PRJPCB DIR` | 调用 `ExportProject.pas` 导出原生工程 JSON（已在 AD26.4.1 真机跑通 `RC_Filter` 及 11 页 172 器件 7kW 工程，`0 ERC`；无 AD 时用离线 `.SchDoc`/`.PrjPcb` 或网表） | Windows + AD |
| `review INPUT DIR [--params JSON] [--config JSON] [--bom FILE] [--pdf FILE] [--dump native-dump.txt] [--annotate-dir DIR]` | 工业级审图：支持计划 JSON、`.SchDoc`、Protel 网表、KiCad `.kicad_sch`/`.kicad_pro`/`.net`；`--dump` 优先读取 `ExportProject.pas` 导出的 `native-dump.txt` 作为工程数据源，`--pdf` 给 Protel 网表审图附上关联的原理图 PDF 路径；导出 JSON/XLSX/DOCX 报告，可选在副本写入 `RECORD=209` Note 批注 | 任何 |
| `bom INPUT OUT.xlsx` | 导出带 Footprint/MPN/厂家/耐压/电流功率的 Excel BOM | 任何 |
| `calc OUT_DIR [--spec FILE]` | 输出 7kW PFC 电感、母线电容、CLLC 谐振参数、驱动功率与采样分压计算书 | 任何 |
| `sync-params PARAMS [--ad-in P] [--ad-out P] [--psim-out P] [--simulink-out P]` | 单一参数源同步生成 AD 器件值、PSIM 参数与 Simulink `.m` | 任何 |
| `run-script PAS PROCEDURE` | 运行本地 DelphiScript | Windows + AD |
| `deliver WORK OUT [--name N] [--include 通配符] [--clean] [--archive] [--dry-run]` | 生成客户目录：只放工程和正式图纸，JSON、脚本、批处理、日志和压缩包一律不放；`--clean` 交付后删除缓存，`--archive` 另写过程归档和 SHA-256 清单 | 任何 |
| `handoff PLAN DIR [--name N] [--include 文件]` | 准备可交给 Windows 原生执行的完整任务 | 任何 |
| `receive JOB RETURNED OUT` | 验证接收原生 PNG、工程与结果；不重绘 | 任何 |
| `compare REFERENCE CANDIDATE [--waveforms]` | 比较文件字节或 CSV 数值，默认零容差 | 任何 |

AD 程序按顺序查找：`--ad-exe`、环境变量 `AD_EXE`、Windows 卸载注册表及常见 Altium 目录。注册表发现兼容自定义盘符；多个有效安装中选择版本号最高的一个。

`check_layout.py`、`review_emf_text.py`、`compare_pin_nets.py`、`deliver.py`、`capture.py` 也可以单独运行，参数见各自的 `--help`。

## 计划格式

```json
{
  "name": "RC_Filter", "units": "10mil", "grid": 10, "canvas": [420, 240],
  "parts": [
    {"kind": "component", "ref": "J1", "value": "INPUT", "body": [60, 130, 90, 160],
     "pins": [{"number": "1", "name": "VIN", "at": [90, 150], "direction": "right"}]},
    {"kind": "R", "ref": "R1", "value": "10k", "at": [180, 150]},
    {"kind": "C", "ref": "C1", "value": "100nF", "at": [240, 120], "vertical": true}
  ],
  "wires": [["J1.1", "R1.1"], ["R1.2", [240, 150], [300, 150]]],
  "labels": [{"name": "VIN", "at": [120, 150]}],
  "power_ports": [{"name": "DGND", "at": "C1.2", "ground": true}],
  "pin_map": {"J1.1": "VIN", "R1.1": "VIN"}
}
```

| 字段 | 说明 |
| --- | --- |
| `units` | 必须是 `"10mil"`；坐标向右、向上 |
| `canvas` | 图纸宽高；`border`（默认 true）在距边 20 处画图框 |
| `grid`、`font` | 默认 10 和 1（9 pt Times New Roman，全部器件文字共用） |
| R/C/L/Y | `ref`、`value`、`at`（中心，须在栅格上）、`vertical`、`symbol_scale`（默认 0.5，热端始终在栅格上） |
| `component` | `body` 矩形与 `pins`；每脚 `number`、`name`、`at`（框边上的点）、`direction`（right/up/left/down）、`electrical`（input/output/bidirectional/open_collector/passive/power）；`pin_length` 默认 20；`expected_pin_count` 可选 |
| `designator_at`、`comment_at` | 覆盖默认文字位置 |
| `wires` | 折线点列表；点可写 `"R1.1"`（引脚热端）或坐标。斜线默认自动补成正交折线（`"autoroute": false` 关闭） |
| `labels` | `name`、`at`，可选 `orientation` |
| `power_ports` | `name`、`at`（坐标或引脚）、`ground`；可选 `orientation`、`style` |
| `junctions`、`texts` | 手动连接点；必要的说明文字（标题写进图签） |
| `pin_map` | 引脚到网络的预期，来自设计意图；预检和 `verify` 都拿它比较拓扑 |

示例计划见 [rc-filter-plan.json](../assets/rc-filter-plan.json)：常规接插件比例、就近地符号，预检 0 error、0 warning。

基础生成器已内置 R/C/L/Y、矩形符号器件与 10 类电力电子符号（SiC MOSFET 四脚开尔文源、二极管、多绕组变压器同名端、继电器/接触器、保险丝、压敏、霍尔传感器、隔离驱动、光耦等）。厂里原生库（SchLib/IntLib/PcbLib）存在时仍优先引用原生库符号和封装。

## 编辑操作

`edit` 的操作清单是 JSON 数组，按顺序执行：

| 操作 | 参数 | 说明 |
| --- | --- | --- |
| `move` | `ref`，`dx`/`dy` 或 `to` | 器件和它的文字一起移动；以引脚名（如 `"R1.1"`）锚定的导线端点跟随引脚，自由坐标导线端点保持不变 |
| `set_value` | `ref`、`value` | 改参数 |
| `move_text` | `ref`、`field`（designator/comment）、`at` | 改文字位置 |
| `rename` | `ref`、`to` | 改位号，导线、标号、`pin_map` 一起更新 |
| `add_part` / `remove_part` | `part` / `ref` | 删除器件时连到它的导线和标号一起删除 |
| `add_wire` / `remove_wire` | `points` / `index` 或 `touching` | |
| `add_label` / `remove_label` | `name`、`at` | |
| `add_power_port` / `remove_power_port` | `name`、`at`、`ground` | |
| `set_canvas` / `shift_all` / `fit_canvas` | `canvas` / `dx`、`dy` / `margin` | `fit_canvas` 按内容缩放画布并居中 |
| `place_text` | 可选 `refs`、`all` | 自动摆放位号和参数：对压字、压线、贴线、出图框、落进别的器件框的文字依次试上方叠放、下方叠放、上下分开、右侧、左侧，取第一个没有问题的位置；逐个挪不开时把附近的文字一起放回标准位置再摆，只在问题变少时采用；没有文字问题时不改动。`"all": true` 先把这些器件的文字放回生成器的标准位置，再消除冲突 |
| `set_pin_map` | `pin_map` | 改预期连接 |

`import` 生成的计划带 `pin_map`，记录导入时的连接；只改排版时，预检会确认连接没有变。导入只支持本生成器能重建的图元，带库图形或多部件的器件会列在 `unsupported` 里。

附加器件参数和可表示的元数据保留；无法重建的模型关联会报告为 unsupported，默认不写计划。导入、编辑和截图不允许输出覆盖输入。`export` 的文字检查未通过时返回非零状态，MCP 同样报告失败。

交给 Windows 的任务、原生预览接收和一致性等级见 [handoff.md](handoff.md)。

## 原生脚本

`verify` 和 `export` 把文档复制到 ASCII 临时目录，生成 DelphiScript 并通过 AD 命令行执行。脚本写出含 `Complete` 的状态文件表示完成，写出 `Failed=原因` 表示失败，启动器会立刻报错，不用等超时。自定义脚本用同一约定：

```pascal
Procedure Main;
Var Status : TStringList;
Begin
    { 在这里做已核实的原生编辑 }
    Status := TStringList.Create;
    Status.Add('Complete');
    Status.SaveToFile('__STATUS__');
    Status.Free;
End;
```

中文参数通过 UTF-16 输入文件传递，脚本本体保持 ASCII。`verify` 的编译调用可能涉及工作区里其他已打开的工程，报告只统计目标工程。`export` 用原生 `RedrawToDC`，只修正 EMF 容器的物理尺寸字段，绘图记录不变。

## 截图

`render` 的 PNG 后端用 `--renderer auto|gdi|resvg|pillow` 选择。`auto` 在有 Pillow 和 Times New Roman/Arial（或同度量的 Liberation）时用 `gdi`：按 Windows 原生导出标定的像素比例（约 2.16 像素/单位）、线宽、取整和 ClearType 式文字，RC 示例与原生导出尺寸相同、线条和文字像素 97.8% 在 1 像素内对齐；没有时退回 resvg 或 Pillow 平滑渲染。`--scale` 不给时按后端取默认值。`--font-file` / `--font-dir` 可指定字体文件（gdi 按字体族名替换，resvg 加入字体库）；`--no-system-fonts` 只用于 resvg。JSON 记录后端和所用字体。与实际 AD 图面一致的最终结果仍应接收 Windows 原生 PNG。

`screenshot` 在 Windows 找到 AD 时：启动 AD 打开文档，等标题出现文档名，最大化，发送 Ctrl+PageDown（适合文档），截取整个窗口为 PNG。其他情况改用仿原生渲染，结果里 `source` 为 `portable_render`。要截已经打开的窗口：`python scripts/capture.py "Altium" shot.png`。

## MCP

`scripts/mcp_server.py` 是只用标准库的 MCP 服务器（stdio），每次调用都在子进程里运行上面的命令。

```text
python scripts/mcp_server.py                                                     # 仅 AD 工具（19 个）
python scripts/mcp_server.py --with ../../ad-pcb/scripts --with ../../psim-simulation/scripts  # 全套件（48 个）
npx -y github:1837620622/ad-psim-pcb mcp --ad-only                             # 不用克隆仓库，需要 Node 18+
```

工具（19 个）：`ad_env`、`ad_check`、`ad_preflight`、`ad_create`、`ad_import`、`ad_edit`、`ad_render`、`ad_screenshot`、`ad_verify`、`ad_export`、`ad_export_project`、`ad_review`、`ad_bom`、`ad_calc`、`ad_sync_params`、`ad_deliver`、`ad_handoff`、`ad_receive`、`ad_compare`。计划和操作清单参数既可以是文件路径，也可以直接写 JSON 文本；渲染和截图结果会附带图片。各客户端的配置写法见仓库 README。
