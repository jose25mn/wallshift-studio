from __future__ import annotations

from pathlib import Path

from dataclasses import dataclass, replace

from PIL import Image, ImageChops, ImageEnhance, ImageFilter, ImageOps, ImageStat

from .config import AppConfig, MonitorProfile
from .upscaler import upscale_with_realesrgan


INPUT_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tiff"}
Image.MAX_IMAGE_PIXELS = 350_000_000
MAX_WORKING_SOURCE_PIXELS = 8_500_000
FALLBACK_UPSCALER_MODEL = "realesr-animevideov3"
FALLBACK_UPSCALER_TILE = 256
FALLBACK_UPSCALER_SCALE = 2
UPSCALE_CACHE_VERSION = "q4"


@dataclass(frozen=True)
class ConversionResult:
    path: Path
    source_size: tuple[int, int]
    working_size: tuple[int, int]
    output_size: tuple[int, int]
    profile: MonitorProfile
    upscaled: bool


def convert_image(input_path: Path, config: AppConfig, output_dir: Path) -> list[ConversionResult]:
    output_dir.mkdir(parents=True, exist_ok=True)
    results: list[ConversionResult] = []

    with Image.open(input_path) as original:
        image = normalize_source_image(
            ImageOps.exif_transpose(original).convert("RGB"),
            input_path,
            output_dir,
        )
        prepared_path = normalized_source_path(input_path, image, output_dir)
        working_path = prepare_working_image(prepared_path, image.size, config, output_dir)
        with Image.open(working_path) as working_original:
            working_image = ImageOps.exif_transpose(working_original).convert("RGB")

        for profile in config.profiles:
            converted = fit_to_profile(working_image, profile, config)
            destination = output_dir / _output_name(input_path, profile, config.output_format)
            save_image(converted, destination, config)
            results.append(
                ConversionResult(
                    path=destination,
                    source_size=image.size,
                    working_size=working_image.size,
                    output_size=converted.size,
                    profile=profile,
                    upscaled=working_path != input_path,
                )
            )

    return results


def batch_convert(input_dir: Path, config: AppConfig, output_dir: Path) -> list[ConversionResult]:
    results: list[ConversionResult] = []
    for input_path in sorted(input_dir.rglob("*")):
        if input_path.is_file() and input_path.suffix.lower() in INPUT_EXTENSIONS:
            results.extend(convert_image(input_path, config, output_dir))
    return results


def fit_to_profile(image: Image.Image, profile: MonitorProfile, config: AppConfig) -> Image.Image:
    target = (profile.width, profile.height)

    if profile.fit == "stretch":
        return enhance_image(image.resize(target, Image.Resampling.LANCZOS), config)

    if profile.fit == "contain":
        background = ImageOps.fit(image, target, Image.Resampling.LANCZOS)
        background = background.filter(ImageFilter.GaussianBlur(radius=36))
        foreground = ImageOps.contain(image, target, Image.Resampling.LANCZOS)
        foreground = enhance_image(foreground, config)
        x = (profile.width - foreground.width) // 2
        y = (profile.height - foreground.height) // 2
        background.paste(foreground, (x, y))
        return enhance_image(background, config)

    return enhance_image(
        ImageOps.fit(image, target, Image.Resampling.LANCZOS, centering=(0.5, 0.5)),
        config,
    )


def normalize_source_image(image: Image.Image, source_path: Path, output_dir: Path) -> Image.Image:
    if image.width * image.height <= MAX_WORKING_SOURCE_PIXELS:
        return image

    normalized = image.copy()
    normalized.thumbnail(_max_size_for_pixels(normalized.size, MAX_WORKING_SOURCE_PIXELS), Image.Resampling.LANCZOS)
    normalized_dir = output_dir / "normalized"
    normalized_dir.mkdir(parents=True, exist_ok=True)
    destination = normalized_dir / f"{source_path.stem}-source-normalized.jpg"
    normalized.save(destination, format="JPEG", quality=96, optimize=True, progressive=True)
    return normalized


