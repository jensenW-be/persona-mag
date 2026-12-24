"""Stdlib-only validator and safe pack reader for PersonaMag v1.0."""

from __future__ import annotations

import hashlib
import json
import math
import mimetypes
import posixpath
import re
import stat
import zipfile
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

SCHEMA_VERSION = "1.0"

MANIFEST_FILENAME = "persona.json"
DEFAULT_PROMPT_FILENAME = "prompt.md"
SKILLS_DIRNAME = "skills"

MAX_ZIP_FILES = 500
MAX_TOTAL_BYTES = 50 * 1024 * 1024  # 50 MiB
MAX_MANIFEST_BYTES = 1 * 1024 * 1024  # 1 MiB
MAX_TEXT_FILE_BYTES = 10 * 1024 * 1024  # 10 MiB
MAX_AVATAR_BYTES = 10 * 1024 * 1024  # 10 MiB

IGNORED_NAMES = frozenset({"__pycache__", ".DS_Store", "Thumbs.db"})

ROOT_REQUIRED_FIELDS = ("name", "version", "author", "description", "tags")
ROOT_ALLOWED_FIELDS = frozenset(
    {
        "schema_version",
        "id",
        "name",
        "version",
        "author",
        "description",
        "tags",
        "prompt",
        "skills",
        "avatar",
        "voice",
        "style",
        "metadata",
    }
)
VOICE_ALLOWED_FIELDS = frozenset(
    {"provider", "voice_id", "language", "speed", "pitch", "stability", "similarity", "extra"}
)
STYLE_ALLOWED_FIELDS = frozenset(
    {"tone", "verbosity", "formatting", "language", "temperature", "top_p", "max_tokens", "extra"}
)
ALLOWED_VERBOSITY = frozenset({"concise", "balanced", "detailed"})
ALLOWED_FORMATTING = frozenset({"plain", "markdown", "json", "custom"})
ALLOWED_AVATAR_EXTENSIONS = frozenset({".png", ".jpg", ".jpeg", ".webp", ".gif", ".svg"})
AVATAR_MIME_TYPES = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".gif": "image/gif",
    ".svg": "image/svg+xml",
}

ID_RE = re.compile(r"^[a-z0-9](?:[a-z0-9_-]{0,62}[a-z0-9])?$")
SEMVER_RE = re.compile(
    r"^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)"
    r"(?:-((?:0|[1-9][0-9]*|[0-9]*[a-zA-Z-][0-9a-zA-Z-]*)"
    r"(?:\.(?:0|[1-9][0-9]*|[0-9]*[a-zA-Z-][0-9a-zA-Z-]*))*))?"
    r"(?:\+([0-9a-zA-Z-]+(?:\.[0-9a-zA-Z-]+)*))?$"
)
TAG_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9_.-]*$")
DRIVE_PREFIX_RE = re.compile(r"^[a-zA-Z]:")


class PersonaValidationError(ValueError):
    """Raised when a persona pack fails schema or safety validation."""

    def __init__(self, errors: list[str], source: str | None = None) -> None:
        self.errors = list(errors)
        self.source = source
        header = f"Invalid persona pack ({source})" if source else "Invalid persona pack"
        detail = "\n".join(f"  - {err}" for err in self.errors)
        super().__init__(f"{header}:\n{detail}")


@dataclass
class ValidationResult:
    """Structured result returned by :func:`validate_pack`."""

    valid: bool
    source: str
    source_type: str | None = None
    errors: list[str] = field(default_factory=list)
    manifest: dict[str, Any] | None = None
    resolved_id: str | None = None
    prompt_path: str | None = None
    skill_paths: list[str] = field(default_factory=list)
    avatar_path: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "valid": self.valid,
            "source": self.source,
            "source_type": self.source_type,
            "id": self.resolved_id,
            "name": self.manifest.get("name") if self.manifest else None,
            "version": self.manifest.get("version") if self.manifest else None,
            "prompt": self.prompt_path,
            "skills": list(self.skill_paths),
            "avatar": self.avatar_path,
            "errors": list(self.errors),
        }


