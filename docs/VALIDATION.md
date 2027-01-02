# 验证记录 / Validation

这里记录实际做过的检查，不是对所有设计的质量保证。原始日志留在维护者本机，仓库不含客户工程和私有路径。

This records the checks actually performed; it is not a guarantee for every design.

## 原生验证 / Native validation

| 项目 | 环境 | 结果 |
| --- | --- | --- |
| AD `ExportProject.pas`（RC 单页 & 7kW 11 页 172 器件） | Altium Designer Enterprise 26.4.1，Windows | v2.2.0–v2.7.0 实机跑通（v2.7.0 11 秒完成）并读取 `DM_DocumentFlattened` 跨页总网表及 `PIN` 逐脚记录：7kW 导出 **11 页 / 172 器件 / 141 展平网 / 579 `PIN` 行 / 0 ERC**，`native_verified: true` |
| AD 7kW 12 管 11 页层次工程编译与单次会话批量出图 | Altium Designer Enterprise 26.4.1，Windows | `verify --expected`：**`passed: True, errors: 0, warnings: 0, compile_return_true: True`**，`topology.match: True`（**579/579 引脚 0 漏/0 多/0 差异**）；`export Charger_7kW_Module.PrjPcb --dpi 35` 单次会话批量导出全部 11 张 `.SchDoc`：**`11/11 text_review: passed`**（0 重叠 / 0 越界 / 0 压线，`coverage_complete: True`），并逐张目视复核迭代定稿 |
| 离线解析 vs AD26 展平网表逐引脚比对 | AD 26.4.1 `verify/nets.txt`（`DM_DocumentFlattened`）& `export-project` `native-dump.txt` vs `design_ingest.py` | **v2.2.0 实现 7kW 11 页 579/579 引脚 100% 完全一致（`match: True`, 0 漏脚, 0 多脚, 0 差异）**；另多部件运放+层次图实测所有可见脚（`C1.1/2`, `U1.1↔U1.5`, `U1.3`, `U1.7`）100% 匹配，隐藏脚在 AD26 二进制/文本属性兼容仍建议优先以 AD 原生网表或明确 `PowerPort` 为准；合成离线 vs Protel `.NET` 回归测试 100% `match: True` |
| PSIM 7kW 谐振级（带 `textlinks`）原生建模、求解与出图 | PSIM 2026.0.0.7209 原生 API，Windows | `check_layout --strict` 0 error/0 warning；原生 `create` + `export`（140 dpi）通过，`text_review: passed`（21 段文字、0 重叠、0 越界、0 压线）；原生 `simulate` 0–5ms 共 **25000 点**（`xlsx_check` 75003 格逐格一致），**3.5–5ms 稳态（7501 点）`V_OUT = 547.02~550.24V`（均值 `548.55V`，纹波 `3.22V / 0.59%`）、`V_SW = -1.21~451.21V`** |
| AD 当前 RC 图纸 | Altium Designer Enterprise 26.4.1，Windows | 创建、编译、重开、逐引脚网表、原生 EMF/PNG；8 个物理引脚的同网关系一致；0 error、4 个缺少封装的 warning；原生文字审查通过 |
| PSIM 当前 RC 电路 | PSIM 2026.0.0.7209 原生 API，Windows | 10 V、100 Ω、1 µF 零初值阶跃；2000 个输出点；与 RC 解析解最大偏差约 0.000488484 V；原生文字审查通过 |
| AD 交接任务执行与接收 | 自包含任务的 `run.bat`，同上 Windows 环境 | 从准备到原生编译、网表与出图全部通过；准备和执行端 SchDoc 字节相同；接收 PNG 与原生导出哈希相同 |
| PSIM 交接任务执行与接收 | 自包含任务的 `run.bat`，同上 Windows 环境 | 原生创建、求解、出图及接收全部通过；返回 CSV 与直接调用 PSIM 的基准文件字节相同，2000 点、全部列、零容差比较通过 |
| 修复后的共用节点移动 | PSIM 原生 API | 移动 C1 后 Vout 探头保持连接，原生求解通过，全部波形与基准数值相等 |
| 中文批处理与中文原理图标注 | PSIM / AD，同上环境 | 中文包名完成创建、求解及出图；GBK 的“漏”字读写和 AD 原生文字保持正确 |
| 附加参数导入重建 | AD，同上环境 | 隐藏 Tolerance=1% 参数保留；重建图纸原生编译、逐引脚网表通过 |
| 原生出图失败传播 | AD / PSIM，同上环境 | 故意重叠位号和数值，两个 export 均返回 1；PSIM 批处理返回失败，不再打印 Done |
| 自动发现与窗口截图 | 自定义盘符安装，同上环境 | 卸载注册表发现 X2.EXE 和 PSIM；实际打开 RC 文档并截到真实软件窗口 |
| 技能发现 | Codex | 三项技能（`ad-schematic`、`ad-pcb`、`psim-simulation`）均被发现 |

当前示例的原生导出：[AD](images/ad-native-rc.png)、[PSIM](images/psim-native-rc.png)。AD 的 4 条封装 warning 不属于 PCB 制造验收通过。

## 明确未验证项 / Explicitly unverified

- `ExportPcb.pas` 与 `ApplyPcbRules.pas`：未在真实客户 `.PcbDoc` 上完成端到端实测。
- PSIM `DEVICE_MOSFET1` 原生热模块结温实时仿真：未在真机执行（`thermal_loss.py` 与 `sweep.py` 为离线解析估算，已标注 `sim_ok: "estimated"` 与「估算非仿真」）。
- `kicad-cli` 原生 ERC/DRC 联调：当前测试宿主机未安装 KiCad，仅验证了零依赖离线 `.kicad_sch`/`.kicad_pcb`/`.net` 解析、审图、审板与 `.kicad_dru` 导出。
- 7kW 样例的编译 0 error、审图 `must_fix: 0` 与审板 `must_fix: 0` **绝不构成可直接制板或安规认证结论**。

## 一致性证据 / Identity evidence

AD 基础示例生成的 SchDoc SHA-256：

```text
bd8a32b1df5075a3ebedfcc4c89ce5359bd79a0842b54bbfa27505f85180cedc
```

PSIM 当前 RC 基准 CSV 与交接任务返回 CSV 的 SHA-256 相同：

```text
08aca6ea5b6d6d6c5ba574f3b36784dd73c2f41c2b89ac13b91c9c44c87931a5
```

以上只针对该示例、当前模型与已列明的软件版本。原始 Time 从 1 µs 到约 2 ms，输出间隔约 1 µs；它是输出采样证据，不单独证明求解器内部步长。

接收器复制 Windows 原生图片，不在 Mac/Linux 上重绘。离线便携渲染仍有字体和未标定符号差异，不用它声称与所有原生图逐像素相同。

## 可移植测试 / Portable tests

```bash
python -m unittest discover -s tests -v
```

