"""Automated pytest suite for Yodeck Photo Prep image processing pipeline."""

from __future__ import annotations

from pathlib import Path

from PIL import Image

from src.config import ProcessingConfig, load_config, save_config
from src.processor import BatchProcessor, process_single_image, scan_images


def _make_config(src: Path, dst: Path, **overrides) -> ProcessingConfig:
    return ProcessingConfig(
        source_folder=str(src),
        output_folder=str(dst),
        **overrides,
    )


def test_oversized_landscape_resized_proportionally_and_original_untouched(tmp_path: Path) -> None:
    src_dir = tmp_path / "src"
    out_dir = tmp_path / "out"
    src_dir.mkdir()

    src_img = src_dir / "landscape.png"
    Image.new("RGB", (4000, 3000), color=(40, 120, 200)).save(src_img)
    orig_bytes = src_img.read_bytes()

    cfg = _make_config(src_dir, out_dir)
    result = BatchProcessor(max_workers=2).run(cfg)

    assert result.processed_count == 1
    assert result.failed_count == 0
    assert result.batches_created == ["Batch_01"]

    out_file = out_dir / "Batch_01" / "landscape.jpg"
    assert out_file.is_file()
    with Image.open(out_file) as im:
        assert im.format == "JPEG"
        # 4000x3000 scaled to fit 1920x1080 -> height hits 1080, width = 1440
        assert im.size == (1440, 1080)

    # Original file must never be modified
    assert src_img.read_bytes() == orig_bytes


def test_exif_rotated_portrait_auto_oriented_and_metadata_stripped(tmp_path: Path) -> None:
    src_dir = tmp_path / "src"
    out_dir = tmp_path / "out"
    src_dir.mkdir()

    # Raw pixels are 3000x2000 (landscape), EXIF Orientation=6 rotates 90 deg CW -> 2000x3000 portrait
    src_img = src_dir / "phone_portrait.jpg"
    im = Image.new("RGB", (3000, 2000), color=(200, 80, 60))
    exif = im.getexif()
    exif[274] = 6  # Orientation tag = Rotate 90 CW
    im.save(src_img, format="JPEG", exif=exif.tobytes())

    cfg = _make_config(src_dir, out_dir)
    result = BatchProcessor(max_workers=2).run(cfg)

    assert result.processed_count == 1
    out_file = out_dir / "Batch_01" / "phone_portrait.jpg"
    with Image.open(out_file) as out_im:
        # After transpose: 2000x3000 -> fit inside 1920x1080 -> 720x1080 (portrait: h > w)
        assert out_im.size == (720, 1080)
        assert out_im.height > out_im.width
        # EXIF should be stripped by default
        assert len(out_im.getexif()) == 0


def test_transparent_png_flattened_to_black_and_white(tmp_path: Path) -> None:
    src_img = tmp_path / "logo.png"
    # Fully transparent image
    Image.new("RGBA", (200, 200), color=(0, 0, 0, 0)).save(src_img)

    # Default background: Black
    out_black = tmp_path / "logo_black.jpg"
    cfg_black = ProcessingConfig(bg_color_label="Black (Default)")
    process_single_image(src_img, out_black, cfg_black)
    with Image.open(out_black) as im:
        assert im.mode == "RGB"
        r, g, b = im.getpixel((100, 100))
        assert (r, g, b) == (0, 0, 0)

    # White background
    out_white = tmp_path / "logo_white.jpg"
    cfg_white = ProcessingConfig(bg_color_label="White")
    process_single_image(src_img, out_white, cfg_white)
    with Image.open(out_white) as im:
        assert im.mode == "RGB"
        r, g, b = im.getpixel((100, 100))
        assert (r, g, b) == (255, 255, 255)