def slugify(value: str) -> str:
    """Convert a display name into a lowercase PersonaMag slug."""
    lowered = value.strip().lower()
    collapsed = re.sub(r"[^a-z0-9_-]+", "-", lowered)
    collapsed = re.sub(r"-{2,}", "-", collapsed).strip("-_")
    if len(collapsed) > 64:
        collapsed = collapsed[:64].rstrip("-_")
    return collapsed


def validate_slot(slot: str) -> str:
    """Validate a magazine slot identifier."""
    if not isinstance(slot, str) or not ID_RE.match(slot):
        raise ValueError(
            f"Invalid slot name {slot!r}: must match {ID_RE.pattern} (lowercase letters, digits, '-' or '_')."
        )
    return slot


def is_safe_relative_path(raw: str) -> tuple[bool, str | None]:
    """Check that *raw* is a safe POSIX relative path without traversal."""
    if not isinstance(raw, str) or not raw:
        return False, "must be a non-empty string"
    if "\x00" in raw:
        return False, "must not contain NUL bytes"
    if "\\" in raw:
        return False, "must use forward slashes ('/'), not backslashes"
    if raw.startswith("/"):
        return False, "must be a relative path (no leading '/')"
    if DRIVE_PREFIX_RE.match(raw):
        return False, "must not contain a drive prefix"
    if "//" in raw:
        return False, "must not contain empty path segments ('//')"
    if raw.endswith("/"):
        return False, "must refer to a file, not a directory (trailing '/')"
    parts = raw.split("/")
    if any(part == ".." for part in parts):
        return False, "must not contain '..' path traversal segments"
    if any(part == "." for part in parts):
        return False, "must not contain '.' path segments; use canonical relative paths"
    return True, None


def _is_hidden_or_ignored(rel_path: str) -> bool:
    for part in rel_path.split("/"):
        if part.startswith(".") or part in IGNORED_NAMES:
            return True
    return False


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _check_optional_str(
    obj: dict[str, Any],
    key: str,
    prefix: str,
    errors: list[str],
    max_length: int,
) -> None:
    if key not in obj or obj[key] is None:
        return
    val = obj[key]
    if not isinstance(val, str):
        errors.append(f"{prefix}.{key}: expected string or null, got {type(val).__name__}")
    elif len(val) > max_length:
        errors.append(f"{prefix}.{key}: length {len(val)} exceeds maximum {max_length}")


def _check_optional_number(
    obj: dict[str, Any],
    key: str,
    prefix: str,
    errors: list[str],
    *,
    minimum: float | None = None,
    exclusive_minimum: float | None = None,
    maximum: float | None = None,
) -> None:
    if key not in obj or obj[key] is None:
        return
    val = obj[key]
    if not _is_number(val):
        errors.append(f"{prefix}.{key}: expected finite number or null, got {type(val).__name__}")
        return
    if exclusive_minimum is not None and not (val > exclusive_minimum):
        errors.append(f"{prefix}.{key}: must be > {exclusive_minimum} (got {val})")
    if minimum is not None and val < minimum:
        errors.append(f"{prefix}.{key}: must be >= {minimum} (got {val})")
    if maximum is not None and val > maximum:
        errors.append(f"{prefix}.{key}: must be <= {maximum} (got {val})")


def _validate_voice(value: Any, errors: list[str]) -> None:
    if value is None:
        return
    if not isinstance(value, dict):
        errors.append(f"voice: expected object or null, got {type(value).__name__}")
        return
    unknown = sorted(set(value.keys()) - VOICE_ALLOWED_FIELDS)
    if unknown:
        errors.append(
            f"voice: unknown field(s) {unknown}; put provider-specific values inside 'voice.extra'"
        )
    _check_optional_str(value, "provider", "voice", errors, 80)
    _check_optional_str(value, "voice_id", "voice", errors, 120)
    _check_optional_str(value, "language", "voice", errors, 32)
    _check_optional_number(value, "speed", "voice", errors, exclusive_minimum=0, maximum=4)
    _check_optional_number(value, "pitch", "voice", errors, exclusive_minimum=0, maximum=4)
    _check_optional_number(value, "stability", "voice", errors, minimum=0, maximum=1)
    _check_optional_number(value, "similarity", "voice", errors, minimum=0, maximum=1)
    if "extra" in value and not isinstance(value["extra"], dict):
        errors.append(f"voice.extra: expected object, got {type(value['extra']).__name__}")


