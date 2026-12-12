#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
build.py —— 由 data/latest.json 生成 ip.txt 与 README 状态块

只依赖标准库。Actions 与本地都能跑：
  python3 build.py
  python3 build.py --latest data/latest.json --ip ip.txt --readme README.md
"""

import argparse
import json
import os
import sys
from datetime import datetime, timedelta, timezone

START = "<!-- STATUS:START -->"
END = "<!-- STATUS:END -->"

STALE_HOURS = 24


def load(path):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def age_hours(iso):
    try:
        t = datetime.strptime(iso, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
        return (datetime.now(timezone.utc) - t).total_seconds() / 3600.0
    except Exception:
        return 9999.0


def render_status(latest, count):
    gen = latest.get("generated_at", "未知")
    region = latest.get("region", "?")
    isp = latest.get("isp") or "未标注"
    alive = latest.get("alive", "?")
    cand = latest.get("candidates", "?")
    mode = latest.get("mode", "?")
    age = age_hours(gen)
    try:
        _t = datetime.strptime(gen, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
        _bj = _t + timedelta(hours=8)
        stamp = f"{_t.strftime('%Y-%m-%d %H:%M')} UTC（北京时间 {_bj.strftime('%H:%M')}）"
    except Exception:
        stamp = str(gen)

    if age > STALE_HOURS:
        badge = f"⚠️ **数据可能已过期**：最近一次测速 {stamp}，距今已超过 {STALE_HOURS} 小时"
    else:
        badge = f"✅ **最近一次测速**：{stamp}　·　每 6 小时自动重测一次（北京时间 08:23 / 14:23 / 20:23 / 02:23）"

    rows = []
    for i, r in enumerate(latest.get("best", [])[:10], 1):
        rows.append(
            "| {n} | `{ip}` | {colo} | {loss} | {avg} | {mbps} |".format(
                n=i,
                ip=r.get("ip", "-"),
                colo=(r.get("colo") or "-"),
                loss=f"{r.get('loss','-')}%",
                avg=f"{r.get('avg','-')} ms",
                mbps=(f"{r.get('mbps')} Mbps" if r.get("mbps") else "-"),
            )
        )

    table = "\n".join(rows) if rows else "| - | - | - | - | - | - |"

    allow = latest.get("colo_allow") or []
    fallback = latest.get("colo_fallback")
    dist = latest.get("colo_dist") or {}
    if allow:
        if fallback:
            colo_line = f"⚠️ 指定 {'/'.join(allow)}，但本次 0 命中，已回退全球结果"
        else:
            colo_line = "/".join(allow)
    else:
        colo_line = "未筛选（全球）"
    dist_line = "、".join(f"{k} {v}" for k, v in list(dist.items())[:8]) or "-"

    return f"""{START}
> 自动生成，请勿手工编辑此区块。

{badge}

| 项目 | 值 |
|---|---|
| 实测地点 | {region} |
| 运营商 | {isp} |
| 最近更新 | {gen} |
| 测速模式 | {mode} |
| 候选 / 可达 | {cand} / {alive} |
| 输出条数 | {count} |
| 机房筛选 | {colo_line} |
| 机房分布 | {dist_line} |

**延迟与速度 Top 10**

| # | IP | 机房 | 丢包 | 平均延迟 | 下载 |
|---|---|---|---|---|---|
{table}

订阅地址（纯 IP 列表）：
`https://raw.githubusercontent.com/{os.environ.get('GITHUB_REPO','<owner>/<repo>')}/main/ip.txt`
{END}
"""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--latest", default="data/latest.json")
    ap.add_argument("--ip", default="ip.txt")
    ap.add_argument("--readme", default="README.md")
    args = ap.parse_args()

    if not os.path.exists(args.latest):
        print(f"找不到 {args.latest}", file=sys.stderr)
        return 1

    latest = load(args.latest)
    best = latest.get("best") or []
    ips = [r["ip"] for r in best if r.get("ip")]
    if not ips:
        print("latest.json 里没有 IP", file=sys.stderr)
        return 1

    with open(args.ip, "w", encoding="utf-8") as f:
        f.write("\n".join(ips) + "\n")
    print(f"{args.ip}: {len(ips)} 条")

    if os.path.exists(args.readme):
        with open(args.readme, "r", encoding="utf-8") as f:
            md = f.read()
        block = render_status(latest, len(ips))
        if START in md and END in md:
            pre = md.split(START)[0]
            post = md.split(END, 1)[1]
            md = pre + block + post
        else:
            md = md.rstrip() + "\n\n" + block + "\n"
        with open(args.readme, "w", encoding="utf-8") as f:
            f.write(md)
        print(f"{args.readme}: 状态块已更新")

    return 0


if __name__ == "__main__":
    sys.exit(main())
