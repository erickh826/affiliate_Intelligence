from __future__ import annotations

import json
import logging
import os
import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import requests

from mdx_safety import mdx_syntax_issues
from models import ArticleArtifact

_LOG = logging.getLogger(__name__)

_SEARCH_URL = "https://api.pexels.com/v1/search"
_IMAGE_PREFIX = "https://images.pexels.com/"
_PHOTO_PREFIX = "https://www.pexels.com/photo/"
_PAGE_PREFIX = "https://www.pexels.com/"
_USER_AGENT = "ShadonaArticleBot/1.0 (+https://www.shadona.co)"
_MAX_BYTES = 800_000
_MIN_BYTES = 32
_TIMEOUT = (5, 12)
_MAX_BODY_IMAGES = 2
_CANDIDATES = 3
_SLUG_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
_FAQ_RE = re.compile(r"frequently asked questions", re.IGNORECASE)
_HEADING_RE = re.compile(r"^## +(.+)$", re.MULTILINE)
_YEAR_RE = re.compile(r"\b20\d{2}\b")
_STOP = frozenset(
    {
        "a",
        "an",
        "the",
        "and",
        "or",
        "for",
        "to",
        "of",
        "in",
        "on",
        "with",
        "your",
        "how",
        "what",
        "why",
        "is",
        "are",
        "vs",
        "versus",
        "best",
        "top",
        "review",
        "guide",
        "tutorial",
        "tools",
        "tool",
        "using",
        "use",
    }
)
_SCENES = {
    "ai-writing": "person writing on a laptop",
    "seo": "person reviewing website analytics",
    "ai-video": "video editor at a computer",
    "ai-productivity": "person organizing work at a desk",
    "ai-code": "software developer coding",
    "ai-image": "graphic designer at a computer",
}
_DEFAULT_SCENE = "person working at a computer"

SearchFn = Callable[[str], list[dict[str, Any]]]
DownloadFn = Callable[[str], bytes | None]


class _SearchFailed(RuntimeError):
    pass


@dataclass(frozen=True)
class ImageAttachResult:
    status: str
    reason: str
    cover: bool
    body_count: int
    cover_query: str
    body_queries: tuple[str, ...]


@dataclass(frozen=True)
class ParsedPhoto:
    photo_id: int
    alt: str
    photographer: str
    photographer_url: str
    photo_url: str
    download_url: str


class PexelsClient:
    """Pexels search and compressed-rendition download. Failures disable the client."""

    def __init__(self, api_key: str, *, session: Any | None = None) -> None:
        self._api_key = api_key
        self._session = session or requests.Session()
        self.disabled_reason: str | None = None

    def search(self, query: str) -> list[dict[str, Any]]:
        if self.disabled_reason:
            return []
        try:
            response = self._session.get(
                _SEARCH_URL,
                params={
                    "query": query,
                    "per_page": 15,
                    "orientation": "landscape",
                },
                headers={
                    "Authorization": self._api_key,
                    "User-Agent": _USER_AGENT,
                },
                timeout=_TIMEOUT,
            )
        except requests.RequestException as exc:
            self._disable("network", exc)
            return []
        status = int(getattr(response, "status_code", 0))
        if status in {401, 403, 429} or status >= 500:
            self._disable(f"http_{status}", None)
            return []
        if status != 200:
            return []
        try:
            payload = response.json()
        except ValueError as exc:
            self._disable("invalid_json", exc)
            return []
        photos = payload.get("photos") if isinstance(payload, dict) else None
        if not isinstance(photos, list):
            return []
        return [photo for photo in photos if isinstance(photo, dict)]

    def download(self, url: str) -> bytes | None:
        if self.disabled_reason or not url.startswith(_IMAGE_PREFIX):
            return None
        try:
            response = self._session.get(
                url,
                headers={"User-Agent": _USER_AGENT},
                timeout=_TIMEOUT,
                allow_redirects=True,
            )
        except requests.RequestException as exc:
            self._disable("network", exc)
            return None
        final_url = str(getattr(response, "url", ""))
        if not final_url.startswith(_IMAGE_PREFIX):
            return None
        if int(getattr(response, "status_code", 0)) != 200:
            return None
        data = getattr(response, "content", b"")
        if not isinstance(data, bytes):
            return None
        return _accepted_bytes(data)

    def _disable(self, reason: str, exc: BaseException | None) -> None:
        self.disabled_reason = reason
        _LOG.info(
            json.dumps(
                {
                    "event": "article_images_disabled",
                    "reason": reason,
                    "error": _redact(str(exc)) if exc is not None else "",
                }
            )
        )


_shared_client: PexelsClient | None = None
_shared_key: str | None = None