def _validate_style(value: Any, errors: list[str]) -> None:
    if value is None:
        return
    if not isinstance(value, dict):
        errors.append(f"style: expected object or null, got {type(value).__name__}")
        return
    unknown = sorted(set(value.keys()) - STYLE_ALLOWED_FIELDS)
    if unknown:
        errors.append(
            f"style: unknown field(s) {unknown}; put framework-specific values inside 'style.extra'"
        )
    _check_optional_str(value, "tone", "style", errors, 120)
    _check_optional_str(value, "language", "style", errors, 32)

    if "verbosity" in value and value["verbosity"] is not None:
        v = value["verbosity"]
        if not isinstance(v, str) or v not in ALLOWED_VERBOSITY:
            allowed = ", ".join(sorted(ALLOWED_VERBOSITY))
            errors.append(f"style.verbosity: must be one of [{allowed}] or null (got {v!r})")

    if "formatting" in value and value["formatting"] is not None:
        f = value["formatting"]
        if not isinstance(f, str) or f not in ALLOWED_FORMATTING:
            allowed = ", ".join(sorted(ALLOWED_FORMATTING))
            errors.append(f"style.formatting: must be one of [{allowed}] or null (got {f!r})")

    _check_optional_number(value, "temperature", "style", errors, minimum=0, maximum=2)
    _check_optional_number(value, "top_p", "style", errors, minimum=0, maximum=1)

    if "max_tokens" in value and value["max_tokens"] is not None:
        mt = value["max_tokens"]
        if not _is_int(mt):
            errors.append(f"style.max_tokens: expected integer or null, got {type(mt).__name__}")
        elif mt < 1:
            errors.append(f"style.max_tokens: must be >= 1 (got {mt})")

    if "extra" in value and not isinstance(value["extra"], dict):
        errors.append(f"style.extra: expected object, got {type(value['extra']).__name__}")


