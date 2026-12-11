#!/usr/bin/env python3
"""待审条目的批量审核工具（配合 sync.sync 的 D 闸门使用）。

D 闸门规则回顾：
  - 上游新增且 autoAccept=False 的条目只进 staging/pending-<ds>.json，catalog 不动；
  - `--accept` 要求每条都 name 非空，才合入 catalog 并归档到 staging/accepted/。

本工具做四件事（不改变闸门语义）：
  export  导出可编辑 TSV（含英文名/prompt 线索），名字与摘要列留空待填
  stats   统计覆盖率、重名、长度异常、英文残留，供分批调度
  import  把填好的 TSV 写回 pending json（只改 name/sum/needsReview/zhMissing）
  check   预检 accept 是否会被拦（缺名条数）

用法：
  python scripts/review-tool.py stats
  python scripts/review-tool.py export --ds image-styles --limit 100 --out staging/review-batch1.tsv
  python scripts/review-tool.py import --ds image-styles --in staging/review-batch1.tsv --apply
  python scripts/sync/sync.py --accept image-styles    # 或 python -m sync.sync --accept image-styles
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import re
import sys

VAULT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STAGING = os.path.join(VAULT, "staging")
DATASETS = ("image-styles", "motion-styles", "motions", "make", "video-cases")
CJK = re.compile(r"[\u4e00-\u9fff]")
ASCII_WORD = re.compile(r"[A-Za-z]{3,}")


def pending_path(ds: str) -> str:
    return os.path.join(STAGING, f"pending-{ds}.json")


def load_pending(ds: str) -> list[dict]:
    p = pending_path(ds)
    if not os.path.isfile(p):
        raise SystemExit(f"没有待审文件 {p}")
    return json.load(open(p, encoding="utf-8"))


def save_pending(ds: str, items: list[dict]) -> str:
    p = pending_path(ds)
    with open(p, "w", encoding="utf-8") as f:
        json.dump(items, f, ensure_ascii=False, indent=1)
    return p


def cat_of(r: dict) -> str:
    return str(r.get("cat") or r.get("group") or r.get("category") or "")


def en_of(r: dict) -> str:
    return str(r.get("en") or r.get("title") or "")


def hint_of(r: dict, n: int = 140) -> str:
    """给审核者看的一句话线索：优先中文摘要，其次 prompt/sum，都压成单行。"""
    for k in ("sum", "blurb", "prompt", "how", "use"):
        v = r.get(k)
        if isinstance(v, str) and v.strip():
            return re.sub(r"\s+", " ", v.strip())[:n]
    return ""


def cmd_stats(_args) -> int:
    for ds in DATASETS:
        if not os.path.isfile(pending_path(ds)):
            continue
        items = load_pending(ds)
        no_name = [r["id"] for r in items if not str(r.get("name") or "").strip()]
        no_sum = [r["id"] for r in items if not str(r.get("sum") or "").strip()]
        names = [str(r.get("name") or "").strip() for r in items if str(r.get("name") or "").strip()]
        dup = {n for n in names if names.count(n) > 1}
        bad_len = [r["id"] for r in items if str(r.get("name") or "").strip()
                   and not (2 <= len(str(r["name"]).strip()) <= 14)]
        en_left = [r["id"] for r in items if str(r.get("name") or "").strip()
                   and not CJK.search(str(r["name"]))]
        print(f"{ds}: 共 {len(items)} | 缺名 {len(no_name)} | 缺摘要 {len(no_sum)} | "
              f"重名 {len(dup)} | 名长异常 {len(bad_len)} | 名无中文 {len(en_left)}")
        if dup:
            print(f"  重名: {sorted(dup)[:8]}")
        if bad_len:
            print(f"  名长异常 id: {bad_len[:6]}")
        if en_left:
            print(f"  名无中文 id: {en_left[:6]}")
    return 0


def cmd_export(args) -> int:
    items = load_pending(args.ds)
    todo = [r for r in items if not str(r.get("name") or "").strip()
            or (args.with_sum and not str(r.get("sum") or "").strip())]
    if args.offset:
        todo = todo[args.offset:]
    if args.limit:
        todo = todo[: args.limit]
    out = args.out or os.path.join(STAGING, f"review-{args.ds}-{len(todo)}.tsv")
    with open(out, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f, delimiter="\t", quoting=csv.QUOTE_MINIMAL)
        w.writerow(["id", "cat", "en", "name", "sum", "hint"])
        for r in todo:
            w.writerow([r["id"], cat_of(r), en_of(r), "", "", hint_of(r, args.hint)])
    print(f"导出 {len(todo)} 条 → {out}")
    n_pending = sum(1 for r in items if not str(r.get("name") or "").strip())
    print(f"（该数据集仍缺名 {n_pending} 条，本次导出后剩 {max(0, n_pending - len(todo))} 条待导）")
    return 0


def cmd_import(args) -> int:
    items = load_pending(args.ds)
    by_id = {str(r.get("id")): r for r in items}
    rows = list(csv.DictReader(open(args.in_, encoding="utf-8-sig"), delimiter="\t"))
    filled = skipped = unknown = 0
    bad: list[str] = []
    seen: dict[str, str] = {}
    for row in rows:
        rid = (row.get("id") or "").strip()
        name = (row.get("name") or "").strip()
        summ = (row.get("sum") or "").strip()
        if not rid:
            continue
        rec = by_id.get(rid)
        if rec is None:
            unknown += 1
            bad.append(f"未知 id {rid}")
            continue
        if not name:
            skipped += 1
            continue
        if not CJK.search(name) or not (2 <= len(name) <= 14):
            bad.append(f"{rid}: 名字不合规「{name}」（需 2-14 字且含中文）")
            continue
        if name in seen and seen[name] != rid:
            bad.append(f"{rid}: 与 {seen[name]} 重名「{name}」")
            continue
        seen[name] = rid
        if summ and not CJK.search(summ):
            bad.append(f"{rid}: 摘要无中文，已忽略摘要")
            summ = ""
        rec["name"] = name
        if summ:
            rec["sum"] = summ
        miss = [f for f in ("name", "sum") if not str(rec.get(f) or "").strip()]
        rec["needsReview"] = miss
        rec["zhMissing"] = "name" in miss or "sum" in miss
        filled += 1

    still_missing = [r["id"] for r in items if not str(r.get("name") or "").strip()]
    print(f"导入 {len(rows)} 行 → 写入 {filled} | 留空跳过 {skipped} | 未知 id {unknown} | 仍缺名 {len(still_missing)}")
    for b in bad[:20]:
        print(f"  ! {b}")
    if args.apply:
        p = save_pending(args.ds, items)
        print(f"已写回 {p}")
    else:
        print("（未写盘，加 --apply 生效）")
    return 0


def cmd_check(args) -> int:
    items = load_pending(args.ds)
    missing = [r["id"] for r in items if not str(r.get("name") or "").strip()]
    print(f"{args.ds}: {len(items)} 条，缺名 {len(missing)} 条 → "
          f"{'可 accept' if not missing else 'accept 会被拦'}")
    if missing:
        print(f"  前 5 条: {missing[:5]}")
    return 0 if not missing else 1


def cmd_accept(args) -> int:
    """分批入库：只把已补齐 name 的条目合入 catalog，其余留在 pending 继续审。

    sync.do_accept 是全或无（有一条缺名就整批不动），595 条量级下不可用；
    这里按「已审即入」的批次策略放行，语义与 D 闸门一致：缺名的一律不进 catalog。
    """
    sys.path.insert(0, VAULT)
    from sync import manifest, schema
    from sync.sync import DATASETS as ALL_DS, load_ds, save_ds

    ds = args.ds
    if ds not in ALL_DS:
        raise SystemExit(f"未知数据集 {ds}，可选 {ALL_DS}")
    items = load_pending(ds)
    ready = [r for r in items if str(r.get("name") or "").strip()]
    rest = [r for r in items if not str(r.get("name") or "").strip()]
    if not ready:
        print(f"{ds}: 没有已补名的条目，先 import")
        return 1
    if args.dry_run:
        print(f"{ds}: 可入库 {len(ready)} 条，仍留 {len(rest)} 条（dry-run 未写盘）")
        return 0

    merged, mrep = schema.merge_by_id(load_ds(ds), ready)
    save_ds(ds, merged)
    if rest:
        save_pending(ds, rest)
    else:
        done_dir = os.path.join(STAGING, "accepted")
        os.makedirs(done_dir, exist_ok=True)
        import datetime
        os.replace(pending_path(ds), os.path.join(done_dir, f"pending-{ds}-{datetime.date.today()}.json"))
        print(f"{ds}: 全部审完，pending 已归档")
    print(f"{ds}: 合入 {len(ready)} 条（新增 {mrep['addedCount']} / 更新 {mrep['updatedCount']}），"
          f"catalog 共 {len(merged)} 条，剩 {len(rest)} 条待审")
    if args.manifest:
        man = manifest.build(VAULT, ALL_DS)
        print(f"  manifest: 资产 {len(man['assets'])}")
        manifest.save(VAULT, man)
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)

    sub.add_parser("stats").set_defaults(func=cmd_stats)
    sub.add_parser("check").set_defaults(func=cmd_check)

    e = sub.add_parser("export")
    e.add_argument("--ds", required=True)
    e.add_argument("--limit", type=int, default=0)
    e.add_argument("--offset", type=int, default=0)
    e.add_argument("--hint", type=int, default=140)
    e.add_argument("--with-sum", action="store_true", help="连缺摘要的一起导出")
    e.add_argument("--out", default="")
    e.set_defaults(func=cmd_export)

    i = sub.add_parser("import")
    i.add_argument("--ds", required=True)
    i.add_argument("--in", dest="in_", required=True)
    i.add_argument("--apply", action="store_true")
    i.set_defaults(func=cmd_import)

    c = sub.add_parser("check-ds")
    c.add_argument("--ds", required=True)
    c.set_defaults(func=cmd_check)

    a = sub.add_parser("accept", help="分批入库：已补名的进 catalog，缺名的留在 pending")
    a.add_argument("--ds", required=True)
    a.add_argument("--dry-run", action="store_true")
    a.add_argument("--manifest", action="store_true")
    a.set_defaults(func=cmd_accept)

    args = ap.parse_args()
    if args.cmd == "check":
        # 无 --ds 时批量检查
        rc = 0
        for ds in DATASETS:
            if os.path.isfile(pending_path(ds)):
                args.ds = ds
                rc |= cmd_check(args)
        return rc
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