无需 AD 或 PSIM。CI 配置 Windows、macOS、Linux 与 Python 3.10/3.13；1.2.0 在本机 Windows/Python 3.12 运行 84 项测试，1.3.0 的修改在 Linux 上用 Python 3.10 和 3.13 运行 153 项（其中 3 项只在 Windows 上用 cmd.exe 实际运行 `build.bat` 和 `run.bat`，由 CI 的 Windows 机器执行；Linux 上 3.13 装 Pillow 13 和 resvg-py 时其余全部运行，Python 3.10 没有 Pillow 和 resvg-py，另跳过仿原生出图等 7 项）。覆盖：

- 排版预检：两项示例 0 error、0 warning；悬空线、浮空标号、离栅格热端、隐式短接、不可编码字符等结构错误；文字重叠、穿件导线、四向连接、浮动标题、稀疏图面等版面问题；PSIM 的文字压符号、导线穿符号、仿真控制位置、参数写法。
- SchDoc 读写：标准库读写复合文档；二进制引脚记录解码；示例生成文件的 SHA-256 固定（跨系统字节一致）；导入后重建的记录完全相同；各缩放比例下无源件热端在栅格上。
- 编辑：移动器件后导线正交重连；PSIM 移动元件后导线绕开符号。
- 便携渲染：Pillow、resvg PNG 和 SVG；显式字体配置、PNG 来源信息与同一输入重复输出；后端比较见 [预览评测](preview-backends.md)。
- EMF 审查：映射模式换算、文字被线穿过、圆形压字、单个字符不误报。
- 波形测量：非均匀采样积分、RMS、V/I 乘积积分、储能、门极频率、无效 CSV。
- MCP 服务器协议（含 `--with` 相对路径）、两个安装器、交付目录分类、Windows 构建包；`PSIM_DIR`、`AD_EXE` 带引号时也能找到软件。
- README 中的命令流程，包括输出目录不存在时自动创建。
- 输入输出同路径保护、报告不得覆盖已有文件或本次生成的计划/检查文件、附加参数保留、模型关联拒绝静默丢失、GBK/UTF-8 文字解码。
- 交接任务自包含、显式依赖、原生结果接收、文件被改动/请求错配/失败结果/路径越界拒收；计划目录外的依赖被拒绝；准备失败后目录可重用。
- AD 预检草图输出 SVG（只用标准库）和 PNG（resvg-py 或 Pillow）。
- 仿原生出图：AD、PSIM 的 RC 示例与仓库里的 Windows 原生导出逐像素比较，图像尺寸相同，线条和文字像素至少 95% 在 1 像素内对齐（实测 AD 97.8%、PSIM 97.0%，不计白底）；Pillow 有无 raqm 排版引擎出图逐字节相同（macOS 常没有 raqm）；方法与前后对比见 [预览后端](preview-backends.md)。
- PSIM 文字定位：按"起点 = AREA 水平中心 - FormatFactor、字号 6/7·|FontSize|"估算的 7 段文字，与原生导出实测位置相差不超过 2 个单位；文字离电源太近时报出。
- 文字重叠：两项预检把文字互相重叠列为 error，文字离线条不到 2 个单位报 `TEXT_NEAR_LINE`；`place_text` 把故意弄乱的 AD、PSIM 示例修到 0 个文字问题，没有问题的计划不改动，`all` 把挪开的文字放回标准位置。另在测试之外做过随机压力试验：AD 954 个随机弄乱的版面（其中 478 个器件间距只有 80–100、文字偏移达 ±50）、PSIM 1181 个（其中 590 个元件间距只有 70–90、文字偏移达 ±60），`place_text` 全部修到 0 个文字问题；`all` 放回标准位置后 AD 120 个、PSIM 200 个也都没有文字问题；行距只有 20 的 AD 梯形网络也修到 0 个文字问题。
- 离线预仿真：RC 阶跃与解析解最大偏差小于 1e-4 V（实测约 3e-5 V），RL 阶跃电流、RC 正弦稳态幅值与解析值一致；遇到开关等元件拒绝；步长过粗报出。
- 离线预测：AD 示例预测 0 个编译 error、4 条缺少封装的 warning，与 Windows 实测一致；PSIM 示例预检、预览和预仿真都通过；离线预仿真与原生波形的对照记录。
- 交付：客户目录只有模型、原理图、仿真结果和波形曲线；计划和报告 JSON、脚本、批处理、日志、压缩包即使用 `--include` 点名也不进；`preflight/`、presim 文件和草图不交付；默认不写归档，`--archive` 才写；`--clean` 只删缓存，不删 History 和 `*.bak`；`receive` 的 `final/` 可直接交付。
- 波形曲线和 Excel 表：20 万点里的单个尖峰保留在曲线和统计里；刻度文字（如 `2.5`、`25m`、`Time (ms)`）；XLSX 用标准库逐格读回，与 CSV 的表头、行号、列位置、文字和数字原文都相同（openpyxl 读出的值也相同），改动任何一格都会被核对发现，超过行数上限时接着写下一张表并带表头，GB18030 编码的 CSV 也可以；同一输入重复生成的 PNG 和 XLSX 逐字节相同；时间窗和信号选择；时间倒序的 CSV 报错且不留半成品；没有 Pillow 时写 SVG；presim 曲线不交付；`simulate`、构建包和 MCP 都生成。
- 与原始文件对照（PSIM，Linux 上用模拟的 PSIM 接口）：原始 psimsch 用同样参数另行求解后对照，临时目录用完删除；模型改动后报 `different`；原始 CSV 字节相同时为 `byte_identical`，按 7 位小数导出的 CSV 为 `printed_digits_equal`；列不同、文件类型不对或路径越出构建包时报错；对不上时构建失败，Windows 任务的结果不能接收。
- MCP 改图流程：一个服务器进程里导入现有 SchDoc、改参数、挪器件、改位号，故意把文字压在一起后预检报 `TEXT_OVERLAP`，`place_text` 修到 0 error，重新生成后读回确认改动都在，渲染出 PNG，交付时客户目录只有 PrjPcb 和 SchDoc、缓存被清理；PSIM 同样改参数、挪元件、改文字、自动摆放，再把离线预仿真画成曲线和 Excel 表，生成构建包。
- 一条命令安装：临时主目录里运行 `bin/cli.mjs`，技能装进各 Agent 的目录（检测到 ZCode 时也装），Python 安装器的检查通过，再运行一次仍然通过。
- 文件哈希、完整 CSV、零容差与显式容差、时间网格差异和无效数据。
- 安装器检查脚本变更；npm 包排除私有参考和字节码；交付保留输入目录已有的 manifest。

另做过人工对照：二进制引脚解码用公开的 AD 库文件样本核对过名称、编号、长度和方向；当前两张原生全图与真实窗口均查看过。便携图用于布局近似，不能替代原生图片。

CI 另有“新手”任务，在 Windows、macOS、Linux 上各跑一遍（Linux 再加一次系统自带、不允许 pip 安装的 Python）：不克隆仓库，`npx` 安装本次提交，检查自动装上的 Pillow、`check`、`doctor` 和 MCP 工具列表；再只用装好的技能目录，照 SKILL.md 的步骤把 AD、PSIM 示例从预检、改图、离线预测、生成、渲染做到交付，确认客户目录里没有 JSON、脚本、批处理和日志；最后卸载。CI 没有 PSIM，PSIM 交付一步用占位模型代替 `build.bat` 的产物。

