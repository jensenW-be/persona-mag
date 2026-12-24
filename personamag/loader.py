"""PersonaMag loader, bot-agnostic bundle model, and instant hot-swap Magazine."""

from __future__ import annotations

import base64
import json
import os
import posixpath
import tempfile
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from .validator import (
    MAX_AVATAR_BYTES,
    MAX_TEXT_FILE_BYTES,
    SCHEMA_VERSION,
    PersonaValidationError,
    infer_mime_type,
    open_pack_reader,
    validate_pack,
    validate_slot,
)


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


@dataclass(frozen=True)
class SkillAsset:
    """Loaded skill instruction file bundled with a persona round."""

    name: str
    path: str
    content: str
    content_type: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "path": self.path,
            "content": self.content,
            "content_type": self.content_type,
        }


@dataclass(frozen=True)
class AvatarAsset:
    """Metadata (and optional base64 bytes) for a round's avatar image."""

    path: str
    mime_type: str
    size_bytes: int
    data_base64: str | None = None

    def to_dict(self, *, include_bytes: bool = False) -> dict[str, Any]:
        return {
            "path": self.path,
            "mime_type": self.mime_type,
            "size_bytes": self.size_bytes,
            "data_base64": self.data_base64 if include_bytes else None,
        }


@dataclass(frozen=True)
class PersonaBundle:
    """Bot-agnostic loaded persona bundle ready for any framework to consume."""

    schema_version: str
    id: str
    name: str
    version: str
    author: str
    description: str
    tags: list[str]
    system_prompt: str
    prompt_file: str
    skills: list[SkillAsset] = field(default_factory=list)
    avatar: AvatarAsset | None = None
    voice: dict[str, Any] | None = None
    style: dict[str, Any] | None = None
    metadata: dict[str, Any] = field(default_factory=dict)
    source: str = ""
    source_type: str = "folder"
    checksum: str = ""
    loaded_at: str = ""

    def read_avatar_bytes(self) -> bytes | None:
        """Read raw avatar bytes directly from the round folder or ``.zip``."""
        if self.avatar is None:
            return None
        if self.avatar.data_base64 is not None:
            return base64.b64decode(self.avatar.data_base64)
        with open_pack_reader(self.source) as reader:
            return reader.read_bytes(self.avatar.path, MAX_AVATAR_BYTES)

    def render_system_prompt(self, *, include_skills: bool = True) -> str:
        """Return the system prompt, optionally appending loaded skill sections."""
        parts = [self.system_prompt.rstrip()]
        if include_skills and self.skills:
            parts.append("\n\n---\n## Loaded Skills")
            for skill in self.skills:
                parts.append(f"\n### {skill.name}\n{skill.content.rstrip()}")
        return "\n".join(parts) + "\n"

    def summary(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "version": self.version,
            "author": self.author,
            "description": self.description,
            "tags": list(self.tags),
            "skills_count": len(self.skills),
            "has_avatar": self.avatar is not None,
            "source": self.source,
            "source_type": self.source_type,
            "checksum": self.checksum,
            "loaded_at": self.loaded_at,
        }

    def to_dict(self, *, include_avatar_bytes: bool = False) -> dict[str, Any]:
        avatar_dict: dict[str, Any] | None = None
        if self.avatar is not None:
            if include_avatar_bytes and self.avatar.data_base64 is None:
                raw = self.read_avatar_bytes()
                b64 = base64.b64encode(raw).decode("ascii") if raw is not None else None
                avatar_dict = {
                    "path": self.avatar.path,
                    "mime_type": self.avatar.mime_type,
                    "size_bytes": self.avatar.size_bytes,
                    "data_base64": b64,
                }
            else:
                avatar_dict = self.avatar.to_dict(include_bytes=include_avatar_bytes)
        return {
            "schema_version": self.schema_version,
            "id": self.id,
            "name": self.name,
            "version": self.version,
            "author": self.author,
            "description": self.description,
            "tags": list(self.tags),
            "system_prompt": self.system_prompt,
            "prompt_file": self.prompt_file,
            "skills": [s.to_dict() for s in self.skills],
            "avatar": avatar_dict,
            "voice": dict(self.voice) if self.voice is not None else None,
            "style": dict(self.style) if self.style is not None else None,
            "metadata": dict(self.metadata),
            "source": self.source,
            "source_type": self.source_type,
            "checksum": self.checksum,
            "loaded_at": self.loaded_at,
        }


