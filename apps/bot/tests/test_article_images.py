from __future__ import annotations

import sqlite3
from datetime import date
from pathlib import Path
from typing import Any

import pytest
import requests

from article_images import (
    PexelsClient,
    attach_licensed_images,
    body_placements,
    body_query,
    cover_queries,
)
from db_setup import init_db
from mdx_safety import mdx_syntax_issues, strip_frontmatter
from mdx_writer import build_article_artifact, write_article
from quality_gate import CheckResult, QAResult

JPEG = b"\xff\xd8\xff" + b"\x00" * 64
SCENE = "person writing on a laptop"


class FakeResponse:
    def __init__(
        self,
        status_code: int,
        *,
        payload: dict[str, Any] | None = None,
        content: bytes = b"",
        url: str = "",
    ) -> None:
        self.status_code = status_code
        self._payload = {} if payload is None else payload
        self.content = content
        self.url = url
        self.headers: dict[str, str] = {}

    def json(self) -> dict[str, Any]:
        return self._payload


class FakeSession:
    def __init__(self, responses: list[FakeResponse]) -> None:
        self._responses = list(responses)
        self.calls: list[tuple[str, dict[str, Any]]] = []

    def get(self, url: str, **kwargs: Any) -> FakeResponse:
        self.calls.append((url, kwargs))
        if not self._responses:
            raise requests.ConnectionError("no response queued")
        return self._responses.pop(0)


def _photo(
    photo_id: int,
    alt: str,
    *,
    photographer_url: str = "https://www.pexels.com/@ada",
    photo_url: str | None = None,
    download_url: str | None = None,
) -> dict[str, Any]:
    return {
        "id": photo_id,
        "alt": alt,
        "url": photo_url or f"https://www.pexels.com/photo/sample-{photo_id}/",
        "photographer": "Ada Lovelace",
        "photographer_url": photographer_url,
        "src": {
            "landscape": download_url
            or (
                "https://images.pexels.com/photos/"
                f"{photo_id}/pexels-photo-{photo_id}.jpeg"
                "?auto=compress&cs=tinysrgb&fit=crop&h=627&w=1200"
            ),
            "original": "https://images.pexels.com/photos/original.jpeg",
        },
    }


def _article() -> dict[str, Any]:
    return {
        "slug": "best-ai-writing-tools",
        "keyword": "best ai writing tools",
        "category": "ai-writing",
        "intent": "comparison",
        "h1": "Best AI Writing Tools for Teams",
        "meta_description": "Compare the best AI writing tools for teams and workflows.",
        "sections": [
            {
                "h2": "Workflow fit and quality",
                "content": "Teams compare workflow fit and quality before they buy.",
                "word_count": 9,
            },
            {
                "h2": "Team collaboration features",
                "content": "Shared drafts help a team keep one voice.",
                "word_count": 9,
            },
            {
                "h2": "Frequently Asked Questions",
                "content": "Readers ask about pricing and limits.",
                "word_count": 7,
            },
        ],
        "faqs": [],
    }


def _artifact() -> Any:
    qa_result = QAResult(
        overall="PASS",
        checks=[CheckResult("word_count", "PASS", "ok", "none")],
    )
    return build_article_artifact(_article(), qa_result)


def _search_factory() -> tuple[list[str], Any]:
    calls: list[str] = []

    def search(query: str) -> list[dict[str, Any]]:
        calls.append(query)
        if query == "ai writing":
            return [_photo(1, "Mountain lake at sunrise")]
        return [
            _photo(2, "Person writing on a laptop at a wooden desk"),
            _photo(3, "Writer editing a draft beside a notebook"),
            _photo(4, "Closeup of hands typing on a keyboard"),
        ]

    return calls, search


def test_cover_query_strips_filler_and_keeps_a_scene_fallback() -> None:
    assert cover_queries("best ai writing tools 2026", "ai-writing") == [
        ("ai writing", False),
        (SCENE, True),
    ]
    assert cover_queries("review", "ai-code") == [("software developer coding", True)]
    assert body_query("Pricing", "ai-writing") == SCENE
    assert body_query("Workflow fit and quality", "ai-writing") == (
        "workflow fit quality"
    )


def test_body_placements_skip_the_faq() -> None:
    body = _artifact()["mdx_body"]
    titles = [title for title, _offset in body_placements(body)]
    assert titles == ["Workflow fit and quality", "Team collaboration features"]


def test_dry_run_plans_queries_without_calling_search(tmp_path: Path) -> None:
    calls, search = _search_factory()
    result = attach_licensed_images(
        _artifact(),
        media_root=tmp_path,
        dry_run=True,
        search=search,
        download=lambda _url: JPEG,
    )
    assert result.status == "skipped_dry_run"
    assert result.cover_query == "ai writing"
    assert result.body_queries == (
        "workflow fit quality",
        "team collaboration features",
    )
    assert calls == []
    assert list(tmp_path.rglob("*")) == []