MCP 1.2.0 已在 Windows 上完成 29 工具枚举（1.3.0 增加到 33 个，协议测试和改图流程在 Linux 上通过），并真实调用任务准备、AD/PSIM 原生结果接收和 CSV 比较；原生图片随 MCP 结果返回。Ruff、Markdown、技能元数据和打包白名单分别检查。

安全检查使用 betterleaks 1.9.0 扫描 Git 历史与待发布文件，没有检出凭据泄漏；OSV Scanner 2.7.0 扫描固定依赖 resvg-py 0.5.0、Pillow 13.0.0，没有检出已知漏洞。旧 Pillow 的扫描有命中，因此 Python 3.10 的可选安装只包含 resvg，Windows 原生 PNG 转换使用 Python 3.11+。扫描结论只覆盖所列版本和公开扫描范围。

## 边界 / Limits

- AD 编译不是 SPICE/MixedSim 仿真，也不是 PCB 或实物验收；保留的 warning 要按项目处理。
- PSIM 的 RC 解析解对照只验证基础通路；复杂控制、开关损耗、磁性元件、稳态和步长收敛要针对模型检查。
- 原生出图仍要人工看压线、字体、裁切、图框和实际打印比例；工具不判定美观。
- 仿原生渲染是按参考导出标定的预测图，不是原生导出：文字抗锯齿不能逐像素复现；原生导出的像素比例取决于导出机器的设置；未标定的 PSIM 元件画成方框。
- 离线预仿真只覆盖线性元件，与 PSIM 属同类算法但不是 PSIM；初始条件、开关处理和数值细节以 PSIM 为准。
- psimsch 是 PSIM 的私有格式，本包不直接写；Windows 上由 PSIM 原生接口写出后自动打开。
- 其他宿主只按目录适配，没有逐个运行完整电路任务。
- 旧格式在新版中打开和旧版求解器实测是不同结论；没验证过的软件版本不在承诺范围内。
- 未逐个演练所有 DelphiScript 异常、取消组合以及所有厂商库器件；复杂工程仍须按当前任务进行原生验证。

## v2.0.0 7kW 直流充电模块与三技能验证 / v2.0.0 Validation

| 项目 | 环境 | 结果与状态 |
| --- | --- | --- |
| 7kW 9 页层次原理图（离线） | Python 3.12（标准库 + Pillow） | `preflight --require-bom` 0 error / 0 warning；`create` 生成 9 页 `.SchDoc`/`.PrjPcb` + 33 唯一料号 BOM `.xlsx`；`review --params` 正常版 `must_fix: 0`，埋错版 **9/9 全中**；`--annotate-dir` 在副本写入 `RECORD=209` Note 批注且原文件 SHA-256 不变 |
| AD26 `Top.SchDoc` & `04_Driver.SchDoc` 原生验收 | Altium Designer Enterprise 26.4.1，Windows | 修复 `RECORD=16` `DISTANCEFROMTOP` 100mil 单位后，`verify` `Off sheet` 警告由 24 降至 **0**；原生 `export Top.SchDoc`（83 段文字零冲突、`passed=true`）与 `04_Driver.SchDoc`（116 段文字零冲突、`passed=true`）均已目视验收 |
| AD26 `01_PFC.SchDoc` 原生导出 | Altium Designer Enterprise 26.4.1，Windows | 原生图清晰可读，但 `text_review` 报告 3 处 `C2` 文本与右侧端口线微擦（待后续微调文字偏移） |
| 7kW PCB 12 维审板与渲染 | Python 3.12（标准库 + Pillow） | `pcb-good.json`（与 `good-plan.json` 51 器件 1:1 对齐）`review --fab jlcpcb-4l-2oz` 得 `must_fix: 0, suggest: 0, passed: true`；`pcb-faulty.json` 检出 `must_fix: 12, suggest: 1`；高清 PNG/SVG 标注预览已目视验收 |
| KiCad 6–9 零依赖兼容 | Python 3.12（无 KiCad） | `charger-7kw-sample.kicad_sch` 审图 `must_fix: 0`；`charger-7kw-sample.kicad_pcb`（含 `Edge.Cuts` 开槽）联合审板 `must_fix: 0, suggest: 0`；`.kicad_dru` 高压规则导出不含覆盖 Net Class 的通用 clearance |
| PSIM 2026 24 元件真机标定 | PSIM 2026.0.0.7209，`PsimConvertToPython` | 24/24 类元件 `PORTS`/`AREA`/`XFLIP` 与精确参数键名完成标定；确认 `TF_1F_1` 与 `TF_IDEAL` 副边端口顺序相反、`XFLIP=1` 先水平镜像再旋转 |
| PSIM 2026 7kW 谐振 CLLC 级 | PSIM 2026.0.0.7209，Windows | `check --strict` 0 error / 0 warning；`review` 正常版 `must_fix: 0`、埋错版 `must_fix: 6`；此前 5ms 稳态真机仿真（含副边续流复位二极管 `D2`）测得 `V_SW = -1.21~451.21V`、`V_OUT = 547.04~549.86V`（mean **548.47V**，纹波 **2.82V / 0.51%**） |
| 波形分析与热损扫工况 | Python 3.12 | `analyze_waveform.py` 支持纯标准库 DFT 2–40 次谐波 `THDi`/`DPF`、纹波、逐开关 `ZVS`、单信号统计与多页 `.xlsx`；`sweep.py` 支持 36 工况矩阵并已实测生成 `sweep_summary.xlsx` |

> 注：上表为 v2.0.0 当时记录；当前复核实测 `pcb-faulty.json` 审板为 `must_fix: 11, suggest: 1`（不带 `--sch-ir`；加 `--sch-ir` 时另含 2 条原理图核对必改，`must_fix: 13`）。

### 明确未在原生环境验证的项 / Explicitly Unverified Items

- **`ExportProject.pas`**：v2.0.0 阶段在 AD 26.4.1 实机运行曾超时无 `status.txt`；**已在 v2.1.0–v2.2.0 修复并在 AD 26.4.1 真机跑通**（见顶部最新验证表：11 页 / 172 器件 / 141 展平网 / 0 ERC）。
- **`ExportPcb.pas` / `ApplyPcbRules.pas`**：尚未在真实客户 `.PcbDoc` 工程上完成 AD 实机导出与规则写回验证。
- **PSIM `DEVICE_MOSFET1` 原生热模块**：尚未在 PSIM 原生环境中跑通热网表损耗仿真；当前 `thermal_loss.py` 为基于器件手册参数的解析损耗估算。
- **`kicad-cli`**：当前验证宿主机未安装 KiCad，`env` 的 `kicad-cli` 探测与离线 S-expr 解析已验证，但原生 `kicad-cli` 批处理 ERC/DRC 尚未实机调用。
- **重申底线**：编译 0 error、预检 0 error、审图 `must_fix: 0` 或 PCB 审板/DRC 通过**均不等于**可直接投板制造或通过安规认证。

## v2.7.3 第四轮深审边界修复（2027-01-02，Windows 本地门禁）

