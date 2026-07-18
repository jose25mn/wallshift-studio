from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .config import load_config, write_default_config
from .downloader import download_wallpaper
from .image_tools import batch_convert, convert_image
from .upscaler import install_realesrgan


DEFAULT_CONFIG_PATH = Path("monitors.json")
DEFAULT_DOWNLOAD_DIR = Path("downloads")
DEFAULT_OUTPUT_DIR = Path("output")


def main() -> None:
    parser = argparse.ArgumentParser(
        prog="printerest",
        description="Download wallpapers and adapt them to your monitor profiles.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    init_parser = subparsers.add_parser("init-config", help="Create monitors.json.")
    init_parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG_PATH)

    install_parser = subparsers.add_parser("install-upscaler", help="Install Real-ESRGAN.")
    install_parser.add_argument("--out", type=Path, default=Path("tools/realesrgan"))

    download_parser = subparsers.add_parser("download", help="Download one or more image URLs.")
    download_parser.add_argument("urls", nargs="+")
    download_parser.add_argument("--out", type=Path, default=DEFAULT_DOWNLOAD_DIR)

    process_parser = subparsers.add_parser("process", help="Download URLs and convert them.")
    process_parser.add_argument("urls", nargs="+")
    process_parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG_PATH)
    process_parser.add_argument("--downloads", type=Path, default=DEFAULT_DOWNLOAD_DIR)
    process_parser.add_argument("--out", type=Path, default=DEFAULT_OUTPUT_DIR)

    convert_parser = subparsers.add_parser("convert", help="Convert one image.")
    convert_parser.add_argument("image", type=Path)
    convert_parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG_PATH)
    convert_parser.add_argument("--out", type=Path, default=DEFAULT_OUTPUT_DIR)

    batch_parser = subparsers.add_parser("batch", help="Convert every image in a folder.")
    batch_parser.add_argument("folder", type=Path)
    batch_parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG_PATH)
    batch_parser.add_argument("--out", type=Path, default=DEFAULT_OUTPUT_DIR)

    args = parser.parse_args()
    try:
        run_command(args)
    except Exception as exc:
        print(f"Error: {exc}", file=sys.stderr)
        raise SystemExit(1) from exc


def run_command(args: argparse.Namespace) -> None:
    if args.command == "init-config":
        write_default_config(args.config)
        print(f"Created {args.config}")
        return

    if args.command == "install-upscaler":
        exe = install_realesrgan(args.out)
        print(f"Installed Real-ESRGAN at {exe}")
        return

    if args.command == "download":
        for url in args.urls:
            path = download_wallpaper(url, args.out)
            print(f"Downloaded {path}")
        return

    if args.command == "process":
        config = load_config(args.config)
        for url in args.urls:
            downloaded = download_wallpaper(url, args.downloads)
            print(f"Downloaded {downloaded}")
            for result in convert_image(downloaded, config, args.out):
                print(
                    _format_result(
                        result.path,
                        result.source_size,
                        result.working_size,
                        result.output_size,
                        result.upscaled,
                    )
                )
        return

    if args.command == "convert":
        config = load_config(args.config)
        for result in convert_image(args.image, config, args.out):
            print(
                _format_result(
                    result.path,
                    result.source_size,
                    result.working_size,
                    result.output_size,
                    result.upscaled,
                )
            )
        return

    if args.command == "batch":
        config = load_config(args.config)
        results = batch_convert(args.folder, config, args.out)
        print(f"Created {len(results)} files")
        for result in results:
            print(
                _format_result(
                    result.path,
                    result.source_size,
                    result.working_size,
                    result.output_size,
                    result.upscaled,
                )
            )


def _format_result(
    path: Path,
    source_size: tuple[int, int],
    working_size: tuple[int, int],
    output_size: tuple[int, int],
    upscaled: bool,
) -> str:
    source = f"{source_size[0]}x{source_size[1]}"
    working = f"{working_size[0]}x{working_size[1]}"
    output = f"{output_size[0]}x{output_size[1]}"
    if upscaled:
        return f"Created {path} ({source} -> AI {working} -> {output})"
    return f"Created {path} ({source} -> {output})"
