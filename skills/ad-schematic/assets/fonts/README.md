# 内置字体（Source Han Sans SC / 思源黑体简体）

本目录存放三个技能共用的唯一一份字体文件。`skills/*/scripts/font_support.py` 按「本技能 `assets/fonts/` →
同级 `ad-schematic` / `ad-pcb` / `psim-simulation` 的 `assets/fonts/`」查找它；没有安装任何中文字体的机器上，
Pillow 路径（`pil_font`、`Raster`、仿原生 `Gdi`、PCB 审板预览、效率曲线、波形图）和 resvg 后端都优先使用它出图，
系统字体只作为后备。SVG 文本仍由查看器按 `font-family` 回退链加载字体，不内嵌字形。

| 项目 | 内容 |
| --- | --- |
| 字体 | Source Han Sans SC Regular（简体中文黑体，含拉丁字形） |
| 文件 | `SourceHanSansSC-Regular.otf`（OpenType/CFF，16,529,832 字节 ≈ 15.8 MiB） |
| 字体内部家族名 | `Source Han Sans SC`（style `Regular`，65,535 字形，字符表 44,853 个码位） |
| 许可 | SIL Open Font License 1.1，全文见同目录 [`LICENSE.txt`](LICENSE.txt)（4,463 字节） |
| 上游仓库 | <https://github.com/adobe-fonts/source-han-sans> |
| 发布版本 | Release tag **2.005R**（2025-06-18），资产 `09_SourceHanSansSC.zip`（95,177,106 字节） |
| 官方 SHA-256（Release 资产） | `ef7364f7ac2564be1ae9c1d74276de2653fe38b73449070398c4fc0b7e032ff1`（与 GitHub Releases API 的 asset digest 一致） |
| 包内路径 | `OTF/SimplifiedChinese/SourceHanSansSC-Regular.otf` |
| 字体文件 SHA-256 | `f1d8611151880c6c336aabeac4640ef434fa13cbfbf1ffe82d0a71b2a5637256` |
| 许可文件 SHA-256 | `fcac737e761ec63dbfbdce11030a1780161920d80315edba9c8beff1c2bac5a2` |

## 覆盖范围（`tests/test_audit_fixes_v260.py` 断言）

- GB2312 全部汉字 **6763 / 6763** 覆盖（一级字 3755 / 3755、二级字 3008 / 3008）；
- ASCII 可打印字符 95 / 95，常用标点与符号 `− – — ± × ÷ ≥ ≤ ° ％ ‰ · … “ ” ‘ ’ （ ） 【 】 《 》 、 。 ， ； ： ？ ！ ￥ √ ✓ ｜ η Ω μ` 全覆盖；
- 三个技能目录下全部内置文案（脚本、模板、参考文档、JSON 样例里的 CJK 字符）**1124 个不同 CJK 字符、去重后 1249 个不同字符，缺字 0**。

## 体积代价

- 仓库工作区只放这一份：`SourceHanSansSC-Regular.otf` 16,529,832 字节 + 许可与说明约 8 KB；
- npm 包（`npm pack`）随 `skills/*/assets/fonts/*` 白名单收录该字体与许可证：包成员 144 → 150 个，压缩后约 1.15 MB → 约 14.96 MB（+13.8 MB / 13.2 MiB），解压后约 3.21 MB → 约 19.79 MB（+16.6 MB）；字节数随 npm 版本与打包时间略有浮动（v2.5.1 为 144 个成员、约 1.15 MB / 约 3.21 MB；tag v2.6.0 实测 150 个成员、压缩后 14,960,571 字节、解压后 19,792,122 字节）；
- 只内置 Regular 一个字重（标题用字号和字重区分，不靠粗体），中西文同一字体、同一基线。

## 运行时行为

- `canvas.pil_font`、`canvas.Raster.font`、`canvas._find_faces`（仿原生 `Gdi` 的 `cjk` 字面）在文本含 CJK 字符时先加载内置字体，加载失败才走原有系统字体候选链；纯拉丁文本保持原有 Arial / Liberation / Times / DejaVu 回退顺序，避免改变既有英文渲染结果。
- `waveforms.py` 的中文信号名与标题、`sweep.py` 的中文标题/图例、`pcb_render.py` 的中文标题栏都走内置字体。
- 逐字符缺字检查用 Pillow 字形掩码与 `.notdef` 对照（不需要 fontTools）：缺字写到 stderr（`字体缺少以下字形，这些字符无法渲染: …`，同一缺字每进程只报一次），并在命令的 JSON 输出里给出 `glyph_coverage`（`bundled_font`、`font_source`、`missing_chars`、`missing_count`，缺字时另含 `warning`）。
- SVG 导出的 `font-family` 回退链已含 `Source Han Sans SC` 与各平台中文字体，文字由查看器渲染；SVG 不做缺字检查。
