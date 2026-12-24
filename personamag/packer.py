"""Safe pack/unpack utilities for PersonaMag .zip persona packs."""

from __future__ import annotations

import os
import shutil
import tempfile
import zipfile
from pathlib import Path

from .validator import (
    MAX_TOTAL_BYTES,
    MAX_ZIP_FILES,
    PersonaValidationError,
    open_pack_reader,
    validate_pack,
)

# Fixed DOS-compatible timestamp so repeated packs produce identical archives.
DETERMINISTIC_ZIP_TIME = (2026, 1, 1, 0, 0, 0)


def pack_round(
    source_dir: str | Path,
    output_path: str | Path | None = None,
    *,
    force: bool = False,
) -> Path:
    """Validate a persona pack folder and write a deterministic flat-root ``.zip`` archive."""
    src = Path(source_dir).expanduser().resolve()
    if not src.exists():
        raise FileNotFoundError(f"Source folder does not exist: {src}")
    if not src.is_dir():
        raise ValueError(f"Source path must be a folder, not a file: {src}")

    result = validate_pack(src)
    if not result.valid or result.manifest is None or result.resolved_id is None:
        raise PersonaValidationError(result.errors, source=str(src))

    version = result.manifest["version"]
    out = (
        Path(output_path).expanduser().resolve()
        if output_path is not None
        else (Path.cwd() / f"{result.resolved_id}-{version}.zip").resolve()
    )
    if out.exists() and not force:
        raise FileExistsError(f"Output archive already exists: {out} (use --force to overwrite)")
    out.parent.mkdir(parents=True, exist_ok=True)

    fd, tmp_name = tempfile.mkstemp(prefix=".personamag-pack-", suffix=".zip", dir=out.parent)
    os.close(fd)
    tmp_path = Path(tmp_name)

    try:
        with open_pack_reader(src) as reader:
            files = reader.list_files(include_hidden=False)
            with zipfile.ZipFile(tmp_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
                for rel in files:
                    data = reader.read_bytes(rel, MAX_TOTAL_BYTES)
                    zinfo = zipfile.ZipInfo(filename=rel, date_time=DETERMINISTIC_ZIP_TIME)
                    zinfo.compress_type = zipfile.ZIP_DEFLATED
                    zinfo.external_attr = 0o100644 << 16
                    zf.writestr(zinfo, data)

        # Verify the resulting archive passes validation before committing.
        check = validate_pack(tmp_path)
        if not check.valid:
            raise PersonaValidationError(check.errors, source=str(tmp_path))

        os.replace(tmp_path, out)
    except Exception:
        if tmp_path.exists():
            tmp_path.unlink(missing_ok=True)
        raise

    return out


def unpack_round(
    zip_path: str | Path,
    output_dir: str | Path | None = None,
    *,
    force: bool = False,
) -> Path:
    """Safely validate and extract a ``.zip`` persona pack into a directory."""
    src = Path(zip_path).expanduser().resolve()
    if not src.exists():
        raise FileNotFoundError(f"Archive does not exist: {src}")
    if not src.is_file():
        raise ValueError(f"Archive path must be a .zip file, not a directory: {src}")

    result = validate_pack(src)
    if not result.valid or result.manifest is None or result.resolved_id is None:
        raise PersonaValidationError(result.errors, source=str(src))

    dest = (
        Path(output_dir).expanduser().resolve()
        if output_dir is not None
        else (Path.cwd() / result.resolved_id).resolve()
    )
    if dest.exists():
        if not dest.is_dir():
            raise ValueError(f"Destination exists and is not a directory: {dest}")
        if any(dest.iterdir()) and not force:
            raise FileExistsError(
                f"Destination directory is not empty: {dest} (use --force to overwrite)"
            )

    dest.parent.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=".personamag-unpack-", dir=dest.parent))

    try:
        with open_pack_reader(src) as reader:
            files = reader.list_files(include_hidden=False)
            if len(files) > MAX_ZIP_FILES:
                raise ValueError(f"Archive exceeds maximum file count ({MAX_ZIP_FILES})")
            total = 0
            for rel in files:
                data = reader.read_bytes(rel, MAX_TOTAL_BYTES)
                total += len(data)
                if total > MAX_TOTAL_BYTES:
                    raise ValueError(
                        f"Archive uncompressed size exceeds limit ({MAX_TOTAL_BYTES} bytes)"
                    )
                target = (staging / rel).resolve()
                if not target.is_relative_to(staging.resolve()):
                    raise ValueError(f"Unsafe extraction path: {rel!r}")
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(data)

        check = validate_pack(staging)
        if not check.valid:
            raise PersonaValidationError(check.errors, source=str(staging))

        if dest.exists():
            shutil.rmtree(dest)
        os.replace(staging, dest)
    except Exception:
        if staging.exists():
            shutil.rmtree(staging, ignore_errors=True)
        raise

    return dest