def get_pexels_client(api_key: str) -> PexelsClient:
    """Return the process-wide client so one quota or auth failure stops later calls."""
    global _shared_client, _shared_key
    if _shared_client is None or _shared_key != api_key:
        _shared_client = PexelsClient(api_key)
        _shared_key = api_key
    return _shared_client


def category_scene(category: str) -> str:
    return _SCENES.get(category, _DEFAULT_SCENE)


def keyword_from_slug(slug: str) -> str:
    return slug.replace("-", " ")


def cover_queries(keyword: str, category: str) -> list[tuple[str, bool]]:
    """Return (query, allow_unscored) pairs. The scene query is the fallback."""
    scene = category_scene(category)
    words = _tokens(keyword)
    primary = " ".join(words[:6]) if len(words) >= 2 else scene
    if primary == scene:
        return [(scene, True)]
    return [(primary, False), (scene, True)]


def body_query(heading: str, category: str) -> str:
    scene = category_scene(category)
    words = _tokens(heading)
    if len(words) >= 2:
        return " ".join(words[:6])
    return scene


def body_placements(body: str) -> list[tuple[str, int]]:
    """Pick up to two non-FAQ H2 sections and the offset just after each heading."""
    headings = [
        (match.group(1).strip(), match.end())
        for match in _HEADING_RE.finditer(body)
        if not _FAQ_RE.search(match.group(1))
    ]
    chosen: list[tuple[str, int]] = []
    for index in _pick_indexes(len(headings)):
        chosen.append(headings[index])
    return chosen[:_MAX_BODY_IMAGES]


def attach_licensed_images(
    artifact: ArticleArtifact,
    *,
    media_root: Path,
    dry_run: bool = False,
    api_key: str | None = None,
    client: PexelsClient | None = None,
    search: SearchFn | None = None,
    download: DownloadFn | None = None,
) -> ImageAttachResult:
    """Store a Pexels cover and inline photos, or leave the article unchanged."""
    slug = str(artifact.get("slug") or "").strip()
    category = str(artifact.get("category") or "").strip()
    body = str(artifact.get("mdx_body") or "")
    if not _SLUG_RE.fullmatch(slug) or not _SLUG_RE.fullmatch(category):
        result = ImageAttachResult("fallback", "invalid_slug", False, 0, "", ())
        _log_result(slug or "unknown", result)
        return result

    queries = cover_queries(keyword_from_slug(slug), category)
    cover_query = queries[0][0]
    placements = body_placements(body)
    body_queries = tuple(body_query(title, category) for title, _ in placements)
    if dry_run:
        result = ImageAttachResult(
            "skipped_dry_run",
            "dry_run",
            False,
            0,
            cover_query,
            body_queries,
        )
        _log_result(slug, result)
        return result

    if search is None or download is None:
        key = api_key if api_key is not None else os.environ.get("PEXELS_API_KEY", "")
        key = key.strip()
        if not key:
            result = ImageAttachResult(
                "fallback",
                "missing_api_key",
                False,
                0,
                cover_query,
                body_queries,
            )
            _log_result(slug, result)
            return result
        if client is None:
            client = get_pexels_client(key)
        if client.disabled_reason:
            result = ImageAttachResult(
                "fallback",
                client.disabled_reason,
                False,
                0,
                cover_query,
                body_queries,
            )
            _log_result(slug, result)
            return result
        search = client.search
        download = client.download

    directory = _article_dir(media_root, category, slug)
    if directory is None:
        result = ImageAttachResult("fallback", "invalid_slug", False, 0, "", ())
        _log_result(slug, result)
        return result

    try:
        result = _attach_with(
            artifact,
            directory=directory,
            category=category,
            slug=slug,
            queries=queries,
            placements=placements,
            cover_query=cover_query,
            body_queries=body_queries,
            search=search,
            download=download,
            client=client,
        )
    except Exception as exc:  # noqa: BLE001
        _LOG.info(
            json.dumps(
                {
                    "event": "article_images",
                    "slug": slug,
                    "status": "fallback",
                    "reason": "unexpected",
                    "error": _redact(str(exc)),
                }
            )
        )
        return ImageAttachResult(
            "fallback",
            "unexpected",
            False,
            0,
            cover_query,
            body_queries,
        )
    _log_result(slug, result)
    return result


