"""网络通道层。

本机实测（2026-12-11）：
  api.github.com            200  ✅  未认证 60 次/小时，认证 5000
  raw.githubusercontent   000  ❌
  git clone / ls-remote    502  ❌
  cdn.jsdelivr.net          000  ❌
  fastly.jsdelivr.net       206  ✅  唯一支持真 range 的节点
  gcore/testingcf           200  ⚠️  忽略 range，返回全量

因此取文件内容的策略固定为三级：
  1) 小文件（<=1MB）→ contents API，一次请求直接拿 base64
  2) 大文件 → 先 contents 拿 sha/size，再 jsDelivr range 分块（不消耗 GitHub 配额）
  3) jsDelivr 全挂 → git/blobs API（慢，约 30KB/s）
"""

from __future__ import annotations

import base64
import json
import os
import time
import urllib.error
import urllib.request

API = "https://api.github.com"
JSD = ("https://fastly.jsdelivr.net", "https://gcore.jsdelivr.net", "https://testingcf.jsdelivr.net")
UA = "materials-vault-sync/1.0 (+local)"
SMALL_LIMIT = 1024 * 1024
CHUNK = 512 * 1024
CACHE_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".cache")
TIMEOUT = 90


def _token() -> str:
    return (os.environ.get("MATERIALS_GH_TOKEN") or os.environ.get("GITHUB_TOKEN") or "").strip()


def _headers(url: str) -> dict:
    h = {"User-Agent": UA, "Accept": "application/vnd.github+json"}
    tk = _token()
    if tk and url.startswith(API):
        h["Authorization"] = f"Bearer {tk}"
    return h


def _get(url: str, retries: int = 3, allow_404: bool = False) -> bytes:
    last = None
    for i in range(retries):
        try:
            req = urllib.request.Request(url, headers=_headers(url))
            with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            if e.code == 404 and allow_404:
                return b""
            last = e
            if e.code in (403, 429):
                wait = 30 * (i + 1)
                print(f"  [rate-limit {e.code}] {wait}s 后重试", flush=True)
                time.sleep(wait)
                continue
            raise
        except Exception as e:  # noqa: BLE001
            last = e
            time.sleep(3 * (i + 1))
    raise RuntimeError(f"请求失败 {url}: {last}")


def _cache_path(owner: str, repo: str, path: str) -> str:
    os.makedirs(CACHE_DIR, exist_ok=True)
    safe = f"{owner}__{repo}__{path.replace('/', '_')}.json"
    return os.path.join(CACHE_DIR, safe)


def meta(owner: str, repo: str, path: str, ref: str = "main") -> dict:
    """取文件元数据（size / sha / encoding），contents API 一次请求。"""
    url = f"{API}/repos/{owner}/{repo}/contents/{path}?ref={ref}"
    d = json.loads(_get(url, allow_404=True) or b"{}")
    if isinstance(d, list):
        raise RuntimeError(f"{owner}/{repo}/{path} 是目录，不是文件")
    return d


def _contents_inline(owner: str, repo: str, path: str, ref: str) -> str | None:
    d = meta(owner, repo, path, ref)
    if not d:
        return None
    if d.get("encoding") == "base64" and d.get("content"):
        return base64.b64decode(d["content"]).decode("utf-8")
    return None


def _jsd_range(owner: str, repo: str, path: str, ref: str, size: int) -> str | None:
    """jsDelivr 分块拉取：512KB 一块，每块独立重试并轮换节点。

    实测大文件走一次性 range 会中途被掐断，块级重试才能拉完。
    """
    for host in JSD:
        try:
            head = urllib.request.Request(
                f"{host}/gh/{owner}/{repo}@{ref}/{path}",
                headers={"User-Agent": UA, "Range": "bytes=0-0"},
            )
            with urllib.request.urlopen(head, timeout=TIMEOUT) as r:
                code = r.status
                r.read()
            if code != 206:
                print(f"  [jsd] {host.split('//')[1].split('/')[0]} 不支持 range（{code}），跳过", flush=True)
                continue
            buf = bytearray()
            off = 0
            fails = 0
            while off < size:
                end = min(off + CHUNK - 1, size - 1)
                req = urllib.request.Request(
                    f"{host}/gh/{owner}/{repo}@{ref}/{path}",
                    headers={"User-Agent": UA, "Range": f"bytes={off}-{end}"},
                )
                try:
                    with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
                        buf += r.read()
                    off = end + 1
                    fails = 0
                    print(f"  [jsd] {int(off * 100 / size)}% {off}/{size}", flush=True)
                except Exception as e:  # noqa: BLE001
                    fails += 1
                    print(f"  [jsd] 块 {off}-{end} 失败({fails}/3): {type(e).__name__}", flush=True)
                    if fails >= 3:
                        raise
                    time.sleep(2 * fails)
            if len(buf) == size:
                return buf.decode("utf-8")
            print(f"  [jsd] 长度不符 {len(buf)}≠{size}", flush=True)
        except Exception as e:  # noqa: BLE001
            print(f"  [jsd] {host} 放弃: {type(e).__name__}", flush=True)
            continue
    return None


def _blobs(owner: str, repo: str, sha: str) -> str:
    d = json.loads(_get(f"{API}/repos/{owner}/{repo}/git/blobs/{sha}"))
    return base64.b64decode(d["content"]).decode("utf-8")


def fetch_text(owner: str, repo: str, path: str, ref: str = "main", use_cache: bool = True) -> tuple[str, str]:
    """返回 (内容, sha)。sha 未变时走本地缓存，实现零下载的增量检查。"""
    d = meta(owner, repo, path, ref)
    if not d:
        raise RuntimeError(f"文件不存在 {owner}/{repo}/{path}@{ref}")
    sha, size = d.get("sha") or "", int(d.get("size") or 0)
    cp = _cache_path(owner, repo, path)

    if use_cache and sha and os.path.isfile(cp):
        try:
            c = json.load(open(cp, encoding="utf-8"))
            if c.get("sha") == sha:
                print(f"  [cache] {owner}/{repo}/{path} 未变更（sha {sha[:8]}）", flush=True)
                return c["text"], sha
        except Exception:  # noqa: BLE001
            pass

    text = None
    if size <= SMALL_LIMIT:
        text = _contents_inline(owner, repo, path, ref)
        src = "contents"
    if text is None:
        print(f"  [jsd] 大文件 {size/1048576:.1f}MB，走 range 分块", flush=True)
        text = _jsd_range(owner, repo, path, ref, size)
        src = "jsdelivr"
    if text is None:
        print("  [blobs] jsDelivr 全不可用，回退 git/blobs（慢）", flush=True)
        text = _blobs(owner, repo, sha)
        src = "blobs"

    print(f"  [ok] {owner}/{repo}/{path} {len(text)} 字符 via {src}", flush=True)
    if use_cache and sha:
        json.dump({"sha": sha, "text": text}, open(cp, "w", encoding="utf-8"), ensure_ascii=False)
    return text, sha


def fetch_json(owner: str, repo: str, path: str, ref: str = "main") -> tuple[object, str]:
    t, sha = fetch_text(owner, repo, path, ref)
    return json.loads(t), sha


def rate_limit() -> dict:
    try:
        d = json.loads(_get(f"{API}/rate_limit", retries=1))
        c = d["resources"]["core"]
        return {"limit": c["limit"], "remaining": c["remaining"]}
    except Exception as e:  # noqa: BLE001
        return {"error": str(e)}