@dataclass(frozen=True)
class SwapResult:
    """Result of an atomic load or hot-swap transition."""

    slot: str
    unloaded: dict[str, Any] | None
    active: PersonaBundle
    elapsed_ms: float

    def to_dict(self, *, include_avatar_bytes: bool = False) -> dict[str, Any]:
        return {
            "slot": self.slot,
            "unloaded": self.unloaded,
            "active": self.active.summary(),
            "elapsed_ms": round(self.elapsed_ms, 3),
            "bundle": self.active.to_dict(include_avatar_bytes=include_avatar_bytes),
        }


def load_pack(path: str | Path, *, include_avatar_bytes: bool = False) -> PersonaBundle:
    """Validate and load a persona pack directory or ``.zip`` into a :class:`PersonaBundle`."""
    result = validate_pack(path)
    if (
        not result.valid
        or result.manifest is None
        or result.resolved_id is None
        or result.prompt_path is None
    ):
        raise PersonaValidationError(result.errors, source=str(path))

    manifest = result.manifest
    with open_pack_reader(result.source) as reader:
        system_prompt = reader.read_bytes(result.prompt_path, MAX_TEXT_FILE_BYTES).decode("utf-8")

        skills: list[SkillAsset] = []
        for s_path in result.skill_paths:
            content = reader.read_bytes(s_path, MAX_TEXT_FILE_BYTES).decode("utf-8")
            stem = posixpath.splitext(posixpath.basename(s_path))[0]
            skills.append(
                SkillAsset(
                    name=stem,
                    path=s_path,
                    content=content,
                    content_type=infer_mime_type(s_path),
                )
            )

        avatar: AvatarAsset | None = None
        if result.avatar_path is not None:
            raw_avatar = reader.read_bytes(result.avatar_path, MAX_AVATAR_BYTES)
            b64 = base64.b64encode(raw_avatar).decode("ascii") if include_avatar_bytes else None
            avatar = AvatarAsset(
                path=result.avatar_path,
                mime_type=infer_mime_type(result.avatar_path),
                size_bytes=len(raw_avatar),
                data_base64=b64,
            )

        checksum = reader.compute_checksum()

    return PersonaBundle(
        schema_version=manifest.get("schema_version", SCHEMA_VERSION),
        id=result.resolved_id,
        name=manifest["name"],
        version=manifest["version"],
        author=manifest["author"],
        description=manifest["description"],
        tags=list(manifest["tags"]),
        system_prompt=system_prompt,
        prompt_file=result.prompt_path,
        skills=skills,
        avatar=avatar,
        voice=dict(manifest["voice"]) if isinstance(manifest.get("voice"), dict) else None,
        style=dict(manifest["style"]) if isinstance(manifest.get("style"), dict) else None,
        metadata=dict(manifest.get("metadata", {})),
        source=result.source,
        source_type=result.source_type or "folder",
        checksum=checksum,
        loaded_at=_utc_now_iso(),
    )


def _state_filename(slot: str) -> str:
    return ".active.json" if slot == "default" else f".active.{slot}.json"


def _atomic_write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".active-", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, indent=2, ensure_ascii=False)
            fh.write("\n")
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_name, path)
    except Exception:
        Path(tmp_name).unlink(missing_ok=True)
        raise