def _attach_with(
    artifact: ArticleArtifact,
    *,
    directory: Path,
    category: str,
    slug: str,
    queries: list[tuple[str, bool]],
    placements: list[tuple[str, int]],
    cover_query: str,
    body_queries: tuple[str, ...],
    search: SearchFn,
    download: DownloadFn,
    client: PexelsClient | None,
) -> ImageAttachResult:
    cache: dict[str, list[dict[str, Any]]] = {}
    used: set[int] = set()
    cover_saved = False
    search_error_flag = {"failed": False}

    def cached(query: str) -> list[dict[str, Any]]:
        if query in cache:
            return cache[query]
        if search_error_flag["failed"]:
            return []
        try:
            found = search(query)
        except Exception as exc:
            search_error_flag["failed"] = True
            cache[query] = []
            raise _SearchFailed(_redact(str(exc))) from exc
        photos = (
            [item for item in found if isinstance(item, dict)]
            if isinstance(found, list)
            else []
        )
        cache[query] = photos
        return photos

    def fetch(url: str) -> bytes | None:
        try:
            return _accepted_bytes(download(url))
        except Exception:  # noqa: BLE001
            return None

    cover_photo = _first_stored(
        queries,
        cached=cached,
        fetch=fetch,
        used=used,
        directory=directory,
        filename="cover",
        category=category,
        slug=slug,
    )
    if cover_photo is not None:
        public_src, photo = cover_photo
        frontmatter = artifact["frontmatter"]
        frontmatter["image"] = public_src
        frontmatter["image_alt"] = _clean_text(photo.alt, 180)
        frontmatter["image_credit"] = _clean_text(photo.photographer, 80)
        frontmatter["image_credit_url"] = photo.photographer_url
        frontmatter["image_source_url"] = photo.photo_url
        cover_saved = True

    inserts: list[tuple[int, str]] = []
    for title, offset in placements:
        if search_error_flag["failed"]:
            break
        stored = _first_stored(
            _body_query_pairs(title, category),
            cached=cached,
            fetch=fetch,
            used=used,
            directory=directory,
            filename=f"body-{len(inserts) + 1}",
            category=category,
            slug=slug,
        )
        if stored is None:
            continue
        public_src, photo = stored
        tag = _image_tag(public_src, photo)
        if tag is None:
            _unlink_public_file(directory, public_src)
            continue
        inserts.append((offset, tag))

    if inserts:
        body = str(artifact.get("mdx_body") or "")
        for offset, tag in sorted(inserts, key=lambda item: item[0], reverse=True):
            body = f"{body[:offset]}\n\n{tag}\n{body[offset:]}"
        artifact["mdx_body"] = body

    body_count = len(inserts)
    if cover_saved or body_count:
        return ImageAttachResult(
            "attached",
            "ok",
            cover_saved,
            body_count,
            cover_query,
            body_queries,
        )
    if client is not None and client.disabled_reason:
        reason = client.disabled_reason
    elif search_error_flag["failed"]:
        reason = "search_failed"
    else:
        reason = "no_match"
    return ImageAttachResult(
        "fallback",
        reason,
        False,
        0,
        cover_query,
        body_queries,
    )


def _body_query_pairs(heading: str, category: str) -> list[tuple[str, bool]]:
    query = body_query(heading, category)
    scene = category_scene(category)
    if query == scene:
        return [(scene, True)]
    return [(query, False), (scene, True)]


def _first_stored(
    queries: list[tuple[str, bool]],
    *,
    cached: Callable[[str], list[dict[str, Any]]],
    fetch: Callable[[str], bytes | None],
    used: set[int],
    directory: Path,
    filename: str,
    category: str,
    slug: str,
) -> tuple[str, ParsedPhoto] | None:
    seen_queries: set[str] = set()
    for query, allow_unscored in queries:
        if query in seen_queries:
            continue
        seen_queries.add(query)
        try:
            photos = cached(query)
        except _SearchFailed:
            return None
        for photo in _rank(photos, query, used, allow_unscored=allow_unscored)[
            :_CANDIDATES
        ]:
            data = fetch(photo.download_url)
            if data is None:
                continue
            stored = _store(directory, filename, data)
            if stored is None:
                continue
            used.add(photo.photo_id)
            return f"/media/{category}/{slug}/{stored.name}", photo
    return None


def _rank(
    photos: list[dict[str, Any]],
    query: str,
    used: set[int],
    *,
    allow_unscored: bool,
) -> list[ParsedPhoto]:
    tokens = set(_tokens(query))
    ranked: list[tuple[int, int, ParsedPhoto]] = []
    for index, raw in enumerate(photos):
        photo = _parse_photo(raw)
        if photo is None or photo.photo_id in used:
            continue
        score = len(set(_tokens(photo.alt)) & tokens)
        if score <= 0 and not allow_unscored:
            continue
        ranked.append((score, -index, photo))
    ranked.sort(key=lambda item: (item[0], item[1]), reverse=True)
    return [photo for _, _, photo in ranked]


