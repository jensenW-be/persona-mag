"""Command-line interface for PersonaMag."""

from __future__ import annotations

import argparse
import json
import os
import sys
from typing import Any, Sequence

from .loader import Magazine
from .packer import pack_round, unpack_round
from .validator import PersonaValidationError, validate_pack


def _default_mag_dir() -> str:
    return os.environ.get("PERSONAMAG_DIR", "magazine")


def _print_json(data: Any) -> None:
    print(json.dumps(data, indent=2, ensure_ascii=False))


def _add_mag_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--mag",
        default=_default_mag_dir(),
        help="Path to the magazine directory (default: $PERSONAMAG_DIR or ./magazine).",
    )
    parser.add_argument(
        "--slot",
        default="default",
        help="Named bot slot inside the magazine (default: default).",
    )


def _cmd_list(args: argparse.Namespace) -> int:
    mag = Magazine(args.mag, slot=args.slot)
    packs = mag.list_packs()
    if args.json:
        _print_json({"magazine": str(mag.directory), "slot": mag.slot, "rounds": packs})
        return 0
    if not packs:
        print(f"Magazine '{mag.directory}' is empty (no persona folders or .zip archives found).")
        return 0
    print(f"Magazine: {mag.directory} (slot: {mag.slot})")
    for item in packs:
        marker = "*" if item["active"] else " "
        if item["valid"]:
            tags = f" [{', '.join(item['tags'])}]" if item["tags"] else ""
            print(
                f"  {marker} {item['id']}  v{item['version']}  ({item['source_type']})  "
                f"{item['name']}{tags}"
            )
        else:
            first_err = item["errors"][0] if item["errors"] else "invalid"
            print(f"  ! {item['source']}  ({item['source_type']})  INVALID: {first_err}")
    return 0


def _cmd_load_or_switch(args: argparse.Namespace, *, verb: str) -> int:
    mag = Magazine(args.mag, slot=args.slot)
    result = (
        mag.load(args.target, include_avatar_bytes=args.include_avatar)
        if verb == "load"
        else mag.switch(args.target, include_avatar_bytes=args.include_avatar)
    )
    if args.json:
        _print_json(result.to_dict(include_avatar_bytes=args.include_avatar))
        return 0

    if result.unloaded is not None:
        print(f"Unloaded: {result.unloaded['id']} v{result.unloaded['version']} ({result.unloaded['name']})")
    else:
        print("Unloaded: (none)")
    b = result.active
    print(f"Loaded:   {b.id} v{b.version} ({b.name}) [{b.source_type}]")
    print(
        f"Active:   {b.id} v{b.version} (slot: {result.slot}, "
        f"skills: {len(b.skills)}, avatar: {'yes' if b.avatar else 'no'}, "
        f"{result.elapsed_ms:.2f} ms)"
    )
    return 0


def _cmd_current(args: argparse.Namespace) -> int:
    mag = Magazine(args.mag, slot=args.slot)
    bundle = mag.current(include_avatar_bytes=args.include_avatar)
    if bundle is None:
        if args.json or args.bundle:
            _print_json({"slot": mag.slot, "active": None})
        else:
            print(f"No active persona in '{mag.directory}' (slot: {mag.slot}).")
        return 0

    if args.json or args.bundle:
        _print_json(bundle.to_dict(include_avatar_bytes=args.include_avatar))
        return 0

    print(f"Active:      {bundle.id} v{bundle.version} ({bundle.name})")
    print(f"Slot:        {mag.slot}")
    print(f"Author:      {bundle.author}")
    print(f"Description: {bundle.description}")
    print(f"Tags:        {', '.join(bundle.tags) if bundle.tags else '(none)'}")
    print(f"Prompt:      {bundle.prompt_file} ({len(bundle.system_prompt)} chars)")
    print(f"Skills:      {len(bundle.skills)}")
    print(f"Avatar:      {bundle.avatar.path if bundle.avatar else '(none)'}")
    print(f"Source:      {bundle.source} ({bundle.source_type})")
    print(f"Checksum:    {bundle.checksum}")
    print(f"Loaded at:   {bundle.loaded_at}")
    return 0


def _cmd_validate(args: argparse.Namespace) -> int:
    res = validate_pack(args.path)
    if args.json:
        _print_json(res.to_dict())
        return 0 if res.valid else 1
    if res.valid:
        name = res.manifest["name"] if res.manifest else ""
        version = res.manifest["version"] if res.manifest else ""
        print(
            f"VALID: {res.resolved_id} v{version} ({name}) [{res.source_type}] "
            f"- prompt: {res.prompt_path}, skills: {len(res.skill_paths)}, "
            f"avatar: {res.avatar_path or 'none'}"
        )
        return 0
    print(f"INVALID: {res.source}", file=sys.stderr)
    for err in res.errors:
        print(f"  - {err}", file=sys.stderr)
    return 1


