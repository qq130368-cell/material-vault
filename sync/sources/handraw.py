"""handraw-style → image-styles 适配器。

上游：yang0/handraw-style STYLES.md（372 种，9 大分类，纯中文）
本地：image-styles.json 里 282 条 id 形如 hd-fa-001，缺 90 条

字段推导规则（全部可机械生成，唯一缺中文名）：
  id     = hd-{分组小写}-{分类内编号}         例：FA-001 → hd-fa-001
  cat    = 章节标题「## FA · 国际社论幽默」里的中文分类名
  name   = 无（上游只有英文名）→ 标 zhMissing，交 D 闸门补
  en     = 单元格「· Playful Deadpan Doodle」
  sum    = 核心特征按「；」切第一段
  prompt = 风格：{编号}，主题：{topic}\n{核心特征全文}
  by/lic = 固定来源与许可（MIT + 署名要求）
"""

from __future__ import annotations

import re

OWNER, REPO, PATH = "yang0", "handraw-style", "STYLES.md"
LIC = "MIT + Attribution Requirement"
BY = "handraw-style by yang0 (https://github.com/yang0/handraw-style)"

SECTION = re.compile(r"^## ([A-Z]{2}) · (.+?)（", re.M)
ANCHOR = re.compile(r"\*\*([A-Z]{2}-\d{3})\*\*")
IMG = re.compile(r"<img src='([^']+)'")
SMALL = re.compile(r"^\s*<small>[^<]*</small>")
REF = re.compile(r"<sub>参考:\s*([^<]*)</sub>")
FEAT = re.compile(r"<details[^>]*>.*?<br>(.*?)</details>", re.S)


def _first_clause(features: str) -> str:
    t = features.strip()
    for sep in ("；", ";"):
        if sep in t:
            t = t.split(sep)[0].strip()
            break
    t = t.strip("，,、 ")
    if t and not t.endswith(("。", ".", "！", "!")):
        t += "。"
    return t


def parse(raw: str) -> list[dict]:
    """以 **CODE** 为锚点切块解析，容忍「无核心特征段」等格式变体（实测 21 条）。"""
    heads = [(m.start(), m.group(1), m.group(2).strip()) for m in SECTION.finditer(raw)]
    out, seen, no_feat = [], set(), []
    for i, (pos, grp, cat) in enumerate(heads):
        end = heads[i + 1][0] if i + 1 < len(heads) else len(raw)
        body = raw[pos:end]
        parts = ANCHOR.split(body)
        for k in range(1, len(parts), 2):
            code, text, pre = parts[k], parts[k + 1], parts[k - 1]
            rid = f"hd-{grp.lower()}-{code.split('-')[1]}"
            if rid in seen:
                continue
            seen.add(rid)

            head = SMALL.sub("", text).split("<", 1)[0].strip(" ·\t\r\n")
            ref_m = REF.search(text)
            ref = ref_m.group(1).strip() if ref_m else ""
            fm = FEAT.search(text)
            feat = re.sub(r"<[^>]+>", "", fm.group(1)).strip() if fm else ""
            if not feat:
                no_feat.append(rid)
            imgs = IMG.findall(pre)
            img = imgs[-1] if imgs else ""

            en = head or code
            fallback = f"参考 {ref}" if ref else code
            out.append({
                "id": rid,
                "cat": cat,
                "name": None,
                "en": en,
                "sum": _first_clause(feat) if feat else f"{en}（上游未提供特征描述）",
                "prompt": f"风格：{code}，主题：{{topic}}\n{feat}" if feat
                          else f"风格：{code}，主题：{{topic}}\n{en}；{fallback}",
                "aspect": None,
                "by": BY,
                "lic": LIC,
                "repo": f"{OWNER}/{REPO}",
                "source": {
                    "repo": f"{OWNER}/{REPO}",
                    "url": f"https://github.com/{OWNER}/{REPO}/blob/main/{PATH}",
                    "author": "yang0",
                    "license": LIC,
                    "attributionRequired": True,
                    "ref": ref,
                    "asset": img,
                },
                "zhMissing": True,
                "needsReview": ["name"] + ([] if feat else ["sum"]),
            })
    if no_feat:
        print(f"  [warn] {len(no_feat)} 条上游无核心特征，已用参考兜底：{no_feat[:6]}", flush=True)
    return out


def expected_groups(raw: str) -> dict[str, int]:
    """章节标题里自报的条数，用于核对解析完整性。"""
    out = {}
    for m in re.finditer(r"^## ([A-Z]{2}) · .+?（[A-Z]{2}-\d{3}–[A-Z]{2}-(\d{3}) · (\d+) 种）", raw, re.M):
        out[m.group(1)] = int(m.group(3))
    return out
