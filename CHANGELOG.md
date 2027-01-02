# 更新记录 / Changelog

## [2.7.3] - 2027-01-02

### 第四轮深审边界修复（KiCad 层次网载流与过孔隔离 / 几何与域表大小写边界 / `parse_si` 紧贴前缀）

- **PCB 审板 KiCad 层次网载流与换层过孔 `skills/ad-pcb/scripts/pcb_review.py`**：
  - `_match_all_net_lists()` 不再在 `by_net.get(cand)` 命中时短路跳过 `by_norm`，顶层网（如 `AC_L_IN`）与层次同名网（如 `/Sub/AC_L_IN`）同板共存时逐一按板上实际网名检查载流线宽，按对象 `id` 去重且保留精确网优先顺序；
  - 换层过孔对齐新增 `_via_net_key()`（忽略空白、大小写与前导根斜杠，但**保留层次子路径**），`/A/VOUT_P` 换层缺过孔时不再误借 `/B/VOUT_P` 或顶层 `VOUT_P` 的过孔，同时保留 `VOUT_P` ↔ `/VOUT_P` 兼容；
  - `PCB_HIGH_CURRENT_NET_UNMATCHED` 未匹配提示改用 `_norm_net_for_match()` 比对，板上仅有 `/AC_L_EMI`、`/Power/AC_L_EMI` 等带层级前缀网名时也能正常给出提示而不再静默跳过；
  - 维 2 覆铜内部重叠（0mm）告警的 `location` 改为指向落入覆铜内部的违规对象中心（不再偏移到覆铜首条边中点）；
  - 维 11 `_bucket_cells()` 与邻桶查询增加 `math.isfinite()` 保护并将单段采样步数封顶为 `8192`（完整覆盖 1 米长走线且防止畸形超大坐标卡死或 OOM）；
  - `review_pcb()` 为 `net_zones` 预建规范化大写兜底视图，小写或带前导斜杠的 `net_zones` 键在热循环中以 `O(1)` 正常命中。
- **原理图域表大小写无关回填 `skills/ad-pcb/scripts/native_pcb.py`**：`merge_sch_net_zones()` 以大小写无关方式比对 `pin_map` 与 `net_domains`/`net_isolation`，并在回填 `pcb_ir['net_zones']` 时按大小写无关去重（保留 PCB 原有键不覆盖、不插入重复大小写变体）。
- **共享 `params_sync.py`（三目录逐字节同步）**：`parse_si()` 的 `AC`/`DC`/`AC/DC` 前导前缀剥离放宽为支持紧贴数字写法（`'AC220V'`→`220.0`、`'DC750V'`→`750.0`、`'AC/DC100V'`→`100.0`、`'DC-48V'`→`-48.0`），同时拒绝 `'ACTIVE'`/`'DCDC'`/`'AC_L'` 等非数值词元。
- **测试与文档**：新增 `tests/test_audit_fixes_v273.py` 10 项回归测试，总计 `376` 项单元测试全过；版本统一升 **`2.7.3`**（`package.json`、`.claude-plugin/plugin.json`、3 份 `mcp_server.py`、3 份 `SKILL.md`、中英文 `README`、`docs/VALIDATION.md`）。
- **工程红线声明**：保留全部 `LICENSE`、`THIRD_PARTY_NOTICES.md` 与历史章节；审图审板通过不等于可直接下单制板或通过安规认证。

## [2.7.2] - 2027-01-02

### 第三轮独立复核修复（别名共存漏检 / DRV 回填收紧 / `params: null` 残留崩溃点）

- **PCB 审板高流别名共存 `skills/ad-pcb/scripts/pcb_review.py`**：高流循环的网名匹配由「命中第一个候选就返回」改为 `_match_all_net_lists()` 返回**所有**命中候选网的（板上实际网名, 对象列表），逐网做载流线宽与换层过孔检查。`AC_L_IN`（12mm 合格）与 `AC_L_FUSED`（8mm 过细）同板共存时，`AC_L_FUSED` 不再被静默漏检（finding 报该网名）；只有**所有候选都没命中**时才发 `提示` 级 `PCB_HIGH_CURRENT_NET_UNMATCHED`。规范化匹配到的层次网名（如 `/AC_L_FUSED`）按板上实际网名报告，同一网名不会重复检查；换层过孔按各自命中网统计。
- **原理图域表 `DRV_<位号>_*` 回填收紧 `skills/ad-pcb/scripts/native_pcb.py`**：`merge_sch_net_zones()` 的 DRV 回填是保守启发式，以下两条须同时满足，否则保持未分类不猜：
  1. 位号必须是功率开关（`Q`/`M`/`SW`/`IGBT`/`FET`/`MOS`/`MOSFET` + 数字序号，可带一个字母后缀），不对 `U*` 等驱动 IC / 控制 IC 生效（隔离驱动 IC 副边按 `DRV_U5_*` 命名的网络不会再被归到原边域）；
  2. 该位号在 `pin_map` 中除 `DRV_<位号>_*` 本身外的**其余引脚网络全部已列入域表**且同属唯一一个 PCB 域；有任何未入表或未连线的引脚就视为可能跨域，跳过。
  `net_isolation` 显式声明仍优先；7kW 资产回填结果不变（Q1/Q2→`PRI_HV`、Q9–Q12→`SEC_HV`、Q3/Q4 跨域保持未分类，无 `DRV_U*` 键）。
- **`params: null` 残留崩溃点**：`pcb_review.py` 两处高压分压链取电阻值、三份 `reference_designs.py` 两处（`_detect_subcircuits` 与 `compare_subcircuits`）、`review_engine.py` 十处统一改为 `(x.get('params') or {}).get(...)`；`skills/`、`scripts/` 已无 `.get('params', {})` 直接链式取值。
- **测试与文档**：新增 `tests/test_audit_fixes_v272.py` 15 项（别名共存 1 好 1 细 / 全好 / 全细 / 层次前缀 / 跨层过孔；DRV 回填：驱动 IC 不回填、四种功率开关前缀、未入表引脚、空网络引脚、跨域、显式覆盖、7kW 资产；三处 `params: null` 不崩）。版本统一升 **`2.7.2`**（`package.json`、`.claude-plugin/plugin.json`、3 份 `mcp_server.py`、3 份 `SKILL.md`、中英文 `README`、`docs/VALIDATION.md`）。
- **工程红线声明**：保留全部 `LICENSE`、`THIRD_PARTY_NOTICES.md` 与历史章节；审板通过不等于可直接下单制板或通过安规认证。

## [2.7.1] - 2027-01-02

### 第二轮深审修复（PCB 审板性能与边界 / 渲染上限 / 网名回填 / 安装器回滚 / 参数解析）

- **PCB 审板 `skills/ad-pcb/scripts/pcb_review.py`**：
  - 隔离间距检查（维 2）加空间剪枝：每个走线/过孔/覆铜边预存含线宽 bbox，覆铜 `zone_ref` 另存整体多边形 bbox；按 `pair_key` 取 `need = max(间隙, 爬电)`，`minx` 排序 + 前缀最大 `maxx` 扫描线只枚举 bbox 间距 ≤ `need` 的候选；覆铜内部重叠（0mm）按 `zone_ref` 级判断并按 `(id(zone_ref), id(obj))` 缓存点入多边形结果，远处的覆铜边不再导致漏报；`_slot_separates` 判定与 finding 文案/排序不变。合成板（800 顶点覆铜 + 60 LV + 60 HV + 3000 段单网）`review_pcb` 从约 53 s 降到约 0.5 s；120 块随机板与旧实现逐条 finding 一致（除本次有意修改的覆铜板边 `location`）。
  - 同网锐角检查（维 11）改 0.5mm 网格索引：线段按 bbox 扩 0.05mm 入桶（跨格过多时沿线段采样），每段两端点查 3×3 邻桶收集候选对并去重；沿用原 `triples`、阈值与 `PCB_ACUTE_ANGLE` 判定（4000 段单网约 0.07 s）。
  - `DEFAULT_PCB_CONFIG` 新增 `high_current_net_aliases: {'AC_L': ['AC_L_IN', 'AC_L_FUSED']}`，高流循环按 `[net_name, *aliases]` 先原样再规范化匹配，finding 报实际匹配网名；某配置键完全没匹配到但板上存在以其为前缀的网络时发一条 `提示` 级 `PCB_HIGH_CURRENT_NET_UNMATCHED`（不改变 `passed`）。
  - 覆铜板边距（维 9）：有 `polygons` 时按全部顶点求真实最小边距（`loc` 取最近顶点），无 `polygons` 才回退 bbox 与中心点；`all_copper_zones` 收纳仅带 `polygons` 无 `bbox_mm` 的 `zones`。
- **原理图域表回填 `skills/ad-pcb/scripts/native_pcb.py`**：`review --sch-ir` 读到计划 JSON（或 design-ir）时，把 `net_domains`/`net_isolation`（含 `meta` 与 `sheets[]`）按 `AC_IN→AC_IN`、`PFC_BUS→PRI_HV`、`SEC_OUT→SEC_HV`、`LV_CTRL→LV_CTRL`、`PE→PE` 合并进 `ir['net_zones']`（`net_isolation` 覆盖优先，PCB 已有键优先）；计划 `pin_map` 中未列入域表的 `DRV_<位号>_*` 驱动网络，在受控器件其余引脚恰好只属同一 PCB 域时按该域回填（跨域不猜）。7kW `good-plan.json + charger-7kw-sample.kicad_pcb` 回填后 `DRV_Q1_G`/`DRV_Q1_KS`/`VCC_5V_ISO` 均为 `PRI_HV`，样品审板 `must_fix: 0`；`skills/ad-pcb/assets/charger-7kw/pcb-good.json` 的 `net_zones` 补 `VCC_5V_ISO: PRI_HV`（与原理图 `net_isolation` 一致）。
- **渲染像素上限（三份 `canvas.py` 逐字节同步 + `pcb_render.py`）**：`Raster.__init__` 先按最终尺寸 `_check_canvas_pixels`，2× 超采样缓冲超 `MAX_PNG_SIDE_PX`/`MAX_PNG_PIXELS` 时自动降为 1 倍（A4 竖版 4K 3840×5811、A3 默认 6200×4440、A2 默认均正常出图，A4 横版 4K 仍 `ss=2`）；`Resvg.__init__` 补同一校验；`pcb_render.render_pcb_png` 缩放后校验并删除死代码 `_fourk_scene`。
- **KiCad 导入 `kicad_pcb_ingest.py`**：旋转封装 NPTH 椭圆槽角度改为 `math.radians(-prot + (0.0 if dw >= dh else 90.0))`（KiCad 6+ pad `at` 角度为板坐标绝对角，不再叠加封装旋转）；`_fp_to_world` 与封装 bbox 的 `pad_rot - rot` 未动。12 组旋转矩阵与手算端点一致。
- **共享脚本（三份同步逐字节一致）**：`font_support.merge_reports()` 补 `checked`（全部报告都检查过才为 `true`，空列表仍返回 `None`）；`params_sync.parse_si()` float 分支拒绝 NaN/Inf，`split('/', 1)` 前剥离前导 `AC/DC`、`AC`、`DC` token（`'AC/DC 100V'` → `100.0`）；`compare_params_with_design()` 三处 `params` 取值改 `(… or {})`，`params: null` 不再抛 `AttributeError`。
- **安装器回滚**：`scripts/install_skills.py` 与 `bin/cli.mjs` 的 copy 模式先把旧 `target` 改名到同级 `.{name}.old-{pid}`，再把 `staging` 替换到 `target`；第二步失败时把 backup 恢复回 `target` 后抛出，成功后删除 backup；link 模式不变。
- **测试与文档**：新增 `tests/test_audit_fixes_v271.py` 15 项（隔离剪枝基准与 0mm 漏报反例、有效隔离槽降距、4000 段锐角基准与 30°/90°/T 型、Pillow/resvg/PCB 像素上限与超采样回退、AC_L_IN 别名/未匹配提示/域表回填与 DRV 归类、NPTH 12 组旋转矩阵、`merge_reports` 三种情形、凹形 L 与多岛覆铜板边距、安装器 `os.replace` 失败回滚、`params: null` 与 `parse_si` 边界）。版本统一升 **`2.7.1`**（`package.json`、`.claude-plugin/plugin.json`、3 份 `mcp_server.py`、3 份 `SKILL.md`、中英文 `README`、`docs/VALIDATION.md`）。
- **工程红线声明**：保留全部 `LICENSE`、`THIRD_PARTY_NOTICES.md` 与历史章节；审板通过不等于可直接下单制板或通过安规认证。

