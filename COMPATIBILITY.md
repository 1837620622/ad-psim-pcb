# 兼容说明 / Compatibility

三项技能（`ad-schematic`、`ad-pcb`、`psim-simulation`）遵循 [Agent Skills 开放规范](https://agentskills.io/specification)：合法 YAML frontmatter、`name` 与目录名一致、`description <= 1024`、`compatibility <= 500`、正文 `< 500` 行，核心脚本只用 Python 3.10+ 标准库。

All three skills follow the Agent Skills specification and rely only on the Python 3.10+ standard library for core workflows (Pillow and resvg-py are optional PNG backends).

## 宿主与目录 / Hosts and directories

| 宿主 / Host | 用户级目录 / User directory | 安装器 Agent 名 |
| --- | --- | --- |
| Codex | `~/.agents/skills` | `universal` 或 `codex` |
| Gemini CLI | `~/.agents/skills`（或 `~/.gemini/skills`） | `universal` 或 `gemini` |
| GitHub Copilot | `~/.agents/skills`、`~/.copilot/skills`、`~/.claude/skills` | `universal` 或 `copilot` |
| Cursor | `~/.agents/skills`、`~/.cursor/skills`、`~/.claude/skills` | `universal` 或 `cursor` |
| OpenCode | `~/.agents/skills`、`~/.claude/skills`、`~/.config/opencode/skills` | `universal` 或 `opencode` |
| Claude Code | `~/.claude/skills`，或 `.claude-plugin/plugin.json` | `claude` |
| ZCode | `~/.zcode/skills` | `zcode` |
| 其他宿主 / Others | 由宿主决定 | 见下方手动加载 |

安装方式：`npx -y github:1837620622/ad-psim-pcb install`、`npx skills add 1837620622/ad-psim-pcb` 或 `python scripts/install_skills.py`。

## CLI-First 与可选 MCP

默认推荐**零常驻内存 CLI-First 模式**（执行即退出、无后台常驻进程、不占用额外上下文 token）：

- `npx -y github:1837620622/ad-psim-pcb ad <子命令>`
- `npx -y github:1837620622/ad-psim-pcb pcb <子命令>`
- `npx -y github:1837620622/ad-psim-pcb psim <子命令>`

对不支持技能目录但支持 MCP 的客户端，可按需启动 stdio MCP 服务器（支持全套件 48 个工具，或 `--ad-only` 19 / `--pcb-only` 7 / `--psim-only` 22 裁剪模式）：

`npx -y github:1837620622/ad-psim-pcb mcp [--ad-only | --pcb-only | --psim-only]`

## 手动加载 / Explicit loading

```text
Use the current repository as the skill-suite root.
For AD/KiCad schematics, read skills/ad-schematic/SKILL.md and references/drafting-rules.md.
For AD/KiCad PCBs, read skills/ad-pcb/SKILL.md and references/pcb-rules.md.
For PSIM simulation, read skills/psim-simulation/SKILL.md and references/drafting-rules.md.
Prefer stateless CLI-first commands; keep verification boundaries explicit.
```

## 操作系统 / Operating systems

规划、预检、生成 `.SchDoc`/`.PrjPcb`、KiCad 6–9 `.kicad_sch`/`.net`/`.kicad_pcb` 解析与 `.kicad_dru` 导出、12 维审板、审图、离线线性预仿真、热损计算、36 工况扫描、SVG/PNG 渲染与 XLSX/DOCX 报告在 Windows、macOS、Linux 均可运行。AD 编译出图与 PSIM 原生建模求解需在装有对应软件的 Windows 机器完成，支持 `handoff`/`receive` 跨系统校验交接。
