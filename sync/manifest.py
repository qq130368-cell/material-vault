"""manifest 生成与差量比对。

manifest 是 C 方案（订阅差量）的唯一契约：上游托管一份，客户端只拉它，
比对条目级 hash 后仅下载变更条目，日常开销几十 KB。
"""

from __future__ import annotations

import datetime
import hashlib
import json
import os

SCHEMA_VERSION = 2


def entry_hash(rec: dict) -> str:
    payload = json.dumps({k: rec.get(k) for k in ("cat", "name", "en", "sum", "prompt", "lic")},
                         ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:12]


def file_sha(path: str) -> str:
    return hashlib.sha256(open(path, "rb").read()).hexdigest()


def build(vault: str, datasets: list[str]) -> dict:
    man = {
        "schemaVersion": SCHEMA_VERSION,
        "generatedAt": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
        "datasets": {},
        "assets": {},
    }
    for ds in datasets:
        p = os.path.join(vault, "catalog", f"{ds}.json")
        if not os.path.isfile(p):
            continue
        recs = json.load(open(p, encoding="utf-8"))
        if isinstance(recs, dict):
            recs = recs.get("cards") or []
        records = {}
        for i, r in enumerate(recs):
            # motions.json 的卡没有 id，park-studio 用 card-{name}（materials.py:176）
            rid = r.get("id")
            if not rid:
                nm = str(r.get("name") or r.get("en") or "").strip()
                rid = f"card-{nm}" if (ds == "motions" and nm) else (nm or f"idx-{i}")
            records[str(rid)] = entry_hash(r)
        man["datasets"][ds] = {
            "count": len(recs),
            "path": f"catalog/{ds}.json",
            "sha256": file_sha(p),
            "records": records,
        }
    st = os.path.join(vault, "static")
    for folder in ("styles", "motion", "motion-styles", "make-previews"):
        d = os.path.join(st, folder)
        if not os.path.isdir(d):
            continue
        for name in sorted(os.listdir(d)):
            fp = os.path.join(d, name)
            if not os.path.isfile(fp):
                continue
            man["assets"][f"static/{folder}/{name}"] = {
                "bytes": os.path.getsize(fp),
                "sha256": file_sha(fp)[:16],
            }
    return man


def diff(old: dict, new: dict) -> dict:
    """条目级差量：新增 / 变更 / 消失。"""
    out = {}
    for ds, nd in (new.get("datasets") or {}).items():
        od = (old.get("datasets") or {}).get(ds) or {}
        orr, nrr = od.get("records") or {}, nd.get("records") or {}
        out[ds] = {
            "added": [i for i in nrr if i not in orr],
            "updated": [i for i in nrr if i in orr and nrr[i] != orr[i]],
            "removed": [i for i in orr if i not in nrr],
        }
    return out


def save(vault: str, man: dict) -> str:
    p = os.path.join(vault, "manifest.json")
    json.dump(man, open(p, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    return p