def normalized_source_path(source_path: Path, image: Image.Image, output_dir: Path) -> Path:
    if image.width * image.height > MAX_WORKING_SOURCE_PIXELS:
        return output_dir / "normalized" / f"{source_path.stem}-source-normalized.jpg"
    normalized_path = output_dir / "normalized" / f"{source_path.stem}-source-normalized.jpg"
    return normalized_path if normalized_path.exists() else source_path


def enhance_image(image: Image.Image, config: AppConfig) -> Image.Image:
    if config.enhance == "none":
        return image

    sharpened = image.filter(ImageFilter.UnsharpMask(radius=1.2, percent=120, threshold=3))
    contrasted = ImageEnhance.Contrast(sharpened).enhance(1.06)
    return ImageEnhance.Sharpness(contrasted).enhance(1.08)


def prepare_working_image(
    input_path: Path,
    source_size: tuple[int, int],
    config: AppConfig,
    output_dir: Path,
) -> Path:
    if config.upscaler == "none":
        return input_path

    cache_dir = output_dir / "upscaled"
    cache_dir.mkdir(parents=True, exist_ok=True)
    destination = (
        cache_dir
        / (
            f"{input_path.stem}-{_safe_cache_part(config.upscaler_model)}"
            f"-x{config.upscaler_scale}-tile{config.upscaler_tile}-{UPSCALE_CACHE_VERSION}.png"
        )
    )
    if destination.exists():
        if not is_broken_upscale(destination, input_path):
            return destination
        destination.unlink(missing_ok=True)

    upscaled = upscale_with_realesrgan(input_path, destination, source_size, config)
    if not is_broken_upscale(upscaled, input_path):
        return upscaled

    upscaled.unlink(missing_ok=True)
    fallback_config = replace(
        config,
        upscaler_model=FALLBACK_UPSCALER_MODEL,
        upscaler_scale=min(config.upscaler_scale, FALLBACK_UPSCALER_SCALE),
        upscaler_tile=FALLBACK_UPSCALER_TILE,
    )
    fallback_destination = (
        cache_dir
        / (
            f"{input_path.stem}-{_safe_cache_part(fallback_config.upscaler_model)}"
            f"-x{fallback_config.upscaler_scale}-tile{fallback_config.upscaler_tile}-{UPSCALE_CACHE_VERSION}.png"
        )
    )
    if fallback_destination.exists() and not is_broken_upscale(fallback_destination, input_path):
        return fallback_destination
    fallback_destination.unlink(missing_ok=True)

    fallback = upscale_with_realesrgan(input_path, fallback_destination, source_size, fallback_config)
    if not is_broken_upscale(fallback, input_path):
        return fallback

    fallback.unlink(missing_ok=True)
    return input_path


def save_image(image: Image.Image, destination: Path, config: AppConfig) -> None:
    if config.output_format == "png":
        image.save(destination, format="PNG", optimize=True)
        return

    image.save(
        destination,
        format="JPEG",
        quality=config.quality,
        optimize=True,
        progressive=True,
    )


def _output_name(input_path: Path, profile: MonitorProfile, output_format: str) -> str:
    suffix = ".jpg" if output_format == "jpg" else ".png"
    return f"{input_path.stem}-{profile.name}-{profile.width}x{profile.height}{suffix}"


def _safe_cache_part(value: str) -> str:
    return "".join(char if char.isalnum() or char in "._-" else "-" for char in value)


def _max_size_for_pixels(size: tuple[int, int], max_pixels: int) -> tuple[int, int]:
    width, height = size
    scale = (max_pixels / (width * height)) ** 0.5
    return max(1, int(width * scale)), max(1, int(height * scale))


def is_broken_upscale(path: Path, source_path: Path | None = None) -> bool:
    try:
        with Image.open(path) as image:
            if image.width * image.height < 1_000_000:
                return False
            sample = image.convert("RGB")
            sample.thumbnail((64, 64), Image.Resampling.BILINEAR)
            extrema = sample.getextrema()
            if all(channel_max <= 1 for _, channel_max in extrema):
                return True
            if source_path and (
                is_structurally_scrambled(image, source_path)
                or has_periodic_artifacts_against_source(image, source_path)
            ):
                return True
            return has_grid_artifacts(image)
    except OSError:
        return True
    return False


