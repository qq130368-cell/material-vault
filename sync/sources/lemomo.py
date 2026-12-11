"""lemomo → make 适配器。

上游：lemomo-ai/lemo-opuscar（MIT · CC BY 4.0）
      styles/<slug>/style.json 100 个（含 _template），每个 500B 左右的结构化元数据
      slug / num / en / cn / category_en / category_cn / film / film_cn /
      line / line_cn / uses[] / frame_sec / dur

本地：make.json 里 51 条来自该源，id 形如 lemo-{slug}，与上游 99 条交集 51。
      上游中文（cn / line_cn / category_cn）齐全，是四个源里质量最好的。

字段：
  id      = lemo-{slug}
  src     = lemo
  name    = cn（中文风格名）
  en      = en
  sum     = line_cn（中文一句话剧情）
  fit     = None（上游只有英文 uses，中文适用场景交 D 闸门补）
  group   = CAT_GROUP[category_cn]，映射由本地 51 条实测反推
  use     = CAT_USE[category_cn]
  url     = tree/HEAD/styles/{slug}
  style_md= blob/HEAD/styles/{slug}/STYLE.md
"""

from __future__ import annotations

import json

from sync import net

OWNER, REPO = "lemomo-ai", "lemo-opuscar"
ROOT = "styles/"
LIC = "MIT · CC BY 4.0"

# 实测反推：本地 51 条里 category_cn → group 的多数归类
CAT_GROUP = {
    "仪器实证": "实证影像",
    "剪辑纪实": "实证影像",
    "数据地图": "信息与发布",
    "线稿图解": "信息与发布",
    "屏幕界面": "信息与发布",
    "平面排版": "图形与排版",
    "发光线条": "图形与排版",
    "胶片录像": "电影与时代",
    "立体微缩": "材质与 3D",
    "卡通动画": "卡通与动画",
    "速写板书": "手绘与绘画",
    "绘画插画": "手绘与绘画",
    "印刷版画": "印刷与版画",
    "电子游戏": "游戏",
    "传统工艺": "东方传统",
}

# 本地 use 只有三档：知识讲解 / 产品宣传 / 画风
CAT_USE = {
    "仪器实证": "知识讲解",
    "数据地图": "知识讲解",
    "线稿图解": "知识讲解",
    "屏幕界面": "产品宣传",
    "立体微缩": "产品宣传",
}


def signature() -> str:
    return net.head_sha(OWNER, REPO)


def parse_one(path: str, raw: str) -> dict | None:
    try:
        d = json.loads(raw)
    except Exception:  # noqa: BLE001
        return None
    slug = (d.get("slug") or "").strip()
    if not slug:
        return None
    cn = (d.get("cn") or "").strip()
    en = (d.get("en") or "").strip()
    if not (cn or en):
        return None
    cat = (d.get("category_cn") or "").strip()
    uses = [u for u in (d.get("uses") or []) if u]
    sum_cn = (d.get("line_cn") or "").strip()
    needs = ([f for f, ok in (("name", bool(cn)), ("sum", bool(sum_cn))) if not ok])
    return {
        "id": f"lemo-{slug}",
        "src": "lemo",
        "name": cn or None,
        "en": en or cn,
        "sum": (d.get("line_cn") or "").strip() or None,
        "fit": None,
        "group": CAT_GROUP.get(cat, cat or "未分类"),
        "use": CAT_USE.get(cat, "画风"),
        "repo": f"{OWNER}/{REPO}",
        "lic": LIC,
        "url": f"https://github.com/{OWNER}/{REPO}/tree/HEAD/styles/{slug}",
        "style_md": f"https://github.com/{OWNER}/{REPO}/blob/HEAD/styles/{slug}/STYLE.md",
        "film": (d.get("film") or "").strip() or None,
        "film_cn": (d.get("film_cn") or "").strip() or None,
        "num": d.get("num"),
        "frame_sec": d.get("frame_sec"),
        "dur": d.get("dur"),
        "uses_en": uses,
        "source": {
            "repo": f"{OWNER}/{REPO}",
            "url": f"https://github.com/{OWNER}/{REPO}/blob/HEAD/{path}",
            "license": LIC,
            "asset": f"https://github.com/{OWNER}/{REPO}/blob/HEAD/styles/{slug}/poster.jpg",
        },
        "zhMissing": not bool(cn),
        "needsReview": needs,
        # 本地 51 条是策展过的子集（带中文 fit），上游 99 条全集；新增一律走 D 闸门
        "autoAccept": False,
        # 已存在条目：中文名/中文摘要/人工分类以本地为准
        "_keep": ["name", "sum", "fit", "group", "use"],
    }


def collect() -> tuple[list[dict], str]:
    paths = net.tree(OWNER, REPO)
    targets = [p for p in paths
               if p.startswith(ROOT) and p.endswith("style.json") and "_template" not in p]
    if not targets:
        raise RuntimeError("上游 styles/*/style.json 未找到，结构可能已变更")
    files = net.fetch_many(OWNER, REPO, targets)
    recs = []
    for p in targets:
        if p not in files:
            continue
        r = parse_one(p, files[p])
        if r:
            recs.append(r)
    print(f"  [lemomo] {len(recs)}/{len(targets)} 个风格解析成功", flush=True)
    return recs, signature()


def parse(raw: str) -> list[dict]:  # pragma: no cover
    raise NotImplementedError("lemomo 是多文件源，请用 collect()")
