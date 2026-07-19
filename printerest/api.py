from __future__ import annotations

import shutil
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
from typing import Annotated

import requests
from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from PIL import Image, ImageOps

from .config import AppConfig, MonitorProfile, load_config
from .downloader import (
    download_pinterest_board,
    download_wallpaper,
    open_pinterest_session,
    pinterest_browser_info,
)
from .image_tools import (
    fit_to_profile,
    normalize_source_image,
    normalized_source_path,
    prepare_working_image,
    save_image,
)
from .monitors import DisplayMonitor, detect_monitors, virtual_bounds
from .wallpaper import apply_wallpaper, apply_wallpapers_to_monitors


ROOT = Path.cwd()
FRONTEND_DIST = ROOT / "frontend" / "dist"
UPLOAD_DIR = ROOT / "uploads"
DOWNLOAD_DIR = ROOT / "downloads"
OUTPUT_DIR = ROOT / "output"
CONFIG_PATH = ROOT / "monitors.json"


class UrlRequest(BaseModel):
    url: str


class TargetRequest(BaseModel):
    monitor_id: str
    fit: str = "contain"


class RenderRequest(BaseModel):
    source_path: str
    targets: list[TargetRequest]
    rotation: int = 0
    apply: bool = False


class ApplyRequest(BaseModel):
    path: str


class ApplyGeneratedItem(BaseModel):
    monitor_id: str
    path: str


class ApplyGeneratedRequest(BaseModel):
    items: list[ApplyGeneratedItem]


class SaveDownloadsRequest(BaseModel):
    path: str


class SaveGeneratedDownloadsRequest(BaseModel):
    paths: list[str]
    folder_name: str | None = None


class BatchRenderRequest(BaseModel):
    source_paths: list[str]
    targets: list[TargetRequest]
    rotation: int = 0
    folder_name: str | None = None


class PinterestBoardRequest(BaseModel):
    url: str
    rotation: int = 0
    limit: int = 500
    folder_name: str | None = None
    use_session: bool = True
    max_scrolls: int = 160


class PinterestBoardPreviewRequest(BaseModel):
    url: str
    limit: int = 500
    use_session: bool = True
    max_scrolls: int = 160


class UpscalerSettingsRequest(BaseModel):
    upscaler: str = "realesrgan"
    upscaler_model: str = "realesr-animevideov3"
    upscaler_scale: int = 4
    upscaler_tile: int = 256


app = FastAPI(title="WallShift Studio Local API")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

for folder in (UPLOAD_DIR, DOWNLOAD_DIR, OUTPUT_DIR):
    folder.mkdir(parents=True, exist_ok=True)

app.mount("/files/uploads", StaticFiles(directory=UPLOAD_DIR), name="uploads")
app.mount("/files/downloads", StaticFiles(directory=DOWNLOAD_DIR), name="downloads")
app.mount("/files/output", StaticFiles(directory=OUTPUT_DIR), name="output")


@app.get("/api/status")
def status() -> dict[str, object]:
    config = load_config(CONFIG_PATH)
    return {
        "app": "WallShift Studio",
        "api_version": "2026.07.18-upscaler-controls",
        "upscaler": config.upscaler,
        "upscaler_model": config.upscaler_model,
        "upscaler_scale": config.upscaler_scale,
        "upscaler_tile": config.upscaler_tile,
        "upscaler_exe": config.upscaler_exe,
        "pinterest_browser": pinterest_browser_info(),
        "output_dir": str(OUTPUT_DIR),
    }


@app.get("/api/monitors")
def monitors() -> list[dict[str, object]]:
    return [asdict(monitor) for monitor in detect_monitors()]


