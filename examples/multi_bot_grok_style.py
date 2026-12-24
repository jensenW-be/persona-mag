#!/usr/bin/env python3
"""Grok-Bot-style multi-bot fleet adapter example for PersonaMag.

Demonstrates multiple named bot slots sharing a single local magazine
directory. Each bot independently loads and hot-swaps its own round
without restarting the fleet, and failed swaps keep the previous round active.

Run from the repository root:
    python3 examples/multi_bot_grok_style.py
"""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path
from typing import Any

# Allow running directly from the repo root without installing.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from personamag import Magazine, PersonaBundle, PersonaValidationError  # noqa: E402


class MultiBotRouter:
    """Routes messages to named bot slots backed by one shared magazine."""

    def __init__(self, magazine_dir: str | Path) -> None:
        self.magazine_dir = Path(magazine_dir)
        self.slots: dict[str, Magazine] = {}

    def register_bot(self, slot_name: str, initial_round: str | None = None) -> Magazine:
        mag = Magazine(
            self.magazine_dir,
            slot=slot_name,
            on_swap=lambda old, new, s=slot_name: self._log_swap(s, old, new),
        )
        self.slots[slot_name] = mag
        if initial_round is not None:
            mag.load(initial_round)
        return mag

    def _log_swap(
        self, slot: str, unloaded: dict[str, Any] | None, active: PersonaBundle
    ) -> None:
        prev = unloaded["id"] if unloaded else "(none)"
        print(f"[fleet:{slot}] {prev} -> {active.id} v{active.version}")

    def switch_bot(self, slot_name: str, target_round: str) -> PersonaBundle:
        mag = self.slots[slot_name]
        result = mag.switch(target_round)
        return result.active

    def dispatch(self, slot_name: str, user_text: str) -> dict[str, Any]:
        bundle = self.slots[slot_name].current()
        if bundle is None:
            raise RuntimeError(f"Bot slot {slot_name!r} has no active persona.")
        return {
            "bot_slot": slot_name,
            "active_round": f"{bundle.id}@{bundle.version}",
            "system_prompt": bundle.render_system_prompt(include_skills=True),
            "style": bundle.style,
            "voice": bundle.voice,
            "user_input": user_text,
        }

    def fleet_status(self) -> dict[str, str | None]:
        return {
            slot: (f"{b.id}@{b.version}" if (b := mag.current()) is not None else None)
            for slot, mag in self.slots.items()
        }


def _create_placeholder_round(parent: Path, round_id: str, label: str) -> Path:
    round_dir = parent / round_id
    round_dir.mkdir(parents=True, exist_ok=True)
    manifest = {
        "schema_version": "1.0",
        "id": round_id,
        "name": label,
        "version": "0.1.0",
        "author": "Example Author",
        "description": f"Placeholder round ({label}) for multi-bot demo.",
        "tags": ["example"],
        "prompt": "prompt.md",
    }
    (round_dir / "persona.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    (round_dir / "prompt.md").write_text(
        f"<!-- Replace with your own system prompt for {label}. -->\n",
        encoding="utf-8",
    )
    return round_dir


def main() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        mag_dir = Path(tmp) / "magazine"
        _create_placeholder_round(mag_dir, "slot-alpha-round", "Placeholder Alpha")
        _create_placeholder_round(mag_dir, "slot-beta-round", "Placeholder Beta")
        _create_placeholder_round(mag_dir, "slot-gamma-round", "Placeholder Gamma")

        # Also create an intentionally broken round to show safe swap rollback.
        broken = mag_dir / "broken-round"
        broken.mkdir(parents=True)
        (broken / "persona.json").write_text('{"name": "Broken"}', encoding="utf-8")

        fleet = MultiBotRouter(mag_dir)
        fleet.register_bot("bot-1", "slot-alpha-round")
        fleet.register_bot("bot-2", "slot-beta-round")

        print("Initial fleet:", json.dumps(fleet.fleet_status()))

        # Hot-swap only bot-1; bot-2 keeps running undisturbed.
        fleet.switch_bot("bot-1", "slot-gamma-round")
        print("After swap:   ", json.dumps(fleet.fleet_status()))

        # Attempt to swap bot-2 to a malformed round -> rejected, bot-2 stays active.
        try:
            fleet.switch_bot("bot-2", "broken-round")
        except PersonaValidationError as exc:
            print(f"[fleet:bot-2] Swap rejected safely ({len(exc.errors)} error(s))")
        print("After reject: ", json.dumps(fleet.fleet_status()))

        print("Dispatch bot-1:", json.dumps(fleet.dispatch("bot-1", "ping"), indent=2))


if __name__ == "__main__":
    main()
