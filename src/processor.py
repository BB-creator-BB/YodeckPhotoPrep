"""Core image processing pipeline and multi-threaded batch processor."""

from __future__ import annotations

import concurrent.futures
import io
import os
import shutil
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

from PIL import Image, ImageCms, ImageOps
from pillow_heif import register_heif_opener

from src.config import ProcessingConfig

# Register HEIC/HEIF opener natively with Pillow at startup
register_heif_opener()

SUPPORTED_EXTENSIONS: frozenset[str] = frozenset(
    {
        ".jpg",
        ".jpeg",
        ".png",
        ".webp",
        ".heic",
        ".heif",
        ".bmp",
        ".tif",
        ".tiff",
    }
)

ProgressCallback = Callable[[int, int, str], None]


@dataclass
class ProcessingResult:
    """Summary of a completed (or cancelled) batch run."""

    total_files: int = 0
    processed_count: int = 0
    errors: list[tuple[str, str]] = field(default_factory=list)
    total_original_bytes: int = 0
    total_output_bytes: int = 0
    batches_created: list[str] = field(default_factory=list)
    cancelled: bool = False

    @property
    def failed_count(self) -> int:
        return len(self.errors)

    @property
    def reduction_percent(self) -> float:
        if self.total_original_bytes <= 0:
            return 0.0
        saved = self.total_original_bytes - self.total_output_bytes
        return (saved / self.total_original_bytes) * 100.0


def scan_images(source_dir: Path | str, include_subfolders: bool = False) -> list[Path]:
    """Return all supported image files in source_dir sorted alphabetically by filename."""
    root = Path(source_dir)
    if not root.is_dir():
        return []

    found: list[Path] = []
    if include_subfolders:
        for dirpath, _, filenames in os.walk(root):
            for name in filenames:
                p = Path(dirpath) / name
                if p.suffix.lower() in SUPPORTED_EXTENSIONS:
                    found.append(p)
    else:
        for entry in root.iterdir():
            if entry.is_file() and entry.suffix.lower() in SUPPORTED_EXTENSIONS:
                found.append(entry)

    # Sort alphabetically by filename (case-insensitive), tie-break by full path
    found.sort(key=lambda p: (p.name.lower(), str(p).lower()))
    return found


def has_existing_output(output_dir: Path | str, batch_prefix: str = "Batch_") -> bool:
    """Return True if output_dir already contains files or Batch_* folders."""
    out = Path(output_dir)
    if not out.is_dir():
        return False
    prefix_lower = batch_prefix.lower()
    for entry in out.iterdir():
        if entry.is_file():
            return True
        if entry.is_dir() and entry.name.lower().startswith(prefix_lower):
            return True
    return False


def clear_existing_batches(output_dir: Path | str, batch_prefix: str = "Batch_") -> None:
    """Remove existing Batch_* folders and top-level image files in output_dir."""
    out = Path(output_dir)
    if not out.is_dir():
        return
    prefix_lower = batch_prefix.lower()
    for entry in list(out.iterdir()):
        if entry.is_dir() and entry.name.lower().startswith(prefix_lower):
            shutil.rmtree(entry, ignore_errors=False)
        elif entry.is_file() and entry.suffix.lower() in SUPPORTED_EXTENSIONS:
            entry.unlink()


def _has_alpha(img: Image.Image) -> bool:
    """Return True if the image has an alpha channel or palette transparency."""
    if img.mode in ("RGBA", "LA", "PA"):
        return True
    if img.mode == "P" and "transparency" in img.info:
        return True
    return False


