"""shotcraft → motions 适配器。

上游：Vincentwei1021/video-shotcraft（Apache-2.0）
      references/shots/{category}/*.md，每卡一个文件，YAML frontmatter 五字段
      name / 一句话 / 适用 / 时长 / 能量（50 条另有「标签」）

本地：motions.json 157 条，无 id 字段，靠 name(slug) 唯一标识。
      上游现存量 124 条，与本地 name 交集 124 —— 33 条已在 2026-12 前被上游删除。

id 规则：id = name（沿用 slug），与本地既有条目对齐，避免重复入库。
字段：
  name     = frontmatter.name
  id       = 同 name
  category = 目录名（camera / effects / interaction / opening / outro / rhythm / transition / typography / ui-entrance / data）
  summary  = 一句话
  use      = 适用
  duration = 时长
  energy   = 能量
  intention= 正文「## 意图」段首段
  styles   = []（本地 mp4 资产由 park-studio 产出，适配器不臆造；同步时保留旧值）
  zh       = None（中文短名交 D 闸门补）
"""

from __future__ import annotations

import re

from sync import net

OWNER, REPO = "Vincentwei1021", "video-shotcraft"
ROOT = "references/shots/"
LIC = "Apache-2.0"
BY = "video-shotcraft by Vincentwei1021 (https://github.com/Vincentwei1021/video-shotcraft)"

FM = re.compile(r"^---\r?\n(.*?)\r?\n---\r?\n?(.*)$", re.S)
INTENT = re.compile(r"^##\s*意图\s*$(.*?)(?=^##\s|\Z)", re.M | re.S)


def signature() -> str:
    """分支最新 commit sha，--check 用，零下载。配额耗尽时返回空串（不阻断）。"""
    return net.head_sha(OWNER, REPO)


def _frontmatter(block: str) -> dict[str, str]:
    """YAML frontmatter 简解析：只支持 key: value 单行 + 列表项。"""
    out: dict[str, str] = {}
    key = None
    for line in block.splitlines():
        if not line.strip():
            continue
        if line.lstrip().startswith("- ") and key:
            out[key] = (out.get(key, "") + "、" + line.lstrip()[2:].strip()).strip("、")
            continue
        if ":" in line:
            k, v = line.split(":", 1)
            key = k.strip()
            out[key] = v.strip()
    return out


def _first_para(text: str) -> str:
    for para in re.split(r"\n\s*\n", text.strip()):
        p = para.strip()
        if p and not p.startswith(("#", "|", "-", ">")):
            return re.sub(r"\s+", " ", p)
    return ""


def parse_one(path: str, text: str) -> dict | None:
    m = FM.match(text)
    if not m:
        return None
    fm, body = _frontmatter(m.group(1)), m.group(2)
    name = (fm.get("name") or "").strip()
    if not name:
        return None
    parts = path.split("/")
    category = parts[2] if len(parts) > 2 else ""
    intent = INTENT.search(body)
    return {
        "id": name,
        "name": name,
        "category": category,
        "summary": (fm.get("一句话") or "").strip(),
        "use": (fm.get("适用") or "").strip(),
        "intention": _first_para(intent.group(1)) if intent else "",
        "duration": (fm.get("时长") or "").strip(),
        "energy": (fm.get("能量") or "").strip(),
        "styles": [],
        "summary_en": None,
        "zh": None,
        "repo": f"{OWNER}/{REPO}",
        "lic": LIC,
        "by": BY,
        "source": {
            "repo": f"{OWNER}/{REPO}",
            "url": f"https://github.com/{OWNER}/{REPO}/blob/main/{path}",
            "license": LIC,
            "tags": (fm.get("标签") or "").strip() or None,
        },
        "zhMissing": True,
        "needsReview": ["zh"],
        # 已存在条目：mp4 资产与中文短名由本地维护，不被空值覆盖
        "_keep": ["styles", "zh", "summary_en"],
    }


def collect() -> tuple[list[dict], str]:
    """拉文件树 + 并行取全部卡片，返回 (记录, 签名)。"""
    paths = net.tree(OWNER, REPO)
    targets = [p for p in paths
               if p.startswith(ROOT) and p.endswith(".md") and "ATTRIBUTION" not in p]
    if not targets:
        raise RuntimeError("上游 references/shots 下没有卡片文件，结构可能已变更")
    files = net.fetch_many(OWNER, REPO, targets)
    recs = []
    for p in targets:
        if p not in files:
            continue
        r = parse_one(p, files[p])
        if r:
            recs.append(r)
    print(f"  [shotcraft] {len(recs)}/{len(targets)} 张卡解析成功", flush=True)
    return recs, signature()


# 兼容旧接口：单文件 parse 不适用，保留空实现以明确报错
def parse(raw: str) -> list[dict]:  # pragma: no cover
    raise NotImplementedError("shotcraft 是多文件源，请用 collect()")