## [2.7.0] - 2027-01-02

### 全仓第六轮深度审计修复（字体 / 渲染 / AD / PCB / PSIM / 交付 / CLI / CI）

- **交付与参数同步（共享脚本）**：
  - `deliver.py`：补禁 `.7z`/`.rar`/`.tar`/`.gz`/`.tgz`/`.bz2`/`.xz` 压缩包；将 `PROCESS_DIRS`、`PROCESS_MARKS` 与草图/未定稿报告（`DRAFT_MARKS`）提前到 `--include` 之前拦截；`REPORT_DOCS` 排除草稿；默认名称将 `.` 规范化为 `_` 并拒绝 Windows 保留设备名；校验交付目标非软链/联接点且非普通文件。
  - `params_sync.py`：`parse_si()` 统一 `\u2126` → `Ω`、支持 `meg`/`MEG`、空白合并支持大小写无关 `DC`/`AC`/`RMS`/`PK` 与 `W`/`s`/`C` 及 `± ; %` 分隔；`compare_params_with_design()` 匝比优先 `n=` 与冒号 `a:b` 并排除电气单位斜杠误判。
- **内置字体、缺字审计与渲染安全（共享脚本）**：
  - `font_support.py`：`bundled_font_path()` 支持 `AD_PSIM_FONT_PATH` 与用户级回退；`glyph_missing()` 捕获 `UnicodeError` 并缓存 `NOTDEF_PROBE`；`_unique_chars()` 过滤 C1/零宽控制符并在报警中附 `U+XXXX`；`_file_fonts()` 探测 `.ttc` 前 5 个子字面；`GlyphAudit` 区分 `BytesIO` 为 `pillow-default` 并新增 `checked` 字段（保留 `bundled_font`）。
  - `canvas.py`：`SVG_FAMILIES['serif'/'mono']` 补 `'Source Han Sans SC'` 与简体回退，`FACES['sans']` 补 `DejaVu Sans`；新增 `_prefer_bundled_if_missing()`；`Resvg` 修复 `skip_system_fonts=True` 记为 `explicit` 且始终缓存并校验字体路径；`Raster`/`Gdi` 规范化 `rotation %= 4`、`Gdi` 保存 `background`；新增 `MAX_PNG_SIDE_PX=16384`、`MAX_PNG_PIXELS=64_000_000` 与 `out_w < 64` 校验防 OOM/除零。
- **AD 原理图与 7kW 样例资产**：
  - `schdoc.py`：`read_compound` 小于 512 字节报 `ValueError`；`encode()` 改为逐字段字节编码（普通字段恒 GBK，仅 `%UTF8%` 按 UTF-8 消除混合乱码）；`Sheet.save()` 读回失败删除半成品。
  - `tidy_wires.py`：竖向 Port `STYLE 4-7` 读 `WIDTH_FRAC` 并按 `'U'`/`'D'` 计算方向；直通导线穿过 Port 端点时正常补打连接点。
  - `render.py` / `native_ad.py` / `check_layout.py` / `kicad_ingest.py` / `compare_pin_nets.py` / `bom_export.py` / `review_config.py` / `plan_tools.py`：中文字体归类 `'sans'`、竖向 Port 绘制、标题栏钳位、`--scale` 有限正数校验、KiCad 7/8/9 `.net` 属性与 `(dnp)` 支持、大小写无关位号/域/对端检查、重命名/删除/平移覆盖全部记录类型。
  - `design_ingest.py` / `review_engine.py`：`ingest_native_dump` 解析 `PIN|` 行并兼容 6/7 列 `NETPIN`；二进制与跨页合并仅合并同库且 `CURRENTPARTID` 互异的多部件实例，普通重复位号保留独立记录供 `DUPLICATE_DESIGNATOR` 告警；Protel 网表解析引脚名与电气类型；`_is_series_node` 严格限定节点电阻数 `==2` 并允许高阻感测脚、排除功率/储能/端子元件；新增 `_is_iso_driver` 与 `DESAT_DIODE` 阻断高压反传。
  - `VerifyProject.pas` / `ExportSchematic.pas` / `ExportProject.pas`：补齐 `Try..Except`（无异常变量名），跳过非 `SCH` 文档并判空；`ExportProject.pas` 增补安全的 `PIN|` 行导出（AD 26.4.1 真机 11 秒导出 579/579 引脚；实测 `DM_PartId` 与 `DM_ElectricalType` 触发模态阻塞已移除，`NETPIN` 保持真机实证 6 列，`design_ingest.py` 兼容解析 6/7 列）。
  - 7kW 样例：`good-plan.json` Top 页 `NOTE` 顶边由 `70` 降至 `60` 避开 `RECORD=33` 文件名；`faulty-plan.json` 清理 12 条指向缺失器件（`CD23`/`CD34`/`U8`/`C12`）的死导线锚点。
- **AD / KiCad PCB 审板与渲染**：
  - `kicad_pcb_ingest.py`：覆铜 `(zone ...)` 独立写入 `ir['copper_zones']`（过滤 `keepout`、遍历全部 `filled_polygon` 保留真实层名与 `polygons`），避免 `pcb_render.py` `KeyError: 'rect_mm'`；去网络名前导 `/`；封装尺寸下限由 `4.0mm` 改为 `0.4mm` 并补 `fp_poly`/`fp_circle`/`fp_arc` CrtYd；支持封装内 `Edge.Cuts`、圆弧离散闭合环路、斜槽/跑道槽/短槽（`>=4mm`）与 NPTH 椭圆槽孔，去外板框 `1.1` 魔数；`(arc ...)` 走线细分为多段并标 `from_arc: True`；小封装二极管不标功率 `diode`，隔离驱动标 `driver`。
  - `pcb_review.py`：非法 `fab_preset` 抛 `ValueError`；统一 `_norm_net_for_match()`（去 `/` 取末段大写）；维度 2 支持覆铜内部 0mm 测距、最小槽宽门槛（PD2 `>=1.0mm` / PD3 `>=1.5mm`）与走线入槽检测，绕槽端距改用真实 `_point_to_seg_dist`；维度 3 纳入 `iso_psu` 与 `copper_zones`；维度 6 `_parse_ohms` 先保大小写识别 `'10mΩ 1% 3W'`/`'4m7'` 并沿电阻串联链传播整条分压链；维度 9 补覆铜板边距；维度 11 跳过圆弧离散段并调阈值 `<44.9°`；`_obb_overlap` 零面积返 `False`。
  - `pcb_calc.py`：非法 `ovc`/`cti_group`/`u_imp_kv<=0` 抛 `ValueError`；`>12kV` 写超表告警；`export_kicad_dru()` 透传工况并补充 `DRV_ISO` 规则。
  - `pcb_render.py` / `native_pcb.py` / `ExportPcb.pas` / `pcb_ingest.py`：渲染 `copper_zones`、PNG 旋转 Keepout 半透明合成、虚线圆环真实弧段、`bold + halo` 缩放修正、`fourk=True` 保持 `hidden_labels` 一致、散热带按实际 MOSFET 数量动态显示、斜槽标签旋转；`ExportPcb.pas` 增 `BBOX_ROTATED`、`INNER_COPPER`、`Comment.Text` 与 `Try..Finally BoardIterator_Destroy`；`pcb-good.json` 对齐 `AC_L_IN`。
- **PSIM 仿真、审阅、波形与扫参**：
  - `render.py`：按 `y_up=False` 修正 `_title_block()` 基线并钳位宽度，`_bounds()` 计入 `LABEL`，校验 `--scale`。
  - `psim_review.py` / `presim.py`：按 `f'{t}:{nm}#{idx}.{port}'` 修复 `PSIM_SHORTED_ELEMENT` 死代码；`LABEL` 统一 `.upper()` 归并。
  - `analyze_waveform.py`：`n_cycles < 1` 返回 `None` 拒报假 THD；恒零 `Vds` 返回 `zero_vds_signal`；单信号模式支持 `--gate`。
  - `waveforms.py` / `sweep.py` / `native_psim.py`：无系统字体时西文与缺字回退内置 OTF、`columns=max(2, ...)`、Fortran `D`/`d` 指数按文本原文写入 Excel 防崩溃；扫参校验空/非正输入、水印按 `getbbox` 防裁、图例按实际系列折行、支持 `params-7kw.json` 嵌套结构并写 PNG `Source`；`sync-params` 补 `--ad-in`/`--ad-out`。
- **CLI、安装器、MCP、CI 与文档**：
  - `bin/cli.mjs` & `scripts/install_skills.py`：原子临时目录复制写 `MARKER` 后替换、`check` 改大小 + 流式 SHA-256；`mcp()` 拒多 `*-only`；`setup()` 输出 `kicad_cli`；默认分支自动检测 `~/.zcode`。
  - 3 份 `mcp_tools.py`：保持 **48** 工具数不变，补齐 `scale`/`fourk`/`dpi`（`ad_preflight`/`pcb_review`/`pcb_render`/`psim_waveforms`/`psim_sweep`）与 `dry_run`（3 个 `*_deliver`）。
  - `.github/workflows/checks.yml` & `release.yml`：补 `pcb/delivery` 检查、唯一 OTF/`LICENSE.txt`/3 份 `font_support.py`/`.claude-plugin/plugin.json`/`THIRD_PARTY_NOTICES.md`、`SKILL.md` `#v<version>`、`node bin/cli.mjs --version` 与 `markdownlint-cli2` 校验。
  - 版本统一升 **`2.7.0`**（`package.json`、`.claude-plugin/plugin.json`、3 份 `mcp_server.py`、3 份 `SKILL.md`）；更新 `docs/preview-backends.md` 内置字体说明；新增 `tests/test_audit_fixes_v270.py`；`tests/test_tools.py` `SHARED` 补 `'font_support.py'`。

- **工程红线声明**：保留全部 `LICENSE`、`THIRD_PARTY_NOTICES.md` 与历史章节；预检、审图、审板与离线估算通过均不等于可直接下单制板、投产或通过安规认证。

## [2.6.3] - 2027-01-02

### 打包体积改用约数表述

