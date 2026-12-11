"""Gemini model catalog: what the user's API key can actually use.

Turns the raw ``models.list`` answer into a short, ordered list for the model
picker, describes each model in plain words, and keeps the last list on disk
so Settings can show it without a network call.

The cache never holds the API key. It is tagged with a short SHA-256
fingerprint of the key, so a list fetched for one key is not shown for
another.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, List, Optional

# The two aliases Google keeps pointed at its current Flash and Pro releases.
# They work for any key, so they are always offered, first.
ALIASES = (
    ("gemini-flash-latest", "Gemini Flash (always the latest)"),
    ("gemini-pro-latest", "Gemini Pro (always the latest)"),
)

# Retired generations: no longer accept new requests.
RETIRED_PREFIXES = ("gemini-1.0", "gemini-1.5", "gemini-2.0")
# Not text troubleshooting models.
EXCLUDED_TAGS = ("image", "tts", "audio", "live", "robotics", "embedding", "aqa", "native-audio", "computer-use")
FAMILY_ORDER = {"pro": 0, "flash": 1, "flash-lite": 2}
STAGE_ORDER = {"stable": 0, "preview": 1, "experimental": 2}
CACHE_MAX_AGE_HOURS = 24


@dataclass(frozen=True)
class ModelInfo:
    id: str
    display_name: str
    description: str = ""
    version: str = ""
    input_token_limit: Optional[int] = None
    output_token_limit: Optional[int] = None
    thinking: Optional[bool] = None
    stage: str = "stable"  # stable | preview | experimental | alias
    family: str = ""  # pro | flash | flash-lite | ""

    @property
    def is_alias(self) -> bool:
        return self.stage == "alias"

    def label(self) -> str:
        """Text for the combo box: readable name, then the exact ID."""
        tag = {"preview": " · preview", "experimental": " · experimental"}.get(self.stage, "")
        if self.is_alias:
            return f"{self.display_name} — {self.id}"
        return f"{self.display_name}{tag} — {self.id}"

    def summary(self) -> str:
        """One plain-language line for the Capabilities row."""
        if self.is_alias:
            family = "Pro" if "pro" in self.id else "Flash"
            return (f"Follows Google's current {family} release, so it keeps working when models are retired. "
                    "The exact model behind it can change.")
        parts = []
        if self.input_token_limit:
            parts.append(f"reads up to {self.input_token_limit:,} tokens")
        if self.output_token_limit:
            parts.append(f"answers up to {self.output_token_limit:,} tokens")
        if self.thinking is True:
            parts.append("supports thinking")
        elif self.thinking is False:
            parts.append("no thinking")
        text = (", ".join(parts).capitalize() + ".") if parts else "Google did not publish limits for this model."
        if self.stage == "preview":
            text += " Preview: may change or be removed at short notice."
        elif self.stage == "experimental":
            text += " Experimental: not meant for everyday use."
        return text

    def tooltip(self) -> str:
        return "\n".join(x for x in (self.display_name, self.id, self.description.strip(), self.summary()) if x)


def alias_models() -> List[ModelInfo]:
    return [ModelInfo(id=model_id, display_name=name, stage="alias", family="pro" if "pro" in model_id else "flash")
            for model_id, name in ALIASES]


def _stage(model_id: str) -> str:
    lowered = model_id.lower()
    if "exp" in lowered.split("-") or "-exp-" in lowered or lowered.endswith("-exp"):
        return "experimental"
    if "preview" in lowered:
        return "preview"
    return "stable"


def _family(model_id: str) -> str:
    lowered = model_id.lower()
    if "flash-lite" in lowered:
        return "flash-lite"
    if "flash" in lowered:
        return "flash"
    if "pro" in lowered:
        return "pro"
    return ""


def _generation(model_id: str) -> float:
    match = re.match(r"gemini-(\d+(?:\.\d+)?)", model_id)
    return float(match.group(1)) if match else 0.0


def is_usable(model_id: str, supported_actions: Iterable[str]) -> bool:
    """A model the troubleshooting flow can call with generateContent."""
    lowered = model_id.lower()
    return (lowered.startswith("gemini-")
            and "generateContent" in list(supported_actions or [])
            and not lowered.startswith(RETIRED_PREFIXES)
            and not lowered.endswith("-latest")
            and not any(tag in lowered for tag in EXCLUDED_TAGS))


def _int_or_none(value: Any) -> Optional[int]:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return None
    return number if number > 0 else None


def from_sdk(model: Any) -> Optional[ModelInfo]:
    """Convert one google-genai ``types.Model``; None when it is not usable."""
    model_id = str(getattr(model, "name", "") or "").removeprefix("models/")
    if not is_usable(model_id, getattr(model, "supported_actions", None) or []):
        return None
    thinking = getattr(model, "thinking", None)
    return ModelInfo(
        id=model_id,
        display_name=str(getattr(model, "display_name", "") or model_id),
        description=str(getattr(model, "description", "") or ""),
        version=str(getattr(model, "version", "") or ""),
        input_token_limit=_int_or_none(getattr(model, "input_token_limit", None)),
        output_token_limit=_int_or_none(getattr(model, "output_token_limit", None)),
        thinking=thinking if isinstance(thinking, bool) else None,
        stage=_stage(model_id),
        family=_family(model_id),
    )


def sort_models(models: Iterable[ModelInfo]) -> List[ModelInfo]:
    """Stable before preview, newest generation first, then Pro, Flash, Flash-Lite."""
    unique = {m.id: m for m in models}
    return sorted(unique.values(), key=lambda m: (
        STAGE_ORDER.get(m.stage, 3), -_generation(m.id), FAMILY_ORDER.get(m.family, 3), m.id))


def key_fingerprint(api_key: str) -> str:
    return hashlib.sha256(api_key.strip().encode("utf-8")).hexdigest()[:16] if api_key.strip() else ""


def default_cache_path() -> Path:
    return Path.home() / ".winsayver" / "model_catalog.json"


@dataclass
class CachedCatalog:
    models: List[ModelInfo]
    fetched_at: datetime

    def age_hours(self, now: Optional[datetime] = None) -> float:
        now = now or datetime.now(timezone.utc)
        return max(0.0, (now - self.fetched_at).total_seconds() / 3600)

    def is_stale(self, now: Optional[datetime] = None) -> bool:
        return self.age_hours(now) >= CACHE_MAX_AGE_HOURS


def save_cache(models: List[ModelInfo], api_key: str, path: Optional[Path] = None,
               now: Optional[datetime] = None) -> None:
    path = path or default_cache_path()
    payload = {
        "key_fingerprint": key_fingerprint(api_key),
        "fetched_at": (now or datetime.now(timezone.utc)).isoformat(),
        "models": [asdict(m) for m in models],
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(payload, indent=1), encoding="utf-8")
    temp.replace(path)  # atomic on the same volume


def load_cache(api_key: str, path: Optional[Path] = None) -> Optional[CachedCatalog]:
    """The saved list for this key, or None (missing, other key, or unreadable)."""
    path = path or default_cache_path()
    fingerprint = key_fingerprint(api_key)
    if not fingerprint:
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if data.get("key_fingerprint") != fingerprint:
            return None
        fetched_at = datetime.fromisoformat(data["fetched_at"])
        if fetched_at.tzinfo is None:
            fetched_at = fetched_at.replace(tzinfo=timezone.utc)
        fields = set(ModelInfo.__dataclass_fields__)
        models = [ModelInfo(**{k: v for k, v in item.items() if k in fields}) for item in data.get("models", [])]
        return CachedCatalog(models=sort_models(models), fetched_at=fetched_at)
    except (OSError, ValueError, KeyError, TypeError):
        return None


def describe_age(fetched_at: datetime, now: Optional[datetime] = None) -> str:
    minutes = int(((now or datetime.now(timezone.utc)) - fetched_at).total_seconds() // 60)
    if minutes < 1:
        return "just now"
    if minutes < 60:
        return f"{minutes} min ago"
    hours = minutes // 60
    if hours < 48:
        return f"{hours} h ago"
    return f"{hours // 24} days ago"
