# PersonaMag Format Specification (v1.0)

Status: **Draft 1.0**  
Schema: [`schema/persona.schema.json`](schema/persona.schema.json)

PersonaMag specifies a portable, file-based format for AI bot persona packs (**"rounds"**), a directory structure holding them (**"magazine"**), validation rules, and an atomic hot-swap contract. PersonaMag defines **only** the container format, loader, and switcher; it ships no persona content beyond a blank structural template.

---

## 1. Terminology

| Term | Meaning |
| --- | --- |
| **Round** (Persona Pack) | A self-contained directory or `.zip` archive containing a `persona.json` manifest, a system prompt file, and optional skills, avatar, and voice/style settings. |
| **Magazine** | A local directory containing one or more rounds (folders and/or `.zip` archives) plus PersonaMag's hidden active-state file(s). |
| **Slot** | Optional named bot slot inside a magazine (default: `default`). Enables multi-bot setups to share one magazine while holding independent active rounds. |
| **Bundle** (`PersonaBundle`) | The validated, bot-agnostic JSON/object payload emitted by the loader when a round is loaded or swapped in. |

---

## 2. File Layout

### 2.1 Folder Layout

A round folder MUST contain `persona.json` and the system prompt file (default `prompt.md`):

```text
my-round/
├── persona.json          # Required: manifest metadata & settings
├── prompt.md             # Required (or path declared in persona.json "prompt")
├── skills/               # Optional: skill / tool instruction files
│   ├── .gitkeep          # Hidden files (leading ".") are always ignored
│   └── example.md
└── avatar.png            # Optional: .png, .jpg, .jpeg, .webp, .gif, or .svg
```

### 2.2 Archive Layout (`.zip`)

A packaged round is a standard DEFLATE or STORE `.zip` archive. Two layouts are accepted:

1. **Flat root (preferred, produced by `personamag pack`)**:
   ```text
   persona.json
   prompt.md
   skills/...
   avatar.png
   ```
2. **Single top-level folder**:
   ```text
   my-round/persona.json
   my-round/prompt.md
   my-round/skills/...
   my-round/avatar.png
   ```

Archives containing `persona.json` at multiple depths, multiple competing manifests, or loose files outside a single top-level folder MUST be rejected.

### 2.3 Magazine Directory Layout

```text
magazine/
├── .active.json          # Managed automatically (slot: "default")
├── .active.<slot>.json   # Managed automatically for named slots (optional)
├── round-a/              # Folder round
└── round-b-1.0.0.zip     # Zipped round
```

---

## 3. Manifest Format (`persona.json`)

`persona.json` MUST be a valid UTF-8 JSON object conforming to [`schema/persona.schema.json`](schema/persona.schema.json). Unknown top-level keys are **rejected** (`additionalProperties: false`) to catch typos early. Put custom extensions inside `metadata`, `voice.extra`, or `style.extra`.

### 3.1 Required Fields

| Field | Type | Constraints | Description |
| --- | --- | --- | --- |
| `name` | `string` | 1–100 chars, contains non-whitespace | Display name of the round. |
| `version` | `string` | Strict SemVer 2.0.0 | Round version (e.g. `0.1.0`, `1.2.3-rc.1+build.4`). |
| `author` | `string` | 1–120 chars, contains non-whitespace | Author or maintainer name. |
| `description` | `string` | 1–500 chars, contains non-whitespace | Brief description of the round's purpose. |
| `tags` | `string[]` | 0–32 unique items, 1–40 chars each, `^[a-zA-Z0-9][a-zA-Z0-9_.-]*$` | Tags for organizing and filtering rounds. |

### 3.2 Optional Fields

