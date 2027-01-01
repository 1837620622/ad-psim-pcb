# AD-PSIM-PCB

把自然语言需求或他人工程做成工业级可编辑的 Altium Designer / KiCad 原理图、高压电源 PCB 规划与 12 维审板报告、以及经 PSIM 2026 标定的真实仿真模型。

- AD / KiCad 原理图任务先读 `skills/ad-schematic/SKILL.md` 及 `references/drafting-rules.md`；
- AD / KiCad PCB 任务先读 `skills/ad-pcb/SKILL.md` 及 `references/pcb-rules.md`；
- PSIM 仿真任务先读 `skills/psim-simulation/SKILL.md` 及 `references/drafting-rules.md`。

## 维护约定

- 每个技能目录自成一体：脚本只引用同目录模块，复制到任何 Agent 技能目录都能独立运行。
- 三项技能共用的 12 个脚本（`canvas.py`、`font_support.py`、`capture.py`、`deliver.py`、`mcp_server.py`、`review_emf_text.py`、`compare_results.py`、`native_job.py`、`native_discovery.py`、`office_export.py`、`params_sync.py`、`reference_designs.py`）在三个 `scripts/` 目录各存一份完全相同的副本；改一处必须同步另外两处，测试会校验三方逐字节一致。
- 内置中文字体只有一份：`skills/ad-schematic/assets/fonts/SourceHanSansSC-Regular.otf`（思源黑体简体 Regular，SIL OFL 1.1）与同目录 `LICENSE.txt`、`README.md`，已在 `package.json` 的 `files` 中按 `skills/*/assets/fonts/*` 打包；不要再在三个技能目录各放一份。`font_support.py` 从本技能目录及同级 `ad-schematic`/`ad-pcb`/`psim-simulation` 的 `assets/fonts/` 查找它。
- 默认优先无状态 CLI-First 调用（`npx -y github:1837620622/ad-psim-pcb ad|pcb|psim ...`），MCP 仅作可选按需启动。
- 脚本核心只用 Python 3.10+ 标准库；Pillow 与 resvg-py 为可选图像后端。提交前运行：

```bash
python -m ruff format skills scripts tests
python -m ruff check skills scripts tests
python -m unittest discover -s tests -v
node --check bin/cli.mjs
npx --yes markdownlint-cli2 "**/*.md"
```

- 保持 `RC_Filter.SchDoc` 生成 SHA-256 固定为 `bd8a32b1df5075a3ebedfcc4c89ce5359bd79a0842b54bbfa27505f85180cedc`。
- 严禁修改 `LICENSE`、`THIRD_PARTY_NOTICES.md`、`skills/*/LICENSE`、`skills/*/THIRD_PARTY_NOTICES.md`；内置的第三方组件（如字体）必须在 `THIRD_PARTY_NOTICES.md` 与 `skills/*/THIRD_PARTY_NOTICES.md` 中登记：只允许追加条目，或更正与仓库实际内容相矛盾的陈述，不得删改既有许可文本；未在原生环境实测的功能须在 `docs/VALIDATION.md` 如实标注未验证。
- `README.md` 与 `README.en.md` 保持一致；文档用 UTF-8，不夸大自动化程度，不暗示厂商背书，不写“编译/审图/审板通过即可直接制板”。

## 发布与资料

用户的原始工程、scratch 临时输出和本机参考副本不进 Git。发布新版本时同步更新 `package.json`、`.claude-plugin/plugin.json`、三份 `skills/*/scripts/mcp_server.py` 的版本号，并在 `CHANGELOG.md` 写明精确的 `## <版本号>` 一节。本项目为专有商业授权，见 `LICENSE`。
