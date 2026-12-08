"""Configuration model, preset mappings, and %APPDATA% persistence."""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Optional

APP_NAME = "YodeckPhotoPrep"

# Dropdown presets — keys match the exact UI labels
RESOLUTION_OPTIONS: dict[str, Optional[tuple[int, int]]] = {
    "1920 × 1080 (Full HD - Default)": (1920, 1080),
    "3840 × 2160 (4K UHD)": (3840, 2160),
    "1080 × 1920 (Portrait Full HD)": (1080, 1920),
    "2160 × 3840 (Portrait 4K)": (2160, 3840),
    "1280 × 720 (HD 720p)": (1280, 720),
    "Original Size (No Resize)": None,
}

BATCH_SIZE_OPTIONS: dict[str, int] = {
    "100 files per folder (Yodeck Limit - Default)": 100,
    "50 files per folder": 50,
    "250 files per folder": 250,
    "No Batching (Single Output Folder)": 0,
}

QUALITY_OPTIONS: dict[str, int] = {
    "85% - TV Optimal (Default)": 85,
    "92% - Very High": 92,
    "75% - Balanced / Smaller": 75,
    "65% - Compact": 65,
}

FORMAT_OPTIONS: dict[str, tuple[str, str]] = {
    "JPEG (.jpg) - Default": ("JPEG", ".jpg"),
    "PNG (.png)": ("PNG", ".png"),
    "WebP (.webp)": ("WEBP", ".webp"),
}

BG_COLOR_OPTIONS: dict[str, tuple[int, int, int]] = {
    "Black (Default)": (0, 0, 0),
    "White": (255, 255, 255),
}

DEFAULT_RESOLUTION_LABEL = "1920 × 1080 (Full HD - Default)"
DEFAULT_BATCH_SIZE_LABEL = "100 files per folder (Yodeck Limit - Default)"
DEFAULT_QUALITY_LABEL = "85% - TV Optimal (Default)"
DEFAULT_FORMAT_LABEL = "JPEG (.jpg) - Default"
DEFAULT_BG_COLOR_LABEL = "Black (Default)"


@dataclass
class ProcessingConfig:
    """User-configurable settings for Yodeck Photo Prep."""

    source_folder: str = ""
    output_folder: str = ""
    include_subfolders: bool = False

    resolution_label: str = DEFAULT_RESOLUTION_LABEL
    batch_size_label: str = DEFAULT_BATCH_SIZE_LABEL
    quality_label: str = DEFAULT_QUALITY_LABEL
    format_label: str = DEFAULT_FORMAT_LABEL
    bg_color_label: str = DEFAULT_BG_COLOR_LABEL

    batch_prefix: str = "Batch_"
    auto_rotate: bool = True
    convert_srgb: bool = True
    strip_metadata: bool = True
    never_upscale: bool = True

    @property
    def max_resolution(self) -> Optional[tuple[int, int]]:
        return RESOLUTION_OPTIONS.get(
            self.resolution_label, RESOLUTION_OPTIONS[DEFAULT_RESOLUTION_LABEL]
        )

    @property
    def batch_size(self) -> int:
        return BATCH_SIZE_OPTIONS.get(
            self.batch_size_label, BATCH_SIZE_OPTIONS[DEFAULT_BATCH_SIZE_LABEL]
        )

    @property
    def quality(self) -> int:
        return QUALITY_OPTIONS.get(
            self.quality_label, QUALITY_OPTIONS[DEFAULT_QUALITY_LABEL]
        )

    @property
    def output_format(self) -> str:
        return FORMAT_OPTIONS.get(
            self.format_label, FORMAT_OPTIONS[DEFAULT_FORMAT_LABEL]
        )[0]

    @property
    def output_extension(self) -> str:
        return FORMAT_OPTIONS.get(
            self.format_label, FORMAT_OPTIONS[DEFAULT_FORMAT_LABEL]
        )[1]

    @property
    def bg_color(self) -> tuple[int, int, int]:
        return BG_COLOR_OPTIONS.get(
            self.bg_color_label, BG_COLOR_OPTIONS[DEFAULT_BG_COLOR_LABEL]
        )

    @property
    def sanitized_batch_prefix(self) -> str:
        prefix = self.batch_prefix.strip()
        # Strip characters invalid in Windows folder names
        invalid_chars = '<>:"/\\|?*'
        for ch in invalid_chars:
            prefix = prefix.replace(ch, "")
        return prefix or "Batch_"


def get_config_path() -> Path:
    """Return %APPDATA%\\YodeckPhotoPrep\\config.json (with fallback to home dir)."""
    appdata = os.environ.get("APPDATA")
    if appdata:
        base = Path(appdata)
    else:
        base = Path.home() / ".config"
    return base / APP_NAME / "config.json"


def load_config(config_path: Optional[Path] = None) -> ProcessingConfig:
    """Load saved preferences from disk, falling back to defaults on any error."""
    path = config_path or get_config_path()
    defaults = ProcessingConfig()
    if not path.is_file():
        return defaults
    try:
        with path.open("r", encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict):
            return defaults

        # Validate dropdown labels against known presets
        if data.get("resolution_label") not in RESOLUTION_OPTIONS:
            data["resolution_label"] = DEFAULT_RESOLUTION_LABEL
        if data.get("batch_size_label") not in BATCH_SIZE_OPTIONS:
            data["batch_size_label"] = DEFAULT_BATCH_SIZE_LABEL
        if data.get("quality_label") not in QUALITY_OPTIONS:
            data["quality_label"] = DEFAULT_QUALITY_LABEL
        if data.get("format_label") not in FORMAT_OPTIONS:
            data["format_label"] = DEFAULT_FORMAT_LABEL
        if data.get("bg_color_label") not in BG_COLOR_OPTIONS:
            data["bg_color_label"] = DEFAULT_BG_COLOR_LABEL

        valid_fields = {k: v for k, v in data.items() if k in asdict(defaults)}
        return ProcessingConfig(**valid_fields)
    except Exception:
        return defaults


def save_config(config: ProcessingConfig, config_path: Optional[Path] = None) -> None:
    """Persist user preferences to %APPDATA%\\YodeckPhotoPrep\\config.json."""
    path = config_path or get_config_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", encoding="utf-8") as f:
            json.dump(asdict(config), f, indent=2)
    except Exception:
        # Non-fatal if config cannot be saved (e.g., restricted permissions)
        pass