| Field | Type | Default | Description |
| --- | --- | --- | --- |
| `schema_version` | `string` | `"1.0"` | Specification version. Must equal `"1.0"`. |
| `id` | `string` | slugified `name` | Stable lowercase slug (`^[a-z0-9](?:[a-z0-9_-]{0,62}[a-z0-9])?$`) used for switching and filenames. |
| `prompt` | `string` | `"prompt.md"` | Safe relative path to the UTF-8 system prompt file inside the pack. |
| `skills` | `string[]` | auto-discover `skills/` | Explicit list of up to 64 unique safe relative paths to UTF-8 skill files. If omitted, non-hidden regular files inside `skills/` are discovered in sorted order. If set to `[]`, no skills are loaded. |
| `avatar` | `string \| null` | `null` | Safe relative path to an avatar image (`.png`, `.jpg`, `.jpeg`, `.webp`, `.gif`, `.svg`). |
| `voice` | `object \| null` | `null` | Optional TTS/voice configuration (see §3.3). |
| `style` | `object \| null` | `null` | Optional response style & LLM sampling hints (see §3.4). |
| `metadata` | `object` | `{}` | Arbitrary user- or framework-defined metadata. |

### 3.3 `voice` Object (optional)

Unknown keys inside `voice` are rejected; put provider-specific fields under `voice.extra`.

| Key | Type | Constraints |
| --- | --- | --- |
| `provider` | `string \| null` | Max 80 chars |
| `voice_id` | `string \| null` | Max 120 chars |
| `language` | `string \| null` | Max 32 chars (e.g. BCP-47 tag `"en"`, `"zh-CN"`) |
| `speed` | `number \| null` | `0 < speed <= 4` |
| `pitch` | `number \| null` | `0 < pitch <= 4` |
| `stability` | `number \| null` | `0 <= stability <= 1` |
| `similarity` | `number \| null` | `0 <= similarity <= 1` |
| `extra` | `object` | Arbitrary key-value pairs |

### 3.4 `style` Object (optional)

Unknown keys inside `style` are rejected; put framework-specific fields under `style.extra`.

| Key | Type | Constraints |
| --- | --- | --- |
| `tone` | `string \| null` | Max 120 chars |
| `verbosity` | `string \| null` | `"concise"`, `"balanced"`, `"detailed"`, or `null` |
| `formatting` | `string \| null` | `"plain"`, `"markdown"`, `"json"`, `"custom"`, or `null` |
| `language` | `string \| null` | Max 32 chars |
| `temperature` | `number \| null` | `0 <= temperature <= 2` |
| `top_p` | `number \| null` | `0 <= top_p <= 1` |
| `max_tokens` | `integer \| null` | `>= 1` |
| `extra` | `object` | Arbitrary key-value pairs |

---

## 4. Versioning Rules

### 4.1 Pack Version (`version`)