- **改动**：`pcb_review.py` 修复顶层网与层次同名网共存短路漏检、换层过孔跨子页误借（`_via_net_key` 保留子路径）、层次前缀网漏发 `PCB_HIGH_CURRENT_NET_UNMATCHED` 提示、覆铜内含重叠告警 `location` 指向入内对象中心、维 11 锐角分桶步数封顶与非有限坐标保护、以及 `net_zones` 大小写无关兜底查找；`native_pcb.py` `merge_sch_net_zones()` 支持大小写无关回填与去重；三份共享 `params_sync.py` 的 `parse_si()` 支持紧贴 `AC220V`/`DC750V`/`AC/DC100V` 前缀（详见 [CHANGELOG.md](../CHANGELOG.md)）。
- **复现与回归**：改动前先实证复现 `AC_L_IN`（12mm）+ `/Sub/AC_L_IN`（0.5mm）0 告警漏检、`/A/VOUT_P`（0 过孔）借用 `/B/VOUT_P`（20 过孔）0 告警、`/AC_L_EMI` 0 条未匹配提示以及 `parse_si('AC220V') is None`；新增 `tests/test_audit_fixes_v273.py` 10 项回归测试后 10/10 通过（同时捕获并修复维 11 邻桶查询处 `NaN` 坐标 `ValueError`），7kW `good-plan.json + charger-7kw-sample.kicad_pcb` 与 `pcb-good.json` 审板 `must_fix: 0` 不变。
- **本地门禁全绿（Windows 11，Python 3.13，Node，ruff）**：`ruff format --check skills scripts tests`（126 文件）、`ruff check skills scripts tests`（0 告警）、`node --check bin/cli.mjs`、`node bin/cli.mjs --version` → `{"name":"ad-psim-pcb","version":"2.7.3"}`、**`376` 项单元测试全部通过**（含新增 `tests/test_audit_fixes_v273.py` 10 项，0 失败，1 项平台相关跳过）、5 条 CI 预检全部通过、12 个共享脚本三目录与 `kicad_ingest.py` 两目录逐字节一致、`markdownlint-cli2` 34 文件 0 问题、`npm pack --dry-run --json` 150 个成员（压缩后约 14.3–15.0 MB、解压后约 19.1–19.9 MB，仅含一份内置字体）。
- **仍明确未在本轮真机复验的边界**：AD 26.4.1 / PSIM 2026 / `ExportPcb.pas` / `kicad-cli` 本轮未重跑原生软件（AD/PSIM 原生脚本与资产本轮未改动，最近真机复验见 v2.7.0 节）；审图审板通过绝不构成可直接制板或安规认证结论。

## v2.7.2 第三轮独立复核修复（2027-01-02，Linux 本地门禁）

- **改动**：高流别名共存时逐个命中网检查载流（走线与换层过孔）；`DRV_<位号>_*` 域表回填收紧为只对功率开关位号且要求其余引脚网络全部入表并同属唯一 PCB 域；`pcb_review.py`、三份 `reference_designs.py`、`review_engine.py` 其余 `params` 取值改 `(… or {})`（详见 [CHANGELOG.md](../CHANGELOG.md)）。
- **复现与回归**：改动前先写 `tests/test_audit_fixes_v272.py` 15 项，对 v2.7.1 代码实测 7 fail + 4 error（同板 `AC_L_IN` 12mm + `AC_L_FUSED` 8mm 零 finding且 `passed: true`；`DRV_U5_G/KS/OUT` 被回填为 `LV_CTRL`；`DRV_Q3_G/KS` 在 `AC_N` 未入表时被回填 `PRI_HV`；`pcb_review` L1161、`reference_designs` L64、`review_engine` L261 `AttributeError: 'NoneType' object has no attribute 'get'`）；修复后 15/15 通过，7kW `good-plan.json + charger-7kw-sample.kicad_pcb` 与 `pcb-good.json` 审板 `must_fix: 0` 不变，Q3/Q4 仍保持未分类。
- **本地门禁全绿（Linux，Python 3.12.16，Node 22.11.0，ruff 0.17.8）**：`ruff format --check skills scripts tests`（125 文件）、`ruff check skills scripts tests`（0 告警）、`node --check bin/cli.mjs`、`node bin/cli.mjs --version` → `{"name":"ad-psim-pcb","version":"2.7.2"}`、**`366` 项单元测试全部通过**（含新增 `tests/test_audit_fixes_v272.py` 15 项，0 失败，3 项仅 Windows 批处理跳过）、5 条 CI 预检全部通过、三份 `canvas.py`/`font_support.py`/`params_sync.py`/`reference_designs.py` 与 `kicad_ingest.py` 两目录逐字节一致、`npm pack --dry-run --json` 150 个成员（压缩后约 15.0 MB、解压后约 19.9 MB，仅含一份内置字体）。
- **仍明确未验证的边界**：本机（Linux）没有 Altium Designer / PSIM / KiCad GUI 与真实 Windows；Windows/macOS 结果以 CI 为准。`ExportPcb.pas` 与 `.github/workflows/*` 本轮未改动。

## v2.7.1 第二轮深审修复（2027-01-02，Linux 本地门禁）

- **改动**：隔离间距空间剪枝与覆铜内含缓存、同网锐角 0.5mm 网格索引、渲染像素上限统一（Raster 超采样回退 / Resvg / `pcb_render`）、高流网别名与未匹配提示、`--sch-ir` 原理图域表回填 `net_zones`（含 `DRV_<位号>_*` 按受控开关同域回填）、KiCad 旋转封装 NPTH 椭圆槽角度、`merge_reports` 补 `checked`、覆铜板边距按多边形顶点、安装器复制模式失败回滚、`params_sync` 边界解析（详见 [CHANGELOG.md](../CHANGELOG.md)）。
- **性能实测（Linux，Python 3.12.16）**：800 顶点双覆铜 + 60 LV + 60 HV + 3000 段单网合成板 `review_pcb` 约 0.5 s（修复前同类合成板 53.3 s）；4000 段单网锐角检查约 0.07 s（修复前 18.74 s）；120 块随机板与旧实现隔离/锐角/载流 finding 逐条一致（仅覆铜板边 `location` 改为最近顶点）。
- **边界实测**：Pillow A4 横版 4K 3840×2538（缓冲 7680×5076，ss=2）；A4 竖版 4K 3840×5811（ss=1）；A3 默认 6200×4440（ss=1）；A2 默认 8920×6280（ss=1）；700×3000×4K（3840×16458）与 40×900mm PCB 4K（3840×20341）按上限报 `ValueError`，resvg 同口径。KiCad NPTH 椭圆槽 12 组（frot 0/30/45/90/180/270/-90 × drill 8×3 / 3×8）与手算端点误差 < 0.01mm。
- **本地门禁全绿（Linux，Python 3.12.16，Node 22.11.0，ruff 0.17.8）**：`ruff format --check skills scripts tests`（124 文件）、`ruff check skills scripts tests`（0 告警）、`node --check bin/cli.mjs`、`node bin/cli.mjs --version` → `{"name":"ad-psim-pcb","version":"2.7.1"}`、**`351` 项单元测试全部通过**（含新增 `tests/test_audit_fixes_v271.py` 15 项，0 失败，3 项仅 Windows 批处理跳过）、5 条 CI 预检全部通过、三份 `canvas.py`/`font_support.py`/`params_sync.py` 与 `kicad_ingest.py` 两目录逐字节一致、`markdownlint-cli2` 0 问题、`npm pack --dry-run --json` 150 个成员（压缩后约 15.0 MB、解压后约 19.9 MB，仅含一份内置字体）。
- **仍明确未验证的边界**：本机（Linux）没有 Altium Designer / PSIM / KiCad GUI 与真实 Windows；Windows/macOS 结果以 CI 为准。`ExportPcb.pas` 本轮未改动。

