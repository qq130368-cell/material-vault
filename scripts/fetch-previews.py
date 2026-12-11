#!/usr/bin/env python
"""从上游仓库补齐预览图 / 样片。

用法：
  python scripts/fetch-previews.py --dry-run                     # 只解析候选，不下载
  python scripts/fetch-previews.py --dataset image-styles        # 图片风格（webp）
  python scripts/fetch-previews.py --dataset motion-styles       # 动效（mp4 + webp 海报）
  python scripts/fetch-previews.py --dataset make                # 做视频模板（webp 海报）
  python scripts/fetch-previews.py --dataset all --jobs 8        # 依次跑三套

规则：
  · 落盘文件名与 catalog 的 id 完全一致，前端按 id 找文件，不写死任何 URL
  · 候选顺序：source.asset → 同 asset 换扩展名 → 按上游目录约定推导
  · 计算类资源（jpg/png）统一转 webp；mp4 原样保存
  · 已存在的文件跳过，可反复执行
"""
from __future__ import annotations

import argparse
import io
import json
import os
import sys
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STAGING = ROOT / "staging"

# 上游仓库改名过：旧名仍可访问（GitHub 301），统一用新名，避免以后失效
EVO_OLD = "EvoLinkAI/awesome-gpt-image-2-API-and-Prompts"
EVO_NEW = "Evolink-AI/awesome-gpt-image-2-API-Prompts"
HANDRAW = "yang0/handraw-style"
GONGNYANG = "gongnyang/awesome-ai-motion"
LEMO = "lemomo-ai/lemo-opuscar"

UA = "material-vault/preview-fetcher"


def raw(repo: str, branch: str, path: str) -> str:
    return f"https://raw.githubusercontent.com/{repo}/{branch}/{path.lstrip('/')}"


# ---------------------------------------------------------------- 各数据集的候选推导

def targets_image(item: dict) -> list[dict]:
    """image-styles → static/styles/<id>.webp"""
    src = item.get("source") or {}
    asset = str(src.get("asset") or "").strip()
    repo = str(src.get("repo") or "")
    urls: list[str] = []

    if asset.startswith("http"):
        urls.append(asset.replace(EVO_OLD, EVO_NEW))
    elif asset.startswith("../images/"):
        urls.append(raw(EVO_NEW, "main", asset[3:]))
    elif asset.startswith("images/"):
        branch = "master" if "handraw" in repo else "main"
        urls.append(raw(HANDRAW if "handraw" in repo else EVO_NEW, branch, asset))

    if urls:
        base, ext = os.path.splitext(urls[0])
        for alt in (".png", ".webp", ".jpeg"):
            if alt != ext:
                urls.append(base + alt)
    else:
        # 上游没给 asset 时才按 case 编号推。二者编号会错位（case 31 对应 images/..._case187），
        # 所以 asset 存在时绝不走这里，避免补错图。
        case, cf = item.get("case"), item.get("caseFile")
        if case and cf:
            for name in ("output.jpg", "output.png", "input.jpg", "image.jpg"):
                urls.append(raw(EVO_NEW, "main", f"images/{cf}_case{case}/{name}"))

    return [{"dest": f"static/styles/{item['id']}.webp", "urls": urls, "video": False}]


def targets_motion(item: dict) -> list[dict]:
    """motion-styles → static/motion-styles/<id>.mp4（原片）+ <id>.webp（海报）"""
    src = item.get("source") or {}
    slug = item["id"][4:] if item["id"].startswith("aim-") else item["id"]
    asset = str(src.get("asset") or "").strip()          # effects/<slug>/clip.mp4
    base = asset.rsplit("/", 1)[0] if asset.startswith("effects/") else f"effects/{slug}"
    return [
        {"dest": f"static/motion-styles/{item['id']}.mp4",
         "urls": [raw(GONGNYANG, "HEAD", f"{base}/clip.mp4")], "video": True},
        {"dest": f"static/motion-styles/{item['id']}.webp",
         "urls": [raw(GONGNYANG, "HEAD", f"{base}/poster.jpg"),
                  raw(GONGNYANG, "HEAD", f"{base}/poster.png")], "video": False},
    ]


def targets_make(item: dict) -> list[dict]:
    """make → static/make-previews/<id>.webp（上游 docs/readme/cards/<slug>-poster.webp）"""
    slug = item["id"][5:] if item["id"].startswith("lemo-") else item["id"]
    stem = f"docs/readme/cards/{slug}"
    return [{"dest": f"static/make-previews/{item['id']}.webp",
             "urls": [raw(LEMO, "HEAD", f"{stem}-poster.webp"),
                      raw(LEMO, "HEAD", f"{stem}-zh-dark.webp"),
                      raw(LEMO, "HEAD", f"{stem}-en-dark.webp")], "video": False}]


DATASETS = {
    "image-styles": {"catalog": "catalog/image-styles.json", "targets": targets_image},
    "motion-styles": {"catalog": "catalog/motion-styles.json", "targets": targets_motion},
    "make": {"catalog": "catalog/make.json", "targets": targets_make},
}


