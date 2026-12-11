"""evo → image-styles 适配器。

上游：EvoLinkAI/awesome-gpt-image-2-API-and-Prompts（CC0-1.0）
      案例按分类拆成 cases/{category}.md（英文原版）+ cases/{category}_zh-CN.md（中译）
      每条格式：

        ### Case 90: [英文标题](tweet_url) (by [@handle](...))
        | <img src=".../images/ui_case90/output.jpg" ...> |
        **提示词：**
        ```
        { prompt }
        ```

关键事实（2026-12-12 实测）：
  * 中英文文件条数不同步（en 966 / zh 884），所以以英文文件为准取编号+标题+prompt
  * zh-CN 文件的标题已中文化（`[悬浮美食摄影组图]`），正好用作 name
  * Case 编号是分类内序号，不是全局唯一 —— 与图片目录编号（ecommerce_case176）不对应

本地：image-styles.json 里 70 条来自该源，id = gi-{CASE:03d}-{slug(英文标题)}，
      已用英文文件验证匹配（ecommerce Case 16 → gi-016-levitating-food-photography-set）。
      70 / 966 是人工策展，所以新增一律走 D 闸门。

字段：
  id     = gi-{N:03d}-{slug(英文标题)}
  en     = 英文标题
  name   = 中文标题（zh-CN 文件同 case 号的那条）
  prompt = 提示词代码块
  by     = @handle
"""

from __future__ import annotations

import re

from sync import net

OWNER, REPO = "EvoLinkAI", "awesome-gpt-image-2-API-and-Prompts"
LIC = "CC0-1.0"

FILE_CAT = {
    "ad-creative": "广告创意",
    "character": "角色与概念设计",
    "comparison": "对比与社区示例",
    "ecommerce": "电商",
    "portrait": "人像与摄影",
    "poster": "海报与插画",
    "ui": "界面与社交媒体样机",
}

CASE = re.compile(
    r"^### Case (\d+):\s*\[([^\]]+)\]\(([^)]*)\)\s*(?:\(by\s*\[@?([^\]@]+)\]\([^)]*\)\))?",
    re.M,
)
IMG = re.compile(r'<img[^>]+src="([^"]+)"')
FENCE = re.compile(r"`{3}[a-zA-Z]*\n(.*?)`{3}", re.S)
COMMENT = re.compile(r"<!--.*?-->", re.S)


def _prompt_of(block: str) -> str:
    """取块内最长的代码块作为提示词。

    上游会在 prompt 前插 `<!-- Case N: 标题 (by @xxx) -->` 版权注释，
    导致第一个代码块是空的，所以要遍历全部代码块取最长者，并剥掉注释。
    """
    best = ""
    for m in FENCE.finditer(block):
        body = COMMENT.sub("", m.group(1)).strip()
        if len(body) > len(best):
            best = body
    return best


def _slug(text: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", text.lower())
    return s.strip("-")


def _blocks(path: str, text: str) -> dict[int, dict]:
    """按 Case 编号切块，返回 {case_no: {title, tweet, handle, prompt, img}}。"""
    heads = list(CASE.finditer(text))
    out: dict[int, dict] = {}
    for i, m in enumerate(heads):
        end = heads[i + 1].start() if i + 1 < len(heads) else len(text)
        block = text[m.end():end]
        no = int(m.group(1))
        if no in out:
            continue
        prompt = _prompt_of(block)
        img = IMG.search(block)
        out[no] = {
            "title": m.group(2).strip(),
            "tweet": m.group(3) or None,
            "handle": (m.group(4) or "").strip().lstrip("@"),
            "prompt": prompt,
            "img": img.group(1) if img else None,
        }
    return out


def build(cat_file: str, en_text: str, zh_text: str | None) -> list[dict]:
    stem = cat_file
    cat = FILE_CAT.get(stem, stem)
    en = _blocks(cat_file, en_text)
    zh = _blocks(cat_file, zh_text) if zh_text else {}
    out = []
    for no, b in sorted(en.items()):
        if len(b["prompt"]) < 20:
            continue
        slug = _slug(b["title"])
        if not slug:
            continue
        cn = (zh.get(no) or {}).get("title") or ""
        cn = cn.strip() if cn and not re.fullmatch(r"[A-Za-z0-9\s\W]+", cn) else ""
        out.append({
            "id": f"gi-{no:03d}-{slug}",
            "cat": cat,
            "name": cn or None,
            "en": b["title"],
            "sum": None,
            "prompt": b["prompt"],
            "aspect": None,
            "by": f"@{b['handle']}" if b["handle"] else None,
            "lic": LIC,
            "repo": f"{OWNER}/{REPO}",
            "case": no,
            "caseFile": stem,
            "source": {
                "repo": f"{OWNER}/{REPO}",
                "url": f"https://github.com/{OWNER}/{REPO}/blob/main/cases/{stem}.md",
                "license": LIC,
                "asset": b["img"],
                "tweet": b["tweet"],
            },
            "zhMissing": not bool(cn),
            "needsReview": ([] if cn else ["name"]) + ["sum"],
            # 上游 966 条 vs 本地 70 条 = 精选制，新增一律走 D 闸门，不自动入库
            "autoAccept": False,
            "_keep": ["name", "sum"],
        })
    return out


def signature() -> str:
    return net.head_sha(OWNER, REPO)


def collect() -> tuple[list[dict], str]:
    paths = net.tree(OWNER, REPO)
    en_paths = [p for p in paths if p.startswith("cases/") and p.endswith(".md")
                and not re.search(r"_(de|es|fr|ja|ko|pt|ru|tr|zh-TW|zh-CN)\.md$", p)]
    if not en_paths:
        raise RuntimeError("上游 cases/ 下没有英文案例文件，结构可能已变更")
    zh_paths = [f"{p[:-3]}_zh-CN.md" for p in en_paths]
    have = set(paths)
    files = net.fetch_many(OWNER, REPO, en_paths + [p for p in zh_paths if p in have], workers=6)
    recs = []
    for p in en_paths:
        stem = p.rsplit("/", 1)[-1][:-3]
        zp = f"cases/{stem}_zh-CN.md"
        got = build(stem, files.get(p, ""), files.get(zp))
        print(f"  [evo] {stem}: {len(got)} 条（中文名 {sum(1 for x in got if x['name'])} 条）", flush=True)
        recs.extend(got)
    print(f"  [evo] 合计 {len(recs)} 条", flush=True)
    return recs, signature()


def parse(raw: str) -> list[dict]:  # pragma: no cover
    raise NotImplementedError("evo 是多文件源，请用 collect()")