def validate_manifest(data: Any) -> tuple[list[str], str | None]:
    """Validate a parsed ``persona.json`` object against PersonaMag v1.0 rules.

    Returns ``(errors, resolved_id)``.
    """
    errors: list[str] = []
    if not isinstance(data, dict):
        return [f"persona.json: root must be a JSON object, got {type(data).__name__}"], None

    unknown = sorted(set(data.keys()) - ROOT_ALLOWED_FIELDS)
    if unknown:
        errors.append(
            f"persona.json: unknown top-level field(s) {unknown}; custom data belongs in 'metadata'"
        )

    for req in ROOT_REQUIRED_FIELDS:
        if req not in data:
            errors.append(f"persona.json: missing required field '{req}'")

    if "schema_version" in data:
        sv = data["schema_version"]
        if not isinstance(sv, str) or sv != SCHEMA_VERSION:
            errors.append(
                f"schema_version: unsupported version {sv!r}; this loader supports '{SCHEMA_VERSION}'"
            )

    resolved_id: str | None = None
    if "id" in data:
        raw_id = data["id"]
        if not isinstance(raw_id, str) or not ID_RE.match(raw_id):
            errors.append(
                f"id: invalid slug {raw_id!r}; use 1-64 chars of lowercase letters, digits, '-' or '_'"
            )
        else:
            resolved_id = raw_id

    for field_name, max_len in (("name", 100), ("author", 120), ("description", 500)):
        if field_name not in data:
            continue
        val = data[field_name]
        if not isinstance(val, str):
            errors.append(f"{field_name}: expected string, got {type(val).__name__}")
        elif not val.strip():
            errors.append(f"{field_name}: must not be empty or whitespace-only")
        elif len(val) > max_len:
            errors.append(f"{field_name}: length {len(val)} exceeds maximum {max_len}")

    if resolved_id is None and isinstance(data.get("name"), str) and data["name"].strip():
        candidate = slugify(data["name"])
        if ID_RE.match(candidate):
            resolved_id = candidate
        else:
            errors.append(
                f"id: could not derive a valid slug from name {data['name']!r}; specify 'id' explicitly"
            )

    if "version" in data:
        ver = data["version"]
        if not isinstance(ver, str) or not SEMVER_RE.match(ver):
            errors.append(
                f"version: invalid SemVer 2.0.0 string {ver!r} (expected e.g. '0.1.0' or '1.2.3-beta.1')"
            )

    if "tags" in data:
        tags = data["tags"]
        if not isinstance(tags, list):
            errors.append(f"tags: expected array of strings, got {type(tags).__name__}")
        else:
            if len(tags) > 32:
                errors.append(f"tags: maximum 32 tags allowed (got {len(tags)})")
            seen: set[str] = set()
            for idx, item in enumerate(tags):
                if not isinstance(item, str):
                    errors.append(f"tags[{idx}]: expected string, got {type(item).__name__}")
                    continue
                if len(item) == 0 or len(item) > 40 or not TAG_RE.match(item):
                    errors.append(
                        f"tags[{idx}]: invalid tag {item!r} (1-40 chars, start alphanumeric, allow _ . -)"
                    )
                if item in seen:
                    errors.append(f"tags[{idx}]: duplicate tag {item!r}")
                seen.add(item)

    if "prompt" in data:
        prompt = data["prompt"]
        if not isinstance(prompt, str):
            errors.append(f"prompt: expected relative file path string, got {type(prompt).__name__}")
        elif len(prompt) > 255:
            errors.append(f"prompt: path length {len(prompt)} exceeds maximum 255")
        else:
            ok, reason = is_safe_relative_path(prompt)
            if not ok:
                errors.append(f"prompt: unsafe path {prompt!r} ({reason})")

    if "skills" in data:
        skills = data["skills"]
        if not isinstance(skills, list):
            errors.append(f"skills: expected array of relative file paths, got {type(skills).__name__}")
        else:
            if len(skills) > 64:
                errors.append(f"skills: maximum 64 skill files allowed (got {len(skills)})")
            seen_skills: set[str] = set()
            for idx, item in enumerate(skills):
                if not isinstance(item, str):
                    errors.append(f"skills[{idx}]: expected string, got {type(item).__name__}")
                    continue
                if len(item) > 255:
                    errors.append(f"skills[{idx}]: path length {len(item)} exceeds maximum 255")
                ok, reason = is_safe_relative_path(item)
                if not ok:
                    errors.append(f"skills[{idx}]: unsafe path {item!r} ({reason})")
                if item in seen_skills:
                    errors.append(f"skills[{idx}]: duplicate skill path {item!r}")
                seen_skills.add(item)

    if "avatar" in data and data["avatar"] is not None:
        avatar = data["avatar"]
        if not isinstance(avatar, str):
            errors.append(f"avatar: expected string or null, got {type(avatar).__name__}")
        elif len(avatar) > 255:
            errors.append(f"avatar: path length {len(avatar)} exceeds maximum 255")
        else:
            ok, reason = is_safe_relative_path(avatar)
            if not ok:
                errors.append(f"avatar: unsafe path {avatar!r} ({reason})")
            else:
                ext = posixpath.splitext(avatar)[1].lower()
                if ext not in ALLOWED_AVATAR_EXTENSIONS:
                    allowed = ", ".join(sorted(ALLOWED_AVATAR_EXTENSIONS))
                    errors.append(f"avatar: unsupported image extension {ext!r} (allowed: {allowed})")

    if "voice" in data:
        _validate_voice(data["voice"], errors)
    if "style" in data:
        _validate_style(data["style"], errors)
    if "metadata" in data and not isinstance(data["metadata"], dict):
        errors.append(f"metadata: expected object, got {type(data['metadata']).__name__}")

    return errors, resolved_id


