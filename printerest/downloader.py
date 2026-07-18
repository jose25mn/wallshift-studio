from __future__ import annotations

import mimetypes
import os
import shutil
import re
import subprocess
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urljoin, urlparse

import requests


IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tiff"}
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/126.0 Safari/537.36"
)
PINTEREST_PROFILE_DIR = Path(".browser") / "pinterest-browser-profile"
PINTEREST_DEBUG_PORT = 9223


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


def download_pinterest_board(
    url: str,
    output_dir: Path,
    limit: int = 500,
    use_session: bool = True,
    max_scrolls: int = 160,
) -> list[Path]:
    validate_url(url)
    output_dir.mkdir(parents=True, exist_ok=True)
    response = requests.get(url, headers={"User-Agent": USER_AGENT}, timeout=30)
    response.raise_for_status()

    static_urls = extract_pinterest_image_urls(response.text)
    image_urls = static_urls
    if len(static_urls) < limit:
        browser_urls = extract_pinterest_board_with_browser(
            url,
            limit=limit,
            use_session=use_session,
            max_scrolls=max_scrolls,
        )
        if browser_urls:
            image_urls = browser_urls
    if not image_urls:
        raise ValueError(
            "Could not find public images in this Pinterest board. "
            "Open/public boards usually work, but Pinterest may hide images behind JavaScript/login."
        )

    downloaded: list[Path] = []
    for image_url in image_urls[:limit]:
        try:
            downloaded.append(download_wallpaper(image_url, output_dir))
        except requests.RequestException:
            continue

    if not downloaded:
        raise ValueError("Found image references, but none could be downloaded.")
    return downloaded


def extract_pinterest_board_with_browser(
    url: str,
    limit: int = 500,
    use_session: bool = True,
    max_scrolls: int = 160,
) -> list[str]:
    try:
        from playwright.sync_api import sync_playwright
    except ImportError as exc:
        raise ValueError("Playwright is required to render Pinterest boards.") from exc

    browser = _find_chromium_browser()
    if browser is None:
        raise ValueError("Brave, Chrome, or Microsoft Edge was not found for Pinterest board rendering.")
    browser_name, browser_path = browser

    validate_url(url)
    pins: dict[str, str] = {}
    feed_pins: dict[str, str] = {}
    with sync_playwright() as playwright:
        connected_browser = None
        if use_session:
            try:
                connected_browser = playwright.chromium.connect_over_cdp(
                    f"http://127.0.0.1:{PINTEREST_DEBUG_PORT}",
                    timeout=2500,
                )
                context = connected_browser.contexts[0]
                page = context.new_page()
                close_browser = connected_browser.close
            except Exception:
                PINTEREST_PROFILE_DIR.mkdir(parents=True, exist_ok=True)
                try:
                    context = playwright.chromium.launch_persistent_context(
                        user_data_dir=str(PINTEREST_PROFILE_DIR),
                        executable_path=str(browser_path),
                        headless=True,
                        args=["--disable-gpu"],
                        user_agent=USER_AGENT,
                        viewport={"width": 1440, "height": 1800},
                    )
                except Exception as exc:
                    if "ProcessSingleton" in str(exc) or "profile directory" in str(exc):
                        raise ValueError(
                            "A sessao do Brave ja esta aberta sem controle remoto. "
                            "Feche a janela aberta pelo WallShift, clique em Sessao Brave de novo e depois Verificar board."
                        ) from exc
                    raise
                page = context.new_page()
                close_browser = context.close
        else:
            browser = playwright.chromium.launch(
                executable_path=str(browser_path),
                headless=True,
                args=["--disable-gpu", "--no-sandbox"],
            )
            page = browser.new_page(user_agent=USER_AGENT, viewport={"width": 1440, "height": 1800})
            close_browser = browser.close

        def collect_board_feed(response) -> None:
            if "BoardFeedResource/get" not in response.url:
                return
            try:
                for pin_id, image_url in _extract_board_feed_pins(response.json()).items():
                    feed_pins[pin_id] = image_url
            except Exception:
                return

        page.on("response", collect_board_feed)
        try:
            page.goto(url, wait_until="domcontentloaded", timeout=60_000)
            page.wait_for_timeout(5000)
            stale_rounds = 0
            for _ in range(max_scrolls):
                previous_count = len(feed_pins) if feed_pins else len(pins)
                batch = page.evaluate(_PIN_COLLECTOR_JS)
                for item in batch.get("items", []):
                    pin_id = str(item.get("pinId") or "")
                    image_url = str(item.get("imageUrl") or "")
                    if pin_id and image_url and pin_id not in pins:
                        pins[pin_id] = image_url

                current_count = len(feed_pins) if feed_pins else len(pins)
                if current_count >= limit:
                    break
                if batch.get("reachedRecommendations") and not feed_pins:
                    break
                stale_rounds = 0 if current_count > previous_count else stale_rounds + 1
                max_stale_rounds = 30 if feed_pins else 14
                if stale_rounds >= max_stale_rounds:
                    break

                page.mouse.wheel(0, 2600)
                page.wait_for_timeout(1200)
        finally:
            close_browser()

    if feed_pins:
        return _normalize_pinimg_urls(list(feed_pins.values()))[:limit]
    return _normalize_pinimg_urls(list(pins.values()))[:limit]