- **`npm pack` 字节数改为约数**：2.6.2 节与 `docs/VALIDATION.md` v2.6.2 节写死的 `npm pack` 精确字节数在定稿提交后重测不再一致（自指漂移：文档本身计入包体积），本版改为约数表述「150 个成员，压缩后约 14.96 MB、解压后约 19.82 MB，仅含一份字体」。此后当前版本的精确字节数不再写入仓库文档；tag v2.6.0 / v2.5.1 的实测精确值是对已发布 tag 的历史记录（包内容已固定），保持不变。同时把泛称 v2.6.0 起体积的约数统一为约 19.8 MB。
- **版本与文档**：`package.json`、`.claude-plugin/plugin.json`、三份 `skills/*/scripts/mcp_server.py` 版本号统一为 `2.6.3`，三份 `SKILL.md` 的 `npx` 固定 tag 更新为 `#v2.6.3`，中英文 README 当前版本条目与 `docs/VALIDATION.md` 同步更新。无逻辑代码改动，未改动 `.otf`、`LICENSE*` 与 `.github/workflows/*`。

## [2.6.2] - 2027-01-02

### 文档口径修正

- **技能通知补回参考来源链接**：`skills/ad-pcb/THIRD_PARTY_NOTICES.md` 与 `skills/ad-schematic/THIRD_PARTY_NOTICES.md` 末尾补回一行 `来源与适用范围另见 [参考来源](references/sources-and-lessons.md)。`（两份 `references/sources-and-lessons.md` 均存在）；根目录 `THIRD_PARTY_NOTICES.md` 与 `skills/psim-simulation/THIRD_PARTY_NOTICES.md` 不变。2.6.1 节同步更正表述：2.6.1 当时把这两份原各为 3 行简明通知的文件整篇替换为根目录全文，原通知里的参考来源链接随之消失，并非「既有条目与许可文本未改动」。
- **代码改动口径**：`docs/VALIDATION.md` 的 v2.6.1 节改为准确表述：v2.6.1 未改动任何逻辑代码，三份 `skills/*/scripts/mcp_server.py` 仅更新版本号字符串 `2.6.0→2.6.1`。
- **字符计数更新为实测值**：按仓库同一口径（`skills/` 下可读文本文件，排除 `.otf/.ttf/.ttc/.png/.pyc/.xlsx` 与空白/控制字符；CJK = U+4E00–9FFF + U+3000–303F + U+FF00–FFEF）重算，三个技能内置文案现为 **1125 个不同 CJK 字符、去重后 1250 个不同字符**，缺字 0。v2.6.1 因新登记条文包含「遵」字，实测当时已是 1125 / 1250，当版文档写的 1249 / 1124 未同步；2.6.2 补回链接一行未新增字符。中英文 README、`skills/ad-schematic/assets/fonts/README.md`、本文件与 `docs/VALIDATION.md` 的数字改为实测值。
- **打包体积**：`npm pack --dry-run --json`（Node 22.11.0 / npm 10.9.0）实测 150 个成员，压缩后约 14.96 MB、解压后约 19.82 MB，包内只有一份字体（原精确字节数已在 v2.6.3 改为约数，原因见 2.6.3）。
- **版本与文档**：`package.json`、`.claude-plugin/plugin.json`、三份 `skills/*/scripts/mcp_server.py` 版本号统一为 `2.6.2`，三份 `SKILL.md` 的 `npx` 固定 tag 更新为 `#v2.6.2`，中英文 README 当前版本条目与 `docs/VALIDATION.md` 同步更新。无逻辑代码改动，未改动 `.otf`、`LICENSE*` 与 `.github/workflows/*`。

## [2.6.1] - 2027-01-02

### 第三方字体声明与文档口径

- **第三方声明**：`THIRD_PARTY_NOTICES.md`（根目录与 `skills/ad-pcb`、`skills/ad-schematic` 三份内容一致）把「仓库不包含任何字体文件 / no font files are distributed」的过时陈述改为 Liberation Serif 字体文件本身不随仓库分发，并新增「内置字体 / Bundled fonts」一节登记内置的 Source Han Sans SC Regular（版权声明与保留字体名照 `skills/ad-schematic/assets/fonts/LICENSE.txt` 原文，SIL OFL 1.1，来源 Adobe Source Han Sans 2.005R 发行包 `09_SourceHanSansSC.zip`，路径 `skills/ad-schematic/assets/fonts/SourceHanSansSC-Regular.otf`，SHA-256 `f1d8611151880c6c336aabeac4640ef434fa13cbfbf1ffe82d0a71b2a5637256`，许可全文见同目录 `LICENSE.txt`，未作修改）；`skills/psim-simulation/THIRD_PARTY_NOTICES.md` 按其简明体例追加同一字体的登记。许可文本未改动，根目录原有条目只更正了与仓库实际内容矛盾的「仓库不包含任何字体文件」一句；`skills/ad-pcb`、`skills/ad-schematic` 两份原各为 3 行简明通知，本版整篇替换为根目录全文，原通知里的 `[参考来源](references/sources-and-lessons.md)` 链接随之消失（v2.6.2 已补回）。`AGENTS.md` 的「严禁修改」规则追加窄范围说明：内置第三方组件必须在两份声明中登记，只允许追加条目或更正与仓库实际内容相矛盾的陈述，不得删改既有许可文本。
- **字节数口径**：`docs/VALIDATION.md` 与 `skills/ad-schematic/assets/fonts/README.md` 的 `npm pack` 体积改为约数：v2.6.0 起 150 个成员、压缩后约 14.96 MB、解压后约 19.8 MB（v2.5.1 为 144 个成员、约 1.15 MB / 约 3.21 MB；字节数随 npm 版本与打包时间略有浮动）。上面 2.6.0 小节里的精确数字是改动未定稿时量的，保留作已发布版本的历史记录；tag v2.6.0 实测为 150 个成员、压缩后 14,960,571 字节、解压后 19,792,122 字节（v2.5.1 的 144 / 1,153,605 / 3,211,563 与记录一致）。
- **CJK 统计口径**：中英文 README「中文字体 / Chinese fonts」一节写明 1124 个 CJK 字符的统计范围：汉字、中文标点（U+3000–303F）与全角字符（U+FF00–FFEF）合计；三个技能内置文案共 1249 个不同字符，缺字 0。
- **版本与文档**：`package.json`、`.claude-plugin/plugin.json`、三份 `skills/*/scripts/mcp_server.py` 版本号统一为 `2.6.1`，三份 `SKILL.md` 的 `npx` 固定 tag 更新为 `#v2.6.1`，中英文 README 当前版本条目与 `docs/VALIDATION.md` 同步更新。

## [2.6.0] - 2027-01-02

### 内置中文字体与逐字符缺字报警

- **内置字体**：三个技能共用仓库里唯一一份 **Source Han Sans SC Regular**（思源黑体简体，SIL OFL 1.1）：`skills/ad-schematic/assets/fonts/SourceHanSansSC-Regular.otf`（16,529,832 字节，SHA-256 `f1d8611151880c6c336aabeac4640ef434fa13cbfbf1ffe82d0a71b2a5637256`，来自 Adobe 官方 Release `2.005R` 的 `09_SourceHanSansSC.zip`，官方 SHA-256 `ef7364f7ac2564be1ae9c1d74276de2653fe38b73449070398c4fc0b7e032ff1`），同目录放 `LICENSE.txt`（4,463 字节）与 `README.md`（来源、哈希、覆盖统计、运行时行为）。`package.json` 的 `files` 增加 `skills/*/assets/fonts/*`，`.gitattributes` 把 `*.otf` 标为二进制；`AGENTS.md` 与三份脚本的查找规则同步登记。
- **共享字体模块**：新增三份逐字节一致的 `skills/*/scripts/font_support.py`（第 12 个共享脚本）：按「本技能 `assets/fonts/` → 同级 `ad-schematic`/`ad-pcb`/`psim-simulation` 的 `assets/fonts/`」查找内置字体，提供 Pillow `.notdef` 掩码逐字符缺字检查、stderr 报警（`字体缺少以下字形，这些字符无法渲染: …`，同一缺字每进程只报一次）与 `glyph_coverage` 诊断（`bundled_font`、`font_source`、`missing_chars`、`missing_count`，缺字时含 `warning`）。
- **Pillow 与 resvg 路径**：`canvas.pil_font`、`canvas.Raster.font` 与仿原生 `Gdi` 的 `cjk` 字面（`_find_faces`）在文本含 CJK 字符时优先加载内置字体，失败才回退原有系统字体候选链；纯拉丁文本保持原有 Arial / Liberation / Times / DejaVu 顺序，英文输出不变。`Resvg` 默认把内置字体加入 `font_files`（`skip_system_fonts=True` 仍须显式给字体，行为不变）。`waveforms.py` 的 `_fonts`/标题、`sweep.py` 的中文标题与图例、`pcb_render.py` 的中文标题栏都走内置字体。
- **结构化输出**：`native_psim.py waveforms`/`sweep`/`preflight`、`native_pcb.py review`/`render`、`native_ad.py preflight`、三处 `render.py` 与 `check_layout.py` 的渲染结果新增 `glyph_coverage` 字段（SVG 输出为 `null`，SVG 文本依赖查看器字体、不做缺字检查）。
- **回归测试**：新增 `tests/test_audit_fixes_v260.py` 11 项（字体与许可能仅存一份并固定 SHA-256、三份 `font_support.py` 逐字节一致、GB2312 6763/6763 与内置文案（1124 个不同 CJK 字符、1249 个不同字符）0 缺字、模拟无 CJK 系统字体时 `pil_font`/`Gdi`/`Raster`/波形/效率图/PCB 预览均用内置字体且无报警、罕见字 `𠀀` 逐字报警并写入 `glyph_coverage`、`npm pack` 包含唯一一份字体与许可）；`SharedModuleParityTests` 的共享清单加入 `font_support.py`。
- **体积**：仓库工作区 +16,529,832 字节字体与约 8 KB 许可/说明；`npm pack` 成员 144 → 150 个，压缩后 1,153,605 → 14,958,869 字节（+13,805,264 字节），解压后 3,211,563 → 19,784,898 字节（+16,573,335 字节）。
- **文档与版本**：中英文 README 增加「中文字体 / Chinese fonts」一节并写入实测覆盖数字；`docs/VALIDATION.md` 增加 v2.6.0 门禁记录；`package.json`、`.claude-plugin/plugin.json`、三份 `mcp_server.py` 版本号统一为 `2.6.0`，三份 `SKILL.md` 的 `npx` 固定 tag 更新为 `#v2.6.0`。

## [2.5.1] - 2027-01-02

### 字体与文档修正

- SVG 预览字族回退链补齐 `Source Han Sans SC`：三份同步的 `canvas.py` 在 `SVG_FAMILIES` 的 `sans` 与 `cjk` 链中加入；`waveforms.py` 的 `SVG_FONTS` 补齐 `Hiragino Sans GB`、`Noto Sans CJK KR`、`Source Han Sans SC`、`WenQuanYi Zen Hei`、`SimSun`，与 `canvas.py` 的 `sans` 链一致。
- `docs/VALIDATION.md` 的 v2.5.0 本地门禁记录写明 ruff 命令范围 `skills scripts tests`（117 文件，与 CI 一致；对全仓 `.` 运行含 33 份 Markdown 为 126 文件）。

## [2.5.0] - 2027-01-01

### CLI 修复

- `--version` 统一输出与 `package.json` 一致的版本 JSON `{"name":"ad-psim-pcb","version":"2.5.0"}`：`node bin/cli.mjs --version`（或 `-V`、`ad --version`）此前落到 `setup` 并报「命令 setup 存在未知参数：--version」；三份 `native_ad.py` / `native_pcb.py` / `native_psim.py` 补上 `--version`，版本号读同目录 `mcp_server.py` 的 `SERVER`（发版检查的同一处）。

### 离线 PNG 缩放与 DPI 元数据