class Magazine:
    """Manages a local magazine directory and atomic hot-swapping of persona rounds."""

    def __init__(
        self,
        directory: str | Path = "magazine",
        *,
        slot: str = "default",
        on_swap: Callable[[dict[str, Any] | None, PersonaBundle], None] | None = None,
    ) -> None:
        self.directory = Path(directory).expanduser().resolve()
        self.slot = validate_slot(slot)
        self._on_swap = on_swap
        self._lock = threading.RLock()
        self._active: PersonaBundle | None = None

    @property
    def state_file(self) -> Path:
        return self.directory / _state_filename(self.slot)

    def _read_state(self) -> dict[str, Any] | None:
        if not self.state_file.exists():
            return None
        try:
            data = json.loads(self.state_file.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise ValueError(f"Corrupt active state file {self.state_file}: {exc}") from exc
        if not isinstance(data, dict) or "source" not in data:
            raise ValueError(f"Malformed active state file: {self.state_file}")
        return data

    def _resolve_state_source(self, source_value: str) -> Path:
        p = Path(source_value)
        if p.is_absolute():
            return p
        return (self.directory / p).resolve()

    def _format_state_source(self, bundle_source: str) -> str:
        resolved = Path(bundle_source).resolve()
        try:
            return resolved.relative_to(self.directory).as_posix()
        except ValueError:
            return str(resolved)

    def _candidate_entries(self) -> list[Path]:
        if not self.directory.exists():
            raise FileNotFoundError(f"Magazine directory does not exist: {self.directory}")
        if not self.directory.is_dir():
            raise ValueError(f"Magazine path is not a directory: {self.directory}")
        entries: list[Path] = []
        for entry in sorted(self.directory.iterdir(), key=lambda p: p.name.lower()):
            if entry.name.startswith(".") or entry.name == "__pycache__":
                continue
            if entry.is_dir() or (entry.is_file() and entry.suffix.lower() == ".zip"):
                entries.append(entry)
        return entries

    def list_packs(self) -> list[dict[str, Any]]:
        """Scan the magazine directory and return metadata for valid and invalid packs."""
        active_state = self._read_state()
        active_resolved = (
            self._resolve_state_source(active_state["source"])
            if active_state is not None
            else None
        )
        items: list[dict[str, Any]] = []
        for entry in self._candidate_entries():
            res = validate_pack(entry)
            is_active = active_resolved is not None and entry.resolve() == active_resolved
            if res.valid and res.manifest is not None:
                items.append(
                    {
                        "valid": True,
                        "active": is_active,
                        "id": res.resolved_id,
                        "name": res.manifest["name"],
                        "version": res.manifest["version"],
                        "author": res.manifest["author"],
                        "description": res.manifest["description"],
                        "tags": list(res.manifest["tags"]),
                        "skills_count": len(res.skill_paths),
                        "has_avatar": res.avatar_path is not None,
                        "source": self._format_state_source(res.source),
                        "source_type": res.source_type,
                        "errors": [],
                    }
                )
            else:
                items.append(
                    {
                        "valid": False,
                        "active": is_active,
                        "id": res.resolved_id,
                        "name": None,
                        "version": None,
                        "author": None,
                        "description": None,
                        "tags": [],
                        "skills_count": 0,
                        "has_avatar": False,
                        "source": self._format_state_source(str(entry.resolve())),
                        "source_type": res.source_type or ("folder" if entry.is_dir() else "zip"),
                        "errors": list(res.errors),
                    }
                )
        return items

    def resolve_target(self, target: str | Path) -> Path:
        """Resolve a pack ID, magazine entry name, or filesystem path."""
        raw = str(target)
        is_bare_name = (
            os.sep not in raw
            and "/" not in raw
            and not raw.startswith(".")
            and not raw.startswith("~")
        )
        if is_bare_name and self.directory.is_dir():
            matches: list[Path] = []
            for entry in self._candidate_entries():
                if entry.name == raw or entry.stem == raw:
                    matches.append(entry)
                    continue
                res = validate_pack(entry)
                if res.valid and res.resolved_id == raw:
                    matches.append(entry)
            if len(matches) == 1:
                return matches[0]
            if len(matches) > 1:
                names = ", ".join(m.name for m in matches)
                raise ValueError(
                    f"Ambiguous round id {raw!r} matches multiple entries in magazine: {names}"
                )

        candidate = Path(raw).expanduser()
        if candidate.exists():
            return candidate.resolve()

        if is_bare_name:
            if not self.directory.exists():
                raise FileNotFoundError(
                    f"Round {raw!r} not found (magazine directory does not exist: {self.directory})"
                )
            raise FileNotFoundError(f"Round {raw!r} not found in magazine: {self.directory}")
        raise FileNotFoundError(f"Pack path does not exist: {candidate}")

    def current(self, *, include_avatar_bytes: bool = False) -> PersonaBundle | None:
        """Return the active persona bundle, reloading automatically if changed on disk."""
        with self._lock:
            state = self._read_state()
            if state is None:
                self._active = None
                return None
            source_path = self._resolve_state_source(state["source"])
            needs_reload = (
                self._active is None
                or Path(self._active.source).resolve() != source_path.resolve()
                or (state.get("checksum") and self._active.checksum != state["checksum"])
                or (include_avatar_bytes and self._active.avatar is not None and self._active.avatar.data_base64 is None)
            )
            if needs_reload:
                previous = self._active.summary() if self._active is not None else None
                bundle = load_pack(source_path, include_avatar_bytes=include_avatar_bytes)
                self._active = bundle
                if previous is not None and self._on_swap is not None:
                    self._on_swap(previous, bundle)
            return self._active

    def _activate(
        self, target: str | Path, *, include_avatar_bytes: bool = False
    ) -> SwapResult:
        started = time.perf_counter()
        with self._lock:
            resolved_path = self.resolve_target(target)
            # Step 1: Validate & load next round completely BEFORE touching current state.
            next_bundle = load_pack(resolved_path, include_avatar_bytes=include_avatar_bytes)

            # Step 2: Capture & unload current active round.
            previous_state = self._read_state()
            unloaded: dict[str, Any] | None = None
            if self._active is not None:
                unloaded = self._active.summary()
            elif previous_state is not None:
                unloaded = {
                    "id": previous_state.get("id"),
                    "name": previous_state.get("name"),
                    "version": previous_state.get("version"),
                    "source": previous_state.get("source"),
                    "source_type": previous_state.get("source_type"),
                    "checksum": previous_state.get("checksum"),
                }
            self._active = None

            # Step 3: Commit active state atomically to disk and memory.
            state_payload = {
                "slot": self.slot,
                "id": next_bundle.id,
                "name": next_bundle.name,
                "version": next_bundle.version,
                "source": self._format_state_source(next_bundle.source),
                "source_type": next_bundle.source_type,
                "checksum": next_bundle.checksum,
                "loaded_at": next_bundle.loaded_at,
                "previous": (
                    {
                        "id": unloaded.get("id"),
                        "name": unloaded.get("name"),
                        "version": unloaded.get("version"),
                    }
                    if unloaded is not None
                    else None
                ),
            }
            _atomic_write_json(self.state_file, state_payload)
            self._active = next_bundle

            # Step 4: Notify optional host-bot callback.
            if self._on_swap is not None:
                self._on_swap(unloaded, next_bundle)

            elapsed_ms = (time.perf_counter() - started) * 1000.0
            return SwapResult(
                slot=self.slot,
                unloaded=unloaded,
                active=next_bundle,
                elapsed_ms=elapsed_ms,
            )

    def load(self, target: str | Path, *, include_avatar_bytes: bool = False) -> SwapResult:
        """Validate, load, and activate a round by path or magazine ID."""
        return self._activate(target, include_avatar_bytes=include_avatar_bytes)

    def switch(self, target: str | Path, *, include_avatar_bytes: bool = False) -> SwapResult:
        """Instantly hot-swap from the current active round to *target*."""
        return self._activate(target, include_avatar_bytes=include_avatar_bytes)

    def unload(self) -> dict[str, Any] | None:
        """Unload the currently active round and remove the slot state file."""
        with self._lock:
            state = self._read_state()
            unloaded: dict[str, Any] | None = None
            if self._active is not None:
                unloaded = self._active.summary()
            elif state is not None:
                unloaded = state
            self._active = None
            if self.state_file.exists():
                self.state_file.unlink()
            return unloaded
