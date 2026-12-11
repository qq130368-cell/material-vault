#!/usr/bin/env python3
"""一键完成 material-vault 的 GitHub 远端搭建。

用法:
    python scripts/setup-github.py ghp_xxxxxxxxxxxx
    python scripts/setup-github.py <PAT> --owner qq130368-cell --repo material-vault

做的事情（幂等，可重复执行）:
    1. 建 public 仓库（已存在则跳过）
    2. 配置 remote 并推送 main（token 仅用于单次命令，不写入 .git/config）
    3. 写入 Actions secret MATERIALS_GH_TOKEN（libsodium sealed box 加密）
    4. 手动触发一次 sync-materials workflow 验证 A 端

凭据要求: classic PAT，scope 勾 `repo`（public 仓库场景等价于 public_repo）。
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import subprocess
import sys
import urllib.error
import urllib.request

API = "https://api.github.com"
SECRET_NAME = "MATERIALS_GH_TOKEN"
WORKFLOW_FILE = "sync.yml"


def req(method: str, path: str, token: str, payload: dict | None = None) -> tuple[int, object]:
    url = path if path.startswith("http") else API + path
    data = json.dumps(payload).encode() if payload is not None else None
    r = urllib.request.Request(url, data=data, method=method)
    r.add_header("Authorization", f"Bearer {token}")
    r.add_header("Accept", "application/vnd.github+json")
    r.add_header("X-GitHub-Api-Version", "2022-11-28")
    r.add_header("User-Agent", "material-vault-setup")
    if data:
        r.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(r, timeout=60) as resp:
            body = resp.read().decode()
            return resp.status, (json.loads(body) if body.strip() else {})
    except urllib.error.HTTPError as e:
        body = e.read().decode()
        try:
            parsed = json.loads(body)
        except Exception:
            parsed = {"raw": body[:400]}
        return e.code, parsed


def step(n: int, msg: str) -> None:
    print(f"\n[{n}/4] {msg}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("token", help="classic PAT，scope 需含 repo")
    ap.add_argument("--owner", default=None)
    ap.add_argument("--repo", default="material-vault")
    ap.add_argument("--desc", default="视觉素材库镜像与自动同步：catalog + static + manifest 差量更新，Actions 每周自动跑")
    ap.add_argument("--skip-push", action="store_true")
    ap.add_argument("--skip-trigger", action="store_true")
    args = ap.parse_args()

    token = args.token.strip()
    if not token:
        print("PAT 为空", file=sys.stderr)
        return 2

    # 0. 鉴权 + 拿 owner
    code, me = req("GET", "/user", token)
    if code != 200:
        print(f"鉴权失败 HTTP {code}: {me}", file=sys.stderr)
        return 1
    owner = args.owner or me.get("login")
    repo = args.repo
    full = f"{owner}/{repo}"
    print(f"账号: {owner}  目标仓库: {full}")

    repo_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    if not os.path.isdir(os.path.join(repo_dir, ".git")):
        print(f"{repo_dir} 不是 git 仓库", file=sys.stderr)
        return 1

    # 1. 建仓
    step(1, f"建 public 仓库 {full}")
    code, body = req("POST", "/user/repos", token, {
        "name": repo, "description": args.desc, "private": False, "auto_init": False,
    })
    if code == 201:
        print(f"  已创建: {body.get('html_url')}")
    elif code == 422:
        msg = str(body.get("errors") or body.get("message", ""))
        if "already exists" in msg:
            print("  已存在，跳过创建")
        else:
            print(f"  创建失败 422: {body}", file=sys.stderr)
            return 1
    else:
        print(f"  创建失败 HTTP {code}: {body}", file=sys.stderr)
        return 1

    # 2. push
    if not args.skip_push:
        step(2, "推送 main（token 不落盘）")
        basic = base64.b64encode(f"x-access-token:{token}".encode()).decode()
        # 先确保 remote 存在
        subprocess.run(["git", "-C", repo_dir, "remote", "remove", "origin"],
                       capture_output=True, text=True)
        subprocess.run(["git", "-C", repo_dir, "remote", "add", "origin",
                        f"https://github.com/{full}.git"], check=True, text=True)
        push = subprocess.run(
            ["git", "-C", repo_dir,
             "-c", f"http.https://github.com/.extraheader=Authorization: Basic {basic}",
             "push", "-u", "origin", "HEAD:main"],
            capture_output=True, text=True, timeout=1800,
        )
        tail = (push.stderr or push.stdout).strip().splitlines()[-6:]
        print("  " + "\n  ".join(tail) if tail else "  (无输出)")
        if push.returncode != 0:
            print("  推送失败", file=sys.stderr)
            return 1
        print("  推送成功")
    else:
        step(2, "跳过推送")

    # 3. 写 secret
    step(3, f"写入 Actions secret {SECRET_NAME}")
    code, keyinfo = req("GET", f"/repos/{full}/actions/secrets/public-key", token)
    if code != 200:
        print(f"  取公钥失败 HTTP {code}: {keyinfo}", file=sys.stderr)
        return 1
    try:
        from nacl.public import PublicKey, SealedBox
    except ImportError:
        print("  缺少 pynacl，先执行: pip install pynacl", file=sys.stderr)
        return 1
    sealed = SealedBox(PublicKey(base64.b64decode(keyinfo["key"]))).encrypt(token.encode())
    code, body = req("PUT", f"/repos/{full}/actions/secrets/{SECRET_NAME}", token, {
        "encrypted_value": base64.b64encode(sealed).decode(),
        "key_id": keyinfo["key_id"],
    })
    if code in (201, 204):
        print("  已写入")
    else:
        print(f"  写入失败 HTTP {code}: {body}", file=sys.stderr)
        return 1

    # 4. 触发首次运行
    if not args.skip_trigger:
        step(4, "触发 sync-materials 首轮验证")
        code, body = req("POST", f"/repos/{full}/actions/workflows/{WORKFLOW_FILE}/dispatches",
                         token, {"ref": "main"})
        if code == 204:
            print(f"  已触发 → https://github.com/{full}/actions")
        else:
            print(f"  触发失败 HTTP {code}: {body}", file=sys.stderr)
            print("  （secret 已就绪，下周一 03:00 UTC 仍会自动跑）")
    else:
        step(4, "跳过触发")

    print(f"\n完成: https://github.com/{full}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