def _parse_photo(photo: dict[str, Any]) -> ParsedPhoto | None:
    photo_id = photo.get("id")
    if not isinstance(photo_id, int):
        return None
    alt = _clean_text(str(photo.get("alt") or ""), 180)
    photographer = _clean_text(str(photo.get("photographer") or ""), 80)
    photographer_url = _pexels_url(
        str(photo.get("photographer_url") or ""), _PAGE_PREFIX
    )
    photo_url = _pexels_url(str(photo.get("url") or ""), _PHOTO_PREFIX)
    src = photo.get("src")
    download = ""
    if isinstance(src, dict):
        landscape = src.get("landscape")
        if isinstance(landscape, str):
            download = _pexels_url(landscape, _IMAGE_PREFIX)
    if (
        not alt
        or not photographer
        or not photographer_url
        or not photo_url
        or not download
    ):
        return None
    return ParsedPhoto(
        photo_id=photo_id,
        alt=alt,
        photographer=photographer,
        photographer_url=photographer_url,
        photo_url=photo_url,
        download_url=download,
    )


def _image_tag(public_src: str, photo: ParsedPhoto) -> str | None:
    tag = (
        f'<Image src="{public_src}" alt="{photo.alt}" '
        f'credit="{photo.photographer}" creditUrl="{photo.photographer_url}" '
        f'sourceUrl="{photo.photo_url}" />'
    )
    if mdx_syntax_issues(tag):
        return None
    return tag


def _store(directory: Path, filename: str, data: bytes) -> Path | None:
    extension = _image_extension(data)
    accepted = _accepted_bytes(data)
    if extension is None or accepted is None:
        return None
    try:
        directory.mkdir(parents=True, exist_ok=True)
        target = directory / f"{filename}.{extension}"
        partial = directory / f".{filename}.{extension}.partial"
        partial.write_bytes(accepted)
        partial.replace(target)
    except OSError:
        return None
    finally:
        partial_path = directory / f".{filename}.{extension}.partial"
        partial_path.unlink(missing_ok=True)
    return target


def _unlink_public_file(directory: Path, public_src: str) -> None:
    name = public_src.rsplit("/", 1)[-1]
    if not re.fullmatch(r"(?:cover|body-[1-9])\.(?:jpg|png|webp)", name):
        return
    target = directory / name
    try:
        target.unlink(missing_ok=True)
    except OSError:
        return


def _article_dir(media_root: Path, category: str, slug: str) -> Path | None:
    if not _SLUG_RE.fullmatch(category) or not _SLUG_RE.fullmatch(slug):
        return None
    root = media_root.resolve()
    dest = (root / category / slug).resolve()
    if dest != root and root not in dest.parents:
        return None
    return dest


def _pick_indexes(count: int) -> list[int]:
    if count <= 0:
        return []
    if count == 1:
        return [0]
    second = count // 2
    if second == 0:
        second = 1
    return [0, second]


def _tokens(text: str) -> list[str]:
    cleaned = _YEAR_RE.sub(" ", text.lower())
    return [
        token
        for token in re.findall(r"[a-z0-9]+", cleaned)
        if token not in _STOP and not token.isdigit() and len(token) > 1
    ]


def _clean_text(value: str, limit: int) -> str:
    text = " ".join(value.split())
    for char in '"<>{}`':
        text = text.replace(char, "")
    text = text.strip()
    if len(text) <= limit:
        return text
    return text[: limit - 3].rstrip() + "..."


def _pexels_url(value: str, prefix: str) -> str:
    text = value.strip()
    if not text.startswith(prefix):
        return ""
    if any(char in text for char in " \"'<>{}"):
        return ""
    if prefix == _PAGE_PREFIX and text.startswith(_PHOTO_PREFIX):
        return ""
    return text


def _accepted_bytes(data: bytes | None) -> bytes | None:
    if not isinstance(data, bytes):
        return None
    if len(data) < _MIN_BYTES or len(data) > _MAX_BYTES:
        return None
    if _image_extension(data) is None:
        return None
    return data


def _image_extension(data: bytes) -> str | None:
    if data.startswith(b"\xff\xd8\xff"):
        return "jpg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if len(data) >= 12 and data.startswith(b"RIFF") and data[8:12] == b"WEBP":
        return "webp"
    return None


def _redact(text: str) -> str:
    redacted = text
    for name in (
        "PEXELS_API_KEY",
        "OPENAI_API_KEY",
        "ANTHROPIC_API_KEY",
        "PERPLEXITY_API_KEY",
        "FIRECRAWL_API_KEY",
        "GOOGLE_SERVICE_ACCOUNT_JSON",
    ):
        value = os.environ.get(name, "")
        if len(value) >= 8:
            redacted = redacted.replace(value, f"[redacted:{name}]")
    return redacted


def _log_result(slug: str, result: ImageAttachResult) -> None:
    _LOG.info(
        json.dumps(
            {
                "event": "article_images",
                "slug": slug,
                "status": result.status,
                "reason": result.reason,
                "cover": result.cover,
                "body": result.body_count,
                "cover_query": result.cover_query,
                "body_queries": list(result.body_queries),
            }
        )
    )
