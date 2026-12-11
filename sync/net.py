"""网络通道层。

本机实测（2026-12-11 / 12-12 复测）：
  api.github.com            200  ✅  未认证 60 次/小时，认证 5000
  raw.githubusercontent   200  ✅  12-12 恢复，无速率限制、不计配额
  git clone / ls-remote    502 → 200  ✅  12-12 恢复
  cdn.jsdelivr.net          000  ❌
  fastly.jsdelivr.net       206  ✅  唯一支持真 range 的节点
  gcore/testingcf           200  ⚠️  忽略 range，返回全量

取文件内容两条路：
  A) 单文件、需 sha 做增量（guanmo 5.9MB）→ fetch_text：三级回退
     1) 小文件（<=1MB）→ contents API，一次请求直接拿 base64
     2) 大文件 → 先 contents 拿 sha/size，再 jsDelivr range 分块（不消耗 GitHub 配额）
     3) jsDelivr 全挂 → git/blobs API（慢，约 30KB/s）
  B) 多文件批量（shotcraft 124 卡 / lemomo 99 风格 / evo 7 案例包）→ fetch_many
     只花 1 次 API 拿文件树，其余全走 raw（零配额）。配额耗尽时仍可工作。
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import time
import urllib.error
import urllib.request

API = "https://api.github.com"
RAW = "https://raw.githubusercontent.com"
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


def _get(url: str, retries: int = 3, allow_404: bool = False, fast_fail: bool = False) -> bytes:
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
                if fast_fail:
                    raise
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


def meta(owner: str, repo: str, path: str, ref: str = "main", fast_fail: bool = False) -> dict:
    """取文件元数据（size / sha / encoding），contents API 一次请求。"""
    url = f"{API}/repos/{owner}/{repo}/contents/{path}?ref={ref}"
    d = json.loads(_get(url, allow_404=True, fast_fail=fast_fail) or b"{}")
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
    """返回 (内容, sha)。sha 未变时走本地缓存，实现零下载的增量检查。

    配额耗尽（403）时自动降级为 raw 直取，sha 用内容 sha1 替代（仍能做变化检测）。
    """
    try:
        d = meta(owner, repo, path, ref, fast_fail=True)
    except Exception as e:  # noqa: BLE001
        print(f"  [fallback] contents API 不可用（{type(e).__name__}），改走 raw", flush=True)
        t = raw_text(owner, repo, path, ref)
        if t is None:
            raise RuntimeError(f"文件不存在或不可达 {owner}/{repo}/{path}@{ref}") from e
        return t, hashlib.sha1(t.encode()).hexdigest()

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


# ---------------------------------------------------------------- raw 通道

def raw_text(owner: str, repo: str, path: str, ref: str = "main") -> str | None:
    """直连 raw.githubusercontent 取单文件，不计 API 配额。404/401 返回 None。

    ref 为 main 时若 404，自动回退 master（部分老仓库默认分支不是 main）。
    """
    for attempt in ([ref, "master"] if ref == "main" else [ref]):
        url = f"{RAW}/{owner}/{repo}/{attempt}/{path}"
        req = urllib.request.Request(url, headers={"User-Agent": UA})
        try:
            with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
                return r.read().decode("utf-8", errors="replace")
        except urllib.error.HTTPError as e:
            if e.code in (401, 403, 404):
                continue
            raise
        except Exception:  # noqa: BLE001
            continue
    return None


def fetch_many(owner: str, repo: str, paths: list[str], ref: str = "main",
               workers: int = 8) -> dict[str, str]:
    """并行拉多文件内容，全走 raw（零配额）。失败的路径不出现在返回值里。"""
    from concurrent.futures import ThreadPoolExecutor

    def _one(p: str) -> tuple[str, str | None]:
        return p, raw_text(owner, repo, p, ref)

    with ThreadPoolExecutor(max_workers=workers) as ex:
        results = list(ex.map(_one, paths))
    ok = {p: t for p, t in results if t is not None}
    if len(ok) != len(paths):
        miss = [p for p, t in results if t is None]
        print(f"  [warn] {len(miss)}/{len(paths)} 个文件未取到：{miss[:3]}", flush=True)
    return ok


def head_sha(owner: str, repo: str, ref: str = "main") -> str:
    """拿分支最新 commit sha，用于零下载的变更检查。"""
    try:
        d = json.loads(_get(f"{API}/repos/{owner}/{repo}/commits/{ref}", retries=1, fast_fail=True))
        return str(d.get("sha") or "")
    except Exception:  # noqa: BLE001
        return ""


def tree(owner: str, repo: str, ref: str = "HEAD") -> list[str]:
    """取全量文件路径。优先 git/trees API（1 次配额）；配额耗尽时流式读 codeload tarball。"""
    try:
        d = json.loads(_get(f"{API}/repos/{owner}/{repo}/git/trees/{ref}?recursive=1", retries=1,
                            fast_fail=True))
        if d.get("tree"):
            return [x["path"] for x in d["tree"] if x["type"] == "blob"]
    except Exception as e:  # noqa: BLE001
        print(f"  [tree] API 不可用（{type(e).__name__}），改走 codeload", flush=True)
    return _tree_from_tarball(owner, repo)


def _tree_from_tarball(owner: str, repo: str, branch: str = "main") -> list[str]:
    """codeload tar.gz 流式读文件名，不落盘、不计配额。"""
    import tarfile

    branches = [branch] if branch != "main" else ["main", "master"]
    last: Exception | None = None
    for br in branches:
        url = f"https://codeload.github.com/{owner}/{repo}/tar.gz/refs/heads/{br}"
        req = urllib.request.Request(url, headers={"User-Agent": UA})
        try:
            out: list[str] = []
            with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
                with tarfile.open(fileobj=r, mode="r|gz") as tf:
                    for m in tf:
                        if m.isfile():
                            out.append(m.name.split("/", 1)[1] if "/" in m.name else m.name)
            return out
        except Exception as e:  # noqa: BLE001
            last = e
            continue
    raise RuntimeError(f"取文件树失败 {owner}/{repo}: {last}")