def test_missing_key_publishes_without_images(tmp_path: Path) -> None:
    result = attach_licensed_images(_artifact(), media_root=tmp_path, api_key="")
    assert result.status == "fallback"
    assert result.reason == "missing_api_key"
    assert result.cover is False
    assert list(tmp_path.rglob("*")) == []


def test_attach_stores_cover_and_two_body_images(tmp_path: Path) -> None:
    calls, search = _search_factory()
    downloaded: list[str] = []

    def download(url: str) -> bytes:
        downloaded.append(url)
        return JPEG

    artifact = _artifact()
    result = attach_licensed_images(
        artifact,
        media_root=tmp_path,
        search=search,
        download=download,
    )

    assert result.status == "attached"
    assert result.cover is True
    assert result.body_count == 2
    assert calls.count(SCENE) == 1
    assert "frequently" not in " ".join(calls)
    assert all("/photos/1/" not in url for url in downloaded)
    assert len(downloaded) == 3

    cover = tmp_path / "ai-writing" / "best-ai-writing-tools" / "cover.jpg"
    body_1 = tmp_path / "ai-writing" / "best-ai-writing-tools" / "body-1.jpg"
    body_2 = tmp_path / "ai-writing" / "best-ai-writing-tools" / "body-2.jpg"
    assert cover.read_bytes() == JPEG
    assert body_1.read_bytes() == JPEG
    assert body_2.read_bytes() == JPEG
    assert not list(tmp_path.rglob("*.partial"))

    frontmatter = artifact["frontmatter"]
    assert frontmatter["image"] == ("/media/ai-writing/best-ai-writing-tools/cover.jpg")
    assert frontmatter["image_alt"] == "Person writing on a laptop at a wooden desk"
    assert frontmatter["image_credit"] == "Ada Lovelace"
    assert frontmatter["image_credit_url"] == "https://www.pexels.com/@ada"
    assert frontmatter["image_source_url"] == "https://www.pexels.com/photo/sample-2/"

    body = artifact["mdx_body"]
    assert body.count("<Image ") == 2
    assert 'src="/media/ai-writing/best-ai-writing-tools/body-1.jpg"' in body
    assert 'src="/media/ai-writing/best-ai-writing-tools/body-2.jpg"' in body
    assert "https://www.pexels.com/@ada" in body
    faq = body.split("## Frequently Asked Questions", 1)[1]
    assert "<Image " not in faq
    assert mdx_syntax_issues(body) == []


def test_oversized_or_unlicensed_bytes_are_skipped(tmp_path: Path) -> None:
    def search(_query: str) -> list[dict[str, Any]]:
        return [
            _photo(2, "Person writing on a laptop"),
            _photo(3, "Writer editing a draft on a laptop"),
            _photo(
                9,
                "Person writing on a laptop",
                photographer_url="https://evil.example/@ada",
            ),
            _photo(
                8,
                "Person writing on a laptop",
                download_url="https://evil.example/photo.jpg",
            ),
        ]

    def download(url: str) -> bytes:
        if "/photos/2/" in url:
            return b"\xff\xd8\xff" + b"x" * 900_000
        if "/photos/3/" in url:
            return b"this is not an image but it is long enough!!"
        return JPEG

    artifact = _artifact()
    artifact["mdx_body"] = "# Title\n\nNo sections here.\n"
    artifact["slug"] = "writing-desk"
    result = attach_licensed_images(
        artifact,
        media_root=tmp_path,
        search=search,
        download=download,
    )
    assert result.cover is False
    assert result.body_count == 0
    assert result.reason == "no_match"
    assert list(tmp_path.rglob("*.jpg")) == []


def test_search_failure_does_not_raise(tmp_path: Path) -> None:
    def search(_query: str) -> list[dict[str, Any]]:
        raise RuntimeError("pexels down")

    result = attach_licensed_images(
        _artifact(),
        media_root=tmp_path,
        search=search,
        download=lambda _url: JPEG,
    )
    assert result.status == "fallback"
    assert result.reason == "search_failed"
    assert list(tmp_path.rglob("*")) == []


def test_invalid_slug_does_not_write(tmp_path: Path) -> None:
    artifact = _artifact()
    artifact["slug"] = "../secrets"
    artifact["category"] = "ai-writing"
    result = attach_licensed_images(
        artifact,
        media_root=tmp_path,
        search=lambda _query: [_photo(2, "Person writing on a laptop")],
        download=lambda _url: JPEG,
    )
    assert result.reason == "invalid_slug"
    assert list(tmp_path.rglob("*")) == []


