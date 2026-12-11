"""gongnyang → motion-styles 适配器。

上游：gongnyang/awesome-ai-motion（MIT）的 index.json，3.4MB，韩英双语
      顶层 effects[637]，每项含 slug / family / ko / en / oneLiner / oneLinerEn /
      prompts / promptsEn / files / sources / render 等 29 个字段
      render 取值：done（128 条，已出片）/ planned（509 条，未出片）

本地：motion-styles.json 里 83 条来自该源，全部是 render=done，
      id 形如 aim-{slug}，与上游 128 条 done 交集 83 —— 新增 45 条待审。

策略：只收 render=done。planned 条目没有 demo 资产，收进来是空壳。
字段：
  id     = aim-{slug}
  cat    = FAMILY_CAT[family]（14 个 family 与本地 cat 实测一一对应）
  name   = None（上游只有韩文 ko，不能当中文名；已有条目由 sync 保留旧中文名）
  en     = effects.en
  sum    = oneLinerEn（新增条目缺中文，标 needsReview）
  prompt = promptsEn.claude，把 <占位> 统一换成 {script}
  how    = 固定说明（与本地 83 条一致）
  url    = effects/{slug}/README.md
  refs   = sources 的 [title, url] 对
"""

from __future__ import annotations

import json
import re

from sync import net

OWNER, REPO, PATH = "gongnyang", "awesome-ai-motion", "index.json"
LIC = "MIT"
HOW = "提示词是 gongnyang 的原文，只把占位换成 {script}"

# 实测反推：本地 83 条里 family → cat 一一对应，无跨类
FAMILY_CAT = {
    "principles": "运动基本功",
    "entrance": "入场与出场",
    "emphasis": "强调与注意",
    "type": "文字排版",
    "transitions": "转场与剪辑",
    "camera": "虚拟镜头",
    "data": "数据动画",
    "ui": "界面演示",
    "explainer": "原理图解",
    "shape": "图形与路径",
    "texture": "纹理与画面风格",
    "generative": "粒子与生成",
    "depth": "三维与景深",
    "loop": "循环与氛围",
    "caption": "字幕与落款",
}

PLACEHOLDER = re.compile(r"<[^<>\n]{1,60}>")


def _prompt(e: dict) -> str:
    """优先英文提示词（promptsEn.claude），占位换 {script}；无则退回韩文 prompts。"""
    for bucket in ("promptsEn", "prompts"):
        p = e.get(bucket) or {}
        if isinstance(p, dict):
            for eng in ("claude", "codex", "hyperframes"):
                v = p.get(eng)
                if isinstance(v, str) and v.strip():
                    return PLACEHOLDER.sub("{script}", v.strip())
        elif isinstance(p, str) and p.strip():
            return PLACEHOLDER.sub("{script}", p.strip())
    return ""


def _refs(e: dict) -> list[list[str]]:
    out = []
    for s in e.get("sources") or []:
        if isinstance(s, dict) and s.get("title"):
            out.append([s["title"], s.get("url") or ""])
    return out


def parse(raw: str) -> list[dict]:
    d = json.loads(raw)
    effects = d.get("effects") or []
    out, skipped = [], 0
    for e in effects:
        if e.get("render") != "done":
            skipped += 1
            continue
        slug = (e.get("slug") or "").strip()
        en = (e.get("en") or "").strip()
        if not slug or not en:
            skipped += 1
            continue
        prompt = _prompt(e)
        if not prompt:
            skipped += 1
            continue
        fam = e.get("family") or ""
        out.append({
            "id": f"aim-{slug}",
            "cat": FAMILY_CAT.get(fam, fam or "未分类"),
            "name": None,
            "en": en,
            "sum": (e.get("oneLinerEn") or "").strip(),
            "prompt": prompt,
            "repo": f"{OWNER}/{REPO}",
            "lic": LIC,
            "how": HOW,
            "url": f"https://github.com/{OWNER}/{REPO}/blob/HEAD/effects/{slug}/README.md",
            "refs": _refs(e),
            "level": e.get("level"),
            "family": fam,
            "files": e.get("files") or {},
            "source": {
                "repo": f"{OWNER}/{REPO}",
                "url": f"https://github.com/{OWNER}/{REPO}/blob/HEAD/index.json",
                "license": LIC,
                "asset": (e.get("files") or {}).get("mp4"),
                "poster": (e.get("files") or {}).get("poster"),
            },
            "zhMissing": True,
            "needsReview": ["name"] + ([] if (e.get("oneLinerEn") or "").strip() else ["sum"]),
            "autoAccept": False,
            # 已存在条目：中文名/中文摘要/人工筛选过的引用以本地为准
            "_keep": ["name", "sum", "refs", "how"],
        })
    print(f"  [gongnyang] render=done {len(out)} 条，跳过 {skipped}（planned/残缺）", flush=True)
    return out