def is_structurally_scrambled(image: Image.Image, source_path: Path) -> bool:
    try:
        with Image.open(source_path) as source:
            source_image = ImageOps.exif_transpose(source).convert("L")
            output_image = image.convert("L")
            source_image.thumbnail((512, 512), Image.Resampling.BILINEAR)
            target_size = source_image.size
            output_image = output_image.resize(target_size, Image.Resampling.BILINEAR)
            difference = ImageChops.difference(source_image, output_image)
            mean_difference = ImageStat.Stat(difference).mean[0]
            return mean_difference > 42
    except OSError:
        return True


def has_periodic_artifacts_against_source(image: Image.Image, source_path: Path) -> bool:
    try:
        with Image.open(source_path) as source:
            output = image.convert("L")
            source_image = ImageOps.exif_transpose(source).convert("L")
            target_size = output.size
            if output.width * output.height > 60_000_000:
                target_size = _bounded_size(output.size, 4096)
            output = output.resize(target_size, Image.Resampling.BILINEAR)
            source_image = source_image.resize(target_size, Image.Resampling.BILINEAR)
            for spacing in (64, 128, 256, 512):
                if target_size[0] // spacing < 3 and target_size[1] // spacing < 3:
                    continue
                output_score = _periodic_seam_score(output, spacing)
                source_score = _periodic_seam_score(source_image, spacing)
                if output_score > max(10, source_score * 6):
                    return True
    except OSError:
        return True
    return False


def _periodic_seam_score(image: Image.Image, spacing: int) -> float:
    pixels = image.load()
    width, height = image.size
    scores: list[float] = []
    y_step = max(1, height // 700)
    x_step = max(1, width // 700)
    for x in range(spacing, width, spacing):
        values = [abs(pixels[x, y] - pixels[x - 1, y]) for y in range(0, height, y_step)]
        scores.append(sum(values) / len(values))
    for y in range(spacing, height, spacing):
        values = [abs(pixels[x, y] - pixels[x, y - 1]) for x in range(0, width, x_step)]
        scores.append(sum(values) / len(values))
    return sum(scores) / len(scores) if scores else 0


def _bounded_size(size: tuple[int, int], max_side: int) -> tuple[int, int]:
    width, height = size
    longest = max(width, height)
    if longest <= max_side:
        return size
    scale = max_side / longest
    return max(1, int(width * scale)), max(1, int(height * scale))


def has_grid_artifacts(image: Image.Image) -> bool:
    sample = image.convert("L")
    sample.thumbnail((1024, 1024), Image.Resampling.BILINEAR)
    width, height = sample.size
    if width < 256 or height < 256:
        return False

    pixels = sample.load()
    vertical_diffs = [
        _column_diff(pixels, x, height)
        for x in range(1, width)
    ]
    horizontal_diffs = [
        _row_diff(pixels, y, width)
        for y in range(1, height)
    ]
    baseline = _median(vertical_diffs + horizontal_diffs)
    if baseline <= 0:
        return False

    for spacing in (32, 64, 128, 256):
        if width // spacing < 3 and height // spacing < 3:
            continue
        seam_diffs = [
            vertical_diffs[x - 1]
            for x in range(spacing, width, spacing)
        ] + [
            horizontal_diffs[y - 1]
            for y in range(spacing, height, spacing)
        ]
        if len(seam_diffs) < 4:
            continue
        seam_score = sum(seam_diffs) / len(seam_diffs)
        if seam_score > max(18, baseline * 2.8):
            return True
    return False


def _column_diff(pixels, x: int, height: int) -> float:
    return sum(abs(pixels[x, y] - pixels[x - 1, y]) for y in range(height)) / height


def _row_diff(pixels, y: int, width: int) -> float:
    return sum(abs(pixels[x, y] - pixels[x, y - 1]) for x in range(width)) / width


def _median(values: list[float]) -> float:
    if not values:
        return 0
    ordered = sorted(values)
    midpoint = len(ordered) // 2
    if len(ordered) % 2:
        return ordered[midpoint]
    return (ordered[midpoint - 1] + ordered[midpoint]) / 2