def test_client_disables_after_unauthorized_and_stops() -> None:
    session = FakeSession([FakeResponse(401, url="https://api.pexels.com/v1/search")])
    client = PexelsClient("test-key", session=session)
    assert client.search("laptop") == []
    assert client.disabled_reason == "http_401"
    assert client.search("again") == []
    assert len(session.calls) == 1
    headers = session.calls[0][1]["headers"]
    assert headers["Authorization"] == "test-key"
    assert "ShadonaArticleBot" in headers["User-Agent"]


def test_client_rejects_non_pexels_downloads() -> None:
    image_url = (
        "https://images.pexels.com/photos/2/pexels-photo-2.jpeg"
        "?auto=compress&cs=tinysrgb&fit=crop&h=627&w=1200"
    )
    session = FakeSession(
        [FakeResponse(200, content=JPEG, url="https://evil.example/stolen.jpg")]
    )
    client = PexelsClient("test-key", session=session)
    assert client.download("https://evil.example/stolen.jpg") is None
    assert session.calls == []
    assert client.download(image_url) is None
    assert client.disabled_reason is None


def test_client_downloads_compressed_jpeg() -> None:
    image_url = (
        "https://images.pexels.com/photos/2/pexels-photo-2.jpeg"
        "?auto=compress&cs=tinysrgb&fit=crop&h=627&w=1200"
    )
    session = FakeSession([FakeResponse(200, content=JPEG, url=image_url)])
    client = PexelsClient("test-key", session=session)
    assert client.download(image_url) == JPEG


def test_disabled_client_falls_back_for_later_articles(tmp_path: Path) -> None:
    session = FakeSession([FakeResponse(429, url="https://api.pexels.com/v1/search")])
    client = PexelsClient("test-key", session=session)
    first = attach_licensed_images(
        _artifact(),
        media_root=tmp_path,
        api_key="test-key",
        client=client,
    )
    second = attach_licensed_images(
        _artifact(),
        media_root=tmp_path,
        api_key="test-key",
        client=client,
    )
    assert first.reason == "http_429"
    assert second.reason == "http_429"
    assert len(session.calls) == 1


def test_network_error_disables_the_client() -> None:
    class BoomSession:
        def get(self, _url: str, **_kwargs: Any) -> FakeResponse:
            raise requests.ConnectionError("dns")

    client = PexelsClient("test-key", session=BoomSession())
    assert client.search("laptop") == []
    assert client.disabled_reason == "network"


def test_write_article_keeps_publishing_when_images_fail(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def explode(*_args: Any, **_kwargs: Any) -> None:
        raise RuntimeError("pexels down")

    monkeypatch.setattr("mdx_writer.attach_licensed_images", explode)
    db_path = tmp_path / "keywords.db"
    init_db(db_path).close()
    result = write_article(
        _artifact(),
        db_path=db_path,
        content_root=tmp_path / "content",
        affiliate_map_root=tmp_path / "affiliate",
        media_root=tmp_path / "media",
        today=date(2026, 5, 17),
    )
    assert result.mdx_path is not None
    text = result.mdx_path.read_text(encoding="utf-8")
    assert "\nimage:" not in text
    assert "<Image " not in text


def test_write_article_embeds_licensed_images(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _calls, search = _search_factory()
    media_root = tmp_path / "media"

    def fake_attach(artifact: Any, *, media_root: Path, dry_run: bool) -> Any:
        return attach_licensed_images(
            artifact,
            media_root=media_root,
            dry_run=dry_run,
            search=search,
            download=lambda _url: JPEG,
        )

    monkeypatch.setattr("mdx_writer.attach_licensed_images", fake_attach)
    db_path = tmp_path / "keywords.db"
    conn = init_db(db_path)
    conn.execute(
        """
        INSERT INTO keywords
        (keyword, category, intent, monthly_volume, difficulty, status, slug)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (
            "best ai writing tools",
            "ai-writing",
            "comparison",
            1000,
            20,
            "generating",
            "best-ai-writing-tools",
        ),
    )
    conn.commit()
    conn.close()

    result = write_article(
        _artifact(),
        db_path=db_path,
        content_root=tmp_path / "content",
        affiliate_map_root=tmp_path / "affiliate",
        media_root=media_root,
        today=date(2026, 5, 17),
    )
    assert result.mdx_path is not None
    text = result.mdx_path.read_text(encoding="utf-8")
    assert 'image: "/media/ai-writing/best-ai-writing-tools/cover.jpg"' in text
    assert 'image_credit: "Ada Lovelace"' in text
    assert 'image_source_url: "https://www.pexels.com/photo/sample-2/"' in text
    assert "<Image " in strip_frontmatter(text)
    assert mdx_syntax_issues(strip_frontmatter(text)) == []
    assert (media_root / "ai-writing" / "best-ai-writing-tools" / "cover.jpg").is_file()
    with sqlite3.connect(db_path) as conn:
        status = conn.execute(
            "SELECT status FROM keywords WHERE slug = ?",
            ("best-ai-writing-tools",),
        ).fetchone()
    assert status == ("published",)