def _extract_board_feed_pins(payload: object) -> dict[str, str]:
    if not isinstance(payload, dict):
        return {}
    data = payload.get("resource_response", {}).get("data", [])
    if not isinstance(data, list):
        return {}

    pins: dict[str, str] = {}
    for item in data:
        if not isinstance(item, dict):
            continue
        pin_id = str(item.get("id") or "")
        image_url = _best_pin_image_url(item)
        if pin_id and image_url:
            pins[pin_id] = image_url
    return pins


def _best_pin_image_url(pin: dict[str, object]) -> str:
    direct = _best_image_from_sizes(pin.get("images"))
    if direct:
        return direct

    story_data = pin.get("story_pin_data")
    if not isinstance(story_data, dict):
        return ""
    pages = []
    for key in ("pages", "pages_preview"):
        value = story_data.get(key)
        if isinstance(value, list):
            pages.extend(value)
    for page in pages:
        if not isinstance(page, dict):
            continue
        blocks = page.get("blocks")
        if not isinstance(blocks, list):
            continue
        for block in blocks:
            if not isinstance(block, dict):
                continue
            image = block.get("image")
            if not isinstance(image, dict):
                continue
            image_url = _best_image_from_sizes(image.get("images"))
            if image_url:
                return image_url
    return ""


def _best_image_from_sizes(images: object) -> str:
    if not isinstance(images, dict):
        return ""
    for size in ("orig", "originals", "1200x", "736x", "564x", "474x", "236x"):
        item = images.get(size)
        if isinstance(item, dict):
            url = item.get("url")
            if isinstance(url, str) and "i.pinimg.com" in url:
                return url
    return ""