- 四处离线 PNG 增加 `--scale <倍数>`（相对默认像素尺寸，0–20，默认 1）、`--4k`（宽 3840 像素、高按原比例）与 `--dpi <72–600>`（默认 96），`--scale` 与 `--4k` 互斥；PNG 保存时写入 `dpi=(dpi, dpi)`（pHYs 元数据），SVG 输出不受影响：
  - 波形曲线（`waveforms.py`、`native_psim.py waveforms`）：按 `SCALE × 倍数` 超采样后缩到 `1600×倍数` 宽，包络列数同比增加；先按 2 倍画再缩小的抗锯齿做法不变。默认仍为 1600 宽；`--4k` 为 3840 宽。
  - 36 工况效率图（`sweep.py`、`native_psim.py sweep`）：PNG 的全部坐标、线宽、字号与旋转水印文字按倍数缩放（`canvas.ScaledDraw`），默认仍为 1000×640；`--4k` 为 3840×2458。
  - PCB 审板预览（`pcb_render.py`、`native_pcb.py review`/`render`）：场景整体线性缩放，`review` 默认 1872×1281、`render` 输出的 PNG 默认 1560×1068（与改动前一致）；`--4k` 输出宽 3840。`review` 同时产出的 SVG 仍为 1560×1068。
  - 原理图 `preflight` 预览（`native_ad.py preflight`）：按后端默认比例×倍数或每页换算到宽 3840（`ceil` 宽度恰好 3840）；默认 11 页 7kW 预览像素与改动前逐像素一致，只多写 dpi。
- `canvas.py`（三份同步）新增 `add_png_arguments`、`png_output_options`、`ScaledDraw`、`_phys_chunk`/`_dpi_kwargs`，`open_canvas` 接受 `dpi`/`scale_factor`；Pillow 后端写 `dpi=(dpi, dpi)`，resvg 后端在 IHDR 后插入 pHYs 块。
- 新增 8 条回归测试（`tests/test_audit_fixes_v250.py`）：版本 JSON、四处 PNG 的默认尺寸与 dpi、`--scale`/`--4k`/`--dpi`、SVG 不受影响与非法参数报错；默认图像与改动前样张逐像素一致（sweep 36 工况、waveforms、PCB 审板预览、preflight 11 页）。
- 版本号统一为 `2.5.0`（`package.json`、`.claude-plugin/plugin.json`、三份 `mcp_server.py`），三份 `SKILL.md` 的 `npx` 示例固定到 `#v2.5.0`。`docs/VALIDATION.md` 补上 v2.5.0 门禁记录；三份 `references/commands.md` 与中英 README 写明新参数。

## [2.4.2] - 2027-01-01

### 文档修正

- `README.md` 与 `README.en.md` 的「只用 Python 标准库就能跑」能力清单中，把「SVG/PNG 预览」更正为「SVG 预览」（英文版 `SVG/PNG previews` → `SVG previews`）。PNG 预览需要可选的 Pillow 或 resvg-py（`canvas.py` 的 SVG 后端用标准库，PNG 由 Pillow 或 resvg-py 生成），与同文件「跨系统」一节及三份 `SKILL.md` 的 `compatibility` 一致；清单其余功能与 PNG 说明不变。
- `package.json`、`.claude-plugin/plugin.json`、三份 `skills/*/scripts/mcp_server.py` 版本号统一为 `2.4.2`；三份 `SKILL.md` 中 `npx` 示例固定到 tag `#v2.4.2`。

## [2.4.1] - 2027-01-01

### 发布前修复与规范化（v2.4.0 之后 5 个提交 + 本次收口）

- **原理图 / PCB（`ad-schematic` / `ad-pcb`）**：
  - 7kW 顶层图签、图框边距均衡与器件位号避让（`good-plan.json` 重新排版）；
  - `params_sync.parse_si` 支持带空格的 SI 单位（`4.7 kΩ`、`100 nF`、`470 μF`），`pcb_review._parse_ohms` 将小写 `mΩ` 按毫欧解析；
  - `kicad_pcb_ingest` 按圆弧/圆极值点计算 `Edge.Cuts` 外轮廓，圆角板框不再偏移，内层 `gr_rect` 仍按铣槽处理；
  - AD 网名匹配改为大小写不敏感，竖向 Port 端点、裸 `mΩ`、`kVDC` 单位与 PCB 埋错样例说明对齐；
  - `deliver` 允许交付只含正式审图/审板报告包的目录；
  - `pcb_render` 隔离槽标号避让被覆盖器件、图尺标号移到延长线下方、密集位号隐藏并在页脚注明（`hidden_labels`）。
- **PSIM（`psim-simulation`）**：
  - 辅助电源 `06_AuxPSU` 合并重复 `VCC_15V` 标号；效率扫描图坐标轴仅由已绘工况点推导并标出已绘/总工况数；
  - 热损模型励磁电感 `L_m=99.5uH` 与总效率 0.9604 与 `params_sync.calculate_design` 对齐，修正 PFC 半周电流注释；
  - 波形分析非负值坐标轴在 0 处截断。
- **发布与文档（本次）**：
  - `bin/cli.mjs` `runSkills`：`install` 与 `check`/`uninstall` 一致调用 `setupAgents(options)`，存在 `~/.zcode` 时 `install → check` 不再失败；新增 `tests/test_audit_fixes_v241.py` 回归测试；
  - 三份 `SKILL.md` 命令示例统一为在技能目录（`SKILL.md` 所在目录）下执行 `python scripts/native_*.py …`，`description` 补充 `Use when …` 触发语，`npx` 示例固定 tag `#v2.4.1`；补全 `references/commands.md` 中 `rules` 输出参数、`review --pdf/--dump/--fsw-hz`、`create --allow-layout-errors`、`sweep` 参数说明；
  - `package.json` 的 `files` 加入 `.claude-plugin/plugin.json`；`.claude-plugin/plugin.json` 的 `license` 改为 SPDX `LicenseRef-Proprietary`（description 保留专有商业授权说明）；
  - 统一 5 处版本号为 **`2.4.1`**；`tests/test_audit_fixes_v240.py` 版本断言改为读取 `package.json['version']`；
  - 仓库文件与提交历史检索旧 QQ 邮箱地址均为 0 处，无需替换邮箱；`CLAUDE.md` 保留；`docs/VALIDATION.md` 更新单测计数与验证边界。

## [2.4.0] - 2026-12-30

### 第五轮全仓红队深度审计与工业级修复

- **共享模块与跨技能安全加固（三目录 11 脚本逐字节同步 + `ad-pcb/scripts/kicad_ingest.py` 独立副本）**：
  - `params_sync.py`：`parse_si()` 支持 `μ`、多字符 `Hz`/`ohm`、`4R7`/`0R` 及去尾后缀；`sync_params()` 兼容精简 `params` 不整包覆盖；`_simulink_m()` 清洗换行与单引号防注入；`compare_params_with_design()` 支持 `n=<float>` 与 `A:B`；电容裕量改为动态计算；
  - `canvas.py`：`Gdi.lines()` `y_up=False` 填充矩形按变换后坐标取 min/max；`Gdi.crop_to_ink()` 钳位 `[0, width]`/`[0, height]` 消除黑边；
  - `deliver.py`：放行 KiCad 工程文件与 `pcb_review_preview/annotated.png/.svg`；新增 `_is_link_or_reparse()` 阻断 NTFS Junction/软链接穿透删除与外泄；
  - `office_export.py`：`_sheet_title()` 先 `_clean_text()` 截断再 `.strip("'")`；`write_xlsx()` 拒空表；`read_xlsx()` 规范化 `./`/`../` 路径、跳过 `<rPh>`、缺 `r` 属性按顺序自增列号；`_w_table()` 跳过空表；
  - `review_emf_text.py`：`EMR_RESTOREDC` 正数恢复 1-based 绝对栈深；`parse_emf()` 增加记录最小长度与 `polys` 边界校验；`--border` 校验有限值；
  - `native_job.py` / `native_discovery.py` / `compare_results.py` / `capture.py` / `reference_designs.py`：64 位 Python 探测回退、`utf-8-sig` 读 CSV、`InstallLocation` 去引号、`printed_digits >= 5`、`sample_count_mismatch`、`keybd_event` 前台窗口保护；
  - `mcp_server.py`：协议版本升 **`2.4.0`**；`params:null` 返回 `-32602`、空批处理 `[]` 返回 `-32600`、区分 `_UnknownTool`、子进程加 `PYTHONUTF8=1`、`_find_image_path()` 支持嵌套图片路径。
- **AD / KiCad 原理图与审图（`ad-schematic`）**：
  - `schdoc.py`：CFB v3 `size &= 0xFFFFFFFF`、取消迭代栈 `depth > 64` 截断、`encode()` 非 GBK 字符写 `%UTF8%` 双字段并替换 `|` 为 `/`、`pin_end()` 读 `PINLENGTH_FRAC`；
  - `tidy_wires.py`：按原始端点判定分支避免纯贯穿十字交叉误打 Junction 导致短路（同时保留合法 T/四向支线切分与 `FOUR_WAY_JUNCTION` 告警）、含斜线导线整条原样保留、`OWNERINDEX` 校验数字并同步 `WEIGHT`；
  - `design_ingest.py`：BOM 表头精确+最长子串互斥匹配（不再吞 `Manufacturer`）、多部件 `OWNERPARTID=0` 去重合并、隐藏引脚优先读 `HIDDENNETNAME`、支持竖向 `RECORD=18` Port、输出 `net_aliases`；
  - `review_engine.py`：支持 `1/4W` 分数功率、正则词边界排除 `DRV`/`CN`/`LED`/`TP` 前缀误判、新增 `DUPLICATE_DESIGNATOR` 与 `ISOLATION_NET_SHORT`、高压电阻真串联链总降额校验（放行带高阻感测节点的下分压电阻，并联/单颗必报）、DESAT 4 跳任意顺序及 `DRV_SHARED_SUPPLY_COMMON_GND` 降级提示；
  - `VerifyProject.pas` 先写 `messages.txt` 再写 `Complete` 消除竞态；`ExportProject.pas` 过滤非 `SCH` 文档并移除器件循环 O(N²) 刷盘。
- **高压 PCB 安规与几何（`ad-pcb`）**：
  - `pcb_calc.py`：修正 `TABLE_F2[2]` PD2 前 3 档 `0.2mm`、`TABLE_F1` 补 `50/100V`、新增 `AC_IN__LV_CTRL`、统一 `net_classes` 主名与 `export_kicad_dru()` 8 对规则及 `(layer outer)`；
  - `pcb_review.py`：`AC_L/N` 32A、绕槽爬电校验（短槽可绕行不降级间隙）、OBB SAT 旋转碰撞与 4 顶点出框、`_zone_of_net()` 移除 `DRV` 防止浮地栅极误归 `LV_CTRL`、`PCB_HV_DIVIDER_COPPER` 限定电阻位号防止 `C3M0032120K` 被误判为 3MΩ 电阻、Keepout 反旋+半宽+隔离驱动纳入、区分外/内层载流与实际孔径累加、过孔板边距与出框必改、DFM `<=0` 必改；
  - 更新 `pcb-good.json`（`DRV_Q1/Q2` 起点移出 `U1`/`U6` 腹部 Keepout）与 `charger-7kw-sample.kicad_pcb`（`HV_BUS_P`/`PGND_PFC` 母排移出 `PS1` 腹部 Keepout）；
  - `ad-pcb` 内置 `kicad_ingest.py` 副本实现独立运行；修复 `pcb_render.py` 缺 `import re`。