# ---------------------------------------------------------------- IO

def fetch(url: str, timeout: int = 30, tries: int = 3) -> bytes | None:
    """404 视为「上游没有」，立即返回；其余（429/5xx/抖动）退避重试。"""
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    for i in range(tries):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read()
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                return None
            if i == tries - 1:
                return None
            time.sleep(1.5 * (i + 1))
        except (urllib.error.URLError, TimeoutError, OSError):
            if i == tries - 1:
                return None
            time.sleep(1.5 * (i + 1))
    return None


def to_webp(data: bytes, dest: Path, max_side: int, quality: int) -> tuple[bool, str]:
    try:
        from PIL import Image
    except ImportError:
        if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(data)
            return True, "raw-webp"
        return False, "no-pillow"

    try:
        im = Image.open(io.BytesIO(data))
        im.load()
    except Exception as exc:            # 拿到错误页 / 半截文件
        return False, f"decode:{type(exc).__name__}"

    if max(im.size) > max_side:
        im.thumbnail((max_side, max_side), Image.LANCZOS)
    if im.mode not in ("RGB", "RGBA"):
        im = im.convert("RGBA" if "A" in im.getbands() else "RGB")
    dest.parent.mkdir(parents=True, exist_ok=True)
    im.save(dest, "WEBP", quality=quality, method=4)
    return True, f"{im.size[0]}x{im.size[1]}"


def work(task: dict, args) -> dict:
    dest = ROOT / task["dest"]
    if dest.is_file() and dest.stat().st_size > 0:
        return {"file": task["dest"], "status": "skip"}
    if args.dry_run:
        return {"file": task["dest"], "status": "dry", "n": len(task["urls"]),
                "urls": task["urls"][:2]}

    for url in task["urls"]:
        data = fetch(url, timeout=args.timeout)
        if not data:
            continue
        if task["video"]:
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(data)
            return {"file": task["dest"], "status": "ok", "url": url,
                    "note": "mp4", "bytes": len(data)}
        ok, note = to_webp(data, dest, args.max_side, args.quality)
        if ok:
            return {"file": task["dest"], "status": "ok", "url": url,
                    "note": note, "bytes": dest.stat().st_size}
    return {"file": task["dest"], "status": "fail", "tried": len(task["urls"])}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dataset", default="image-styles", choices=[*DATASETS, "all"])
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--jobs", type=int, default=6)
    ap.add_argument("--limit", type=int, default=0, help="只处理前 N 个文件（调试用）")
    ap.add_argument("--only", default="", help="只处理文件名前缀，如 gi- / hd-")
    ap.add_argument("--max-side", type=int, default=1280)
    ap.add_argument("--quality", type=int, default=82)
    ap.add_argument("--timeout", type=int, default=30)
    ap.add_argument("--report", default="")
    args = ap.parse_args()

    names = list(DATASETS) if args.dataset == "all" else [args.dataset]
    failed_total = 0
    for ds in names:
        cfg = DATASETS[ds]
        items = json.loads((ROOT / cfg["catalog"]).read_text(encoding="utf-8"))
        if isinstance(items, dict):
            items = items.get("cards", [])
        tasks: list[dict] = []
        for it in items:
            for t in cfg["targets"](it):
                dest = ROOT / t["dest"]
                if dest.is_file() and dest.stat().st_size > 0:
                    continue
                if args.only and not Path(t["dest"]).name.startswith(args.only):
                    continue
                tasks.append(t)
        if args.limit:
            tasks = tasks[: args.limit]

        print(f"[{ds}] 待补齐文件 {len(tasks)} 个（/ {len(items)} 条）", flush=True)
        if not tasks:
            continue

        results: list[dict] = []
        done = 0
        with ThreadPoolExecutor(max_workers=max(1, args.jobs)) as ex:
            futs = {ex.submit(work, t, args): t for t in tasks}
            for fu in as_completed(futs):
                results.append(fu.result())
                done += 1
                if done % 50 == 0 or done == len(tasks):
                    ok = sum(1 for r in results if r["status"] == "ok")
                    print(f"  {done}/{len(tasks)} 成功 {ok}", flush=True)

        stat: dict[str, int] = {}
        for r in results:
            stat[r["status"]] = stat.get(r["status"], 0) + 1
        print(f"[{ds}] 结果 {stat}", flush=True)
        if stat.get("fail"):
            failed_total += stat["fail"]
            print(f"  失败: {[r['file'] for r in results if r['status'] == 'fail'][:8]}", flush=True)
        report = args.report or str(STAGING / f"fetch-{ds}.json")
        Path(report).parent.mkdir(parents=True, exist_ok=True)
        Path(report).write_text(json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"  报告 {report}", flush=True)

    return 0 if not failed_total else 1


if __name__ == "__main__":
    sys.exit(main())