## v2.7.0 第六轮全仓深度审计修复与 AD 26.4.1 真机复验（2027-01-02，Windows）

- **改动概要**：完成四路红队审计发现的字体/缺字审计、渲染安全、交付与参数同步、AD 原理图/7kW 资产/DelphiScript、AD/KiCad PCB 审板与渲染、PSIM 审阅/波形/扫参、CLI/安装器/48 MCP 工具及 CI 发布校验全部修复（详见 [CHANGELOG.md](../CHANGELOG.md)）。
- **本地门禁全绿（Windows 11，Python 3.13，Node，ruff）**：`ruff format --check skills scripts tests`（123 文件）、`ruff check skills scripts tests`（0 告警）、`node --check bin/cli.mjs`、**`336` 项单元测试全部通过**（含新增 `tests/test_audit_fixes_v270.py` 16 项，0 失败）、5 条 CI 预检全部通过、`RC_Filter.SchDoc` SHA-256 严格一致（`bd8a32b1df5075a3ebedfcc4c89ce5359bd79a0842b54bbfa27505f85180cedc`）、`npm pack --dry-run` 约 `150` 个成员（压缩后约 14.99 MB、解压后约 19.94 MB，仅含一份内置字体）、12 个共享脚本三目录与 `kicad_ingest.py` 两目录逐字节一致、`markdownlint-cli2`（34 文件 0 问题）。
- **Altium Designer Enterprise 26.4.1 真机复验（7kW 11 页 / 172 器件）**：
  - `create`：生成 11 页 / 172 器件 / 47 行唯一 BOM，`hierarchy_check` **0 error / 0 warning**；
  - `verify --expected`：**`passed: true`, `errors: 0`, `warnings: 0`, `compile_return_true: true`, `579/579` 引脚 100% 一致**；
  - 独立进程 `export --dpi 35`：单次会话批量导出全部 11 张 `.SchDoc`，**`11/11 text_review: passed`**（0 重叠 / 0 越界 / 0 压线）；
  - 独立进程 `export-project`（11 秒完成）：实测初版新增的 `Comp.DM_PartId` 与 `DM_ElectricalType` 会在 AD 26.4.1 触发模态阻塞弹窗（`Try..Except` 无法拦截）；移除这两处非法属性调用并保留安全的 `Comp.DM_PinCount` / `Comp.DM_Pins(L)` 后成功导出 **11 页 / 172 器件 / 141 展平网 / 579 行 `PIN|` / 0 ERC**（`native_verified: true`）。`design_ingest.py` 对 `PIN|` 及 7 列 `NETPIN` 的解析兼容性仍保留并由单元测试覆盖。
  - 注意：`review --dump` 面对未附带 `net_domains`/`net_isolation` 的 AD 原生自动网名导出（如 `NetC5_2`、`VCC_5V_ISO`、`AUX_SW`）会严格报出未归类功率网络/相近网名/隔离域提示；需传入配置文件明确种子电压域后方可得到完整电气审查结论。
  - 连跑 `verify` 后紧接启动第二个 `X2.EXE` 执行 `export` 时曾遇残留进程干扰导致未写 `Complete`；建议每轮原生批处理间确保前一个 `X2.EXE` 退出。
- **仍明确未在本轮真机复验的边界**：PSIM 2026 原生求解、`ExportPcb.pas` 原生 `.PcbDoc` 导出、`DEVICE_MOSFET1` 原生热模块与 `kicad-cli` 原生 ERC/DRC 本轮未重新实机运行；预检、审图、审板与离线估算通过均不代表可直接下单制板、投产或通过安规认证。

## v2.6.3 打包体积改用约数（2027-01-02，Linux 本地门禁）

- **改动**：`CHANGELOG.md` 2.6.2 节与本文件 v2.6.2 节里写死的 `npm pack` 精确字节数（定稿提交后重测不再一致，属自指漂移）改为约数表述：150 个成员，压缩后约 14.96 MB、解压后约 19.82 MB，仅含一份字体；当前版本的精确字节数此后不再写入仓库文档（tag v2.6.0 / v2.5.1 的实测精确值是对已发布 tag 的历史记录，保持不变）。泛称 v2.6.0 起体积的约数统一为约 19.8 MB。成员数、约数与「仅一份字体」经复测仍成立。未改动逻辑代码、`.otf`、`LICENSE*` 与 `.github/workflows/*`。
- **本地门禁全绿（Linux，Python 3.12.16，Node 22.11.0，ruff 0.15.10）**：`ruff format --check skills scripts tests`（97 文件）、`ruff check skills scripts tests`（0 告警）、`node --check bin/cli.mjs`、**`320` 项单元测试全部通过**（`315 ok / 5 skipped`：2 项因未装可选 `resvg-py`、3 项只在 Windows 上运行 `build.bat`/`run.bat`）、`npm pack --dry-run --json` 150 个成员、压缩后约 14.96 MB、解压后约 19.82 MB 且仅含一份字体。
- **`--version` 实测**：`node bin/cli.mjs --version` 与三份 `native_*.py --version` 均输出 `{"name":"ad-psim-pcb","version":"2.6.3"}`，退出码 0。
- **仍明确未验证的边界**：本机（Linux）没有 Altium Designer / PSIM / KiCad GUI，Windows/macOS 结果以 CI 为准。

## v2.6.2 文档口径修正（2027-01-02，Linux 本地门禁）

- **改动**：`skills/ad-pcb/THIRD_PARTY_NOTICES.md` 与 `skills/ad-schematic/THIRD_PARTY_NOTICES.md` 末尾补回 `来源与适用范围另见 [参考来源](references/sources-and-lessons.md)。`（两份 `references/sources-and-lessons.md` 均存在）；`CHANGELOG.md` 2.6.1 节更正为准确表述（该版把两份 3 行简明通知整篇替换为根目录全文，原参考来源链接随之消失）；本文件 v2.6.1 节改为「未改动任何逻辑代码；三份 `skills/*/scripts/mcp_server.py` 仅更新版本号字符串 `2.6.0→2.6.1`」；中英文 README、`skills/ad-schematic/assets/fonts/README.md` 的字符计数按同一口径（`skills/` 下可读文本文件，排除 `.otf/.ttf/.ttc/.png/.pyc/.xlsx` 与空白/控制字符；CJK = U+4E00–9FFF + U+3000–303F + U+FF00–FFEF）重算为 **1125 个不同 CJK 字符、去重后 1250 个不同字符**，缺字 0。未改动逻辑代码、`.otf`、`LICENSE*` 与 `.github/workflows/*`。
- **本地门禁全绿（Linux，Python 3.12.16，Node 22.11.0，ruff 0.15.10）**：`ruff format --check skills scripts tests`（97 文件）、`ruff check skills scripts tests`（0 告警）、`node --check bin/cli.mjs`、**`320` 项单元测试全部通过**（`315 ok / 5 skipped`：2 项因未装可选 `resvg-py`、3 项只在 Windows 上运行 `build.bat`/`run.bat`）、`markdownlint-cli2` 34 个 Markdown 0 问题、`npm pack --dry-run --json` 150 个成员、压缩后约 14.96 MB、解压后约 19.82 MB 且仅含一份字体。
- **`--version` 实测**：`node bin/cli.mjs --version` 与三份 `native_*.py --version` 均输出 `{"name":"ad-psim-pcb","version":"2.6.2"}`，退出码 0。
- **仍明确未验证的边界**：本机（Linux）没有 Altium Designer / PSIM / KiCad GUI，Windows/macOS 结果以 CI 为准。

