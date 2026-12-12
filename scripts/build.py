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

CST = timezone(timedelta(hours=8))

# 亚洲主要机房（与 cfbench.py 保持一致）
ASIA_COLOS = {
    "HKG", "NRT", "KIX", "ICN", "TPE", "SIN", "KHH",
    "BKK", "MNL", "CGK", "SGN", "HAN", "DEL", "BOM", "KUL", "CCU",
}


def load(path):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def _parse(iso):
    t = datetime.fromisoformat(str(iso))
    if t.tzinfo is None:
        t = t.replace(tzinfo=timezone.utc)
    return t


def age_hours(iso):
    try:
        return (datetime.now(timezone.utc) - _parse(iso)).total_seconds() / 3600.0
    except Exception:
        return 9999.0


def bj(iso):
    """统一转成北京时间显示。"""
    try:
        return _parse(iso).astimezone(CST).strftime("%Y-%m-%d %H:%M")
    except Exception:
        return str(iso)


def render_status(latest, count):
    gen = latest.get("generated_at", "未知")
    region = latest.get("region", "?")
    isp = latest.get("isp") or "未标注"
    alive = latest.get("alive", "?")
    cand = latest.get("candidates", "?")
    mode = latest.get("mode", "?")
    age = age_hours(gen)
    stamp = f"{bj(gen)}（北京时间）"

    if age > STALE_HOURS:
        badge = f"⚠️ **数据可能已过期**：最近一次测速 {stamp}，距今已超过 {STALE_HOURS} 小时"
    else:
        badge = f"✅ **最近一次测速**：{stamp}　·　每 6 小时自动重测（北京时间 01:20 / 07:20 / 13:20 / 19:20）"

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

    pools = latest.get("pools") or {}
    pool_rows = []
    for colo, ips in sorted(pools.items(), key=lambda kv: -len(kv[1])):
        if not ips:
            continue
        pool_rows.append(f"| `{colo}` | {len(ips)} | `ip/{colo}.txt` |")
    pool_table = "\n".join(pool_rows) if pool_rows else "| - | - | - |"

    return f"""{START}
> 自动生成，请勿手工编辑此区块。

{badge}

| 项目 | 值 |
|---|---|
| 实测地点 | {region} |
| 运营商 | {isp} |
| 最近更新 | {bj(gen)}（北京时间） |
| 测速模式 | {mode} |
| 候选 / 可达 | {cand} / {alive} |
| 输出条数 | {count} |
| 机房筛选 | {colo_line} |
| 机房分布 | {dist_line} |

**按机房分组的候选池**（按你自己实际落地的机房取，剩下的交给客户端 url-test）

| 机房 | 条数 | 文件 |
|---|---|---|
{pool_table}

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

    # 按机房分池输出：ip/<COLO>.txt
    pools = latest.get("pools") or {}
    base = os.path.dirname(os.path.abspath(args.ip))
    if pools:
        ipdir = os.path.join(base, "ip")
        if os.path.isdir(ipdir):
            # 清掉上一轮的机房文件，避免本次没有的机房残留过期 IP
            for fn in os.listdir(ipdir):
                if fn.endswith(".txt"):
                    os.remove(os.path.join(ipdir, fn))
        os.makedirs(ipdir, exist_ok=True)
        n_pool = 0
        for colo, lst in pools.items():
            if not lst:
                continue
            with open(os.path.join(ipdir, f"{colo}.txt"), "w", encoding="utf-8") as f:
                f.write("\n".join(lst) + "\n")
            n_pool += 1
        print(f"ip/: {n_pool} 个机房池")

        # 亚洲机房汇总；本次没有亚洲机房时删掉旧文件，避免过期
        asia_ips = []
        for colo, lst in pools.items():
            if colo.upper() in ASIA_COLOS:
                asia_ips.extend(lst)
        asia_path = os.path.join(base, "ip-asia.txt")
        if asia_ips:
            with open(asia_path, "w", encoding="utf-8") as f:
                f.write("\n".join(asia_ips) + "\n")
            print(f"ip-asia.txt: {len(asia_ips)} 条")
        elif os.path.exists(asia_path):
            os.remove(asia_path)
            print("ip-asia.txt: 本次无亚洲机房，已删除过期文件")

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