- **PSIM 物理建模、审阅与扫频（`psim-simulation`）**：
  - `native_psim.py`：修复 `calc`/`sync-params` 导入名与参数名（同步修复 MCP `psim_calc` 100% 崩溃）、允许同名 `LABEL`、禁零长导线、`_solve` 校验 `is_valid`、补 `--waveforms`/`--limit`/`--params`/`--dry-run`；
  - `psim_review.py`：保留 `0`、防除零、360° 环形重叠与 `G3/G4` 互补对、恢复 `VP`/`GATING` 悬空与孤立 `LABEL`/二端短接、缺失 `--csv` 报错；
  - `analyze_waveform.py`：原始非均匀网格分段梯形 DFT + 整数周期 + Nyquist 上限、`detect_zvs` 改看 `idx-1`、DPF 零基波返回 `None`；
  - `thermal_loss.py` / `sweep.py`：PFC 开关损耗补 `/pi`、CLLC 无 `sqrt(1.15)` 且关断用 `i_m_pk`、动态选 `Vout` 标题、解除 `[75,99]` 效率钳位、真机使用 `Simview=0` 且不伪标、纳入副边 SR 结温；
  - `presim.py`：`t=0+` 对纯电感割集按 `1/L` 感抗分压消除串联电感梯形积分奇偶振铃（同时保持常规节点 `RC` 阶跃误差 `< 1e-4`）、支持 `LABEL`、拒绝非零初始条件与 `PRINTTIME >= TOTALTIME`。
- **CLI / MCP / 安装器 / CI 与文档对齐**：
  - `bin/cli.mjs` 与 `scripts/install_skills.py`：精确判定 NTFS Junction（含悬空链接）、参数缺值与未知选项报错、`mcp` 透传 `PYTHON_ENV`、`home()` 加 `path.sep` 边界、`check`/`uninstall` 对称 `~/.zcode`；
  - 3 份 `mcp_tools.py`（严格保持 **48** 工具不变）：补齐 `strict`/`fab`/`kicad_dru`/`include`/`archive`/`overwrite`/`dpi`/`count`/`i_in_max`/`params` 等参数，修复 `psim_measure` 传入 `signals: null` 崩溃与单字符串拆分；
  - `.github/workflows/release.yml` 增加发布前 `ruff` + `unittest` + 本地安装门禁并在打 Tag 前完成验包；`.github/workflows/checks.yml` 的 `beginner` 补齐 `ad-pcb` 全流程与 `psim calc`/`sync-params` 验收；
  - 统一 5 处版本号为 **`2.4.0`**，修复 `README.md`/`README.en.md`、3 份 `SKILL.md`、3 份 `references/commands.md`、`docs/preview-backends.md` 与 `docs/VALIDATION.md` 失效命令与过时表述。

## [2.3.2] - 2026-12-30

### 深度审计收口修复（FRAC 全链路 / PCB 原点与旋转 / PnP 单位 / DNP 一致性 / 版本号对齐）

- **原理图 `_FRAC` 分数坐标全链路打通**：
  - `check_layout.py` 新增 `coord()` 并升级 `RECORD=14`/`6`/`7`/`27` 读取逻辑，`.5`/`.75` 格导线不再误报 `DANGLING_WIRE`；
  - `design_ingest.py` 新增 `_coord_val()` 与 `_qpt()`（`1/100000` 量化整数哈希），统一引脚热端、导线、总线、`BusEntry`、线束、标号、电源端口、离图连接器、端口、`NoERC`、结点及 `SheetEntry` 坐标空间，同步将 `_point_on_rect_border` 默认容差对齐至 `2 * _COORD_SCALE`；
  - `tidy_wires.py` `_coord_fields()` 与 `schdoc.py` `Sheet.wire()` 改用朝零截断拆分 `whole` / `*_FRAC`（负小数坐标符合 AD 原生规范，整数坐标保持字节完全不变）。
- **PCB 渲染、审板、读取与原生导出修复**：
  - `pcb_render.py` 支持非零板框原点（`origin_x_mm` / `min_x_mm`），修复偏移板渲染时器件与必改红圈飞出板框；
  - `pcb_review.py` 新增 `_effective_bbox_mm()` 按 `rotation` 计算有效轴对齐包围盒（应用于 Keepout、分压电阻禁铜、器件出框与碰撞检查）；`has_pri_sec` 改查 `zone_objs` 以覆盖仅有高压过孔无走线场景；
  - `pcb_ingest.py` 修复 `_parse_length_mm()` 中单元格显式 `mm` 后缀被表头 `(mil)` 覆盖的单位 bug；
  - `ExportPcb.pas` 移除 `BOARD|` 宽高 `Round(...)` 截断以保留毫米小数精度，并在 `LayerStack_V7` 中优先读取 `eTopLayer` 铜厚。
- **DNP 全链路规则一致**：
  - `design_ingest.py` 从计划 JSON 与 SchDoc 参数（`DNP`/`DNI`/`Fitted`/`Populate`）透传 `dnp` 字段；
  - `review_engine.py` 对 DNP 器件豁免 `BOM_MISSING_MPN` / `BOM_MISSING_FOOTPRINT` 及缺耐压/电流告警；`pcb_review.py` 对缺失的 DNP 器件不报 `SCH_PCB_MISSING_PART`；`bom_export.py` 返回新增 `active_parts`。
- **版本号统一与清理**：统一 `package.json`、`.claude-plugin/plugin.json` 与 3 份 `mcp_server.py` 为 **`2.3.2`**（修复 `2.3.1` vs `2.2.0` 漂移）；移除 `.gitignore` 中残留的 `/_r3_renders/`；新增 `tests/test_audit_fixes_v232.py`。

## [2.3.1] - 2026-12-30

### 第四轮审计最小修复（逻辑、CI 与文档对齐） / Round-4 Minimal Fixes

- **CI Python 3.10**：`tests/test_audit_fixes_v230.py` 的 `test_r1_m6_font_fallback_cjk_and_symbols` 增加 `@unittest.skipUnless(find_spec('PIL')...)` 守卫（3.10 无法安装 Pillow 13，此前为 CI 唯一 error）。
- **原理图导线分数坐标（`tidy_wires.py` / `plan_tools.py`）**：按「整数 + `*_FRAC`/100000」读写导线与引脚/节点坐标（与 `schdoc.point` 一致），.5/.75 格导线不再截断导致标号/电源端口浮空；`tidy` 接受可选 `warnings` 列表并逐条报告被移除的零长度导线段（不再静默丢弃；保留 7kW 样例中引脚锤点重合的无操作段归一化）。
- **IntLib 内嵌库流（`library_resolver.py`）**：`load_intlib` 先解出首字节 `0x02`+zlib 或 `0x00`+未压缩的 CFB 流（也兼容直接 CFB）再解析；普通 `.SchLib`/`.PcbLib` 路径不变。
- **原生 PCB 导出与审板**：
  - `native_pcb.py` 生成脚本时按 Pascal 字面量转义路径单引号（`'` → `''`）；
  - `ExportPcb.pas` 从 `LayerStack_V7` 读取铜层数与顶层铜厚，输出 `COPPER|<µm>` 与 `ORIGIN|<x_µm>|<y_µm>`（读取失败回退 4 层且不输出铜厚）；
  - `pcb_ingest.py` 解析 `COPPER`/`ORIGIN` 并把坐标归一化到板框局部坐标；缺铜厚时保留 2oz 默认但写入 `warnings` 与 `board.copper_oz_assumed`；
  - `pcb_review.py` 支持非零板框原点（`origin_x_mm`/`min_x_mm` 等，修复偏移板 `-82mm` 板边误报）、对 `copper_oz_assumed` 给出提示，`drc_violations` 非空时逐条记为必改并令 `passed=false`。
- **BOM（`bom_export.py`）**：`check_bom_completeness` 新增重复位号错误 `BOM_DUPLICATE_REF`；`dnp: true` 器件免必填字段且不计入汇总数量（明细页 `DNP` 列标注）；`export_bom_xlsx` docstring 对齐实际 8 项归并键。
- **MCP 描述修正**：`ad_edit`（导线不再声称自动正交重布）、`pcb_export`（不再声称导出 DRC）、`pcb_render`（SVG/PNG）、`pcb_review`（输出含 PNG）。
- **文档对齐**：三个 `SKILL.md` 与 `README.md`/`README.en.md` 更新白底工程图预览描述、PNG 后端（Pillow 或 resvg-py）与 BOM `dnp`/重复位号说明；`package.json`/`.claude-plugin/plugin.json` 版本对齐 2.3.1。
- **测试**：新增 `tests/test_audit_fixes_v231.py`；有 Pillow 与无 Pillow + `resvg-py`（CI 3.10 等价）两套环境全量通过；`ruff format --check` / `ruff check` 通过。

## [2.3.0] - 2026-12-29

### 第三轮审计修复 + 工程图级渲染升级 / Round-3 Audit Fixes & Engineering-Grade Rendering

- **PCB 安规几何引擎加固（`pcb_review.py` / `pcb_calc.py`）**：
  - `_seg_dist` 增加精确线段相交判定（交叉走线不再被当成远离而漏检）；
  - `_slot_separates` 要求隔离槽真正横跨隔离带：走向近似垂直、与最短隔离连线相交、沿槽方向覆盖两条走线（含线宽）并留有余量，小圆点槽/平行槽/短槽不再把爬电降格为间隙；
  - `default_isolation_spacings` 新增 `AC_IN__SEC_HV` 与 `SEC_HV__PE`（750 V 加强绝缘），并同步 `.kicad_dru` 导出；过孔（按焊盘直径）也参与跨域隔离间距/爬电检查；`_zone_of_net` 将 `AC_*` 归入 `AC_IN`；
  - `_seg_intersects_rect` 改为 Liang–Barsky 精确裁剪（长走线穿过隔离器件 Keepout 不再漏检）；`_parse_ohms` 支持 `4k7` / `2M2` / `10R5` / `1e6` / `4.7e3`；
  - `via_current_count` 校验 `drill_mm` / `plating_um` / `delta_t_c` 为正，零电流返回 0 颗、负电流报 `ValueError`。
- **PCB 数据读取加固（`pcb_ingest.py`）**：
  - PnP CSV 支持 `Ref/RefDes/位号`、`LocX/LocY/中心X/中心Y`、`Package/封装`、`Rot/旋转` 等表头，`;`/Tab/`,` 分隔与小数逗号、UTF-16/UTF-8-SIG/GBK 编码、`mil/in/mm` 单位换算；表头无法识别或 `N/A`/畸形坐标不再静默归零，显式报错或写入 `warnings`；
  - `pcb-plan.json` 支持 GBK 编码（`_decode_text`）。
- **工程图级 PCB 预览重构（`pcb_render.py`，GB/T 6988.1-2024 / IEC 61082-1 / IPC-2614 风格）**：
  - 白底图纸 + 外框/内框 + 分区参考坐标（A–D / 1–6）+ 右下角标准标题栏（Title / Board Size / Layers & Copper / Units: mm / Status: Portable Review Preview）；
  - 板框尺寸线（`280 mm` / `160 mm`）、毫米刻度；组件 `rotation` 渲染（90°/270° 交换宽高，任意角多边形）；
  - Keepout 警示带改为器件之上的 22% 半透明填充 + 斜纹 + 虚线边框，不再被不透明器件框盖住；SVG/PNG 共用同一场景，阈值与徽章避让一致；
  - 丝印位号最高 z 序 + 白色描边光晕，自动避让走线/过孔/其他位号与图框，放不下时宁可隐藏也不压字；图例自适应换行，小板（100×80 mm）不再越界或重叠；修复 ≤250 mm 板 SVG 缺 `<text>` 开标签的非法 XML。
