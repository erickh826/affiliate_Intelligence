from __future__ import annotations

import json
import logging
import os
import sqlite3
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any
from urllib import request
from urllib.error import URLError

_LOG = logging.getLogger(__name__)
_DEPLOY_RETRY_DELAY = 60.0

from article_images import attach_licensed_images
from db_setup import DB_PATH
from mdx_safety import prepare_written_mdx
from models import AffiliateMap, ArticleArtifact, FAQItem, Frontmatter
from quality_gate import QAResult

_PROJECT_ROOT = Path(__file__).resolve().parents[2]
_CONTENT_ROOT = _PROJECT_ROOT / "apps" / "web" / "content"
_MEDIA_ROOT = _PROJECT_ROOT / "apps" / "web" / "public" / "media"
_AFFILIATE_MAP_ROOT = _PROJECT_ROOT / "monetisation" / "affiliate_map"
_AUTHOR_NAME = "Affiliate Intelligence Editorial Team"
_SCHEMA_TYPE = "Article"

DeployPost = Callable[[str], None]


@dataclass(frozen=True)
class MDXWriteResult:
    slug: str
    skipped: bool
    mdx_path: Path | None = None
    faq_path: Path | None = None
    affiliate_map_path: Path | None = None
    db_updated: bool = False
    deploy_triggered: bool = False
    reason: str | None = None
    draft: bool = False


class MDXWriterError(RuntimeError):
    pass


def _default_deploy_post(url: str) -> None:
    req = request.Request(url, method="POST")
    try:
        with request.urlopen(req, timeout=10):
            return
    except URLError as exc:
        raise MDXWriterError(f"Deploy hook failed: {exc}") from exc


def apply_article_updates(
    article: dict[str, Any], qa_result: QAResult
) -> dict[str, Any]:
    updated = dict(article)
    for key, value in qa_result.article_updates.items():
        if key != "status":
            updated[key] = value
    return updated


def _article_field(article: dict[str, Any], key: str) -> str:
    value = article.get(key)
    if value is None:
        raise MDXWriterError(f"missing article field: {key}")
    text = str(value).strip()
    if not text:
        raise MDXWriterError(f"empty article field: {key}")
    return text


def _frontmatter_value(value: str) -> str:
    return json.dumps(value, ensure_ascii=False)


def _build_frontmatter(article: dict[str, Any]) -> Frontmatter:
    title = str(article.get("title") or _article_field(article, "h1")).strip()
    partner = article.get("affiliate_partner")
    return {
        "title": title,
        "description": _article_field(article, "meta_description"),
        "slug": _article_field(article, "slug"),
        "category": _article_field(article, "category"),
        "intent": _article_field(article, "intent"),
        "published_at": "",
        "last_reviewed": "",
        "author": str(article.get("author") or _AUTHOR_NAME),
        "affiliate_partner": str(partner).strip() if partner is not None else None,
        "schema_type": _SCHEMA_TYPE,
    }


def _render_frontmatter(
    frontmatter: Frontmatter, *, today_iso: str, draft: bool
) -> str:
    partner = frontmatter["affiliate_partner"] or ""
    fields = [
        ("title", frontmatter["title"]),
        ("description", frontmatter["description"]),
        ("slug", frontmatter["slug"]),
        ("category", frontmatter["category"]),
        ("intent", frontmatter["intent"]),
        ("published_at", today_iso),
        ("last_reviewed", today_iso),
        ("author", frontmatter["author"]),
        ("affiliate_partner", partner),
        ("schema_type", frontmatter["schema_type"]),
    ]
    image = str(frontmatter.get("image") or "").strip()
    if image.startswith("/media/"):
        fields.extend(
            [
                ("image", image),
                ("image_alt", str(frontmatter.get("image_alt") or "")),
                ("image_credit", str(frontmatter.get("image_credit") or "")),
                (
                    "image_credit_url",
                    str(frontmatter.get("image_credit_url") or ""),
                ),
                (
                    "image_source_url",
                    str(frontmatter.get("image_source_url") or ""),
                ),
            ]
        )
    fields.append(("draft", "true" if draft else "false"))
    lines = ["---"]
    for key, value in fields:
        if key == "draft":
            lines.append(f"{key}: {value}")
        else:
            lines.append(f"{key}: {_frontmatter_value(str(value))}")
    lines.append("---")
    return "\n".join(lines)


def _build_mdx_body(article: dict[str, Any]) -> str:
    sections = article.get("sections", [])
    if not isinstance(sections, list) or not sections:
        raise MDXWriterError("article sections must be a non-empty list")

    parts: list[str] = [f"# {prepare_written_mdx(_article_field(article, 'h1'))}"]
    disclosure = " ".join(str(article.get("disclosure") or "").split())
    if disclosure:
        parts.append(prepare_written_mdx(disclosure))
    for section in sections:
        if not isinstance(section, dict):
            raise MDXWriterError("article section must be an object")
        h2 = prepare_written_mdx(_article_field(section, "h2"))
        content = prepare_written_mdx(_article_field(section, "content"))
        parts.append(f"## {h2}\n\n{content}")

    return "\n\n".join(parts)


def _normalise_faqs(article: dict[str, Any]) -> list[FAQItem]:
    faqs = article.get("faqs", [])
    if not isinstance(faqs, list):
        raise MDXWriterError("article faqs must be a list")

    normalised: list[FAQItem] = []
    for item in faqs:
        if isinstance(item, str):
            normalised.append({"question": item, "answer": ""})
        elif isinstance(item, dict):
            question = str(item.get("question", "")).strip()
            answer = str(item.get("answer", "")).strip()
            if not question:
                raise MDXWriterError("FAQ object missing question")
            normalised.append({"question": question, "answer": answer})
        else:
            raise MDXWriterError("FAQ item must be a string or object")
    return normalised


