# AD-PSIM-PCB

本项目包含三项技能：`skills/ad-schematic`、`skills/ad-pcb`、`skills/psim-simulation`。处理相应任务时先读对应目录的 `SKILL.md` 及参考规则文档。默认优先使用零常驻内存 CLI-First 命令（`bin/cli.mjs` 的 `ad`/`pcb`/`psim` 子命令或直接运行 `scripts/native_*.py`）。

建模前须把排版预检修到 0 error；审图/审板通过不等于可直接制板。维护约定见 [AGENTS.md](AGENTS.md)，宿主与工具要求见 [COMPATIBILITY.md](COMPATIBILITY.md)。本项目采用专有商业授权（见 [LICENSE](LICENSE)），未经授权不得发布或重新许可第三方资料。