- **字体回退与效率曲线升级（`canvas.py` / `pcb_render.py` / `sweep.py`）**：
  - CJK 字族新增 Windows `msyh/simhei/simsun`、macOS `PingFang/Hiragino/Songti`、Linux `wqy-zenhei/wqy-microhei/NotoSansCJK/NotoSerifCJK`；SVG 字族链带 CJK 回退，西文与 `— · η Ω μ ≤ ≥ ±` 符号无豆腐块；
  - `sweep_efficiency_est.png/.svg` 重设计为白底工程数据手册风格：细灰网格、单位轴标题（`P_out (W)` / `η (%)`）、清晰状态横幅 `ESTIMATED — NOT PSIM SIMULATION`、自动避让数据标签（不压数据点/曲线/其他标签）。
- **原理图与 PSIM 逻辑修复**：
  - `kicad_ingest.py` + `review_engine.py`：`.kicad_sch` 含导线/标号/结点却 `net_count == 0` 时输出必改 `KICAD_CONNECTIVITY_NOT_EXTRACTED`，阻断静默假通过（`charger-7kw-sample.kicad_sch` 不受影响）；
  - `psim_review.py`：`fsw_detected` 从 0 起算，仅无 GATING 时回退 `max_fsw_hz`；零死区边界（如 0~180°/180~360°）判为重叠；互补配对按 `_H/_L`、`_HIGH/_LOW`、`G1/G2` 规则（`PWM_HV/PWM_LV` 不再误配）；缺 `elements` 键时安全返回；
  - `render.py`：`render_file` 支持 `{"sheets": [...]}` 多页计划（默认渲染首页并回报 `sheet`/`sheet_count`）；
  - `check_layout.py` `check_hierarchy` 校验 `sheets[].name` 满足 `^[\w-]+$`（拦截 `../escaped` 路径穿越）；
  - `params_sync.py`：计算值按 6 位有效数字存 JSON，报告小值用工程单位（如 `Cr1 = 238.6nF`，不再显示 `0.0 F`）；
  - `plan_tools.py`：`import` 识别 RECORD 44/45 封装模型为 `footprint`（缺 MODELNAME 时仍报 unsupported）；
  - `review_report.py`：全局 `sheet=''` 问题只批注在首页副本，每页上限超出时记录 `notes_skipped` / `truncated` / `findings_matched`。
- **测试与工具链**：新增 `tests/test_audit_fixes_v230.py` 18 项回归测试，全仓 **228 tests OK (skipped=9)**；`ruff format --check` 111 文件已格式化、`ruff check` 全部通过。
- **CI 备注**：本次未改动 `.github/workflows/*.yml`（权限限制）；`macos-checks.yml` 的 `node -e` 在生成的 `$PY` 里追加了字面 `\n`（双引号 shell 字符串未转义），需在用户侧把该行改为写入真正的换行（或在后续步骤直接用 `python`），这一行修正后 macOS job 才能正常执行。

## 2.2.0

### 零警告工业级图纸、批量原生导出与 CI 修复 / Zero-Warning AD26, Batch Export & CI Fix

- **AD26 7kW 11 页全量清零 Warning 并重构辅助电源**：
  - `symbols.py` 将 `ISO_DRIVER` 的 `DESAT` 引脚设为 `Passive`、`HALL_SENSOR` 的 `VREF` 设为 `Output`；`05_Sensing`/`06_AuxPSU`/`07_MCU` 修正被动引脚电气类型；
  - `06_AuxPSU` 重构为真实双绕组反激整流（`D2/C11`→15V、`D3/C20`→5V）+ 双线性稳压器（`LM7812`→12V、`AMS1117-3.3`→3.3V）+ 光耦反馈，全工程扩展至 **172 器件**，彻底消除倒吊地符号、假降压电阻与撞磁芯；
  - 补全 `01_PFC`/`02_CLLC_Pri`/`03_CLLC_Sec` 母线与开关节点 `Net Label`（`HV_BUS_P`、`PGND_PFC`、`PFC_SW`、`VOUT_INT_P`、`VOUT_P`、`VOUT_N`），精修 `Top.png` 短线避免贴邻框；
  - **AD26.4.1 真机终验**：`check_layout` 11/11 页 `0 Error + 0 Warning`、`verify --expected` **`0 Error + 0 Warning`**、**`579/579` 引脚 100% 一致（0 漏 / 0 多 / 0 差异）**、`export-project` **11 页 / 172 器件 / 141 网 / 0 ERC**，离线 `design_ingest.py` vs AD26 展平网表 **579/579 一致**；`review` 正常版 `0/0`、埋错版 `15` 条必改，PCB 4 大板厂预设全部 `0/0`。
- **单次 AD 会话工业级批量出图（`native_ad.py export`）**：
  - `export` 支持直接传入 `.PrjPcb`，复用 `ExportSchematic.pas` 多行循环在单次 AD 会话中批量导出全部 `.SchDoc` 的 EMF/PNG，汇总写出 `batch-export-report.json`；AD26.4.1 实测 7kW 11 页一次性 **`11/11 text_review: passed`**（0 重叠 / 0 越界 / 0 压线）；
  - `ad_export` MCP 工具描述同步更新并支持可选 `dpi` 参数（工具总数保持 48 个）；补充单元测试 `test_batch_export_prjpcb_invokes_single_ad_session`。
- **100% 原生软件导出展示**：移除 `docs/images/` 下 4 张 Python 模拟/估算图（`pcb-7kw-*.png`、`psim-sweep-eff-est.png`），替换为 6 张 AD26.4.1 原生白底导出图（`ad-7kw-top.png`、`ad-7kw-pfc.png`、`ad-7kw-cllc-pri.png`、`ad-7kw-cllc-sec.png`、`ad-7kw-driver.png`、`ad-7kw-auxpsu.png`）与 PSIM 2026 原生图 `psim-7kw-cllc.png`。
- **GitHub Actions 跨平台修复（`.github/workflows/checks.yml`）**：
  - `portable` job 显式指定 `shell: bash` 并改用纯 Python `subprocess.run([shutil.which('npm'), 'pack', ...])` 执行打包完整性检查，消除 Windows `$RUNNER_TEMP` 空路径问题；
  - 排除 `(macos-latest, 3.10)` 并将 `beginner-macos` 串行在 `portable` 之后，避免并发争抢 macOS arm64 runner 超时。

## 2.1.1

### 深度修复与真机 100% 验收 / Hardening & Native Verification

- **AD26 跨页展平网表修复（`VerifyProject.pas` / `ExportProject.pas` / `design_ingest.py`）**：
  - `VerifyProject.pas` 与 `ExportProject.pas` 在 `DM_CompileEx` 后优先读取 `Project.DM_DocumentFlattened` 导出跨页合并后的项目级总网表（`ExportProject.pas` 器件仍按页输出、`NETPIN|FLAT|` 按 `ref` 回填并记录 `META|FLATTENED|True`；无展平对象时回退逐页循环）；
  - **AD26.4.1 真机 100% 闭环验证**：7kW 11 页 167 器件工程离线 `design_ingest.py` vs AD26 `verify/nets.txt`（展平）与 `export-project` `native-dump.txt` 均为 **`567 / 567` 引脚 100% 一致（0 漏脚、0 多脚、0 差异，`match: True`）**，彻底消除 v2.1.0 中 30 个纯 `Port` 端差异；
  - 经 AD26.4.1 真机实证 `HierarchyMode` 枚举（`0=Automatic, 1=Flat, 2=Hierarchical, 3=Global`），`design_ingest.py` 与 `native_ad.py create()` 均已对齐一致；
  - 补齐离线 Bus（`RECORD=26`）与 BusEntry（`RECORD=37`）成员语法展开（`_expand_bus_name`）及 `Hierarchical` 模式下父子页总线 `SheetEntry`/`Port` 按成员名跨页连通（绝不短接总线内不同成员）。
- **审图引擎加固（`review_engine.py`）**：
  - `propagate_voltage_domains()` 改为高压优先（`heapq` 最大堆）传播，并禁止 `LV_CTRL`（<60V）越过功率器件污染高压未知节点；
  - 继电器触点与 3 脚 MOSFET 改为优先按引脚名识别（无引脚名且 3 脚 TO-247 不把脚 1 误判为漏极）；
  - 新增 `DESAT` 高压快恢复二极管耐压（`DRV_DESAT_DIODE_VOLTAGE_LOW`）与 `A`/`K` 极性检查（`DRV_DESAT_DIODE_REVERSED`）、`Rg > 200Ω` 去重建议（`DRV_RG_VALUE_ABNORMAL`）、`Rgs < 1kΩ` 必改（`DRV_RGS_VALUE_TOO_LOW`）以及硬件过流比较器替代提示（`DRV_DESAT_REPLACED_BY_HW_OCP`）；
  - `good-plan.json` 与 `faulty-plan.json` 补齐 `"AUX_SEC1_P": "LV_CTRL"` 声明（正常版 `0/0`，埋错版精准 `15` 条必改）。
- **PCB 审板与安规计算加固（`pcb_review.py` / `pcb_calc.py`）**：
  - 隔离槽判定升级为二维线段求交几何验证（`_slot_separates`）：仅当机械槽真正隔开该对跨带走线时才按电气间隙校验，否则严格按爬电距离校验；
  - 修正 `_zone_of_net()` 中 `ADC_VBUS`/`SNS_*` 等采样信号被误判为 `PRI_HV` 的缺陷（优先匹配低压控制/采样前缀）；
  - 高压分压电阻下方禁走低压线改为通用识别（`role`/`HV_DIV`/`DIVIDER`/原理图高压且 `>=50kΩ` 电阻，兼容 `R4–R6`）；
  - `pcb_calc.py` 在 `PD=3`、`CTI=IIIB`、`>630V` 时输出 `cti_warning` 脚注提示。
- **PSIM 热损模型精细化与 7kW 实机求解（`thermal_loss.py`）**：
  - 新增可配 `rds_sr_ohm` 与 `l_m_h`，叠加 CLLC 励磁环流有效值并输出 `cllc_sec_sr_mosfet_each` 单管损耗与结温估计；更新 `docs/images/psim-sweep-eff-est.png`（220V/500V 下 20%=93.56%、50%=95.15%、100%=94.73%）；
  - 实跑 PSIM 2026 真机 `create` + `simulate`（25000 点，75003 格 `xlsx_check` 逐格一致，3.5–5ms 稳态 `V_OUT = 547.02~550.24V`、均值 `548.55V`、纹波 `3.22V / 0.59%`）。
- **测试**：`tests/test_audit_fixes.py` 新增 9 项回归测试（合计 31 项深度审计测试、全仓 209 项单元测试）。

## 2.1.0

### 新增与深修 / Added & Fixed

- **离线 `.SchDoc`/`.PrjPcb` 解析重构（`design_ingest.py`）**：
  - 引脚严格按 `CURRENTPARTID`/`OWNERPARTID` 与 `DISPLAYMODE`/`OWNERPARTDISPLAYMODE` 过滤，消除多部件与 DeMorgan 幽灵引脚；
  - 隐藏引脚（`PINCONGLOMERATE & 0x04` / `ISHIDDEN=T`）按 `CONNECTTO` 或引脚名接入全局电源网，绝不参与几何导线短接；
  - 支持总线（`RECORD=26`）与总线入口（`37`）、线束（`215/216/217`）、离图连接器（`225`）、Net Tie（`COMPONENTTYPE in 2/3/4` 保持两侧网名独立）与 NoERC（`22` 抑制单脚/悬空告警）；
  - 解析 `.PrjPcb` `NetIdentifierScope`（`Automatic`/`Flat`/`Global`/`Hierarchical`），层次图仅经 `SheetSymbol`/`SheetEntry` 连子页 `Port`；
  - 连通算法改为坐标哈希 + 水平/垂直线段桶索引 + 按秩路径压缩并查集，移除三重循环与 `list.index()`（1200 器件实测 `< 0.2s`）；
  - 新增离线 vs Protel `.NET` 逐引脚 `compare_pin_nets` 回归测试（`match: True`）。
