"""同步编排。

用法：
  python -m sync.sync --check                 只查上游是否变更（零下载，看 sha）
  python -m sync.sync --source handraw        拉取并入 catalog
  python -m sync.sync --source handraw --review   新增条目进 staging 等人工/AI 补中文名（D 闸门）
  python -m sync.sync --accept handraw        把 staging 里审核过的条目合入 catalog
  python -m sync.sync --all                   所有已实现源
  python -m sync.sync --source handraw --dry-run  只看差量不写盘

环境：MATERIALS_GH_TOKEN 或 GITHUB_TOKEN（未设则 60 次/小时）
"""

from __future__ import annotations

import argparse
import datetime
import json
import os
import shutil
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sync import manifest, net, schema  # noqa: E402
from sync.sources import evo, gongnyang, guanmo, handraw, lemomo, shotcraft  # noqa: E402

VAULT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CATALOG = os.path.join(VAULT, "catalog")
STAGING = os.path.join(VAULT, "staging")
DATASETS = ("image-styles", "motion-styles", "motions", "make", "video-cases")

SOURCES = {
    "handraw": {"adapter": handraw, "dataset": "image-styles", "impl": True},
    "guanmo": {"adapter": guanmo, "dataset": "video-cases", "impl": True},
    "shotcraft": {"adapter": shotcraft, "dataset": "motions", "impl": True},
    "gongnyang": {"adapter": gongnyang, "dataset": "motion-styles", "impl": True},
    "evo": {"adapter": evo, "dataset": "image-styles", "impl": True},
    "lemomo": {"adapter": lemomo, "dataset": "make", "impl": True},
}


def load_ds(name: str) -> list[dict]:
    p = os.path.join(CATALOG, f"{name}.json")
    if not os.path.isfile(p):
        return []
    d = json.load(open(p, encoding="utf-8"))
    return d.get("cards") if isinstance(d, dict) else d