@app.post("/api/upscaler-settings")
def update_upscaler_settings(request: UpscalerSettingsRequest) -> dict[str, object]:
    config = load_config(CONFIG_PATH)
    raw = _config_to_dict(config)

    if request.upscaler not in {"none", "realesrgan"}:
        raise HTTPException(status_code=400, detail="upscaler must be none or realesrgan.")
    if request.upscaler_model not in {
        "realesr-animevideov3",
        "realesrgan-x4plus-anime",
        "realesrgan-x4plus",
    }:
        raise HTTPException(status_code=400, detail="Unsupported Real-ESRGAN model.")
    if request.upscaler_scale not in {2, 4}:
        raise HTTPException(status_code=400, detail="scale must be 2 or 4.")
    if request.upscaler_tile not in {0, 256, 512}:
        raise HTTPException(status_code=400, detail="tile must be 0, 256, or 512.")

    raw["upscaler"] = request.upscaler
    raw["upscaler_model"] = request.upscaler_model
    raw["upscaler_scale"] = request.upscaler_scale
    raw["upscaler_tile"] = request.upscaler_tile
    CONFIG_PATH.write_text(_json_dumps(raw), encoding="utf-8")

    updated = load_config(CONFIG_PATH)
    return {
        "saved": True,
        "upscaler": updated.upscaler,
        "upscaler_model": updated.upscaler_model,
        "upscaler_scale": updated.upscaler_scale,
        "upscaler_tile": updated.upscaler_tile,
    }


@app.post("/api/upload")
def upload_image(file: Annotated[UploadFile, File()]) -> dict[str, object]:
    suffix = Path(file.filename or "image.jpg").suffix.lower() or ".jpg"
    destination = _dedupe(UPLOAD_DIR / f"upload{suffix}")
    with destination.open("wb") as output:
        shutil.copyfileobj(file.file, output)
    return _asset_response(destination)


@app.post("/api/upload-batch")
def upload_batch(files: Annotated[list[UploadFile], File()]) -> dict[str, object]:
    uploaded: list[dict[str, object]] = []
    for file in files:
        suffix = Path(file.filename or "image.jpg").suffix.lower() or ".jpg"
        stem = _safe_stem(Path(file.filename or "image").stem)
        destination = _dedupe(UPLOAD_DIR / f"{stem}{suffix}")
        with destination.open("wb") as output:
            shutil.copyfileobj(file.file, output)
        uploaded.append(_asset_response(destination))
    return {"uploaded": uploaded}


@app.post("/api/download")
def download_image(request: UrlRequest) -> dict[str, object]:
    return _download_url(request.url)


@app.get("/api/download")
def download_image_get(url: str) -> dict[str, object]:
    return _download_url(url)


@app.post("/api/render")
def render_wallpaper(request: RenderRequest) -> dict[str, object]:
    source_path = _resolve_project_path(request.source_path)
    rotation = _rotation(request.rotation)
    monitors = detect_monitors()
    monitor_map = {monitor.id: monitor for monitor in monitors}
    targets = request.targets or [
        TargetRequest(monitor_id=monitor.id, fit="contain") for monitor in monitors
    ]
    if not targets:
        raise ValueError("Select at least one monitor.")
    config = load_config(CONFIG_PATH)

    monitor_wallpapers: list[tuple[DisplayMonitor, Path]] = []

    with Image.open(source_path) as original:
        original_image = normalize_source_image(
            ImageOps.exif_transpose(original).convert("RGB"),
            source_path,
            OUTPUT_DIR,
        )
        source_for_work = normalized_source_path(source_path, original_image, OUTPUT_DIR)
        prepared_path = prepare_source_image(source_for_work, original_image, rotation)
        with Image.open(prepared_path) as prepared_original:
            prepared_image = ImageOps.exif_transpose(prepared_original).convert("RGB")

        working_path = prepare_working_image(prepared_path, prepared_image.size, config, OUTPUT_DIR)
        with Image.open(working_path) as working_original:
            working_image = ImageOps.exif_transpose(working_original).convert("RGB")

        left, top, virtual_width, virtual_height = virtual_bounds(monitors)
        canvas = Image.new("RGB", (virtual_width, virtual_height), "black")
        generated: list[dict[str, object]] = []

        for target in targets:
            if target.monitor_id not in monitor_map:
                raise ValueError(f"Monitor not found: {target.monitor_id}")
            monitor = monitor_map[target.monitor_id]
            profile = MonitorProfile(
                name=_safe_monitor_name(monitor),
                width=monitor.width,
                height=monitor.height,
                fit=_fit(target.fit),
            )
            monitor_image = fit_to_profile(working_image, profile, config)
            monitor_path = (
                OUTPUT_DIR
                / f"{prepared_path.stem}-{profile.name}-{monitor.width}x{monitor.height}.jpg"
            )
            save_image(monitor_image, monitor_path, config)
            canvas.paste(monitor_image, (monitor.left - left, monitor.top - top))
            monitor_wallpapers.append((monitor, monitor_path))
            generated.append(
                {
                    **_asset_response(monitor_path),
                    "monitor_id": monitor.id,
                    "monitor_name": monitor.name,
                    "size": [monitor.width, monitor.height],
                }
            )

    combined_path = OUTPUT_DIR / f"{prepared_path.stem}-desktop-spanned-{virtual_width}x{virtual_height}.jpg"
    canvas.save(combined_path, format="JPEG", quality=config.quality, optimize=True, progressive=True)

    if request.apply:
        apply_wallpapers_to_monitors(monitor_wallpapers)

    return {
        "source": _asset_response(source_path),
        "prepared": _asset_response(prepared_path),
        "rotation": rotation,
        "upscaled": working_path != source_path,
        "working": _asset_response(working_path),
        "combined": _asset_response(combined_path),
        "generated": generated,
        "virtual_size": [virtual_width, virtual_height],
        "applied": request.apply,
    }


