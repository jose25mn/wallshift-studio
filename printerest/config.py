from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Literal


FitMode = Literal["cover", "contain", "stretch"]
OutputFormat = Literal["jpg", "png"]
EnhanceMode = Literal["none", "art"]
UpscalerMode = Literal["none", "realesrgan"]


@dataclass(frozen=True)
class MonitorProfile:
    name: str
    width: int
    height: int
    fit: FitMode = "cover"


@dataclass(frozen=True)
class AppConfig:
    profiles: list[MonitorProfile]
    output_format: OutputFormat = "jpg"
    quality: int = 95
    enhance: EnhanceMode = "art"
    upscaler: UpscalerMode = "realesrgan"
    upscaler_model: str = "realesr-animevideov3"
    upscaler_scale: int = 4
    upscaler_tile: int = 256
    upscaler_threads: str = "1:1:1"
    upscaler_exe: str = "tools/realesrgan/realesrgan-ncnn-vulkan.exe"


DEFAULT_CONFIG = AppConfig(
    profiles=[
        MonitorProfile(name="monitor-4k", width=3840, height=2160, fit="contain"),
        MonitorProfile(name="qhd", width=2560, height=1440, fit="contain"),
    ],
    output_format="jpg",
    quality=95,
    enhance="art",
    upscaler="realesrgan",
    upscaler_model="realesr-animevideov3",
    upscaler_scale=4,
    upscaler_tile=256,
    upscaler_threads="1:1:1",
    upscaler_exe="tools/realesrgan/realesrgan-ncnn-vulkan.exe",
)


def write_default_config(path: Path) -> None:
    if path.exists():
        raise FileExistsError(f"Config already exists: {path}")

    data = {
        "profiles": [
            {
                "name": profile.name,
                "width": profile.width,
                "height": profile.height,
                "fit": profile.fit,
            }
            for profile in DEFAULT_CONFIG.profiles
        ],
        "output_format": DEFAULT_CONFIG.output_format,
        "quality": DEFAULT_CONFIG.quality,
        "enhance": DEFAULT_CONFIG.enhance,
        "upscaler": DEFAULT_CONFIG.upscaler,
        "upscaler_model": DEFAULT_CONFIG.upscaler_model,
        "upscaler_scale": DEFAULT_CONFIG.upscaler_scale,
        "upscaler_tile": DEFAULT_CONFIG.upscaler_tile,
        "upscaler_threads": DEFAULT_CONFIG.upscaler_threads,
        "upscaler_exe": DEFAULT_CONFIG.upscaler_exe,
    }
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")


def load_config(path: Path) -> AppConfig:
    if not path.exists():
        return DEFAULT_CONFIG

    raw = json.loads(path.read_text(encoding="utf-8"))
    profiles = [
        MonitorProfile(
            name=str(item["name"]),
            width=int(item["width"]),
            height=int(item["height"]),
            fit=_fit_mode(str(item.get("fit", "cover"))),
        )
        for item in raw.get("profiles", [])
    ]
    if not profiles:
        raise ValueError("monitors.json needs at least one profile.")

    output_format = str(raw.get("output_format", "jpg")).lower()
    if output_format not in {"jpg", "png"}:
        raise ValueError("output_format must be 'jpg' or 'png'.")

    quality = int(raw.get("quality", 95))
    if not 1 <= quality <= 100:
        raise ValueError("quality must be between 1 and 100.")

    enhance = str(raw.get("enhance", "art")).lower()
    if enhance not in {"none", "art"}:
        raise ValueError("enhance must be 'none' or 'art'.")

    upscaler = str(raw.get("upscaler", "realesrgan")).lower()
    if upscaler not in {"none", "realesrgan"}:
        raise ValueError("upscaler must be 'none' or 'realesrgan'.")

    upscaler_scale = int(raw.get("upscaler_scale", 4))
    if upscaler_scale not in {2, 3, 4}:
        raise ValueError("upscaler_scale must be 2, 3, or 4.")

    upscaler_tile = int(raw.get("upscaler_tile", 256))
    if upscaler_tile != 0 and upscaler_tile < 32:
        raise ValueError("upscaler_tile must be 0 or at least 32.")

    return AppConfig(
        profiles=profiles,
        output_format=output_format,  # type: ignore[arg-type]
        quality=quality,
        enhance=enhance,  # type: ignore[arg-type]
        upscaler=upscaler,  # type: ignore[arg-type]
        upscaler_model=str(raw.get("upscaler_model", "realesr-animevideov3")),
        upscaler_scale=upscaler_scale,
        upscaler_tile=upscaler_tile,
        upscaler_threads=str(raw.get("upscaler_threads", "1:1:1")),
        upscaler_exe=str(raw.get("upscaler_exe", "tools/realesrgan/realesrgan-ncnn-vulkan.exe")),
    )


def _fit_mode(value: str) -> FitMode:
    if value not in {"cover", "contain", "stretch"}:
        raise ValueError("fit must be 'cover', 'contain', or 'stretch'.")
    return value  # type: ignore[return-value]