- **`ExportProject.pas` AD26.4.1 真机跑通**：移除模块级 `Var` 与非法 DelphiScript `On E : Exception Do` 语法、改用强类型 `IComponent`/`IParameter`/`DM_Footprint` 并增加实时 `__TRACE__` 刷盘日志；在 AD26.4.1 实机上完整跑通 `RC_Filter`（4 器件/3 网/4 ERC）与 11 页 7kW 工程（167 器件/153 网/17 ERC）。
- **电压域源头拓扑传播与未归类功率网报错**：`review_engine.py` 新增 `propagate_voltage_domains()`（经保险丝/电感/`<=10Ω` 电阻/继电器触点 3↔4/MOSFET D↔S/二极管传播，在分压电阻/变压器/隔离器件/电容处停止）；未归类且连接功率脚的网络报 `必改` `UNCLASSIFIED_POWER_NET`。
- **SiC 驱动深度拓扑检查与 12 管完整 7kW 样例**：
  - 严格检查 `VEE2` 必须连负压源（`DRV_VEE2_NO_SOURCE`）且有 `VEE2↔KS` 去耦电容（`DRV_VEE2_NO_DECOUPLING`）；`CLAMP` 必须直连 `G`（`DRV_CLAMP_NOT_DIRECT_TO_GATE`）；`DESAT` 必须经高压快恢复二极管至对应漏极且有消隐电容或存在硬件过流比较器直封 PWM（`DRV_DESAT_INCOMPLETE`）；`Rg` 须在 `OUT↔G` 间、`Rgs` 须在 `G↔KS` 间（`DRV_RG_TOPOLOGY_ERROR` / `DRV_RGS_TOPOLOGY_ERROR`）；
  - 7kW `good-plan.json` 升级为 **11 页 12 颗 SiC MOSFET 完整电路（167 器件，PFC 4 + CLLC 原边 4 + 副边 SR 4 + 12 路独立隔离驱动）**：`preflight --require-bom` 0 error，`review` **`must_fix: 0, suggest: 0`** 且 **0 单脚网络**；`faulty-plan.json` 覆盖 14 类 15 条必改问题。
- **单脚网络分级与 Y 电容接触电流公式**：高压/驱动/PWM 单脚网络升为 `必改` `SINGLE_PIN_CRITICAL_NET`，普通信号保持 `建议`，`NoERC` 豁免；Y 电容上限改为可配公式 `C_Y_max = k_sf * I_touch / (2*pi*f*V_grid)`（默认 3.5mA/264V/50Hz/0.8 → 33.76nF），公式同步写入报告与 `pcb_hv_guide.md`。
- **PCB IEC 60664-1:2020 安规间距单一数据源**：`pcb_calc.py` 内置 Table F.1/F.2/F.4/A.2 查表插值与 `default_isolation_spacings()` 唯一数据源，`pcb_review.py` 与 `export_kicad_dru()` 彻底消除 6.4mm vs 15.0mm 冲突（有槽查间隙、无槽查爬电，仍保留安规工程师核定声明）；167 器件 `pcb-good.json` 在 4 大板厂预设下均 `must_fix: 0, suggest: 0`。
- **PSIM 扫工况修复与 `--count` 参数**：离线估算模式 `sim_ok` 改为 `'estimated'`（非 `True`），Excel 与新生成的 `sweep_efficiency_est.png/svg` 醒目标注「估算非仿真」；`thermal_loss.py` 补齐固定损耗（辅助电源/风扇/12 路驱动/控制/铁损）、EMI/继电器、工频臂导通、母线 ESR 与副边 SiC 同步整流 `Rds_on` 模型（20% 负载效率 < 50% 负载效率）；`sweep.py` 新增单相 `32A` 输入电流限幅自动降功率；`native_psim.py sweep` 补齐 `--count` 参数别名。
- **图集与文档**：修复 `docs/preview-backends.md` 4 处旧目录死链；`docs/images/` 收录 8 张 7kW 高清实战图（AD26 原生 / PSIM 2026 原生 / 便携 PCB 预览 / KiCad 预览 / 36 工况效率曲线估算图）并在中英文 `README` 展示；新增 `tests/test_audit_fixes.py`（22 项回归测试）。

## 2.0.0

### 破坏性变更 / Breaking Changes

- 仓库与包名升级为 **`ad-psim-pcb`**（原 `ad-and-psim-skill`）。
- 技能目录重组为三项符合 Agent Skills 规范的独立技能：`skills/ad-schematic`（原 `ad-schematic-layout`）、`skills/ad-pcb`（新增）、`skills/psim-simulation`（原 `psim-simulation-layout`）。
- 可选 MCP 工具总数由 33 扩充为 **48**（AD 19 + PCB 7 + PSIM 22），`serverInfo.name` 更新为 `ad-psim-pcb`。

### 新增 / Added

- **CLI-First 零常驻内存模式**：`bin/cli.mjs` 新增无状态直接透传子命令 `ad` / `pcb` / `psim`，即用即退、零后台内存、零常驻上下文 token；`mcp` 明确标注为可选按需 stdio 模式并支持 `--ad-only` / `--pcb-only` / `--psim-only`。
- **AD 电力电子增强与多页层次图（`ad-schematic`）**：支持优先引用原生库（`SchLib`/`IntLib`/`PcbLib`）；内置 10 类电力电子符号（含体二极管与四脚开尔文源 SiC MOSFET、多绕组变压器同名端、继电器/接触器、保险丝、压敏、霍尔传感器、隔离驱动、光耦）；支持多页层次图（`SheetSymbol`/`SheetEntry`/`Port`）；BOM `.xlsx` 导出与 `preflight --require-bom` 强制校验；6 套带 `pin_map` 子电路模板；7kW 9 页回归样例（`good-plan.json` / `faulty-plan.json` / `params-7kw.json`）。
- **工业级电气审图与报告**：新增 `review` 命令（支持计划 JSON、离线 `.SchDoc`/`.PrjPcb`、Protel 网表、BOM CSV/XLSX），覆盖连接/去耦/相近网名、电压域耐压降额、跨隔离域直连与 Y 电容总量、SiC 驱动（负压/米勒钳位/退饱和/开尔文源/独立隔离供电）、采样保护链、MCU/CAN、BOM 与仿真参数偏差；输出 JSON/XLSX/DOCX 报告及可选 `.SchDoc` 副本 `RECORD=209` Note 批注（不改原文件）。
- **单一参数源与设计计算书**：新增 `params_sync.py` 与 `reference_designs.py`，支持输出 7kW 设计计算书、同步 AD/PSIM/Simulink `.m` 参数及 TI/Wolfspeed 参考设计对比。
- **全新高压 PCB 技能（`ad-pcb`）**：IPC-2152 载流线宽与过孔计算、12 维审板引擎（双向一致性、隔离铣槽/间距、隔离底 Keepout 禁布铜、载流过孔、驱动环路、分压下禁铜、热过孔、碰撞/出框、板边距、DFM、锐角、人工签署）、4 大板厂预设（`hv-industrial-2oz`、`jlcpcb-4l-2oz`、`jlcpcb-2l`、`pcbway-2oz`）、高对比 SVG/PNG 标注预览图、7kW 正常与埋错 PCB 样例。
- **KiCad 6/7/8/9 零依赖兼容**：新增 `kicad_ingest.py`（`.kicad_sch` / `.kicad_pro` / `.net`）与 `kicad_pcb_ingest.py`（`.kicad_pcb` 含 `Edge.Cuts` 开槽），支持导出 KiCad 9+ 安全高压 `.kicad_dru`（刻意不写覆盖 Net Class 的通用 clearance），内置 KiCad 7kW 原理图与 PCB 回归样例并在 `env` 中探测可选 `kicad-cli`。
- **PSIM 2026 真机标定与工业级仿真（`psim-simulation`）**：用本机 PSIM 2026.0.0.7209 `PsimConvertToPython` 标定 24 类元件端口偏移/`AREA`/`XFLIP`；新增 `thermal_loss.py` 解析损耗、`sweep.py` 36 工况批量扫描导出 Excel、`psim_review.py` 自动执行 `modeling.md` 保存前电气与波形审阅；升级 `analyze_waveform.py` 支持纯标准库 DFT 2–40 次谐波 `THDi`/`DPF`、输出纹波、逐开关 `ZVS` 判定与多页 Excel；新增 7kW 谐振级正常/埋错回归样例。

### 修复 / Fixed

- 修复 AD26 `RECORD=16`（SheetEntry）`DISTANCEFROMTOP` 单位 bug（实为 100mil 而非 10mil），原生 `verify` `Off sheet` 警告由 24 降至 0。
- 修复 `find_ad()` / `find_psim()` 在显式传入无效路径时静默回退注册表的缺陷。
- 修复审图 `_similar_net_name()` 误报差分对/成对后缀与不同电压轨的问题，并修正多页工程同页去耦与局部浮地去耦压差判定。
- 修复 `psim_plan.py` `XFLIP` 先水平镜像再旋转的几何顺序与 `LABEL` 同名网络连通。
- 修复 `analyze_waveform.py` 单信号 `--signal` 模式入口、`window_s` 键名与 Excel 汇总字段名不一致问题。
- 11 个共享脚本在 `ad-schematic`、`ad-pcb`、`psim-simulation` 三目录保持逐字节一致。

### 验证与边界 / Validation and Limits

- 详见 [docs/VALIDATION.md](docs/VALIDATION.md)。`ExportProject.pas` 在 AD 26.4.1 实机两次超时无输出、`ExportPcb.pas`/`ApplyPcbRules.pas` 未在客户 `.PcbDoc` 实测、`DEVICE_MOSFET1` 原生热模块未实测、`kicad-cli` 未在无 KiCad 宿主机实测，均已如实标注。编译 0 error、审图/审板通过均不等于可直接制板。

## 1.3.0

### 新增 / Added