@app.post("/api/apply")
def apply_rendered_wallpaper(request: ApplyRequest) -> dict[str, object]:
    path = _resolve_project_path(request.path)
    apply_wallpaper(path)
    return {"applied": True, "path": str(path)}


@app.post("/api/apply-generated")
def apply_generated_wallpapers(request: ApplyGeneratedRequest) -> dict[str, object]:
    if not request.items:
        raise HTTPException(status_code=400, detail="No generated monitor images to apply.")
    monitors = detect_monitors()
    monitor_map = {monitor.id: monitor for monitor in monitors}
    monitor_wallpapers: list[tuple[DisplayMonitor, Path]] = []
    for item in request.items:
        monitor = monitor_map.get(item.monitor_id)
        if monitor is None:
            raise HTTPException(status_code=400, detail=f"Monitor not found: {item.monitor_id}")
        monitor_wallpapers.append((monitor, _resolve_project_path(item.path)))
    apply_wallpapers_to_monitors(monitor_wallpapers)
    return {"applied": True, "count": len(monitor_wallpapers)}


@app.post("/api/save-downloads")
def save_to_downloads(request: SaveDownloadsRequest) -> dict[str, object]:
    path = _resolve_project_path(request.path)
    downloads_dir = Path.home() / "Downloads"
    downloads_dir.mkdir(parents=True, exist_ok=True)
    destination = _dedupe(downloads_dir / path.name)
    shutil.copy2(path, destination)
    return {
        "saved": True,
        "path": str(destination),
        "name": destination.name,
    }


@app.post("/api/save-generated-downloads")
def save_generated_to_downloads(request: SaveGeneratedDownloadsRequest) -> dict[str, object]:
    if not request.paths:
        raise HTTPException(status_code=400, detail="No generated images to save.")

    folder_name = request.folder_name or datetime.now().strftime("wallshift-%Y%m%d-%H%M%S")
    downloads_dir = _dedupe_dir(Path.home() / "Downloads" / "WallShift Studio" / _safe_stem(folder_name))
    downloads_dir.mkdir(parents=True, exist_ok=True)

    saved: list[dict[str, str]] = []
    for raw_path in request.paths:
        path = _resolve_project_path(raw_path)
        destination = _dedupe(downloads_dir / path.name)
        shutil.copy2(path, destination)
        saved.append({"name": destination.name, "path": str(destination)})

    return {
        "saved": True,
        "folder": str(downloads_dir),
        "count": len(saved),
        "files": saved,
    }


@app.post("/api/batch-render-downloads")
def batch_render_to_downloads(request: BatchRenderRequest) -> dict[str, object]:
    if not request.source_paths:
        raise ValueError("Select at least one source image.")
    if not request.targets:
        raise ValueError("Select at least one monitor.")

    folder_name = request.folder_name or datetime.now().strftime("wallshift-%Y%m%d-%H%M%S")
    batch_dir = _dedupe_dir(Path.home() / "Downloads" / "WallShift Studio" / _safe_stem(folder_name))
    batch_dir.mkdir(parents=True, exist_ok=True)

    results: list[dict[str, object]] = []
    for source in request.source_paths:
        rendered = render_wallpaper(
            RenderRequest(
                source_path=source,
                targets=request.targets,
                rotation=request.rotation,
                apply=False,
            )
        )
        source_dir = batch_dir / _safe_stem(Path(source).stem)
        source_dir.mkdir(parents=True, exist_ok=True)

        copied: list[dict[str, str]] = []
        for item in rendered["generated"]:
            generated_path = _resolve_project_path(str(item["path"]))
            destination = _dedupe(source_dir / generated_path.name)
            shutil.copy2(generated_path, destination)
            copied.append({"name": destination.name, "path": str(destination)})

        combined_path = _resolve_project_path(str(rendered["combined"]["path"]))
        combined_destination = _dedupe(source_dir / combined_path.name)
        shutil.copy2(combined_path, combined_destination)

        results.append(
            {
                "source": source,
                "folder": str(source_dir),
                "combined": str(combined_destination),
                "generated": copied,
            }
        )

    return {"saved": True, "folder": str(batch_dir), "count": len(results), "results": results}


