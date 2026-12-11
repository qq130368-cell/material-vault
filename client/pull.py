"""C 方案客户端：订阅差量。

合约：
  {BASE}/manifest.json          约 110 KB，含每个数据集的 sha256 + 条目级 12 位 hash + 资产清单
  {BASE}/catalog/<dataset>.json 整份数据集
  {BASE}/static/<folder>/<file> 单个资产

传输粒度说明（实测决定，不是设计取舍）：
  · 数据集是单个 JSON 文件 → 传输只能是整文件；条目级 hash 用来判断「要不要拉这个文件」
    以及「哪些条目是新的」，供 UI 高亮，不用于局部传输。
  · 资产是独立文件 → 真正能做到条目级增量，只下缺的/变了的。

用法：
  python -m client.pull --base https://example.com/materials --vault ./material-vault
  python -m client.pull --base D:/share/materials --vault . --dry-run
  python -m client.pull --base ... --assets only       只同步资产，不碰 JSON
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import urllib.parse
import urllib.request

UA = "materials-vault-client/1.0"
TIMEOUT = 60


def _is_url(s: str) -> bool:
    return s.startswith(("http://", "https://"))


def _get(base: str, rel: str) -> bytes:
    if _is_url(base):
        url = base.rstrip("/") + "/" + urllib.parse.quote(rel)
        req = urllib.request.Request(url, headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
            return r.read()
    p = os.path.join(base, rel.replace("/", os.sep))
    if not os.path.isfile(p):
        raise FileNotFoundError(p)
    return open(p, "rb").read()


def _save(vault: str, rel: str, data: bytes) -> str:
    p = os.path.join(vault, rel.replace("/", os.sep))
    os.makedirs(os.path.dirname(p), exist_ok=True)
    tmp = p + ".part"
    open(tmp, "wb").write(data)
    os.replace(tmp, p)
    return p


def _sha(b: bytes) -> str:
    import hashlib
    return hashlib.sha256(b).hexdigest()


def pull(base: str, vault: str, dry: bool = False, assets_only: bool = False) -> dict:
    local_man_p = os.path.join(vault, "manifest.json")
    local = json.load(open(local_man_p, encoding="utf-8")) if os.path.isfile(local_man_p) else {}
    remote = json.loads(_get(base, "manifest.json"))
    if remote.get("schemaVersion") != 2:
        raise RuntimeError(f"远manifest schemaVersion={remote.get('schemaVersion')}，客户端只认 2")

    rep = {"datasets": {}, "assets": {"new": 0, "changed": 0, "bytes": 0, "skipped": 0}}

    if not assets_only:
        for ds, rd in (remote.get("datasets") or {}).items():
            ld = (local.get("datasets") or {}).get(ds) or {}
            if ld.get("sha256") == rd.get("sha256"):
                rep["datasets"][ds] = {"action": "skip", "count": rd.get("count")}
                continue
            lr = ld.get("records") or {}
            nr = rd.get("records") or {}
            added = [i for i in nr if i not in lr]
            rep["datasets"][ds] = {"action": "skip" if dry else "fetch", "count": rd.get("count"),
                                   "addedCount": len(added), "added": added[:50]}
            if not dry:
                data = _get(base, rd["path"])
                _save(vault, rd["path"], data)
                rep["datasets"][ds]["bytes"] = len(data)

    lassets = local.get("assets") or {}
    for rel, meta in (remote.get("assets") or {}).items():
        old = lassets.get(rel)
        fp = os.path.join(vault, rel.replace("/", os.sep))
        need = old is None or old.get("sha256") != meta.get("sha256") or not os.path.isfile(fp)
        if not need:
            rep["assets"]["skipped"] += 1
            continue
        rep["assets"]["new" if old is None else "changed"] += 1
        if dry:
            rep["assets"]["bytes"] += int(meta.get("bytes") or 0)
            continue
        data = _get(base, rel)
        if _sha(data)[:16] != meta.get("sha256"):
            raise RuntimeError(f"校验失败 {rel}：远端 manifest 与文件内容不一致")
        _save(vault, rel, data)
        rep["assets"]["bytes"] += len(data)

    if not dry:
        shutil.copy2(local_man_p, local_man_p + ".bak") if os.path.isfile(local_man_p) else None
        json.dump(remote, open(local_man_p, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    return rep


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", required=True, help="manifest 所在基址：http(s) URL 或本地目录")
    ap.add_argument("--vault", default=".", help="本地素材库目录")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--assets", choices=["all", "only", "none"], default="all")
    args = ap.parse_args()

    rep = pull(args.base, os.path.abspath(args.vault), args.dry_run, args.assets == "only")
    print(json.dumps(rep, ensure_ascii=False, indent=1))
    ds_new = sum(v.get("addedCount", 0) for v in rep["datasets"].values() if v.get("action") != "skip")
    print(f"\n数据集：{sum(1 for v in rep['datasets'].values() if v.get('action')!='skip')} 份需更新，"
          f"新增条目 {ds_new}")
    print(f"资产：新增 {rep['assets']['new']} / 变更 {rep['assets']['changed']} / "
          f"跳过 {rep['assets']['skipped']}，约 {rep['assets']['bytes']/1048576:.1f} MB")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
