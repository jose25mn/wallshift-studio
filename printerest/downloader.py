from __future__ import annotations

import mimetypes
import re
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urljoin, urlparse

import requests


IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tiff"}
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/126.0 Safari/537.36"
)


class PreviewImageParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.image_url: str | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag.lower() != "meta" or self.image_url:
            return

        values = {name.lower(): value for name, value in attrs if value is not None}
        key = values.get("property") or values.get("name")
        if key in {"og:image", "og:image:secure_url", "twitter:image"}:
            self.image_url = values.get("content")


def download_wallpaper(url: str, output_dir: Path) -> Path:
    output_dir.mkdir(parents=True, exist_ok=True)
    image_url = resolve_image_url(url)
    response = None
    downloaded_url = image_url
    for candidate in image_candidates(image_url):
        candidate_response = requests.get(candidate, headers={"User-Agent": USER_AGENT}, timeout=30)
        if candidate_response.ok:
            response = candidate_response
            downloaded_url = candidate
            break

    if response is None:
        response = requests.get(image_url, headers={"User-Agent": USER_AGENT}, timeout=30)
        response.raise_for_status()

    suffix = _suffix_from_response(downloaded_url, response.headers.get("content-type", ""))
    filename = _safe_filename(urlparse(downloaded_url).path, suffix)
    destination = _dedupe(output_dir / filename)
    destination.write_bytes(response.content)
    return destination


def resolve_image_url(url: str) -> str:
    validate_url(url)
    path_suffix = Path(urlparse(url).path).suffix.lower()
    if path_suffix in IMAGE_EXTENSIONS:
        return url

    response = requests.get(url, headers={"User-Agent": USER_AGENT}, timeout=30)
    response.raise_for_status()
    parser = PreviewImageParser()
    parser.feed(response.text)

    if not parser.image_url:
        raise ValueError(f"Could not find a public preview image in: {url}")

    return urljoin(url, parser.image_url)


def validate_url(url: str) -> None:
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ValueError(
            "Use a real URL starting with http:// or https://, for example "
            "https://example.com/wallpaper.jpg"
        )


def image_candidates(url: str) -> list[str]:
    candidates = [_pinterest_original_url(url), url]
    unique: list[str] = []
    for candidate in candidates:
        if candidate and candidate not in unique:
            unique.append(candidate)
    return unique


def _pinterest_original_url(url: str) -> str | None:
    parsed = urlparse(url)
    if not parsed.netloc.endswith("pinimg.com"):
        return None

    parts = parsed.path.strip("/").split("/")
    pinterest_sizes = {"236x", "474x", "564x", "736x"}
    if not parts or parts[0] not in pinterest_sizes:
        return None

    parts[0] = "originals"
    return parsed._replace(path="/" + "/".join(parts)).geturl()


def _suffix_from_response(url: str, content_type: str) -> str:
    path_suffix = Path(urlparse(url).path).suffix.lower()
    if path_suffix in IMAGE_EXTENSIONS:
        return ".jpg" if path_suffix == ".jpeg" else path_suffix

    guessed = mimetypes.guess_extension(content_type.split(";")[0].strip())
    if guessed in {".jpe", ".jpeg"}:
        return ".jpg"
    if guessed in IMAGE_EXTENSIONS:
        return guessed
    return ".jpg"


def _safe_filename(path: str, suffix: str) -> str:
    stem = Path(path).stem or "wallpaper"
    stem = re.sub(r"[^a-zA-Z0-9._-]+", "-", stem).strip(".-") or "wallpaper"
    return f"{stem}{suffix}"


def _dedupe(path: Path) -> Path:
    if not path.exists():
        return path

    for index in range(2, 10_000):
        candidate = path.with_name(f"{path.stem}-{index}{path.suffix}")
        if not candidate.exists():
            return candidate

    raise FileExistsError(f"Could not create a unique filename for {path}")
