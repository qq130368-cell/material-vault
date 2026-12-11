"""guanmo-ai/awesome-ai-motion → video-cases 适配器。

上游 data/cases.json（schemaVersion 2，5.9MB，自带中文）：
  本地 1,922 条里源自此仓库 1,219 条，上游 README 自报 2,129 个作品 → 缺口约 910

字段映射（上游 → 本地）：
  id                      → id
  title / titleEn         → title / en
  category                → cat
  summary / summaryEn     → sum / sum_en
  author.handle / .name   → author / author_name
  source.url              → post
  source.publishedAt      → at（取日期前 10 位）
  cover.path              → cover（拼 gh-pages 前缀）
  media.durationSeconds   → secs（四舍五入）
  model.name              → model
  prompt.text / .status   → prompt / prompt_kind
  discoveredVia           → via[] / blurb
"""

from __future__ import annotations

import json
import re

OWNER, REPO, PATH = "guanmo-ai", "awesome-ai-motion", "data/cases.json"
COVER_BASE = "https://guanmo-ai.github.io/awesome-ai-motion/"
SELF = f"{OWNER}/{REPO}"


def _date(iso: str) -> str:
    return (iso or "")[:10]


def _repo_of(url: str) -> str:
    m = re.match(r"https?://github\.com/([^/]+/[^/#?]+)", url or "")
    return m.group(1) if m else ""


def parse(raw: str) -> list[dict]:
    d = json.loads(raw)
    ver = d.get("schemaVersion")
    if ver != 2:
        raise RuntimeError(f"上游 schemaVersion={ver}，本适配器只认 2，请先更新映射再同步")
    cases = d.get("cases") or []
    out = []
    for c in cases:
        au = c.get("author") or {}
        src = c.get("source") or {}
        cov = c.get("cover") or {}
        md = c.get("media") or {}
        mo = c.get("model") or {}
        pr = c.get("prompt") or {}
        ptxt = (pr.get("text") or "").strip()
        status = str(pr.get("status") or "").strip().lower()
        # 本地 prompt_kind 取值：none / original / partial / on_post / brief，上游 status 直传即可
        kind = "none" if status in ("", "unknown", "none") else status

        via = [SELF]
        dx = _repo_of(c.get("discoveredVia") or "")
        if dx and dx != SELF:
            via.append(dx)

        cover = ""
        if cov.get("path"):
            cover = COVER_BASE + str(cov["path"]).lstrip("/")

        secs = md.get("durationSeconds")
        out.append({
            "id": str(c.get("id") or ""),
            "cat": c.get("category") or "未分类",
            "title": c.get("title") or "",
            "en": c.get("titleEn") or "",
            "sum": c.get("summary") or "",
            "sum_en": c.get("summaryEn") or "",
            "author": au.get("handle") or "",
            "author_name": au.get("name") or "",
            "post": src.get("url") or "",
            "cover": cover,
            "secs": int(round(float(secs))) if isinstance(secs, (int, float)) else None,
            "model": mo.get("name") or "",
            "at": _date(src.get("publishedAt") or ""),
            "via": via,
            "blurb": SELF,
            "prompt": ptxt,
            "prompt_kind": kind,
            "source": {
                "repo": SELF,
                "url": f"https://github.com/{SELF}/blob/main/{PATH}",
                "author": au.get("handle") or "",
                "license": "UNSPECIFIED",
                "attributionRequired": True,
                "note": "上游 THIRD_PARTY.md：第三方视频/封面/提示词不在 MIT 内，仅可引用原帖，不可镜像分发",
                "coverPath": cov.get("path") or "",
                "evidenceQuote": mo.get("evidenceQuote") or "",
                "stage": c.get("stage") or "",
            },
            "zhMissing": False,
            "needsReview": [] if (c.get("title") and c.get("summary")) else ["title"],
        })
    return out


def expected_groups(raw: str) -> dict:
    """无分组自报条数，返回总数用于交叉核对。"""
    try:
        return {"all": len(json.loads(raw).get("cases") or [])}
    except Exception:  # noqa: BLE001
        return {}