def infer_mime_type(rel_path: str) -> str:
    ext = posixpath.splitext(rel_path)[1].lower()
    if ext in AVATAR_MIME_TYPES:
        return AVATAR_MIME_TYPES[ext]
    if ext in {".md", ".markdown"}:
        return "text/markdown"
    if ext == ".json":
        return "application/json"
    if ext == ".txt":
        return "text/plain"
    if ext in {".yaml", ".yml"}:
        return "application/yaml"
    guessed, _ = mimetypes.guess_type(rel_path)
    return guessed or "application/octet-stream"


class PackReader(ABC):
    """Unified safe read-only view over a folder or ``.zip`` persona pack."""

    source_path: Path
    source_type: str

    @abstractmethod
    def exists(self, rel_path: str) -> bool: ...

    @abstractmethod
    def is_file(self, rel_path: str) -> bool: ...

    @abstractmethod
    def read_bytes(self, rel_path: str, max_bytes: int) -> bytes: ...

    @abstractmethod
    def list_files(self, *, include_hidden: bool = False) -> list[str]: ...

    def list_skills_dir(self) -> list[str]:
        prefix = f"{SKILLS_DIRNAME}/"
        return sorted(
            p for p in self.list_files(include_hidden=False) if p.startswith(prefix)
        )

    def compute_checksum(self) -> str:
        digest = hashlib.sha256()
        for rel_path in sorted(self.list_files(include_hidden=False)):
            data = self.read_bytes(rel_path, MAX_TOTAL_BYTES)
            digest.update(rel_path.encode("utf-8"))
            digest.update(b"\x00")
            digest.update(str(len(data)).encode("ascii"))
            digest.update(b"\x00")
            digest.update(data)
            digest.update(b"\x00")
        return f"sha256:{digest.hexdigest()}"

    def close(self) -> None:
        return None

    def __enter__(self) -> PackReader:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()


class FolderPackReader(PackReader):
    """Safe reader for directory-based persona packs."""

    def __init__(self, root: Path) -> None:
        self.source_path = root.resolve()
        self.source_type = "folder"

    def _resolve(self, rel_path: str) -> Path:
        ok, reason = is_safe_relative_path(rel_path)
        if not ok:
            raise ValueError(f"Unsafe path {rel_path!r}: {reason}")
        candidate = (self.source_path / rel_path).resolve()
        if not candidate.is_relative_to(self.source_path) or candidate == self.source_path:
            raise ValueError(f"Path {rel_path!r} escapes the pack directory")
        return candidate

    def exists(self, rel_path: str) -> bool:
        try:
            return self._resolve(rel_path).exists()
        except ValueError:
            return False

    def is_file(self, rel_path: str) -> bool:
        try:
            p = self._resolve(rel_path)
            return p.is_file()
        except ValueError:
            return False

    def read_bytes(self, rel_path: str, max_bytes: int) -> bytes:
        p = self._resolve(rel_path)
        if not p.is_file():
            raise FileNotFoundError(rel_path)
        size = p.stat().st_size
        if size > max_bytes:
            raise ValueError(f"{rel_path}: size {size} bytes exceeds limit {max_bytes} bytes")
        with p.open("rb") as fh:
            data = fh.read(max_bytes + 1)
        if len(data) > max_bytes:
            raise ValueError(f"{rel_path}: size exceeds limit {max_bytes} bytes")
        return data

    def list_files(self, *, include_hidden: bool = False) -> list[str]:
        results: list[str] = []
        for entry in sorted(self.source_path.rglob("*")):
            rel = entry.relative_to(self.source_path).as_posix()
            if not include_hidden and _is_hidden_or_ignored(rel):
                continue
            if entry.is_symlink():
                resolved = entry.resolve()
                if not resolved.is_relative_to(self.source_path):
                    raise ValueError(f"Symlink {rel!r} escapes the pack directory")
            if entry.is_file():
                results.append(rel)
        return sorted(results)


