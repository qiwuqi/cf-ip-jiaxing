#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
publish.py —— 把本机实测结果推回 GitHub 仓库（纯标准库）

环境变量：
  GITHUB_TOKEN   必填，fine-grained PAT 或 classic PAT，需要 Contents: Read and write
  GITHUB_REPO    必填，形如 qiwuqi/cf-ip-jiaxing
  GITHUB_BRANCH  可选，默认 main

用法：
  python3 publish.py result.json
  python3 publish.py result.json --archive     # 同时写一份 data/history/<时间>.json

会更新：
  data/latest.json   最近一次实测明细（Actions 用它生成 ip.txt）
  ip.txt             纯 IP 列表，一行一个，可直接当订阅用
"""

import argparse
import base64
import json
import os
import sys
import urllib.error
import urllib.request

API = "https://api.github.com"


def _req(method, url, token, payload=None):
    data = None
    if payload is not None:
        data = json.dumps(payload).encode()
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("Authorization", f"Bearer {token}")
    req.add_header("Accept", "application/vnd.github+json")
    req.add_header("X-GitHub-Api-Version", "2022-11-28")
    req.add_header("User-Agent", "cfbench-publish/1.0")
    if data:
        req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            body = r.read().decode()
            return r.status, (json.loads(body) if body else {})
    except urllib.error.HTTPError as e:
        body = e.read().decode()
        return e.code, body


def get_sha(repo, path, branch, token):
    url = f"{API}/repos/{repo}/contents/{path}?ref={branch}"
    code, body = _req("GET", url, token)
    if code == 200 and isinstance(body, dict):
        return body.get("sha")
    return None


def put_file(repo, path, branch, token, content, message, sha=None):
    url = f"{API}/repos/{repo}/contents/{path}"
    payload = {
        "message": message,
        "content": base64.b64encode(content.encode("utf-8")).decode("ascii"),
        "branch": branch,
    }
    if sha:
        payload["sha"] = sha
    return _req("PUT", url, token, payload)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("result", help="cfbench.py 产出的 JSON")
    ap.add_argument("--archive", action="store_true")
    args = ap.parse_args()

    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    repo = os.environ.get("GITHUB_REPO")
    branch = os.environ.get("GITHUB_BRANCH", "main")

    if not token:
        print("缺少 GITHUB_TOKEN", file=sys.stderr)
        return 2
    if not repo or "/" not in repo:
        print("缺少 GITHUB_REPO（形如 owner/name）", file=sys.stderr)
        return 2

    with open(args.result, "r", encoding="utf-8") as f:
        result = json.load(f)

    best = result.get("best") or []
    if not best:
        print("结果里没有可用 IP，放弃上传", file=sys.stderr)
        return 1

    stamp = result.get("generated_at", "").replace(":", "").replace("-", "")
    msg = f"bench: {result.get('region','?')} {len(best)} IPs @ {result.get('generated_at','?')}"

    # 1) data/latest.json
    payload = json.dumps(result, ensure_ascii=False, indent=2)
    sha = get_sha(repo, "data/latest.json", branch, token)
    code, body = put_file(repo, "data/latest.json", branch, token, payload, msg, sha)
    print(f"data/latest.json -> {code}")
    if code not in (200, 201):
        print(str(body)[:400], file=sys.stderr)
        return 1

    # 2) ip.txt
    lines = []
    for r in best:
        ip = r.get("ip")
        if ip:
            lines.append(ip)
    iptxt = "\n".join(lines) + "\n"
    sha = get_sha(repo, "ip.txt", branch, token)
    code, body = put_file(repo, "ip.txt", branch, token, iptxt, msg, sha)
    print(f"ip.txt -> {code}")
    if code not in (200, 201):
        print(str(body)[:400], file=sys.stderr)
        return 1

    # 3) 归档
    if args.archive and stamp:
        path = f"data/history/{stamp}.json"
        code, body = put_file(repo, path, branch, token, payload, msg)
        print(f"{path} -> {code}")

    print(f"已推送 {len(lines)} 个 IP 到 {repo}@{branch}")
    return 0


if __name__ == "__main__":
    sys.exit(main())