## v2.6.1 第三方字体声明与文档口径（2027-01-02，Linux 本地门禁）

- **改动**：`THIRD_PARTY_NOTICES.md`（根目录及 `skills/ad-pcb`、`skills/ad-schematic` 逐字节相同）更正「仓库不包含任何字体文件」的过时陈述并新增「内置字体 / Bundled fonts」一节登记 Source Han Sans SC Regular；`skills/psim-simulation/THIRD_PARTY_NOTICES.md` 按简明体例追加同一字体登记；`AGENTS.md` 的「严禁修改」规则补充窄范围说明；`docs/VALIDATION.md` 与 `skills/ad-schematic/assets/fonts/README.md` 的 `npm pack` 字节数改为约数并注明口径；中英文 README 写明 1124 个 CJK 字符的统计口径（汉字、中文标点（U+3000–303F）与全角字符（U+FF00–FFEF）合计；共 1249 个不同字符，缺字 0）。未改动任何逻辑代码；三份 `skills/*/scripts/mcp_server.py` 仅更新版本号字符串 `2.6.0→2.6.1`（与 `package.json`、`.claude-plugin/plugin.json` 同为版本声明）；未改动字体文件与 `LICENSE.txt`。（该版把 `skills/ad-pcb`、`skills/ad-schematic` 两份原各 3 行的简明通知整篇替换为根目录全文，参考来源链接随之消失；实测字符计数当时已是 1125 / 1250——均见 v2.6.2 修正。）
- **本地门禁全绿（Linux，Python 3.12.16，Node 22.11.0，ruff 0.17.8）**：`ruff format --check skills scripts tests`（122 文件）、`ruff check skills scripts tests`（0 告警）、`node --check bin/cli.mjs`、**`320` 项单元测试全部通过**（317 ok / 3 skipped：仅 3 项 Windows 批处理测试）、12 份共享脚本三目录 SHA-256 逐字节一致、`markdownlint-cli2` 34 个 Markdown 0 问题、`npm pack --dry-run` 150 文件且仅含一份字体。
- **`--version` 实测**：`node bin/cli.mjs --version` 与三份 `native_*.py --version` 均输出 `{"name":"ad-psim-pcb","version":"2.6.1"}`，退出码 0。
- **`npm pack` 实测（Node 22.11.0 / npm 10.9.0）**：tag v2.6.0 为 150 个成员、压缩后 14,960,571 字节、解压后 19,792,122 字节；tag v2.5.1 为 144 个成员、压缩后 1,153,605 字节、解压后 3,211,563 字节。
- **仍明确未验证的边界**：本机（Linux）没有 Altium Designer / PSIM / KiCad GUI，Windows/macOS 结果以 CI 为准。

## v2.6.0 内置中文字体与逐字符缺字报警（2027-01-02，Linux 本地门禁）

- **改动**：新增唯一一份内置字体 `skills/ad-schematic/assets/fonts/SourceHanSansSC-Regular.otf`（16,529,832 字节，SHA-256 `f1d86111…a5637256`）、`LICENSE.txt`（SIL OFL 1.1，4,463 字节）与 `README.md`；新增三份逐字节一致的 `font_support.py`（第 12 个共享脚本）；`canvas.py`、`waveforms.py`、`sweep.py`、`pcb_render.py`、三处 `render.py`/`check_layout.py` 与 `native_*.py` 接入内置字体、逐字符缺字检查与 `glyph_coverage` JSON 字段；`package.json` 的 `files` 加入 `skills/*/assets/fonts/*`，`.gitattributes` 标 `*.otf binary`。
- **本地门禁全绿（Linux，Python 3.12.16，Node 22.11.0，ruff 0.17.8）**：`ruff format --check skills scripts tests`（122 文件）、`ruff check skills scripts tests`（0 告警）、`node --check bin/cli.mjs`、**`320` 项单元测试全部通过**（317 ok / 3 skipped：仅 3 项 Windows 批处理测试）、12 份共享脚本三目录 SHA-256 逐字节一致、`markdownlint-cli2` 34 个 Markdown 0 问题、`npm pack --dry-run` 150 文件且仅含一份字体（`skills/ad-schematic/assets/fonts/SourceHanSansSC-Regular.otf`）。
- **实测覆盖**：内置字体覆盖 GB2312 **6763 / 6763** 个汉字（一级 3755、二级 3008）、ASCII 95 / 95、常用符号全部；`skills/` 下全部内置文案（去重 1124 个 CJK 字符、1249 个不同字符）缺字 0（`tests/test_audit_fixes_v260.py` 断言）。
- **无 CJK 系统字体模拟（字体候选表清空、不动系统字体目录）**：`pil_font(24,'sans','输入电压')` 返回内置字体路径，四个字掩码都不等于 `.notdef`；仿原生 `Gdi` 与 `Raster` 的 4K 级中文标题/标签、`waveforms --4k`（信号名 输入电压/输出电压/电感电流）、`sweep --count 4 --4k`（内置中文标题与图例）、`pcb review --4k`（中文板名 七千瓦充电模块PCB）、PSIM `render --scale 4`（中文图签 RC滤波电路）全部渲染成功、stderr 0 警告、`glyph_coverage.missing_chars: []`；修复前同一环境同一输入的中文全部是豆腐块且无任何警告。
- **缺字报警演示**：CSV 信号名含 CJK 扩展 B 的 `𠀀` 时，stderr 输出 `波形图: 字体缺少以下字形，这些字符无法渲染: 𠀀；请检查文本，或安装覆盖这些字符的中文字体；内置 Source Han Sans SC Regular 覆盖 GB2312 全部 6763 个汉字`，JSON 中 `glyph_coverage.missing_chars: ["𠀀"]`、`missing_count: 1` 并带 `warning`。
- **体积**：仓库工作区 +16,529,832 字节字体与约 8 KB 许可/说明；`npm pack` 成员 144 → 150 个，压缩后约 1.15 MB → 约 14.96 MB，解压后约 3.21 MB → 约 19.8 MB（v2.5.1 为 144 个成员、约 1.15 MB / 约 3.21 MB；字节数随 npm 版本与打包时间略有浮动；tag v2.6.0 实测 150 个成员、压缩后 14,960,571 字节、解压后 19,792,122 字节）；实际 `ad-psim-pcb-2.6.0.tgz` 解包后字体、许可证、README 存在且字体 SHA-256 与仓库一致，包内只有这一份字体。
- **`--version` 实测**：`node bin/cli.mjs --version` 与三份 `native_*.py --version` 均输出 `{"name":"ad-psim-pcb","version":"2.6.0"}`，退出码 0。
- **仍明确未验证的边界**：本机（Linux）没有 Altium Designer / PSIM / KiCad GUI 与真实 Windows GDI 字体渲染，Windows/macOS 结果以 CI 为准；SVG 文本不内嵌字体、由查看器加载，未做缺字检查；`--no-system-fonts`/`skip_system_fonts=True` 的 resvg 路径仍要求显式提供字体文件，行为与 v2.5.1 相同。