def _convert_to_srgb(img: Image.Image) -> Image.Image:
    """Convert embedded ICC color profile (e.g., Display P3, Adobe RGB) to sRGB."""
    icc_profile = img.info.get("icc_profile")
    if not icc_profile:
        return img

    try:
        src_profile = ImageCms.ImageCmsProfile(io.BytesIO(icc_profile))
        dst_profile = ImageCms.createProfile("sRGB")

        # Preserve alpha channel if present during ICC conversion
        if _has_alpha(img):
            rgba = img.convert("RGBA")
            rgb = rgba.convert("RGB")
            alpha = rgba.getchannel("A")
            converted_rgb = ImageCms.profileToProfile(
                rgb,
                src_profile,
                dst_profile,
                renderingIntent=ImageCms.Intent.PERCEPTUAL,
                outputMode="RGB",
            )
            if converted_rgb is not None:
                converted_rgb.putalpha(alpha)
                return converted_rgb
            return rgba
        else:
            src_mode = img.mode if img.mode in ("RGB", "CMYK", "LAB") else "RGB"
            work_img = img if img.mode == src_mode else img.convert("RGB")
            converted = ImageCms.profileToProfile(
                work_img,
                src_profile,
                dst_profile,
                renderingIntent=ImageCms.Intent.PERCEPTUAL,
                outputMode="RGB",
            )
            return converted if converted is not None else work_img
    except Exception:
        # Clean fallback if ICC profile is malformed or unsupported
        if _has_alpha(img):
            return img.convert("RGBA")
        return img.convert("RGB")


def _resize_image(
    img: Image.Image,
    max_resolution: Optional[tuple[int, int]],
    never_upscale: bool,
) -> Image.Image:
    """Resize proportionally to fit inside max_resolution using Lanczos."""
    if max_resolution is None:
        return img

    max_w, max_h = max_resolution
    orig_w, orig_h = img.size
    if orig_w <= 0 or orig_h <= 0:
        return img

    scale = min(max_w / orig_w, max_h / orig_h)
    if never_upscale and scale >= 1.0:
        return img

    if abs(scale - 1.0) < 1e-9:
        return img

    new_w = max(1, round(orig_w * scale))
    new_h = max(1, round(orig_h * scale))
    return img.resize((new_w, new_h), Image.Resampling.LANCZOS)


def _flatten_alpha(
    img: Image.Image, bg_color: tuple[int, int, int]
) -> Image.Image:
    """Composite transparent images onto a solid RGB background."""
    if _has_alpha(img):
        rgba = img.convert("RGBA")
        background = Image.new("RGB", rgba.size, bg_color)
        background.paste(rgba, mask=rgba.getchannel("A"))
        return background
    if img.mode != "RGB":
        return img.convert("RGB")
    return img


def process_single_image(
    src_path: Path, dst_path: Path, config: ProcessingConfig
) -> tuple[int, int]:
    """Process one image according to config and save to dst_path.

    Returns (original_bytes, output_bytes). Never modifies src_path.
    """
    original_bytes = src_path.stat().st_size

    with Image.open(src_path) as opened:
        # Preserve raw EXIF bytes before transforms if user disabled stripping
        raw_exif = opened.info.get("exif") if not config.strip_metadata else None

        img: Image.Image = opened
        # 1. Auto-orient via EXIF orientation
        if config.auto_rotate:
            img = ImageOps.exif_transpose(img)

        # 2. Convert embedded color profile to sRGB
        if config.convert_srgb:
            img = _convert_to_srgb(img)

        # 3. Resize proportionally with Lanczos
        img = _resize_image(img, config.max_resolution, config.never_upscale)

        # 4. Prepare mode & flatten transparency for non-alpha formats (JPEG)
        out_format = config.output_format
        if out_format == "JPEG":
            img = _flatten_alpha(img, config.bg_color)
        else:
            if _has_alpha(img):
                img = img.convert("RGBA")
            elif img.mode != "RGB":
                img = img.convert("RGB")

        # 5. Save with format-specific options (strip metadata when enabled)
        dst_path.parent.mkdir(parents=True, exist_ok=True)
        save_kwargs: dict[str, object] = {}

        if out_format == "JPEG":
            save_kwargs["quality"] = config.quality
            save_kwargs["optimize"] = True
        elif out_format == "PNG":
            save_kwargs["optimize"] = True
        elif out_format == "WEBP":
            save_kwargs["quality"] = config.quality
            save_kwargs["method"] = 4

        if not config.strip_metadata and raw_exif:
            save_kwargs["exif"] = raw_exif

        img.save(dst_path, format=out_format, **save_kwargs)

    output_bytes = dst_path.stat().st_size
    return original_bytes, output_bytes