@app.post("/api/pinterest-board-export")
def pinterest_board_export(request: PinterestBoardRequest) -> dict[str, object]:
    try:
        monitors = detect_monitors()
        if not monitors:
            raise ValueError("No monitors detected.")

        board_name = request.folder_name or _safe_stem(Path(request.url.rstrip("/")).name or "pinterest-board")
        board_download_dir = DOWNLOAD_DIR / "boards" / board_name
        sources = download_pinterest_board(
            request.url,
            board_download_dir,
            limit=request.limit,
            use_session=request.use_session,
            max_scrolls=request.max_scrolls,
        )
        export = export_sources_all_monitor_modes(
            sources=sources,
            monitors=monitors,
            rotation=request.rotation,
            folder_name=board_name,
        )
        return {"downloaded": len(sources), **export}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=400, detail=_public_error(exc)) from exc


@app.post("/api/pinterest-login")
def pinterest_login(request: UrlRequest) -> dict[str, object]:
    try:
        session = open_pinterest_session(request.url)
        return {"opened": True, **session}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=400, detail=_public_error(exc)) from exc


@app.post("/api/pinterest-board-preview")
def pinterest_board_preview(request: PinterestBoardPreviewRequest) -> dict[str, object]:
    from .downloader import extract_pinterest_board_with_browser

    try:
        urls = extract_pinterest_board_with_browser(
            request.url,
            limit=request.limit,
            use_session=request.use_session,
            max_scrolls=request.max_scrolls,
        )
        return {"count": len(urls), "urls": urls[:10]}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=400, detail=_public_error(exc)) from exc


def _public_error(exc: Exception) -> str:
    message = str(exc).split("Call log:")[0].strip()
    if "ProcessSingleton" in message or "profile directory" in message:
        return (
            "A sessao do navegador ja esta aberta sem controle remoto. "
            "Feche a janela aberta pelo WallShift, clique em Sessao Brave de novo e depois Verificar board."
        )
    return message or exc.__class__.__name__


def export_sources_all_monitor_modes(
    sources: list[Path],
    monitors: list[DisplayMonitor],
    rotation: int,
    folder_name: str,
) -> dict[str, object]:
    config = load_config(CONFIG_PATH)
    rotation = _rotation(rotation)
    batch_dir = _dedupe_dir(Path.home() / "Downloads" / "WallShift Studio" / _safe_stem(folder_name))
    batch_dir.mkdir(parents=True, exist_ok=True)
    fits = ["contain", "cover", "stretch"]
    results: list[dict[str, object]] = []

    for source_path in sources:
        with Image.open(source_path) as original:
            original_image = normalize_source_image(
                ImageOps.exif_transpose(original).convert("RGB"),
                source_path,
                OUTPUT_DIR,
            )
            source_for_work = normalized_source_path(source_path, original_image, OUTPUT_DIR)
            prepared_path = prepare_source_image(source_for_work, original_image, rotation)
            with Image.open(prepared_path) as prepared_original:
                prepared_image = ImageOps.exif_transpose(prepared_original).convert("RGB")

            working_path = prepare_working_image(prepared_path, prepared_image.size, config, OUTPUT_DIR)
            with Image.open(working_path) as working_original:
                working_image = ImageOps.exif_transpose(working_original).convert("RGB")

            for monitor in monitors:
                for fit in fits:
                    profile = MonitorProfile(
                        name=_safe_monitor_name(monitor),
                        width=monitor.width,
                        height=monitor.height,
                        fit=fit,
                    )
                    monitor_image = fit_to_profile(working_image, profile, config)
                    monitor_folder = batch_dir / monitor.name / fit
                    monitor_folder.mkdir(parents=True, exist_ok=True)
                    destination = _dedupe(
                        monitor_folder
                        / f"{prepared_path.stem}-{fit}-{monitor.width}x{monitor.height}.jpg"
                    )
                    save_image(monitor_image, destination, config)
                    results.append(
                        {
                            "source": str(source_path),
                            "monitor": monitor.name,
                            "fit": fit,
                            "path": str(destination),
                        }
                    )

    return {"saved": True, "folder": str(batch_dir), "count": len(sources), "results": results}


