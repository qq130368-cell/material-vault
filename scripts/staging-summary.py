#!/usr/bin/env python3
"""打印 staging 待审清单的条数摘要（Markdown 表格），用于 PR 正文。

只读 staging/pending-*.json，不写任何文件。PR 正文有 65536 字符上限，
因此这里只输出条数，明细留在分支内的 staging/REVIEW-*.md。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

STAGING = Path(__file__).resolve().parent.parent / "staging"


def count(path: Path) -> int:
    try:
        d = json.loads(path.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return 0
    if isinstance(d, list):
        return len(d)
    if isinstance(d, dict):
        for k in ("items", "cards", "entries"):
            if isinstance(d.get(k), list):
                return len(d[k])
    return 0


def main() -> int:
    files = sorted(STAGING.glob("pending-*.json"))
    if not files:
        print("无待审清单。")
        return 0
    total = 0
    print("| 数据集 | 待审条数 | 明细文件 |")
    print("|---|---:|---|")
    for f in files:
        n = count(f)
        total += n
        ds = f.stem.replace("pending-", "")
        print(f"| {ds} | {n} | `staging/REVIEW-{ds}.md` |")
    print(f"| **合计** | **{total}** | — |")
    return 0


if __name__ == "__main__":
    sys.exit(main())
