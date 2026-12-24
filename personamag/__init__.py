"""PersonaMag: a magazine system for AI bot personas (stdlib only)."""

from .loader import (
    AvatarAsset,
    Magazine,
    PersonaBundle,
    SkillAsset,
    SwapResult,
    load_pack,
)
from .packer import pack_round, unpack_round
from .validator import (
    SCHEMA_VERSION,
    PersonaValidationError,
    ValidationResult,
    slugify,
    validate_manifest,
    validate_pack,
    validate_slot,
)

__all__ = [
    "SCHEMA_VERSION",
    "AvatarAsset",
    "Magazine",
    "PersonaBundle",
    "PersonaValidationError",
    "SkillAsset",
    "SwapResult",
    "ValidationResult",
    "load_pack",
    "pack_round",
    "slugify",
    "unpack_round",
    "validate_manifest",
    "validate_pack",
    "validate_slot",
]
