# PersonaMag

**A magazine system for AI bot personas — Python stdlib only, zero dependencies.**

[English](#english) | [中文](#中文)

---

<a id="english"></a>

## English

### Concept: Magazine vs Rounds

PersonaMag builds **only the magazine** (format, validator, loader, and hot-swapper). Users author their own persona **"rounds"** and load them — like a gun maker selling the firearm and magazine, not the ammunition.

- **Round (Persona Pack):** A portable folder or `.zip` archive holding `persona.json` (metadata, version, tags, optional voice/style settings), a system prompt file (`prompt.md`), optional skill files (`skills/`), and an optional avatar image.
- **Magazine:** A plain local directory containing one or more rounds (folders and/or `.zip` files) plus PersonaMag's hidden active-state file (`.active.json`). No database. No server.
- **Loader / Switcher:** Validates every round against the schema, outputs a bot-agnostic `PersonaBundle` (system prompt + skills + avatar metadata + voice/style settings), and **hot-swaps** the active persona instantly without restarting your bot:
  1. Validate and load the target round into memory first (if invalid, the active round stays untouched).
  2. Unload the current round.
  3. Atomically commit the new round as active (`os.replace` / lock-protected swap).
  4. Confirm the active persona.

> **No persona content is shipped** beyond the blank template at [`templates/persona-template/`](templates/persona-template/).

### Requirements

- Python **3.10+**
- **Zero pip dependencies** (uses Python standard library only)

### Quick Start

```bash
# 1. Validate the blank template round
python3 -m personamag validate templates/persona-template

# 2. Create a local magazine and copy the template into it
mkdir -p magazine
cp -r templates/persona-template magazine/template-round

# 3. List rounds in the magazine
python3 -m personamag list --mag magazine

# 4. Load the round into the active slot
python3 -m personamag load template-round --mag magazine

# 5. Inspect the currently active persona (add --json for full PersonaBundle)
python3 -m personamag current --mag magazine
python3 -m personamag current --mag magazine --json

# 6. Pack the folder into a deterministic .zip archive
python3 -m personamag pack magazine/template-round -o template-round-0.1.0.zip

# 7. Unpack a .zip round safely into a directory
python3 -m personamag unpack template-round-0.1.0.zip -o /tmp/unpacked-round
```

### How to Make Your Own Round

1. Copy the blank template:
   ```bash
   cp -r templates/persona-template magazine/my-round
   ```
2. Edit `magazine/my-round/persona.json`:
   - Required: `name`, `version` (SemVer 2.0.0), `author`, `description`, `tags`
   - Optional: `schema_version` (`"1.0"`), `id`, `prompt` (defaults to `prompt.md`), `skills`, `avatar`, `voice`, `style`, `metadata`
3. Replace `magazine/my-round/prompt.md` with your own system prompt.
4. Optionally add skill files under `skills/` (e.g., `skills/notes.md`). If you omit `"skills"` in `persona.json`, non-hidden files under `skills/` are auto-discovered; if `"skills"` is explicitly listed, only those files are loaded.
5. Optionally add an avatar image (`.png`, `.jpg`, `.jpeg`, `.webp`, `.gif`, `.svg`) and set `"avatar": "avatar.png"`.
6. Validate and optionally pack:
   ```bash
   python3 -m personamag validate magazine/my-round
   python3 -m personamag pack magazine/my-round
   ```

See [`SPEC.md`](SPEC.md) for the complete specification and [`schema/persona.schema.json`](schema/persona.schema.json) for the Draft 2020-12 JSON Schema.

### How to Switch (Instant Hot-Swap)

```bash
# Switch by round ID in the magazine
python3 -m personamag switch my-round --mag magazine

# Switch directly to a .zip archive or folder path
python3 -m personamag switch ./template-round-0.1.0.zip --mag magazine

# Emit full JSON payload (unloaded, active, elapsed_ms, bundle) for bots/scripts
python3 -m personamag switch my-round --mag magazine --json

# Multi-bot: use independent named slots in the same magazine
python3 -m personamag load round-a --mag magazine --slot bot-1
python3 -m personamag load round-b --mag magazine --slot bot-2
python3 -m personamag switch round-c --mag magazine --slot bot-1
```

In Python:

```python
from personamag import Magazine

mag = Magazine("magazine")
swap = mag.switch("my-round")
bundle = swap.active  # PersonaBundle (bot-agnostic)

system_prompt = bundle.render_system_prompt(include_skills=True)
settings = {"style": bundle.style, "voice": bundle.voice}
```

### CLI Reference

| Command | Purpose |
| --- | --- |
| `list [--mag DIR] [--slot SLOT] [--json]` | List all folders and `.zip` rounds in the magazine, marking active (`*`) and invalid (`!`) entries. |
| `load <target> [--mag DIR] [--slot SLOT] [--include-avatar] [--json]` | Validate, load, and activate a round by ID or path. |
| `switch <target> [--mag DIR] [--slot SLOT] [--include-avatar] [--json]` | Atomically hot-swap: validate next, unload current, activate next, confirm. |
| `current [--mag DIR] [--slot SLOT] [--bundle] [--include-avatar] [--json]` | Show the active round (use `--bundle` or `--json` for full `PersonaBundle`). |
| `validate <path> [--json]` | Strictly validate a round folder or `.zip` archive (exit `0` valid, `1` invalid). |
| `pack <folder> [-o FILE] [--force] [--json]` | Validate and package a folder into a deterministic flat-root `.zip` archive. |
| `unpack <zip> [-o DIR] [--force] [--json]` | Safely validate and extract a `.zip` round (zip-slip and symlink protected). |

### Bot Adapter Examples

- [`examples/generic_chatbot.py`](examples/generic_chatbot.py) — Single-bot chat adapter turning a `PersonaBundle` into generic LLM request payloads with mid-session hot-swap.
- [`examples/multi_bot_grok_style.py`](examples/multi_bot_grok_style.py) — Grok-Bot-style multi-bot router with independent named slots sharing one magazine and safe rollback on invalid swaps.

Run them directly:

```bash
python3 examples/generic_chatbot.py
python3 examples/multi_bot_grok_style.py
```

### Running Tests

```bash
python3 -m unittest discover -s tests -v
```

### Repository Structure

```text
persona-mag/
├── LICENSE                       # MIT License
├── README.md                     # Bilingual documentation (EN / 中文)
├── SPEC.md                       # Format & hot-swap specification (v1.0)
├── schema/
│   └── persona.schema.json       # JSON Schema (Draft 2020-12)
├── personamag/                   # Stdlib-only Python package & CLI
│   ├── __init__.py
│   ├── __main__.py
│   ├── cli.py
│   ├── loader.py
│   ├── packer.py
│   └── validator.py
├── templates/
│   └── persona-template/         # Blank template round (no persona content)
├── examples/
│   ├── generic_chatbot.py        # Generic single-bot adapter
│   └── multi_bot_grok_style.py   # Multi-bot (Grok-Bot-style) adapter
└── tests/
    └── test_personamag.py        # Unit & CLI tests (stdlib unittest)
```

### FAQ

**Why doesn't PersonaMag include ready-made personas?**  
Because PersonaMag is strictly the magazine, loader, and switcher. Users bring and own their own persona rounds (prompts, skills, voice profiles, and avatars).

**What happens if I switch to a broken or malformed round?**  
PersonaMag validates and loads the target round *before* unloading the active one. If validation fails, the switch aborts with clear error messages and your current persona stays active.

**Do I need to restart my bot after switching via CLI?**  
No. Calling `mag.current()` checks the small `.active.json` state file (written atomically via `os.replace`) and reloads in memory only when the active round or checksum changes.

**Should I use folders or `.zip` archives?**  
Use folders while editing and iterating; use `personamag pack` to create deterministic `.zip` archives for sharing, versioning, and backups. Both work identically inside a magazine.

**Is `.zip` extraction safe?**  
Yes. `ZipPackReader` and `unpack` reject path traversal (`..`), absolute paths, backslashes, Windows drive prefixes, symlinks, duplicate paths, multiple competing manifests, excessive file counts (500), and excessive uncompressed sizes (50 MiB).

**Is this tied to a specific AI model or bot framework?**  
No. The output is a plain `PersonaBundle` JSON object (`system_prompt`, `skills`, `avatar`, `voice`, `style`, `metadata`) that works with any LLM API or bot framework.

### License

[MIT](LICENSE)

---

<a id="中文"></a>

## 中文

### 核心概念：弹匣 vs 子弹（PersonaMag vs Round）

PersonaMag **只做弹匣**（格式规范、校验器、加载器、热切换器），不内置任何具体人设。用户自己制作人设“子弹（Round）”，装入弹匣即可使用——就像枪厂只卖枪和弹匣，不卖子弹。

- **Round（人设包 / 子弹）：** 一个独立的文件夹或 `.zip` 压缩包，包含 `persona.json`（元数据、版本、标签、可选语音/风格设置）、系统提示词文件（默认 `prompt.md`）、可选技能文件（`skills/`）和可选头像图片。
- **Magazine（弹匣）：** 一个普通的本地目录，用来存放多个 Round（文件夹和/或 `.zip`），并由 PersonaMag 自动维护隐藏状态文件（`.active.json`）。无需数据库，无需服务端。
- **Loader / Switcher（加载器 / 切换器）：** 对人设包做严格 Schema 与安全校验，输出框架无关的 `PersonaBundle`（系统提示词 + 技能 + 头像元数据 + 语音/风格设置），并在**不重启 Bot** 的前提下完成瞬时热切换：
  1. 先校验并预加载目标人设到内存（失败则保留当前人设不动）；
  2. 卸载当前人设；
  3. 原子化提交新的人设状态（`os.replace` / 线程锁保护）；
  4. 确认并输出当前激活人设。

> **本仓库不包含任何人设内容**，仅提供 [`templates/persona-template/`](templates/persona-template/) 空白模板供用户复制修改。

### 环境要求

- Python **3.10+**
- **零第三方依赖**（仅使用 Python 标准库）

### 快速开始

```bash
# 1. 校验空白模板
python3 -m personamag validate templates/persona-template

# 2. 创建本地弹匣目录并复制模板
mkdir -p magazine
cp -r templates/persona-template magazine/template-round

# 3. 查看弹匣内所有人设包
python3 -m personamag list --mag magazine

# 4. 加载并激活人设包
python3 -m personamag load template-round --mag magazine

# 5. 查看当前激活人设（加 --json 输出完整 PersonaBundle）
python3 -m personamag current --mag magazine
python3 -m personamag current --mag magazine --json

# 6. 将文件夹打包为确定性的 .zip 人设包
python3 -m personamag pack magazine/template-round -o template-round-0.1.0.zip

# 7. 安全解包 .zip 人设包到目录
python3 -m personamag unpack template-round-0.1.0.zip -o /tmp/unpacked-round
```

### 如何制作自己的人设包（Round）

1. 复制空白模板：
   ```bash
   cp -r templates/persona-template magazine/my-round
   ```
2. 编辑 `magazine/my-round/persona.json`：
   - 必填：`name`、`version`（SemVer 2.0.0）、`author`、`description`、`tags`
   - 可选：`schema_version`（`"1.0"`）、`id`、`prompt`（默认 `prompt.md`）、`skills`、`avatar`、`voice`、`style`、`metadata`
3. 将 `magazine/my-round/prompt.md` 替换为你自己的系统提示词。
4. 可选：在 `skills/` 下添加技能文件（如 `skills/notes.md`）。若省略 `skills` 字段，将自动发现 `skills/` 下非隐藏文件；若显式填写 `skills` 数组，则仅加载列出的文件。
5. 可选：放入头像图片（`.png`、`.jpg`、`.jpeg`、`.webp`、`.gif`、`.svg`）并在 `persona.json` 中设置 `"avatar": "avatar.png"`。
6. 校验并按需打包：
   ```bash
   python3 -m personamag validate magazine/my-round
   python3 -m personamag pack magazine/my-round
   ```

完整规范见 [`SPEC.md`](SPEC.md)，JSON Schema（Draft 2020-12）见 [`schema/persona.schema.json`](schema/persona.schema.json)。

### 如何热切换人设（Switch）

```bash
# 通过弹匣内的 ID 切换
python3 -m personamag switch my-round --mag magazine

# 直接切换到指定的 .zip 包或文件夹路径
python3 -m personamag switch ./template-round-0.1.0.zip --mag magazine

# 输出完整 JSON（含 unloaded、active、elapsed_ms、bundle）供 Bot 消费
python3 -m personamag switch my-round --mag magazine --json

# 多 Bot 场景：同一弹匣内使用独立命名槽位（slot）
python3 -m personamag load round-a --mag magazine --slot bot-1
python3 -m personamag load round-b --mag magazine --slot bot-2
python3 -m personamag switch round-c --mag magazine --slot bot-1
```

在 Python 中调用：

```python
from personamag import Magazine

mag = Magazine("magazine")
swap = mag.switch("my-round")
bundle = swap.active  # 与具体框架解耦的 PersonaBundle

system_prompt = bundle.render_system_prompt(include_skills=True)
settings = {"style": bundle.style, "voice": bundle.voice}
```

### CLI 命令一览

| 命令 | 说明 |
| --- | --- |
| `list [--mag DIR] [--slot SLOT] [--json]` | 列出弹匣中的文件夹与 `.zip` 人设包，标出激活项（`*`）与损坏项（`!`）。 |
| `load <target> [--mag DIR] [--slot SLOT] [--include-avatar] [--json]` | 校验、加载并激活指定路径或 ID 的人设包。 |
| `switch <target> [--mag DIR] [--slot SLOT] [--include-avatar] [--json]` | 原子热切换：先校验新包，再卸载旧包、激活新包并确认。 |
| `current [--mag DIR] [--slot SLOT] [--bundle] [--include-avatar] [--json]` | 查看当前激活人设（`--bundle` 或 `--json` 输出完整 `PersonaBundle`）。 |
| `validate <path> [--json]` | 严格校验人设包文件夹或 `.zip`（通过返回 `0`，失败返回 `1`）。 |
| `pack <folder> [-o FILE] [--force] [--json]` | 先校验再打包为确定性的扁平根目录 `.zip` 文件。 |
| `unpack <zip> [-o DIR] [--force] [--json]` | 安全校验并解包 `.zip`（防 Zip-Slip、符号链接及解压炸弹）。 |

### Bot 适配器示例

- [`examples/generic_chatbot.py`](examples/generic_chatbot.py) — 通用单 Bot 适配器，演示如何将 `PersonaBundle` 转为标准 LLM 请求并在对话中途热切换。
- [`examples/multi_bot_grok_style.py`](examples/multi_bot_grok_style.py) — 类 Grok Bot 多 Bot 路由器，多个命名槽位共享同一个弹匣目录，切换损坏人设包时安全回滚。

直接运行：

```bash
python3 examples/generic_chatbot.py
python3 examples/multi_bot_grok_style.py
```

### 运行测试

```bash
python3 -m unittest discover -s tests -v
```

### 常见问题（FAQ）

**为什么不附带现成人设？**  
PersonaMag 只负责弹匣、加载器与热切换协议。所有人设（提示词、技能、音色、头像）均由用户自行创作与拥有。

**切换到损坏或格式错误的人设包会怎样？**  
PersonaMag 会先完整校验并加载目标包，再卸载当前人设。一旦校验失败，切换会立即中止并返回明确错误信息，原有激活人设不受影响。

**通过 CLI 切换后需要重启 Bot 吗？**  
不需要。`mag.current()` 会检查原子写入的 `.active.json` 状态文件，仅当激活源或校验和发生变化时才会热重载。

**用文件夹还是 `.zip`？**  
开发编辑时推荐用文件夹；分发、版本存档或备份时使用 `personamag pack` 打成确定性 `.zip`。两者在弹匣中完全兼容。

**`.zip` 解包是否安全？**  
是。加载与解包阶段都会拒绝路径穿越（`..`）、绝对路径、反斜杠、Windows 盘符、符号链接、重复路径、多份 `persona.json`、超文件数限制（500 个）与超解压体积限制（50 MiB）。

**是否绑定某个模型或 Bot 框架？**  
不绑定。输出是纯 JSON 兼容的 `PersonaBundle`（`system_prompt`、`skills`、`avatar`、`voice`、`style`、`metadata`），任何 LLM 接口或 Bot 框架都可以直接消费。

### 开源协议

[MIT](LICENSE)