def _build_affiliate_map(article: dict[str, Any]) -> AffiliateMap:
    partner = str(article.get("affiliate_partner") or "")
    cta_variant = str(article.get("cta_variant") or "A")
    affiliate_map: AffiliateMap = {
        "slug": _article_field(article, "slug"),
        "primary_partner": partner or None,
        "cta_variant": cta_variant,
        "links": {},
    }
    cta_text = str(article.get("cta_text") or "").strip()
    disclosure = " ".join(str(article.get("disclosure") or "").split())
    if cta_text:
        affiliate_map["cta_text"] = cta_text
    if disclosure:
        affiliate_map["disclosure"] = disclosure
    return affiliate_map


def _write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(payload, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


def _qa_should_skip(qa_result: QAResult) -> bool:
    return any(
        check.result == "FAIL" and check.action == "skip" for check in qa_result.checks
    )


def article_is_draft(qa_result: QAResult) -> bool:
    return qa_result.overall in {"WARN", "FAIL"}


def _update_written_status(
    db_path: Path, slug: str, published_at: str, *, draft: bool
) -> None:
    with sqlite3.connect(db_path) as conn:
        if draft:
            conn.execute(
                "UPDATE keywords SET status = 'draft' WHERE slug = ?",
                (slug,),
            )
            return
        conn.execute(
            """
            UPDATE keywords
            SET    status       = 'published',
                   published_at = COALESCE(published_at, ?)
            WHERE  slug = ?
            """,
            (published_at, slug),
        )


def _trigger_deploy(deploy_post: DeployPost) -> bool:
    url = os.environ.get("VERCEL_DEPLOY_HOOK_URL")
    if not url:
        return False
    last_error: Exception | None = None
    for attempt in range(2):
        try:
            deploy_post(url)
            return True
        except (MDXWriterError, OSError, TimeoutError) as exc:
            last_error = exc
            if attempt == 0:
                time.sleep(_DEPLOY_RETRY_DELAY)
    _LOG.info(
        json.dumps(
            {
                "event": "deploy_failed",
                "error": str(last_error) if last_error is not None else "unknown",
            }
        )
    )
    return False


def build_article_artifact(
    merged: dict[str, Any], qa_result: QAResult
) -> ArticleArtifact:
    slug = _article_field(merged, "slug")
    category = _article_field(merged, "category")
    return {
        "slug": slug,
        "category": category,
        "frontmatter": _build_frontmatter(merged),
        "mdx_body": _build_mdx_body(merged),
        "faq_json": _normalise_faqs(merged),
        "affiliate_map": _build_affiliate_map(merged),
        "qa_result": qa_result,
    }


def _attach_images(
    artifact: ArticleArtifact, *, media_root: Path, dry_run: bool
) -> None:
    try:
        attach_licensed_images(artifact, media_root=media_root, dry_run=dry_run)
    except Exception as exc:  # noqa: BLE001
        _LOG.info(
            json.dumps(
                {
                    "event": "article_images",
                    "slug": str(artifact.get("slug") or ""),
                    "status": "fallback",
                    "reason": "unexpected",
                    "error": str(exc)[:200],
                }
            )
        )


def write_article(
    artifact: ArticleArtifact,
    *,
    dry_run: bool = False,
    db_path: Path = DB_PATH,
    content_root: Path = _CONTENT_ROOT,
    affiliate_map_root: Path = _AFFILIATE_MAP_ROOT,
    media_root: Path = _MEDIA_ROOT,
    deploy_post: DeployPost = _default_deploy_post,
    today: date | None = None,
) -> MDXWriteResult:
    slug = str(artifact.get("slug") or "").strip()
    if not slug:
        raise MDXWriterError("missing article field: slug")
    qa_result = artifact["qa_result"]
    if _qa_should_skip(qa_result):
        return MDXWriteResult(slug=slug, skipped=True, reason="qa_failed")

    category = str(artifact.get("category") or "").strip()
    if not category:
        raise MDXWriterError("missing article field: category")
    draft = article_is_draft(qa_result)

    _attach_images(artifact, media_root=media_root, dry_run=dry_run)
    if dry_run:
        return MDXWriteResult(slug=slug, skipped=False, draft=draft)

    published_at = (today or datetime.now(UTC).date()).isoformat()
    mdx_path = content_root / category / f"{slug}.mdx"
    faq_path = content_root / "faq" / f"{slug}.faq.json"
    affiliate_map_path = affiliate_map_root / f"{slug}.json"

    mdx_path.parent.mkdir(parents=True, exist_ok=True)
    mdx = (
        f"{_render_frontmatter(artifact['frontmatter'], today_iso=published_at, draft=draft)}"
        f"\n\n{artifact['mdx_body']}\n"
    )
    mdx_path.write_text(mdx, encoding="utf-8")

    _write_json(
        faq_path,
        {
            "slug": slug,
            "faqs": artifact["faq_json"],
        },
    )
    _write_json(affiliate_map_path, artifact["affiliate_map"])

    _update_written_status(db_path, slug, published_at, draft=draft)
    db_updated = True
    deploy_triggered = _trigger_deploy(deploy_post)

    return MDXWriteResult(
        slug=slug,
        skipped=False,
        mdx_path=mdx_path,
        faq_path=faq_path,
        affiliate_map_path=affiliate_map_path,
        db_updated=db_updated,
        deploy_triggered=deploy_triggered,
        draft=draft,
    )