def _cmd_pack(args: argparse.Namespace) -> int:
    out = pack_round(args.folder, args.output, force=args.force)
    if args.json:
        _print_json({"packed": str(out), "size_bytes": out.stat().st_size})
    else:
        print(f"Packed: {out} ({out.stat().st_size} bytes)")
    return 0


def _cmd_unpack(args: argparse.Namespace) -> int:
    dest = unpack_round(args.zip_file, args.output, force=args.force)
    if args.json:
        _print_json({"unpacked": str(dest)})
    else:
        print(f"Unpacked: {dest}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="personamag",
        description="PersonaMag: load, validate, pack, unpack, and hot-swap AI bot persona rounds.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_list = sub.add_parser("list", help="List persona rounds in a magazine directory.")
    _add_mag_args(p_list)
    p_list.add_argument("--json", action="store_true", help="Emit JSON output.")

    p_load = sub.add_parser("load", help="Validate, load, and activate a persona round.")
    p_load.add_argument("target", help="Pack folder/zip path or round ID in the magazine.")
    _add_mag_args(p_load)
    p_load.add_argument("--include-avatar", action="store_true", help="Embed avatar bytes as base64 in JSON.")
    p_load.add_argument("--json", action="store_true", help="Emit full PersonaBundle JSON.")

    p_switch = sub.add_parser("switch", help="Instantly hot-swap the active persona round.")
    p_switch.add_argument("target", help="Round ID in the magazine or pack folder/zip path.")
    _add_mag_args(p_switch)
    p_switch.add_argument("--include-avatar", action="store_true", help="Embed avatar bytes as base64 in JSON.")
    p_switch.add_argument("--json", action="store_true", help="Emit swap result and PersonaBundle JSON.")

    p_current = sub.add_parser("current", help="Show the currently active persona round.")
    _add_mag_args(p_current)
    p_current.add_argument("--bundle", action="store_true", help="Emit full PersonaBundle JSON.")
    p_current.add_argument("--include-avatar", action="store_true", help="Embed avatar bytes as base64 in JSON.")
    p_current.add_argument("--json", action="store_true", help="Emit full PersonaBundle JSON.")

    p_validate = sub.add_parser("validate", help="Validate a persona round folder or .zip archive.")
    p_validate.add_argument("path", help="Path to persona folder or .zip archive.")
    p_validate.add_argument("--json", action="store_true", help="Emit JSON output.")

    p_pack = sub.add_parser("pack", help="Validate and package a persona folder into a .zip archive.")
    p_pack.add_argument("folder", help="Path to persona round folder.")
    p_pack.add_argument("-o", "--output", default=None, help="Output .zip file path.")
    p_pack.add_argument("--force", action="store_true", help="Overwrite existing output file.")
    p_pack.add_argument("--json", action="store_true", help="Emit JSON output.")

    p_unpack = sub.add_parser("unpack", help="Safely validate and extract a .zip persona round.")
    p_unpack.add_argument("zip_file", help="Path to persona round .zip archive.")
    p_unpack.add_argument("-o", "--output", default=None, help="Destination directory path.")
    p_unpack.add_argument("--force", action="store_true", help="Overwrite existing destination directory.")
    p_unpack.add_argument("--json", action="store_true", help="Emit JSON output.")

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        if args.command == "list":
            return _cmd_list(args)
        if args.command == "load":
            return _cmd_load_or_switch(args, verb="load")
        if args.command == "switch":
            return _cmd_load_or_switch(args, verb="switch")
        if args.command == "current":
            return _cmd_current(args)
        if args.command == "validate":
            return _cmd_validate(args)
        if args.command == "pack":
            return _cmd_pack(args)
        if args.command == "unpack":
            return _cmd_unpack(args)
        parser.error(f"Unknown command: {args.command}")
        return 1
    except PersonaValidationError as exc:
        if getattr(args, "json", False):
            _print_json({"valid": False, "error": str(exc), "errors": exc.errors})
        else:
            print(str(exc), file=sys.stderr)
        return 1
    except (FileNotFoundError, FileExistsError, ValueError, OSError) as exc:
        if getattr(args, "json", False):
            _print_json({"error": str(exc)})
        else:
            print(f"Error: {exc}", file=sys.stderr)
        return 1