def test_small_image_never_upscaled(tmp_path: Path) -> None:
    src_img = tmp_path / "small.jpg"
    Image.new("RGB", (800, 600), color=(10, 20, 30)).save(src_img)

    out_img = tmp_path / "small_out.jpg"
    cfg = ProcessingConfig(never_upscale=True)
    process_single_image(src_img, out_img, cfg)

    with Image.open(out_img) as im:
        assert im.size == (800, 600)


def test_duplicate_basenames_do_not_overwrite(tmp_path: Path) -> None:
    src_dir = tmp_path / "src"
    out_dir = tmp_path / "out"
    src_dir.mkdir()

    Image.new("RGB", (400, 300), color=(255, 0, 0)).save(src_dir / "photo.jpg")
    Image.new("RGBA", (400, 300), color=(0, 255, 0, 255)).save(src_dir / "photo.png")

    cfg = _make_config(src_dir, out_dir)
    result = BatchProcessor(max_workers=2).run(cfg)

    assert result.processed_count == 2
    assert result.failed_count == 0
    batch_dir = out_dir / "Batch_01"
    output_names = sorted(p.name for p in batch_dir.iterdir())
    assert output_names == ["photo.jpg", "photo_1.jpg"]


def test_batch_splitting_over_100_images(tmp_path: Path) -> None:
    src_dir = tmp_path / "src"
    out_dir = tmp_path / "out"
    src_dir.mkdir()

    total = 105
    for i in range(total):
        Image.new("RGB", (100, 100), color=(i % 256, 50, 50)).save(
            src_dir / f"img_{i:03d}.jpg"
        )

    cfg = _make_config(src_dir, out_dir)
    result = BatchProcessor(max_workers=4).run(cfg)

    assert result.processed_count == total
    assert result.failed_count == 0
    assert result.batches_created == ["Batch_01", "Batch_02"]

    batch1_files = list((out_dir / "Batch_01").iterdir())
    batch2_files = list((out_dir / "Batch_02").iterdir())
    assert len(batch1_files) == 100
    assert len(batch2_files) == 5


def test_corrupt_image_skipped_and_logged(tmp_path: Path) -> None:
    src_dir = tmp_path / "src"
    out_dir = tmp_path / "out"
    src_dir.mkdir()

    Image.new("RGB", (300, 200), color=(100, 150, 200)).save(src_dir / "good.jpg")
    (src_dir / "corrupt.jpg").write_bytes(b"not a valid image file at all")

    cfg = _make_config(src_dir, out_dir)
    result = BatchProcessor(max_workers=2).run(cfg)

    assert result.total_files == 2
    assert result.processed_count == 1
    assert result.failed_count == 1
    assert result.errors[0][0] == "corrupt.jpg"
    assert (out_dir / "Batch_01" / "good.jpg").is_file()


def test_scan_images_case_insensitive_and_subfolders(tmp_path: Path) -> None:
    src_dir = tmp_path / "src"
    sub_dir = src_dir / "nested"
    sub_dir.mkdir(parents=True)

    (src_dir / "A.JPG").write_bytes(b"x")
    (src_dir / "notes.txt").write_bytes(b"x")
    (sub_dir / "B.heic").write_bytes(b"x")

    top_only = scan_images(src_dir, include_subfolders=False)
    assert [p.name for p in top_only] == ["A.JPG"]

    with_sub = scan_images(src_dir, include_subfolders=True)
    assert [p.name for p in with_sub] == ["A.JPG", "B.heic"]


def test_config_persistence_roundtrip(tmp_path: Path) -> None:
    cfg_path = tmp_path / "config.json"
    cfg = ProcessingConfig(
        source_folder="C:/Photos",
        output_folder="C:/Batches",
        include_subfolders=True,
        batch_prefix="Signage_",
        quality_label="92% - Very High",
    )
    save_config(cfg, cfg_path)
    loaded = load_config(cfg_path)

    assert loaded.source_folder == "C:/Photos"
    assert loaded.output_folder == "C:/Batches"
    assert loaded.include_subfolders is True
    assert loaded.batch_prefix == "Signage_"
    assert loaded.quality == 92