Rounds MUST use [Semantic Versioning 2.0.0](https://semver.org/): `MAJOR.MINOR.PATCH[-prerelease][+build]`.

- **PATCH** (`1.0.1`): Typo fixes, wording tweaks, metadata corrections with no behavioral shift.
- **MINOR** (`1.1.0`): Backwards-compatible prompt refinements, added optional skills, avatar updates, or style/voice tuning.
- **MAJOR** (`2.0.0`): Fundamental persona role/behavior changes or breaking skill interface changes.

### 4.2 Manifest Spec Version (`schema_version`)

- Currently `"1.0"`.
- A v1.0 loader MUST reject unknown `schema_version` values (e.g. `"2.0"`).
- Future additive changes within `1.x` keep existing v1.0 manifests valid.

---

## 5. Validation Rules

A conforming validator MUST collect and report clear, specific error messages (referencing field names or paths) and reject a pack if ANY rule fails:

### 5.1 Manifest & Schema Rules
1. `persona.json` exists and is readable UTF-8 JSON.
2. Root value is a JSON object (not an array, string, number, boolean, or null).
3. All required fields (`name`, `version`, `author`, `description`, `tags`) are present.
4. No unknown keys exist on the root object, `voice`, or `style`.
5. Field types, enums, numeric ranges, string lengths, regex patterns, and array uniqueness match `schema/persona.schema.json`.
6. Booleans are NEVER accepted as numbers or integers (`true != 1`).
7. If `id` is omitted, slugifying `name` MUST produce a valid non-empty slug.

### 5.2 Content & Asset Rules
1. The system prompt file exists inside the pack, is a regular file, decodes as UTF-8, and is non-empty after stripping whitespace.
2. Every file listed in `skills` exists inside the pack, is a regular file, and decodes as UTF-8.
3. If `skills` is omitted and a `skills/` directory exists, every non-hidden regular file under `skills/` must decode as UTF-8.
4. If `avatar` is a non-null string, it must have an allowed image extension (`.png`, `.jpg`, `.jpeg`, `.webp`, `.gif`, `.svg`), exist inside the pack, be a regular file, and be non-empty (`> 0` bytes).
5. Note on `skills/.gitkeep` and dotfiles: files or directories whose name starts with `.` are ignored during auto-discovery and packing.

### 5.3 Path & Archive Security Rules
1. All declared relative paths (`prompt`, `skills[]`, `avatar`) MUST be relative POSIX paths: no leading `/`, no backslashes `\`, no NUL bytes, no `..` path segments, no `//` empty segments, and no Windows drive prefixes (e.g. `C:`).
2. In folder packs, resolved file paths MUST remain strictly inside the pack root directory (no escaping symlinks).
3. In `.zip` packs:
   - The archive MUST be a valid zip file.
   - Zip-slip entries (absolute paths, `..`, backslashes, NUL bytes) are rejected.
   - Symlink entries (Unix mode `0o120000`) are rejected.
   - Duplicate normalized archive paths are rejected.
   - Default safety limits apply: max **500** files, max **50 MiB** total uncompressed size, max **10 MiB** per text file (prompt/skill), max **10 MiB** for avatar, max **1 MiB** for `persona.json`.

### 5.4 Exit Codes (CLI)
- `0`: Success / pack is valid.
- `1`: Validation failed, pack not found, malformed state, or operation error.

---

## 6. Hot-Swap & State Contract

To switch personas instantaneously without restarting a host bot or risking partial state:

1. **Validate first**: Load and validate the target round completely into memory. If validation fails, abort and leave the currently active round untouched.
2. **Unload current**: Record and detach the currently active round (if any).
3. **Commit swap atomically**:
   - In-memory loaders swap the active `PersonaBundle` reference under a lock.
   - File-based CLI state writes `.active.json` (or `.active.<slot>.json`) via a temporary file in the magazine directory followed by atomic `os.replace()`.
4. **Confirm active**: Return/emit the unloaded round info (if any), the newly active round info, the loaded `PersonaBundle`, and swap duration in milliseconds.

### State File Schema (`.active.json`)

```json
{
  "slot": "default",
  "id": "template-round",
  "name": "Template Round",
  "version": "0.1.0",
  "source": "template-round",
  "source_type": "folder",
  "checksum": "sha256:...",
  "loaded_at": "2026-12-24T19:35:00Z",
  "previous": null
}
```

When `source` points to an item inside the magazine directory, it is stored relative to the magazine root. When loaded from an external path, the resolved absolute path is stored.

---

## 7. Loaded Bundle Contract (`PersonaBundle`)

Any bot framework consumes the JSON object emitted by `load`, `switch`, or `current --json`:

```json
{
  "schema_version": "1.0",
  "id": "template-round",
  "name": "Template Round",
  "version": "0.1.0",
  "author": "Your Name",
  "description": "Empty persona template. Replace these values with your own persona metadata.",
  "tags": ["template"],
  "system_prompt": "...",
  "prompt_file": "prompt.md",
  "skills": [
    {
      "name": "example_skill",
      "path": "skills/example_skill.md",
      "content": "...",
      "content_type": "text/markdown"
    }
  ],
  "avatar": null,
  "voice": {
    "provider": null,
    "voice_id": null,
    "language": "en",
    "speed": 1.0,
    "pitch": 1.0
  },
  "style": {
    "tone": null,
    "verbosity": "balanced",
    "formatting": "markdown",
    "temperature": null,
    "top_p": null,
    "max_tokens": null
  },
  "metadata": {},
  "source": "/path/to/pack",
  "source_type": "folder",
  "checksum": "sha256:...",
  "loaded_at": "2026-12-24T19:35:00Z"
}
```

When an avatar is present, `avatar` contains:

```json
{
  "path": "avatar.png",
  "mime_type": "image/png",
  "size_bytes": 1234,
  "data_base64": null
}
```

`data_base64` is `null` by default to keep stdout and payloads lightweight; pass `include_avatar_bytes=True` (Python API) or `--include-avatar` (CLI) to embed base64 bytes.