def save_ds(name: str, records: list[dict]) -> str:
    p = os.path.join(CATALOG, f"{name}.json")
    if os.path.isfile(p):
        shutil.copy2(p, p + ".bak")
    json.dump(records, open(p, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    return p


def review_md(dataset: str, items: list[dict]) -> str:
    lines = [f"# 待审核：{dataset}", "",
             f"生成时间：{datetime.datetime.now().astimezone().isoformat(timespec='seconds')}",
             f"新增 **{len(items)}** 条。这些条目已能自动生成 id/分类/英文名/许可，"
             f"但缺中文名等人工字段（见「待补」列）。", "",
             "补齐后执行 `python -m sync.sync --accept %s`。" % dataset.split("-")[0], "",
             "| id | 分类 | 英文名 | 待补 | 参考 |",
             "|---|---|---|---|---|"]
    for r in items:
        miss = ",".join(r.get("needsReview") or []) or "name"
        cat = r.get("cat") or r.get("group") or r.get("category") or ""
        src = r.get("source") or {}
        ref = src.get("ref") or src.get("url") or r.get("url") or ""
        ref = str(ref).replace("|", "/")
        en = r.get("en") or r.get("title") or r.get("name") or ""
        lines.append(f"| `{r['id']}` | {cat} | {en} | {miss} | {ref} |")
    return "\n".join(lines) + "\n"


def stage(ds: str, recs: list[dict]) -> tuple[str, str]:
    """把待审条目并入 staging（与已有 pending 按 id 合并，不覆盖上次未审的）。"""
    os.makedirs(STAGING, exist_ok=True)
    sp = os.path.join(STAGING, f"pending-{ds}.json")
    rp = os.path.join(STAGING, f"REVIEW-{ds}.md")
    merged = recs
    if os.path.isfile(sp):
        try:
            prev = json.load(open(sp, encoding="utf-8"))
            merged, _ = schema.merge_by_id(prev, recs)
        except Exception:  # noqa: BLE001
            merged = recs
    json.dump(merged, open(sp, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    open(rp, "w", encoding="utf-8").write(review_md(ds, merged))
    return sp, rp


def do_source(key: str, args) -> dict:
    src = SOURCES[key]
    if not src["impl"] or src["adapter"] is None:
        return {"source": key, "skipped": "适配器未实现（上游结构待探明）"}
    ad, ds = src["adapter"], src["dataset"]

    print(f"\n=== {key} → {ds} ===", flush=True)
    multi = hasattr(ad, "collect")

    if args.check:
        if multi:
            sha = ad.signature()
            return {"source": key, "dataset": ds, "upstreamSha": sha, "checked": True}
        try:
            d = net.meta(ad.OWNER, ad.REPO, ad.PATH, fast_fail=True)
        except Exception:  # noqa: BLE001
            d = {}
        return {"source": key, "dataset": ds, "upstreamSha": (d or {}).get("sha"),
                "upstreamSize": (d or {}).get("size"), "checked": True}

    if multi:
        fresh, sha = ad.collect()
        print(f"  [collect] 上游 {len(fresh)} 条 · {sha[:10]}", flush=True)
    else:
        raw, sha = net.fetch_text(ad.OWNER, ad.REPO, ad.PATH, use_cache=not args.no_cache)
        fresh = ad.parse(raw)
        expect = ad.expected_groups(raw) if hasattr(ad, "expected_groups") else {}
        if expect and sum(expect.values()) != len(fresh):
            print(f"  [warn] 解析 {len(fresh)} 条 ≠ 上游自报 {sum(expect.values())} 条", flush=True)

    fresh, vrep = schema.validate_records(ds, fresh)
    old = load_ds(ds)
    tag = f"{ad.OWNER}/{ad.REPO}"
    def _from_src(r):
        if str(r.get("repo") or "") == tag:
            return True
        via = r.get("via")
        return tag in (via if isinstance(via, list) else [via])
    old_of_source = [r for r in old if _from_src(r)]
    schema.guard_count(ds, len(old_of_source), len(fresh)) if not args.force else None

    merged, mrep = schema.merge_by_id(old, fresh)
    # 保源：同一内容可能被多个上游收录，via 取并集、blurb 保留既有非空值
    # 字段级保留：适配器用 _keep 声明「以本地人工值优先」的字段（中文名/中文摘要/资产/引用）
    old_map = {str(r.get("id")): r for r in old}
    for r in merged:
        prev = old_map.get(str(r.get("id")))
        if not prev:
            continue
        old_via = prev.get("via") if isinstance(prev.get("via"), list) else ([prev["via"]] if prev.get("via") else [])
        new_via = r.get("via") if isinstance(r.get("via"), list) else ([r["via"]] if r.get("via") else [])
        if old_via:
            merged_via = list(dict.fromkeys([*old_via, *new_via]))
            if merged_via != new_via:
                r["via"] = merged_via
        for f in (r.get("_keep") or []):
            if prev.get(f) not in (None, "", [], {}):
                r[f] = prev[f]
        r.pop("_keep", None)
    result = {"source": key, "dataset": ds, "upstreamSha": sha,
              "parsed": len(fresh), "old": len(old), "merged": len(merged),
              "added": mrep["addedCount"], "updated": mrep["updatedCount"],
              "removed": mrep["removedCount"], "validation": vrep,
              "addedIds": mrep["added"][:200]}

    if args.dry_run:
        print(f"  [dry-run] 新增 {mrep['addedCount']} / 变更 {mrep['updatedCount']}，未写盘", flush=True)
        return result

    new_recs = [r for r in fresh if str(r.get("id")) in set(mrep["added"])]
    if args.review and new_recs:
        stage(ds, new_recs)
        print(f"  [review] {len(new_recs)} 条进 staging，catalog 未改", flush=True)
        result["staged"] = os.path.join(STAGING, f"pending-{ds}.json")
        return result

    # D 闸门：新增条目默认不入库（缺中文名，需人工审），已有 id 的更新直接生效。
    if new_recs and not args.force:
        hold = [r for r in new_recs if not r.get("autoAccept")]
        hold_ids = {str(r.get("id")) for r in hold}
        auto = [r for r in new_recs if r.get("autoAccept")]
        kept = [r for r in merged if str(r.get("id")) not in hold_ids]
        save_ds(ds, kept)
        print(f"  [write] {ds}: {len(kept)} 条（更新 {mrep['updatedCount']} / 自动收 {len(auto)} / "
              f"暂缓 {len(hold)}）", flush=True)
        if auto:
            print(f"  [auto] 结构完整直接入库 {len(auto)} 条", flush=True)
        if hold:
            stage(ds, hold)
            print(f"  [gate] {len(hold)} 条新素材待审，清单见 staging/REVIEW-{ds}.md", flush=True)
            result["staged"] = os.path.join(STAGING, f"pending-{ds}.json")
        return result

    save_ds(ds, merged)
    print(f"  [write] {ds}: {len(merged)} 条（+{mrep['addedCount']} / ~{mrep['updatedCount']}）", flush=True)
    if new_recs:
        todo = [r for r in new_recs if r.get("needsReview")]
        if todo:
            open(os.path.join(STAGING, f"REVIEW-{ds}.md"), "w", encoding="utf-8").write(review_md(ds, todo))
            print(f"  [todo] {len(todo)} 条仍缺字段，清单见 staging/REVIEW-{ds}.md", flush=True)
    return result


def do_accept(ds_key: str, args) -> dict:
    """把 staging 里人工补齐后的条目合入 catalog。"""
    ds = SOURCES[ds_key]["dataset"] if ds_key in SOURCES else ds_key
    sp = os.path.join(STAGING, f"pending-{ds}.json")
    if not os.path.isfile(sp):
        print(f"  [block] 没有待审文件 {sp}", flush=True)
        return {"accept": ds, "error": f"没有待审文件 {sp}"}
    pending = json.load(open(sp, encoding="utf-8"))
    still = [r["id"] for r in pending if not str(r.get("name") or "").strip()]
    if still and not args.force:
        msg = f"{len(still)} 条仍缺 name，先补齐或加 --force"
        print(f"  [block] {ds}: {msg}", flush=True)
        return {"accept": ds, "error": msg, "ids": still[:10]}
    merged, mrep = schema.merge_by_id(load_ds(ds), pending)
    save_ds(ds, merged)
    done = os.path.join(STAGING, "accepted")
    os.makedirs(done, exist_ok=True)
    shutil.move(sp, os.path.join(done, f"pending-{ds}-{datetime.date.today()}.json"))
    print(f"  [accept] {ds}: 合入 {len(pending)} 条，总 {len(merged)} 条", flush=True)
    return {"accept": ds, "merged": len(merged), "added": mrep["addedCount"]}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--source", action="append", default=[])
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--review", action="store_true")
    ap.add_argument("--accept", default=None)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--no-cache", action="store_true")
    ap.add_argument("--manifest", action="store_true", help="同步后重建 manifest")
    args = ap.parse_args()

    print(f"GitHub 配额：{net.rate_limit()}", flush=True)
    results = []
    if args.accept:
        results.append(do_accept(args.accept, args))
    else:
        keys = [k for k, v in SOURCES.items() if v["impl"]] if args.all else args.source
        if not keys:
            ap.print_help()
            return 1
        for k in keys:
            if k not in SOURCES:
                print(f"未知源 {k}，可选：{list(SOURCES)}", flush=True)
                continue
            results.append(do_source(k, args))

    if args.manifest and not args.dry_run and not args.check:
        man = manifest.build(VAULT, DATASETS)
        p = manifest.save(VAULT, man)
        print(f"\n[manifest] {p} 数据集 {len(man['datasets'])} 资产 {len(man['assets'])}", flush=True)

    os.makedirs(os.path.join(VAULT, "reports"), exist_ok=True)
    out = os.path.join(VAULT, "reports", f"sync-{datetime.datetime.now():%Y%m%d-%H%M%S}.json")
    json.dump({"at": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
               "results": results}, open(out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(f"\n[report] {out}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
