#!/usr/bin/env python3
"""Generic chat bot adapter example for PersonaMag.

Demonstrates how any single-bot framework consumes a PersonaBundle
(system prompt + style + voice settings) and hot-swaps personas mid-session
without restarting the bot.

Run from the repository root:
    python3 examples/generic_chatbot.py
"""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path
from typing import Any

# Allow running directly from the repo root without installing.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from personamag import Magazine, PersonaBundle, SwapResult  # noqa: E402


class GenericChatBotAdapter:
    """Framework-agnostic chat bot wrapper backed by a PersonaMag Magazine."""

    def __init__(self, magazine_dir: str | Path, slot: str = "default") -> None:
        self.history: list[dict[str, str]] = []
        self.magazine = Magazine(magazine_dir, slot=slot, on_swap=self._on_persona_swap)

    def _on_persona_swap(
        self, unloaded: dict[str, Any] | None, active: PersonaBundle
    ) -> None:
        prev = unloaded["id"] if unloaded else "(none)"
        print(f"[adapter] Swapped persona: {prev} -> {active.id} v{active.version}")

    def build_llm_request(self, user_message: str) -> dict[str, Any]:
        """Convert the active PersonaBundle into a generic LLM API payload."""
        bundle = self.magazine.current()
        if bundle is None:
            raise RuntimeError("No persona round is currently loaded.")

        messages = [
            {"role": "system", "content": bundle.render_system_prompt(include_skills=True)},
            *self.history,
            {"role": "user", "content": user_message},
        ]

        style = bundle.style or {}
        generation_params = {
            k: style[k]
            for k in ("temperature", "top_p", "max_tokens")
            if style.get(k) is not None
        }

        return {
            "persona_id": bundle.id,
            "persona_version": bundle.version,
            "messages": messages,
            "generation": generation_params,
            "voice": bundle.voice,
        }

    def hot_swap(self, target: str) -> SwapResult:
        """Validate, unload current, load next, and confirm active persona."""
        return self.magazine.switch(target)


def _create_placeholder_round(parent: Path, round_id: str, label: str, temp: float) -> Path:
    """Create a neutral structural placeholder round for demonstration only."""
    round_dir = parent / round_id
    round_dir.mkdir(parents=True, exist_ok=True)
    manifest = {
        "schema_version": "1.0",
        "id": round_id,
        "name": label,
        "version": "0.1.0",
        "author": "Example Author",
        "description": f"Placeholder round ({label}) for adapter demo.",
        "tags": ["example"],
        "prompt": "prompt.md",
        "style": {"temperature": temp, "verbosity": "balanced"},
        "voice": {"language": "en", "speed": 1.0},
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
        _create_placeholder_round(mag_dir, "round-a", "Placeholder A", temp=0.3)
        _create_placeholder_round(mag_dir, "round-b", "Placeholder B", temp=0.8)

        bot = GenericChatBotAdapter(mag_dir)
        bot.hot_swap("round-a")
        print(json.dumps(bot.build_llm_request("Hello"), indent=2))

        # Hot-swap without restarting the bot instance.
        res = bot.hot_swap("round-b")
        print(f"Active confirmed: {res.active.id} ({res.elapsed_ms:.2f} ms)")
        print(json.dumps(bot.build_llm_request("Status?"), indent=2))


if __name__ == "__main__":
    main()