class ZipPackReader(PackReader):
    """Safe reader for ``.zip`` persona packs with zip-slip and zip-bomb checks."""

    def __init__(self, archive_path: Path) -> None:
        self.source_path = archive_path.resolve()
        self.source_type = "zip"
        self._zf = zipfile.ZipFile(self.source_path, "r")
        self._entries: dict[str, zipfile.ZipInfo] = {}
        try:
            self._index()
        except Exception:
            self._zf.close()
            raise

    def close(self) -> None:
        self._zf.close()

    def _index(self) -> None:
        raw_files: list[tuple[str, zipfile.ZipInfo]] = []
        total_declared = 0

        for info in self._zf.infolist():
            mode = (info.external_attr >> 16) & 0o170000
            if mode == stat.S_IFLNK:
                raise ValueError(f"Archive contains disallowed symlink entry: {info.filename!r}")
            name = info.filename
            if info.is_dir():
                dir_check = name.rstrip("/")
                if dir_check:
                    ok, reason = is_safe_relative_path(dir_check)
                    if not ok:
                        raise ValueError(f"Unsafe archive directory {name!r} ({reason})")
                continue

            ok, reason = is_safe_relative_path(name)
            if not ok:
                raise ValueError(f"Unsafe archive entry {name!r} ({reason})")
            raw_files.append((name, info))
            if len(raw_files) > MAX_ZIP_FILES:
                raise ValueError(f"Archive exceeds maximum file count ({MAX_ZIP_FILES})")
            total_declared += info.file_size
            if total_declared > MAX_TOTAL_BYTES:
                raise ValueError(
                    f"Archive uncompressed size exceeds limit ({MAX_TOTAL_BYTES} bytes)"
                )

        if not raw_files:
            raise ValueError("Archive is empty")

        # Determine whether pack sits at archive root or inside a single top-level directory.
        manifest_paths = [
            name for name, _ in raw_files if posixpath.basename(name) == MANIFEST_FILENAME
        ]
        root_manifest = MANIFEST_FILENAME in manifest_paths
        prefix = ""

        if root_manifest:
            nested = [p for p in manifest_paths if p != MANIFEST_FILENAME]
            if nested:
                raise ValueError(
                    f"Archive contains multiple {MANIFEST_FILENAME} files: {sorted(manifest_paths)}"
                )
        else:
            top_manifests = [p for p in manifest_paths if p.count("/") == 1]
            if len(top_manifests) != 1:
                if not manifest_paths:
                    raise ValueError(f"Archive is missing {MANIFEST_FILENAME}")
                raise ValueError(
                    f"Archive must contain exactly one {MANIFEST_FILENAME} at root or one level deep "
                    f"(found: {sorted(manifest_paths)})"
                )
            prefix = top_manifests[0].split("/", 1)[0] + "/"
            outside = [name for name, _ in raw_files if not name.startswith(prefix)]
            if outside:
                raise ValueError(
                    f"Archive has files outside top-level pack folder '{prefix[:-1]}': {sorted(outside)[:5]}"
                )

        entries: dict[str, zipfile.ZipInfo] = {}
        for name, info in raw_files:
            rel = name[len(prefix) :] if prefix else name
            if rel in entries:
                raise ValueError(f"Archive contains duplicate path: {rel!r}")
            entries[rel] = info

        self._entries = entries

    def exists(self, rel_path: str) -> bool:
        return rel_path in self._entries

    def is_file(self, rel_path: str) -> bool:
        return rel_path in self._entries

    def read_bytes(self, rel_path: str, max_bytes: int) -> bytes:
        info = self._entries.get(rel_path)
        if info is None:
            raise FileNotFoundError(rel_path)
        if info.file_size > max_bytes:
            raise ValueError(f"{rel_path}: size {info.file_size} bytes exceeds limit {max_bytes} bytes")
        with self._zf.open(info, "r") as fh:
            data = fh.read(max_bytes + 1)
        if len(data) > max_bytes:
            raise ValueError(f"{rel_path}: actual uncompressed size exceeds limit {max_bytes} bytes")
        return data

    def list_files(self, *, include_hidden: bool = False) -> list[str]:
        if include_hidden:
            return sorted(self._entries.keys())
        return sorted(p for p in self._entries if not _is_hidden_or_ignored(p))


