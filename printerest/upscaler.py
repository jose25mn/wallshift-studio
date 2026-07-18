from __future__ import annotations

import shutil
import subprocess
import zipfile
from pathlib import Path

import requests

from .config import AppConfig


REALESRGAN_WINDOWS_URL = (
    "https://github.com/xinntao/Real-ESRGAN/releases/download/v0.2.5.0/"
    "realesrgan-ncnn-vulkan-20220424-windows.zip"
)
DEFAULT_INSTALL_DIR = Path("tools/realesrgan")


def install_realesrgan(install_dir: Path = DEFAULT_INSTALL_DIR) -> Path:
    install_dir.mkdir(parents=True, exist_ok=True)
    archive_path = install_dir / "realesrgan-ncnn-vulkan-windows.zip"

    response = requests.get(REALESRGAN_WINDOWS_URL, stream=True, timeout=120)
    response.raise_for_status()
    with archive_path.open("wb") as archive:
        for chunk in response.iter_content(chunk_size=1024 * 1024):
            if chunk:
                archive.write(chunk)

    with zipfile.ZipFile(archive_path) as archive:
        archive.extractall(install_dir)

    exe = find_realesrgan_exe(install_dir)
    if exe is None:
        raise FileNotFoundError(f"Could not find realesrgan-ncnn-vulkan.exe in {install_dir}")

    flat_exe = install_dir / "realesrgan-ncnn-vulkan.exe"
    if exe != flat_exe:
        _flatten_install(install_dir, exe.parent)

    archive_path.unlink(missing_ok=True)
    exe = find_realesrgan_exe(install_dir)
    if exe is None:
        raise FileNotFoundError(f"Could not find realesrgan-ncnn-vulkan.exe in {install_dir}")
    return exe


def upscale_with_realesrgan(
    input_path: Path,
    output_path: Path,
    source_size: tuple[int, int],
    config: AppConfig,
) -> Path:
    exe = resolve_realesrgan_exe(Path(config.upscaler_exe))
    if exe is None:
        raise FileNotFoundError(
            "Real-ESRGAN is not installed. Run: "
            ".\\.venv\\Scripts\\python.exe -m printerest install-upscaler"
        )

    output_path.parent.mkdir(parents=True, exist_ok=True)
    scale = _scale_for_target(source_size, config.upscaler_scale)
    command = [
        str(exe),
        "-i",
        str(input_path),
        "-o",
        str(output_path),
        "-n",
        config.upscaler_model,
        "-s",
        str(scale),
        "-t",
        str(config.upscaler_tile),
        "-j",
        config.upscaler_threads,
        "-f",
        "png",
    ]
    completed = subprocess.run(command, capture_output=True, text=True, check=False)
    if completed.returncode != 0:
        details = (completed.stderr or completed.stdout).strip()
        raise RuntimeError(f"Real-ESRGAN failed: {details}")

    return output_path


def resolve_realesrgan_exe(configured_path: Path) -> Path | None:
    if configured_path.exists():
        return configured_path

    found = find_realesrgan_exe(DEFAULT_INSTALL_DIR)
    if found:
        return found

    path_exe = shutil.which("realesrgan-ncnn-vulkan.exe")
    return Path(path_exe) if path_exe else None


def find_realesrgan_exe(folder: Path) -> Path | None:
    if not folder.exists():
        return None

    for path in folder.rglob("realesrgan-ncnn-vulkan.exe"):
        return path
    return None


def _scale_for_target(source_size: tuple[int, int], preferred_scale: int) -> int:
    width, height = source_size
    if max(width, height) >= 1800:
        return 2
    return preferred_scale


def _flatten_install(install_dir: Path, extracted_dir: Path) -> None:
    if extracted_dir == install_dir:
        return

    for item in extracted_dir.iterdir():
        destination = install_dir / item.name
        if destination.exists():
            continue
        item.replace(destination)
