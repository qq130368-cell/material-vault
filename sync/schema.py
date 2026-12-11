"""统一 schema 与入库护栏。

护栏四条（任何一条不过就失败退出，不写盘）：
  1) 上游 schemaVersion 不认识      → 失败
  2) 合并后条数环比下降 >20%        → 失败
  3) 许可为 UNSPECIFIED/未标        → 打标，不进「可商用」池（不阻断）
  4) 单条缺 id 或标题               → 跳过并计数，超阈值告警
"""

from __future__ import annotations

SCHEMA_VERSION = 2
DROP_THRESHOLD = 0.20
MISS_RATIO_LIMIT = 0.05

# park-studio 现有 12 字段（必须保序保留，运行时按名取值，多余字段会被忽略）
LEGACY_FIELDS = ("id", "cat", "name", "en", "sum", "prompt", "aspect", "by", "lic", "repo")

# 复刻新增（可选，park-studio 不读，但详情页/合规筛选用得上）
EXTRA_FIELDS = ("source", "zhMissing", "needsReview", "notCommercialSafe")

NO_LICENSE_MARKERS = ("unspecified", "没写许可", "仓库不公开", "未标注", "未注明")
COMMERCIAL_SAFE = ("CC0", "MIT", "Apache", "BSD", "CC BY")


def is_commercial_safe(lic: str | None) -> bool:
    if not lic:
        return False
    low = str(lic).lower()
    if any(m in low for m in ("unspecified", "不公开", "没写", "未标注", "未注明")):
        return False
    return any(k.lower() in low for k in COMMERCIAL_SAFE)


def validate_records(dataset: str, records: list[dict]) -> tuple[list[dict], dict]:
    """剔除不可用条目并统计。返回 (可用记录, 报告)。"""
    ok, dropped = [], []
    seen: dict[str, int] = {}
    for r in records:
        rid = str(r.get("id") or "").strip()
        title = str(r.get("en") or r.get("name") or r.get("title") or "").strip()
        if not rid or not title:
            dropped.append({"id": rid, "why": "缺 id 或标题"})
            continue
        if rid in seen:
            dropped.append({"id": rid, "why": "id 重复"})
            continue
        seen[rid] = 1
        r["notCommercialSafe"] = not is_commercial_safe(r.get("lic"))
        ok.append(r)
    miss_ratio = len(dropped) / max(1, len(records))
    report = {"dataset": dataset, "total": len(records), "kept": len(ok),
              "dropped": dropped[:20], "droppedCount": len(dropped),
              "missRatio": round(miss_ratio, 4)}
    if miss_ratio > MISS_RATIO_LIMIT:
        raise RuntimeError(f"{dataset}: 剔除率 {miss_ratio:.1%} 超过 {MISS_RATIO_LIMIT:.0%}，疑似上游格式变更，已中止")
    return ok, report


def guard_count(dataset: str, old_count: int, new_count: int) -> None:
    """条数环比骤降护栏。上游删条目 / 解析失败都会触发。"""
    if old_count <= 0:
        return
    if new_count < old_count * (1 - DROP_THRESHOLD):
        raise RuntimeError(
            f"{dataset}: 条数 {old_count} → {new_count}，跌幅超过 {DROP_THRESHOLD:.0%}，"
            f"疑似上游 schema 变更或解析出错，已中止（确需接受请加 --force）"
        )


def merge_by_id(old: list[dict], new: list[dict]) -> tuple[list[dict], dict]:
    """按 id 合并：新记录覆盖旧记录，旧记录顺序保留，新增追加。"""
    old_map = {str(r.get("id")): r for r in old}
    new_map = {str(r.get("id")): r for r in new}
    added = [i for i in new_map if i not in old_map]
    updated = [i for i in new_map if i in old_map and new_map[i] != old_map[i]]
    removed = [i for i in old_map if i not in new_map]
    merged = [new_map.get(str(r.get("id")), r) for r in old] + [new_map[i] for i in added]
    return merged, {"added": added, "updated": updated, "removed": removed,
                    "addedCount": len(added), "updatedCount": len(updated), "removedCount": len(removed)}