def open_pinterest_session(url: str) -> dict[str, str]:
    validate_url(url)
    browser = _find_chromium_browser()
    if browser is None:
        raise ValueError("Brave, Chrome, or Microsoft Edge was not found for Pinterest login.")
    browser_name, browser_path = browser

    PINTEREST_PROFILE_DIR.mkdir(parents=True, exist_ok=True)
    subprocess.Popen(
        [
            str(browser_path),
            f"--user-data-dir={PINTEREST_PROFILE_DIR.resolve()}",
            f"--remote-debugging-port={PINTEREST_DEBUG_PORT}",
            "--new-window",
            url,
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    return {
        "browser": browser_name,
        "debug_port": str(PINTEREST_DEBUG_PORT),
        "profile": str(PINTEREST_PROFILE_DIR.resolve()),
        "url": url,
    }


def pinterest_browser_info() -> dict[str, str | None]:
    browser = _find_chromium_browser()
    if browser is None:
        return {"browser": None, "browser_path": None, "profile": str(PINTEREST_PROFILE_DIR.resolve())}
    browser_name, browser_path = browser
    return {
        "browser": browser_name,
        "browser_path": str(browser_path),
        "profile": str(PINTEREST_PROFILE_DIR.resolve()),
    }


_PIN_COLLECTOR_JS = """
() => {
  const recommendationPhrases = [
    'mais ideias',
    'ideias semelhantes',
    'pins semelhantes',
    'talvez voce curta',
    'talvez você curta',
    'more ideas',
    'more like this',
    'similar ideas',
    'you might like',
    'more to explore'
  ];
  const isVisible = (element) => {
    const style = window.getComputedStyle(element);
    const rect = element.getBoundingClientRect();
    return style.visibility !== 'hidden' &&
      style.display !== 'none' &&
      rect.width > 0 &&
      rect.height > 0 &&
      rect.bottom >= 0 &&
      rect.top <= window.innerHeight;
  };
  const headings = Array.from(document.querySelectorAll('h1,h2,h3,h4,[role="heading"]'));
  const cutoff = headings
    .filter(isVisible)
    .map((element) => ({
      text: (element.innerText || element.textContent || '').trim().toLowerCase(),
      top: element.getBoundingClientRect().top,
    }))
    .filter((item) => recommendationPhrases.some((phrase) => item.text.includes(phrase)))
    .sort((a, b) => a.top - b.top)[0];
  const cutoffTop = cutoff ? cutoff.top : null;
  const items = Array.from(document.querySelectorAll("a[href*='/pin/']")).map((anchor) => {
    const rect = anchor.getBoundingClientRect();
    if (cutoffTop !== null && rect.top >= cutoffTop - 20) {
      return null;
    }
    const href = anchor.getAttribute('href') || '';
    const match = href.match(/\\/pin\\/(\\d+)/);
    const img = anchor.querySelector('img');
    const imageUrl = img ? (img.currentSrc || img.src) : '';
    return {
      pinId: match ? match[1] : '',
      imageUrl,
      top: rect.top,
    };
  }).filter((item) => item && item.pinId && item.imageUrl && item.imageUrl.includes('i.pinimg.com'));
  return { items, reachedRecommendations: Boolean(cutoff) };
}
"""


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


def extract_pinterest_image_urls(html: str) -> list[str]:
    normalized = (
        html.replace("\\/", "/")
        .replace("\\u002F", "/")
        .replace("\\u003D", "=")
        .replace("\\u0026", "&")
    )
    matches = re.findall(r"https?://i\.pinimg\.com/[^\\\"'<> )]+", normalized)
    return _normalize_pinimg_urls(matches)


def _normalize_pinimg_urls(urls: list[str]) -> list[str]:
    by_signature: dict[str, str] = {}
    for url in urls:
        cleaned = unquote(url).replace("\\u002F", "/").split("?")[0]
        if "i.pinimg.com" not in cleaned:
            continue
        if "/videos/" in cleaned or cleaned.endswith(".svg"):
            continue
        if Path(urlparse(cleaned).path).suffix.lower() not in IMAGE_EXTENSIONS:
            continue
        for candidate in image_candidates(cleaned):
            signature = _pinimg_signature(candidate)
            current = by_signature.get(signature)
            if current is None or "/originals/" in candidate:
                by_signature[signature] = candidate
    return list(by_signature.values())


def _pinimg_signature(url: str) -> str:
    parts = urlparse(url).path.strip("/").split("/")
    if len(parts) >= 4 and parts[0] in {"originals", "236x", "474x", "564x", "736x"}:
        return "/".join(parts[1:])
    return url


def _find_chromium_browser() -> tuple[str, Path] | None:
    override = os.environ.get("WALLSHIFT_BROWSER_PATH")
    if override:
        override_path = Path(override)
        if override_path.exists():
            return override_path.stem, override_path

    local_app_data = Path(os.environ.get("LOCALAPPDATA", ""))
    candidates = [
        ("Brave", local_app_data / "BraveSoftware/Brave-Browser/Application/brave.exe"),
        ("Brave", Path("C:/Program Files/BraveSoftware/Brave-Browser/Application/brave.exe")),
        ("Brave", Path("C:/Program Files (x86)/BraveSoftware/Brave-Browser/Application/brave.exe")),
        ("Chrome", local_app_data / "Google/Chrome/Application/chrome.exe"),
        ("Chrome", Path("C:/Program Files/Google/Chrome/Application/chrome.exe")),
        ("Chrome", Path("C:/Program Files (x86)/Google/Chrome/Application/chrome.exe")),
        ("Edge", Path("C:/Program Files/Microsoft/Edge/Application/msedge.exe")),
        ("Edge", Path("C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe")),
    ]
    for name, candidate in candidates:
        if candidate.exists():
            return name, candidate

    path_names = [
        ("Brave", "brave.exe"),
        ("Chrome", "chrome.exe"),
        ("Edge", "msedge.exe"),
    ]
    for name, executable in path_names:
        path = shutil.which(executable)
        if path:
            return name, Path(path)
    return None


def _find_edge() -> Path | None:
    candidates = [
        Path("C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe"),
        Path("C:/Program Files/Microsoft/Edge/Application/msedge.exe"),
    ]
    for candidate in candidates:
        if candidate.exists():
            return candidate
    path = shutil.which("msedge.exe")
    return Path(path) if path else None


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