- 仿 Windows 原生出图（`--renderer gdi`，PNG 默认）：按仓库里的原生导出逐像素标定比例、线宽、取整和 ClearType 式文字；RC 示例与原生图尺寸相同，线条和文字像素 AD 97.8%、PSIM 97.0% 在 1 像素内对齐（不计白底）。优先用系统的 Times New Roman/Arial，没有时用字宽相同的 Liberation 字体；`env` 显示所用字体。
- `preflight`：上 Windows 前的离线预测。AD 给出预计的编译 error/warning（RC 示例预测 4 条缺少封装，与实测一致）和网表对照；PSIM 给出仿原生预览和离线预仿真。`ready_for_windows` 为 true 时没有已知阻碍。
- `presim`（PSIM）：用与 PSIM 同类的算法（节点分析 + 固定步长梯形积分）离线预仿真 R、L、C、直流源、正弦源和电压探头组成的线性电路，输出 CSV 并检查步长和时长；其他元件直接拒绝。
- 交接任务带上离线预测；Windows 运行后返回清单的 `forecast` 记录预测与实际的对照。
- `place_text` 编辑操作（AD、PSIM）：自动把压字、压线、压符号的位号和参数（AD 还包括出图框的）挪到第一个没有冲突的位置；单独挪不开时把附近的文字一起放回标准位置再摆；加 `"all": true` 时先把全部文字放回标准位置，让全图标注统一。
- 文字贴线检查（AD、PSIM）：文字离导线、引脚或符号不到 2 个单位时报 `TEXT_NEAR_LINE` warning，`place_text` 一并处理。
- `open` 命令：Windows 上用 AD 打开工程、用 PSIM 打开模型；PSIM 构建包最后自动打开做好的 psimsch（`PSIM_NO_OPEN` 可跳过）。
- 一条命令安装：`npx -y github:1837620622/ad-and-psim-skill` 把两个技能装进 Claude Code、Codex 等 Agent 的技能目录，检查 Python，自动安装可选的 Pillow（Python 3.11+；`--no-pillow` 跳过），再说明本机有没有 AD、PSIM 以及没有时怎么做；没有 Python 时给出各系统的安装办法。再运行一次就是更新，`uninstall` 卸载。
- 波形曲线和 Excel 表（PSIM）：`simulate` 和 `build.bat` 求解后把原生 CSV 画成 `waveforms.png`（每个信号一格、共用时间轴，按像素列画最小到最大值，尖峰不会被抽稀掉）并转成 `waveforms.xlsx`；其他 CSV 用 `waveforms` 命令。Excel 表和 CSV 一模一样：表名取 CSV 文件名，表头、行列位置、空行、文字和数字原文都不改，写完逐格读回核对（`xlsx_check`），有任何一格不同就报错并删掉文件。每个信号的最小、最大、末值、平均、有效值在结果的 `summary` 里。没有 Pillow 时画 SVG；Excel 只用标准库。
- 与原始文件对照（PSIM）：`package`、`handoff`、`simulate` 加 `--reference 原始模型.psimsch` 或 `--reference 原始结果.csv`。给 psimsch 时 Windows 上用同样参数另行求解原始模型，给 CSV 时直接对照；零容差、全部列逐点比较，对不上时 `simulate` 返回 1，`build.bat`、`run.bat` 算失败，`receive` 不接收。原始文件放在 `reference/`，不随结果返回，也不交付。
- 比较结果增加 `printed_digits_equal`：参考 CSV 每个数都按同样的有效位数写成科学计数（SIMVIEW 导出的样式）时，候选按这个位数写出后与参考逐位相同即算相符；其他写法的 CSV 不放宽。
- MCP 增加 `ad_preflight`、`psim_preflight`、`psim_presim`、`psim_waveforms`，共 33 个工具。

### 改进 / Changed

- 文字互相重叠改为 error：AD、PSIM 预检有文字重叠时不生成文件。
- PSIM 文字位置按原生规则估算（起点 = AREA 水平中心 - FormatFactor，字号 6/7·|FontSize|），与原生导出实测相差不超过 2 个单位；电源和探头按圆形判断压字，同一文字压同一元件只报一次。
- PSIM 电阻锯齿和 AD 引脚号位置按原生导出重新标定。
- 交付硬性规则：客户目录只放模型、原理图、仿真结果（SMV、CSV、XLSX）和波形曲线；计划和报告 JSON、Python 脚本、批处理、日志、压缩包一律不放，`--include` 点名也会被拒绝并给出 warning；`preflight/`、名字带 `presim` 的离线预仿真结果和草图也不交付。默认不再写归档目录，需要留底时加 `--archive`；`--clean` 交付后清理工作目录里的缓存（`__pycache__`、`*.pyc`、`Thumbs.db` 等）。`receive` 得到的 `final/` 可以直接交付。
- PSIM 构建包的 `build.bat` 改为调用新的 `build` 命令：先查 Python 3.10+；每一步写入 `build-report.json`，失败时窗口停住显示原因；再次双击沿用已有的 psimsch（不覆盖在 PSIM 里改过的模型），只重新求解和出图；模型建好后即使求解或出图失败也会打开。批处理只含 ASCII，中文名称经 `kit.json` 传递。
- 交接任务的 `run.bat` 先查 Python 3.11+ 和 Pillow，缺少时在启动 AD/PSIM 之前停下并给出安装命令；失败时窗口停住；再次运行时把上次没通过的结果改名为 `native-results.failed-N` 保留，已通过的结果不覆盖。
- 32 位或 ARM64 的 Python 载入 PSIM 接口失败时，报出当前 Python 的架构并提示改用与 PSIM 相同架构的 Python。
- `PSIM_DIR`、`AD_EXE` 带引号也能找到（资源管理器“复制文件地址”和 `set X="..."` 会把引号带进去）；`build.bat` 不再把 `PSIM_DIR` 作为参数转交，以反斜杠结尾的路径不会再把后面的参数吞掉。
- AD 左右朝向的电源端口名称按 AD 的规则从符号末端向外读，不再误报压在自己的符号上。
- 仿原生出图逐字排版：字宽取无微调步进，不做字距调整（与原生导出一致）；Mac 上 Pillow 没有 raqm 排版引擎时也得到与 Linux、Windows 相同的图像尺寸和像素。
- CI 的 Windows 机器上用真实 cmd.exe 运行生成的 `build.bat` 和 `run.bat`：没有 AD/PSIM 或没有 Python 时停下并说明原因、写出报告、重跑保留失败结果；中文名称、带空格路径和带引号的 `PSIM_DIR`/`AD_EXE` 都覆盖。`run.bat` 的报错输出改为 UTF-8，输出被重定向时中文报错不再出错。
- 发布：推送 `v版本号` 标签或手动运行 `release` 工作流时，GitHub Actions 先核对 package.json、plugin.json 和两份 MCP 服务器里的版本号与标签一致，再用 npm 10 按标签试装一次，然后用更新记录里这一版的内容生成 Release。可以用 `npx -y github:1837620622/ad-and-psim-skill#v1.3.0` 固定安装这个版本。
- 两个 SKILL.md 增加“逐步操作（照着做）”：每一步的命令、要看的 JSON 字段、按 finding 代码的处理方法和常见错误表。
- MCP 的 `--with` 相对路径先按当前目录找，找不到再按 `mcp_server.py` 所在目录找；目录里没有 `mcp_tools.py` 时直接报错，不再启动后崩溃。
- 测试增加 MCP 改图流程（导入现有图纸、改参数、挪器件、改位号、故意压字后用 `place_text` 修好、重新生成、渲染、交付）；CI 增加“新手”任务：在 Windows、macOS、Linux 和系统自带 Python 上不克隆仓库，用 npx 一条命令安装，再照技能说明从示例计划做到交付，检查客户目录里没有 JSON、脚本和日志，最后卸载。

This release adds a Windows-look renderer calibrated against native exports, offline forecasts (`preflight`), linear PSIM pre-simulation (`presim`), automatic label placement (`place_text`) one-click opening on Windows, waveform curves with an Excel copy of the CSV that is checked cell by cell, a zero-tolerance comparison with the user's original PSIM model or results (`--reference`), and a one-command `npx` setup that installs the skills, checks Python and installs Pillow. Delivery folders hold only models, drawings, results and curves, never JSON, scripts or logs. Overlapping text is now an error in both checkers. `build.bat` and `run.bat` check Python first, keep the window open on failure and can simply be run again after a fix. psimsch remains PSIM's closed format: it is written by PSIM itself on Windows and then opened automatically.

## 1.2.1

### 改进 / Changed

- AD 预检草图改用与便携渲染相同的画布：`.svg` 只需标准库，`.png` 可用 resvg-py 或 Pillow（之前帮助说支持 resvg，实际只能用 Pillow）。
- `handoff` 中途失败时清掉半成品目录，同一路径可以直接重试；依赖文件在计划目录之外时给出明确提示。
- MCP 的列表参数（`include`、字体、比较信号）可以是列表、JSON 数组文本或单个字符串，不再把字符串逐字符拆开；`*_compare` 增加 `signals` 和 `time`。
- 文档把"移动端"统一改为"Mac/Linux 准备、Windows 运行"，参考文档改名为 `references/handoff.md`；README 把交接和比较放进"使用"一节，命令统一用 `$AD`、`$PSIM` 变量写法。
- 测试文件可以单独运行。

The AD draft preview now uses the shared canvas (SVG without dependencies, PNG via resvg-py or Pillow). A failed `handoff` cleans up so the same folder can be reused. MCP list arguments accept a list, a JSON array string or a single string. Docs say "prepare on Mac/Linux, run on Windows" instead of "mobile"; the reference is now `references/handoff.md`.

## 1.2.0

### 新增 / Added

- Mac/Linux 的 `handoff` → Windows `run.bat` → Mac/Linux `receive`，自带执行脚本和显式依赖，回传原生 PNG、工程和仿真数据；逐文件核对 SHA-256。
- `compare` 比较工程/图片哈希和完整 CSV 波形，区分字节相同、数值相等与显式容差相符；不插值、不平滑。
- 可选 `resvg-py` PNG 预览后端，支持显式字体文件/目录、禁用系统字体、字体文件哈希和便携来源标记；保留 Pillow 与标准库 SVG。
- MCP 增加六项交接与比较工具，共 29 项；渲染工具支持后端与字体选项。
- 通过 Windows 卸载注册表发现自定义盘符中的 AD/PSIM 安装。

### 修复 / Fixed

- 阻止导入、编辑、截图和报告输出覆盖输入或本次生成的重要文件。
- 保留 AD 附加器件参数、支持的原生属性和原始电气类型；无法重建的模型关联明确报告，不静默丢失。
- 修正 GBK 内容被误读成 UTF-8 导致部分中文标注变化的问题。
- PSIM 移动元件时保留共用节点与探头连接，比较已知端口拓扑，意外改网时拒绝保存。
- AD/PSIM 原生文字审查失败返回非零状态，构建批处理正确停止；中文包名使用 UTF-8。
- MCP 收到形状无效的 JSON-RPC 请求后返回错误并继续会话。
- Python/Node 安装器比较完整技能内容，能发现入口文件未变时的陈旧脚本。
- 限制交付名称和目录，保留源目录原有的 manifest；npm 使用发布文件白名单，排除私有参考、厂商资料与字节码。
- 可选依赖固定 resvg-py 0.5.0 与 Pillow 13；Python 3.10 仅安装 resvg，避免自动退回有已知漏洞的旧 Pillow；Windows 原生 PNG 转换要求 Python 3.11+。

### 验证与边界 / Validation and limits

- Windows/Python 3.12 运行 84 项测试，其中 1 项非 Windows 专用检查按平台跳过；Ruff、Markdown、Node 语法、技能元数据和发布内容分别核验。
- betterleaks 未检出待发布内容的凭据泄漏；OSV 未检出固定依赖 resvg-py 0.5.0 与 Pillow 13.0.0 的已知漏洞。
- 在 Altium Designer Enterprise 26.4.1 和 PSIM 2026.0.0.7209 实际运行自建 RC 任务；接收原生 PNG 与执行端文件字节相同，PSIM 返回 CSV 与直接求解基准字节相同。
- 原生 AD 示例保留 4 项缺少封装的 warning；不将编译通过视为 PCB 制造验收。
- 离线预览仍是近似。与 Windows 原软件一致的图片和求解结果来自 Windows 原生执行；未验证其他模型、版本或 Mac/Linux 的原生求解器。

This release adds portable handoff/reception, native-result identity checks, optional resvg previews and six MCP tools. It fixes source-file overwrites, import metadata loss, shared-node disconnection, encoding, failure propagation and distribution issues. Validation uses the native Windows applications; offline rendering remains approximate. See [validation](docs/VALIDATION.md) and [preview backends](docs/preview-backends.md).