def plan_output_paths(
    source_files: list[Path],
    output_dir: Path,
    config: ProcessingConfig,
) -> tuple[list[tuple[Path, Path]], list[str]]:
    """Pre-assign each source file to its deterministic batch folder and collision-free path.

    Returns (list of (src_path, dst_path), list of batch folder names created).
    """
    batch_size = config.batch_size
    prefix = config.sanitized_batch_prefix
    ext = config.output_extension

    plan: list[tuple[Path, Path]] = []
    batch_names: list[str] = []
    seen_batches: set[str] = set()
    # Track allocated lowercase paths per folder to prevent Windows filename collisions
    used_names_per_dir: dict[Path, set[str]] = {}

    for idx, src in enumerate(source_files):
        if batch_size > 0:
            batch_num = (idx // batch_size) + 1
            batch_name = f"{prefix}{batch_num:02d}"
            target_dir = output_dir / batch_name
            if batch_name not in seen_batches:
                seen_batches.add(batch_name)
                batch_names.append(batch_name)
        else:
            target_dir = output_dir

        used = used_names_per_dir.setdefault(target_dir, set())
        # Also account for any pre-existing files on disk (e.g., "Add alongside")
        if not used and target_dir.is_dir():
            for existing in target_dir.iterdir():
                if existing.is_file():
                    used.add(existing.name.lower())

        stem = src.stem
        candidate_name = f"{stem}{ext}"
        counter = 1
        while candidate_name.lower() in used:
            candidate_name = f"{stem}_{counter}{ext}"
            counter += 1

        used.add(candidate_name.lower())
        plan.append((src, target_dir / candidate_name))

    return plan, batch_names


class BatchProcessor:
    """Runs the image pipeline across a folder using a ThreadPoolExecutor."""

    def __init__(self, max_workers: Optional[int] = None) -> None:
        cpu_count = os.cpu_count() or 4
        self.max_workers = max_workers or min(8, max(2, cpu_count))

    def run(
        self,
        config: ProcessingConfig,
        progress_callback: Optional[ProgressCallback] = None,
        cancel_event: Optional[threading.Event] = None,
    ) -> ProcessingResult:
        source_dir = Path(config.source_folder)
        output_dir = Path(config.output_folder)
        source_files = scan_images(source_dir, config.include_subfolders)

        result = ProcessingResult(total_files=len(source_files))
        if not source_files:
            return result

        output_dir.mkdir(parents=True, exist_ok=True)
        plan, planned_batches = plan_output_paths(source_files, output_dir, config)

        cancel = cancel_event or threading.Event()
        completed = 0
        lock = threading.Lock()
        actual_batches: set[str] = set()

        def _worker(src: Path, dst: Path) -> tuple[Path, Path, Optional[tuple[int, int]], Optional[str]]:
            if cancel.is_set():
                return src, dst, None, None
            try:
                sizes = process_single_image(src, dst, config)
                return src, dst, sizes, None
            except Exception as exc:
                return src, dst, None, str(exc)

        with concurrent.futures.ThreadPoolExecutor(max_workers=self.max_workers) as executor:
            futures = [executor.submit(_worker, src, dst) for src, dst in plan]
            for future in concurrent.futures.as_completed(futures):
                src, dst, sizes, err = future.result()
                if cancel.is_set() and sizes is None and err is None:
                    result.cancelled = True
                    continue

                with lock:
                    completed += 1
                    if err is not None:
                        result.errors.append((src.name, err))
                    elif sizes is not None:
                        orig_b, out_b = sizes
                        result.processed_count += 1
                        result.total_original_bytes += orig_b
                        result.total_output_bytes += out_b
                        if config.batch_size > 0:
                            actual_batches.add(dst.parent.name)

                    if progress_callback is not None:
                        progress_callback(completed, result.total_files, src.name)

                if cancel.is_set():
                    result.cancelled = True
                    for pending in futures:
                        pending.cancel()

        # Preserve sequential order of actually created batch folders
        result.batches_created = [b for b in planned_batches if b in actual_batches]
        return result