def _asset_response(path: Path) -> dict[str, object]:
    resolved = path.resolve()
    relative = resolved.relative_to(ROOT.resolve())
    url = "/" + str(relative).replace("\\", "/")
    if relative.parts[0] in {"uploads", "downloads", "output"}:
        url = "/files" + url
    return {
        "path": str(relative),
        "url": url,
        "name": resolved.name,
    }


def _download_url(url: str) -> dict[str, object]:
    try:
        path = download_wallpaper(url, DOWNLOAD_DIR)
    except requests.HTTPError as exc:
        status = exc.response.status_code if exc.response is not None else 400
        raise HTTPException(
            status_code=400,
            detail=f"Could not download the image. Remote server returned HTTP {status}.",
        ) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    return _asset_response(path)


def _resolve_project_path(path: str) -> Path:
    resolved = (ROOT / path).resolve()
    root = ROOT.resolve()
    if root != resolved and root not in resolved.parents:
        raise ValueError("Path must stay inside the project folder.")
    if not resolved.exists():
        raise FileNotFoundError(f"File not found: {path}")
    return resolved


def _dedupe(path: Path) -> Path:
    if not path.exists():
        return path
    for index in range(2, 10000):
        candidate = path.with_name(f"{path.stem}-{index}{path.suffix}")
        if not candidate.exists():
            return candidate
    raise FileExistsError(f"Could not create a unique filename for {path}")


def _safe_monitor_name(monitor: DisplayMonitor) -> str:
    return monitor.id.replace("\\", "").replace(".", "").lower() or monitor.name.lower()


def _safe_stem(value: str) -> str:
    safe = "".join(char if char.isalnum() or char in "._- " else "-" for char in value)
    return safe.strip(" .-_") or "wallpaper"


def _dedupe_dir(path: Path) -> Path:
    if not path.exists():
        return path
    for index in range(2, 10000):
        candidate = path.with_name(f"{path.name}-{index}")
        if not candidate.exists():
            return candidate
    raise FileExistsError(f"Could not create a unique folder for {path}")


def _fit(value: str) -> str:
    if value not in {"cover", "contain", "stretch"}:
        raise ValueError("fit must be cover, contain, or stretch.")
    return value


def _rotation(value: int) -> int:
    rotation = value % 360
    if rotation not in {0, 90, 180, 270}:
        raise ValueError("rotation must be 0, 90, 180, or 270.")
    return rotation


def _config_to_dict(config: AppConfig) -> dict[str, object]:
    return {
        "profiles": [asdict(profile) for profile in config.profiles],
        "output_format": config.output_format,
        "quality": config.quality,
        "enhance": config.enhance,
        "upscaler": config.upscaler,
        "upscaler_model": config.upscaler_model,
        "upscaler_scale": config.upscaler_scale,
        "upscaler_tile": config.upscaler_tile,
        "upscaler_threads": config.upscaler_threads,
        "upscaler_exe": config.upscaler_exe,
    }


def _json_dumps(value: dict[str, object]) -> str:
    import json

    return json.dumps(value, indent=2) + "\n"


def prepare_source_image(source_path: Path, image: Image.Image, rotation: int) -> Path:
    if rotation == 0:
        return source_path

    rotated_dir = OUTPUT_DIR / "rotated"
    rotated_dir.mkdir(parents=True, exist_ok=True)
    destination = rotated_dir / f"{source_path.stem}-rot{rotation}.png"
    if destination.exists():
        return destination

    rotated = image.rotate(-rotation, expand=True)
    rotated.save(destination, format="PNG", optimize=True)
    return destination


if FRONTEND_DIST.exists():
    app.mount("/", StaticFiles(directory=FRONTEND_DIST, html=True), name="frontend")