def open_pack_reader(path: str | Path) -> PackReader:
    """Open a persona pack folder or ``.zip`` archive safely."""
    p = Path(path).expanduser()
    if not p.exists():
        raise FileNotFoundError(f"Pack path does not exist: {p}")
    if p.is_dir():
        return FolderPackReader(p)
    if p.is_file():
        if p.suffix.lower() != ".zip" and not zipfile.is_zipfile(p):
            raise ValueError(f"Pack file must be a directory or .zip archive: {p}")
        try:
            return ZipPackReader(p)
        except zipfile.BadZipFile as exc:
            raise ValueError(f"Corrupt or invalid .zip archive: {exc}") from exc
    raise ValueError(f"Unsupported pack path: {p}")


def validate_pack(path: str | Path) -> ValidationResult:
    """Validate a persona pack directory or ``.zip`` archive.

    Returns a :class:`ValidationResult` with ``valid=False`` and detailed
    human-readable messages in ``errors`` if any check fails.
    """
    raw_path = Path(path).expanduser()
    source_str = str(raw_path)

    try:
        reader = open_pack_reader(raw_path)
    except (FileNotFoundError, ValueError, OSError, RuntimeError) as exc:
        return ValidationResult(valid=False, source=source_str, errors=[str(exc)])

    errors: list[str] = []
    source_type = reader.source_type
    source_str = str(reader.source_path)

    try:
        # Check for escaping symlinks in folder packs upfront.
        if source_type == "folder":
            try:
                reader.list_files(include_hidden=True)
            except ValueError as exc:
                errors.append(str(exc))
                return ValidationResult(
                    valid=False, source=source_str, source_type=source_type, errors=errors
                )

        if not reader.is_file(MANIFEST_FILENAME):
            errors.append(f"Missing required manifest file '{MANIFEST_FILENAME}'")
            return ValidationResult(
                valid=False, source=source_str, source_type=source_type, errors=errors
            )

        try:
            manifest_bytes = reader.read_bytes(MANIFEST_FILENAME, MAX_MANIFEST_BYTES)
        except (ValueError, OSError, RuntimeError, zipfile.BadZipFile) as exc:
            errors.append(f"{MANIFEST_FILENAME}: failed to read ({exc})")
            return ValidationResult(
                valid=False, source=source_str, source_type=source_type, errors=errors
            )

        try:
            manifest_text = manifest_bytes.decode("utf-8")
        except UnicodeDecodeError as exc:
            errors.append(f"{MANIFEST_FILENAME}: must be valid UTF-8 ({exc})")
            return ValidationResult(
                valid=False, source=source_str, source_type=source_type, errors=errors
            )

        try:
            manifest = json.loads(manifest_text)
        except json.JSONDecodeError as exc:
            errors.append(
                f"{MANIFEST_FILENAME}: invalid JSON at line {exc.lineno}, column {exc.colno}: {exc.msg}"
            )
            return ValidationResult(
                valid=False, source=source_str, source_type=source_type, errors=errors
            )

        schema_errors, resolved_id = validate_manifest(manifest)
        errors.extend(schema_errors)

        if not isinstance(manifest, dict):
            return ValidationResult(
                valid=False, source=source_str, source_type=source_type, errors=errors
            )

        # Validate system prompt file.
        prompt_path: str | None = None
        raw_prompt = manifest.get("prompt", DEFAULT_PROMPT_FILENAME)
        if isinstance(raw_prompt, str):
            ok, _ = is_safe_relative_path(raw_prompt)
            if ok:
                prompt_path = raw_prompt
                if not reader.is_file(prompt_path):
                    errors.append(f"prompt: system prompt file '{prompt_path}' not found in pack")
                else:
                    try:
                        p_bytes = reader.read_bytes(prompt_path, MAX_TEXT_FILE_BYTES)
                        p_text = p_bytes.decode("utf-8")
                        if not p_text.strip():
                            errors.append(
                                f"prompt: system prompt file '{prompt_path}' is empty or whitespace-only"
                            )
                    except UnicodeDecodeError as exc:
                        errors.append(f"prompt: '{prompt_path}' must be valid UTF-8 ({exc})")
                    except (ValueError, OSError, RuntimeError, zipfile.BadZipFile) as exc:
                        errors.append(f"prompt: failed to read '{prompt_path}' ({exc})")

        # Validate skill files (explicit list or auto-discovered from skills/).
        skill_paths: list[str] = []
        if "skills" in manifest:
            raw_skills = manifest["skills"]
            if isinstance(raw_skills, list):
                for idx, s_path in enumerate(raw_skills):
                    if not isinstance(s_path, str):
                        continue
                    ok, _ = is_safe_relative_path(s_path)
                    if not ok:
                        continue
                    if not reader.is_file(s_path):
                        errors.append(f"skills[{idx}]: skill file '{s_path}' not found in pack")
                        continue
                    try:
                        s_bytes = reader.read_bytes(s_path, MAX_TEXT_FILE_BYTES)
                        s_bytes.decode("utf-8")
                        skill_paths.append(s_path)
                    except UnicodeDecodeError as exc:
                        errors.append(f"skills[{idx}]: '{s_path}' must be valid UTF-8 ({exc})")
                    except (ValueError, OSError, RuntimeError, zipfile.BadZipFile) as exc:
                        errors.append(f"skills[{idx}]: failed to read '{s_path}' ({exc})")
        else:
            for s_path in reader.list_skills_dir():
                try:
                    s_bytes = reader.read_bytes(s_path, MAX_TEXT_FILE_BYTES)
                    s_bytes.decode("utf-8")
                    skill_paths.append(s_path)
                except UnicodeDecodeError as exc:
                    errors.append(f"skills: auto-discovered '{s_path}' must be valid UTF-8 ({exc})")
                except (ValueError, OSError, RuntimeError, zipfile.BadZipFile) as exc:
                    errors.append(f"skills: failed to read '{s_path}' ({exc})")

        # Validate avatar image file if declared.
        avatar_path: str | None = None
        raw_avatar = manifest.get("avatar")
        if isinstance(raw_avatar, str):
            ok, _ = is_safe_relative_path(raw_avatar)
            ext = posixpath.splitext(raw_avatar)[1].lower()
            if ok and ext in ALLOWED_AVATAR_EXTENSIONS:
                if not reader.is_file(raw_avatar):
                    errors.append(f"avatar: image file '{raw_avatar}' not found in pack")
                else:
                    try:
                        a_bytes = reader.read_bytes(raw_avatar, MAX_AVATAR_BYTES)
                        if len(a_bytes) == 0:
                            errors.append(f"avatar: image file '{raw_avatar}' is empty (0 bytes)")
                        else:
                            avatar_path = raw_avatar
                    except (ValueError, OSError, RuntimeError, zipfile.BadZipFile) as exc:
                        errors.append(f"avatar: failed to read '{raw_avatar}' ({exc})")

        # Guard total pack size for folder packs as well.
        if source_type == "folder":
            try:
                total = 0
                for rel in reader.list_files(include_hidden=False):
                    total += (reader.source_path / rel).stat().st_size
                if total > MAX_TOTAL_BYTES:
                    errors.append(
                        f"Pack total size {total} bytes exceeds limit ({MAX_TOTAL_BYTES} bytes)"
                    )
            except (ValueError, OSError) as exc:
                errors.append(f"Failed to scan pack directory ({exc})")

        return ValidationResult(
            valid=len(errors) == 0,
            source=source_str,
            source_type=source_type,
            errors=errors,
            manifest=manifest,
            resolved_id=resolved_id,
            prompt_path=prompt_path,
            skill_paths=skill_paths,
            avatar_path=avatar_path,
        )
    finally:
        reader.close()