## v2.5.1 SVG 字族回退链补齐（2027-01-02，Linux 本地门禁）

- **改动**：三份同步的 `canvas.py` 在 `SVG_FAMILIES` 的 `sans`/`cjk` 链加入 `'Source Han Sans SC'`；`waveforms.py` 的 `SVG_FONTS` 补齐 `Hiragino Sans GB`、`Noto Sans CJK KR`、`Source Han Sans SC`、`WenQuanYi Zen Hei`、`SimSun`，与 `canvas.py` 的 `sans` 链一致。只影响 SVG 的 `font-family` 属性，PNG 与 SVG 尺寸、默认输出不受影响。实测导出的 SVG `font-family` 同时包含 `Microsoft YaHei`、`PingFang SC`、`Noto Sans CJK SC`、`Source Han Sans SC`、`WenQuanYi Zen Hei`。
- **本地门禁全绿（Linux，Python 3.12.16，Node 22.11.0，ruff 0.17.8）**：`ruff format --check skills scripts tests`（117 文件）、`ruff check skills scripts tests`（0 告警）、`node --check bin/cli.mjs`、**`309` 项单元测试全部通过**（`304 ok / 5 skipped`：2 项因未装可选 `resvg-py`、3 项只在 Windows 上运行 `build.bat`/`run.bat`）、三份 `canvas.py` SHA-256 逐字节一致、`markdownlint-cli2` 33 个文件 0 问题、`npm pack --dry-run` 144 文件。
- **`--version` 实测**：`node bin/cli.mjs --version` 与三份 `native_*.py --version` 均输出 `{"name":"ad-psim-pcb","version":"2.5.1"}`，退出码 0。
- **仍明确未验证的边界**：本机（Linux）没有 Altium Designer / PSIM / KiCad GUI，未在原生软件中复验；Windows/macOS 结果以 CI 为准。无 CJK 字体的 Linux 上 Pillow 预览仍会把中文静默画成豆腐块（缺字未检测），此项属统一字体模块，未在 v2.5.1 处理。

## v2.5.0 离线 PNG 缩放/DPI 与 --version（2027-01-01，Linux 本地门禁）

- **本地门禁全绿（Linux，Python 3.12.16，Node 22.11.0，ruff 0.17.8）**：`ruff format --check skills scripts tests`（117 文件）、`ruff check skills scripts tests`（0 告警）、`node --check bin/cli.mjs`、**`309` 项单元测试全部通过**（`304 ok / 5 skipped`：2 项因未装可选 `resvg-py`、3 项只在 Windows 上运行 `build.bat`/`run.bat`；新增 `tests/test_audit_fixes_v250.py` 8 项）、11 份共享脚本三目录 SHA-256 逐字节一致、`npm pack --dry-run` 144 文件白名单校验通过、`markdownlint-cli2` 33 个文件 0 问题。
- **`--version` 实测**：`node bin/cli.mjs --version`、`-V`、`ad/pcb/psim --version`、三份 `native_*.py --version` 均输出 `{"name":"ad-psim-pcb","version":"2.5.0"}`（与 `package.json` 一致），退出码 0。
- **默认参数逐像素不变**：与改动前样张比较 RGB 像素，`sweep --count 36` 效率图（1000×640）、`waveforms` 5 信号 presim 曲线（1600×1070）、`pcb review` 审板预览（1872×1281）、`pcb render` PNG（1560×1068）、`preflight` 7kW 11 页预览全部逐像素相同；默认 PNG 现在带 pHYs（PIL 读回 dpi `96.012`，未指定时为无元数据）。SVG 输出字节/尺寸不变。
- **新参数实测（PIL 读回尺寸与 dpi）**：`sweep --count 4` `--scale 2 --dpi 300` → 2000×1280 @300；`--4k` → 3840×2458 @96。`waveforms`（1 信号测试 CSV）默认 1600×338 @96，`--scale 2 --dpi 300` → 3200×676 @300，`--4k` → 3840×811 @96；5 信号 presim `--scale 2 --dpi 300` → 3200×2140 @300，`--4k` → 3840×2568 @96。`pcb review` `--scale 2 --dpi 300` → 3744×2562 @300，`--4k --dpi 300` → 3840×2629 @300，SVG 仍 1560×1068；`pcb render` `--scale 2 --dpi 300` → 3120×2136 @300，`--4k` → 3840×2629，输出 `.svg` 时 1560×1068。`native_ad.py preflight` RC 示例默认 908×518 @96，`--scale 2 --dpi 300` → 1816×1036 @300，`--4k --dpi 300` → 3840×2191 @300；7kW `good-plan.json --require-bom --4k --dpi 300` 11 页预览宽全为 3840（如 01_PFC 3840×1358）。`--dpi 601/700`、`--scale 0`、`--scale 2 --4k` 均报错退出。4K 与 2 倍图已抽看（波形、效率图、PCB 审板图）：坐标、字体与图例清晰无遮挡。
- **仍明确未验证的边界**：本机（Linux）没有 Altium Designer / PSIM / KiCad GUI，新参数仅作用于离线便携 PNG（不改原生导出）；Windows/macOS 结果以 CI 为准；Windows 真机字体下 `preflight` 的便携预览像素可能与 Linux 不同（与改动前相同）。

## v2.4.1 发布前修复复核（2027-01-01，Linux 本地门禁）

