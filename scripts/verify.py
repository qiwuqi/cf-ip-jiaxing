#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
verify.py —— 对 ip.txt 做存活性校验，剔除彻底不通的 IP

这是 Actions 侧唯一合理的自动化：runner 在哪里不重要，
"连不上 443 的 IP 在哪都用不了"，所以删掉死 IP 是安全的动作。
不要用 runner 的延迟数去排序——那反映的是机房到 CF 的距离，不是你家宽带。

用法：
  python3 verify.py --ip ip.txt --dead data/dead.txt
"""

import argparse
import asyncio
import socket
import sys
from datetime import datetime, timezone


async def probe(ip, timeout=2.0, rounds=3):
    ok = 0
    for _ in range(rounds):
        try:
            w = None
            r, w = await asyncio.wait_for(asyncio.open_connection(ip, 443), timeout=timeout)
            ok += 1
            if w:
                w.close()
        except Exception:
            pass
        await asyncio.sleep(0.1)
    return ip, ok


async def run(ips, concurrency=40, timeout=2.0):
    sem = asyncio.Semaphore(concurrency)

    async def w(ip):
        async with sem:
            return await probe(ip, timeout=timeout)

    return await asyncio.gather(*(w(i) for i in ips))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ip", default="ip.txt")
    ap.add_argument("--dead", default="data/dead.txt")
    ap.add_argument("--concurrency", type=int, default=40)
    args = ap.parse_args()

    with open(args.ip, "r", encoding="utf-8") as f:
        ips = [l.strip() for l in f if l.strip() and not l.startswith("#")]

    if not ips:
        print("ip.txt 为空", file=sys.stderr)
        return 1

    results = asyncio.run(run(ips, args.concurrency))
    alive = [ip for ip, ok in results if ok > 0]
    dead = [ip for ip, ok in results if ok == 0]

    print(f"总计 {len(ips)}  存活 {len(alive)}  剔除 {len(dead)}")
    for ip in dead:
        print(f"  dead: {ip}")

    if not alive:
        print("全部不可达，保留原文件不动（可能是网络抖动）", file=sys.stderr)
        return 0

    with open(args.ip, "w", encoding="utf-8") as f:
        f.write("\n".join(alive) + "\n")

    if dead:
        stamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        with open(args.dead, "a", encoding="utf-8") as f:
            for ip in dead:
                f.write(f"{stamp} {ip}\n")

    return 0


if __name__ == "__main__":
    sys.exit(main())