- **本地门禁全绿（Linux，Python 3.12.16，Node 22.11.0，ruff 0.17.8）**：`ruff format --check`（116 文件）、`ruff check`（0 告警）、`node --check bin/cli.mjs`、**`301` 项单元测试全部通过**（`296 ok / 5 skipped`：2 项因未装可选 `resvg-py`、3 项只在 Windows 上运行 `build.bat`/`run.bat`），11 份共享脚本三目录 SHA-256 逐字节一致、`kicad_ingest.py` 两处副本一致、`npm pack --dry-run` 144 文件（含 `.claude-plugin/plugin.json`）且无私有参考/字节码、`markdownlint-cli2` 33 个文件 0 问题。
- **安装器实测**：在带模拟 `~/.zcode` 的临时主目录下，`node bin/cli.mjs install --home …` 装出 `.agents/skills`、`.claude/skills`、`.zcode/skills` 3 个目录且 `passed: true`，随后 `check` 返回 0，`uninstall` 后技能目录已移除；修复前 `install` 不识别 `~/.zcode`，随后 `check` 会报 `未安装`。
- **样例与计算复核**：`good-plan.json` 预检 `ready_for_windows: true`，审图 `0 必改 / 0 建议`（172 器件 / 141 网 / 11 页），加 `--params params-7kw.json` 审 `faulty-plan.json` 得 `15 必改`；`pcb-good.json` 审板 `0 必改 / 0 建议`，`pcb-faulty.json` `11 必改 / 1 建议`；`charger-7kw-plan.json` `check_layout --strict` `0 error / 0 warning`、审模型 `0 必改`、`sweep --count 36` 输出 36 工况；计算书数值（`P_in,max=7289 W`、`L_pfc=70.4uH`、`C_bus=7×470uF`、`Lr1=16.6uH`、`Cr1=239nF`、`P_drv=0.18W`）经手工复核一致；合成方波/正弦波 DFT 校验 THDi 与基波 RMS 与解析值一致。
- **文档与截图复核**：AD/PSIM/PCB 便携渲染与审板预览图已逐张目视检查（文字无重叠、标题栏与图框完整、坐标轴与图例清晰）；三份 `SKILL.md` 命令示例统一为技能目录下 `python scripts/native_*.py`，`npx` 示例固定 `#v2.4.1`。
- **仍明确未在真机复验的边界**：本次全部验证在 Linux 完成，**Windows 桌面软件（Altium Designer 26.4.1 / PSIM 2026 / KiCad GUI）没有重新实机运行**；`ExportPcb.pas`/`ApplyPcbRules.pas`、`DEVICE_MOSFET1` 原生热模块、`kicad-cli` 原生 ERC/DRC 仍未实测；所有预检/审图/审板通过均不构成可投板或安规认证结论。

## v2.4.0 第五轮全仓深度审计与 AD26.4.1 真机复验

- **本地门禁全绿**：`ruff format --check`（115 文件）、`ruff check`（0 告警）、`node --check bin/cli.mjs`、**`278` 项单元测试全部通过**（`277 ok / 1 skipped`，含新增 `tests/test_audit_fixes_v240.py` 22 项回归测试）、11 份共享脚本三目录 SHA-256 逐字节一致、`skills/ad-pcb/scripts/kicad_ingest.py` 与 `ad-schematic` 版本一致、`npm pack --dry-run` 143 文件白名单校验通过、`markdownlint-cli2` 33 个文件 0 问题、5 条 CI 预检命令全部通过、`RC_Filter.SchDoc` SHA-256 严格保持 `bd8a32b1df5075a3ebedfcc4c89ce5359bd79a0842b54bbfa27505f85180cedc`。
- **Altium Designer 26.4.1 真机复验（新版 `VerifyProject.pas` + `ExportProject.pas`，13 秒完成）**：
  - `create` 7kW 11 页层次工程：172 器件、47 唯一料号 BOM、`hierarchy_check: 0 error / 0 warning`；
  - `verify --expected`（修复 `messages.txt` 写入竞态与 `NetLines.Free` Use-After-Free）：**`errors: 0, warnings: 0, compile_return_true: true, topology.match: true`（579/579 引脚 0 漏 / 0 多 / 0 差异）**、`passed: true`；
  - `export-project`（移除器件循环 O(N²) 刷盘、过滤非 `SCH` 文档、移除 `On E:`）：**`sheet_count: 11, component_count: 172, net_count: 141, erc_count: 0, native_verified: true`**。
- **本轮仍明确未在真机验证项**：`ExportPcb.pas` 与 `ApplyPcbRules.pas` 尚未在真实客户 `.PcbDoc` 实测；PSIM `DEVICE_MOSFET1` 原生热模块与 `kicad-cli` 原生 ERC/DRC 仍未实测；`charger-7kw-plan.json` 为简化谐振级参考模型；所有编译/预检/审查通过均不构成可投板或安规认证结论。

## v2.3.0–v2.3.2 深度审计收口 / Audit Hardening

- **v2.3.0–v2.3.1**（用户提交并合入 `main`）：加固 PCB 安规几何（交叉线段、隔槽横切覆盖、Liang–Barsky Keepout、`AC_IN__SEC_HV`/`SEC_HV__PE`）、PnP CSV 多格式与编码、工程图风格白底 PCB/效率曲线渲染、CJK 字体回退、KiCad 0 网阻断、`PSIM` 零死区重叠检测、IntLib zlib 流解析、`ExportPcb.pas` 铜厚/原点行与 BOM `dnp`/重复位号校验，并在 `c5afe41` 使主 `checks` 8/8 绿灯。
- **v2.3.2**（本轮审计修复）：打通原理图 `_FRAC` 分数坐标全链路（`schdoc.py`/`tidy_wires.py`/`check_layout.py`/`design_ingest.py`，含负坐标朝零截断）、补全 `pcb_render.py` 非零板框原点、修复 `pcb_review.py` 旋转器件包围盒与孤立高压过孔隔槽检查、修复 `pcb_ingest.py` PnP 单元格显式 `mm` 被表头 `(mil)` 覆盖、保留 `ExportPcb.pas` `BOARD|` 小数精度并优先 `eTopLayer` 铜厚、打通 `dnp` 全链路规则一致（`design_ingest`/`review_engine`/`pcb_review`/`bom_export`）、统一 5 处版本号为 `2.3.2`、清理 `.gitignore` 残留；新增 `tests/test_audit_fixes_v232.py`。
- **仍未在真机验证项**：`ExportPcb.pas`（含新增 `LayerStack_V7`/`ORIGIN`/`COPPER` 逻辑）与 `ApplyPcbRules.pas` 尚未在真实客户 `.PcbDoc` 实测；PSIM `DEVICE_MOSFET1` 原生热模块及 `kicad-cli` 原生 ERC/DRC 仍未实测；所有审查/预检/编译通过均不构成可投板或安规认证结论。

## 待在 Windows 上复验 / Pending native re-check

1.3.0 的以下部分只在 Linux 上做了可移植测试：

| 改动 | 复验方法 | 要看什么 |
| --- | --- | --- |
| 构建包最后自动用 PSIM 打开模型；`open` 命令 | 双击 `build.bat`；`native_ad.py open X.PrjPcb` | PSIM、AD 窗口打开且已载入模型；设置 `PSIM_NO_OPEN` 时不打开 |
| 交接任务的 `forecast` 对照 | `handoff` → `run.bat` → `receive` | AD 预计与实际 warning 数一致；PSIM 离线预仿真与原生波形的最大偏差 |
| macOS 上用真 Times New Roman/Arial 的仿原生出图 | `render` 后与原生导出比较 | 尺寸相同，线条和文字对齐率不低于 Linux |
| `build.bat` 改走 `build` 命令 | 中文名称的构建包双击两次；再故意让一步失败 | 两次都通过且第二次沿用模型；失败时窗口停住、`build-report.json` 记下原因、模型仍被打开 |
| `run.bat` 先查依赖并可重跑 | 未装 Pillow 时双击；装好后再双击 | 启动软件前停下并提示安装命令；第二次通过，上次结果留在 `native-results.failed-1` |
