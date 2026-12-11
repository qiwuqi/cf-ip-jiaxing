#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
cfbench.py —— Cloudflare 边缘 IP 实测优选（纯标准库，无第三方依赖）

两级测速：
  1) TCP 443 握手延迟（多轮，统计 min/avg/丢包）
  2) 对延迟最好的一批做 TLS + HTTP 下载测速（SNI=speed.cloudflare.com）

用法：
  python3 cfbench.py --subnets 200 --tails 2 --top 30 --out result.json
  python3 cfbench.py --mode tcp          # 只测延迟，快
  python3 cfbench.py --mode full --bytes 6000000

注意：这个脚本在哪台机器上跑，测的就是"那台机器到 Cloudflare 边缘"的质量。
      要得到"对嘉兴移动最快"的结果，必须在嘉兴本地网络里跑。
"""

import argparse
import asyncio
import base64
import ipaddress
import json
import random
import socket
import ssl
import sys
import time
import urllib.request
from datetime import datetime, timezone

DEFAULT_SEGMENTS = [
    "104.16.0.0/13", "104.24.0.0/14", "172.64.0.0/13", "162.158.0.0/15",
    "188.114.96.0/20", "190.93.240.0/20", "198.41.128.0/17", "197.234.240.0/22",
]

TAILS = [1, 200, 100, 50, 250, 10, 2, 150, 3, 4, 5, 6, 7, 8, 9]


def fetch_segments(timeout=10):
    """取 Cloudflare 官方 IPv4 段；失败则用内置常用段。"""
    try:
        req = urllib.request.Request(
            "https://www.cloudflare.com/ips-v4",
            headers={"User-Agent": "cfbench/1.0"},
        )
        txt = urllib.request.urlopen(req, timeout=timeout).read().decode()
        segs = [l.strip() for l in txt.splitlines() if "/" in l]
        segs = [s for s in segs if _valid_seg(s)]
        if segs:
            return segs, "official"
    except Exception:
        pass
    return DEFAULT_SEGMENTS, "builtin"


def _valid_seg(s):
    try:
        ipaddress.IPv4Network(s, strict=False)
        return True
    except Exception:
        return False


def expand_slash24(segs):
    """把段展开成 /24 的基址整数列表。"""
    out = []
    for s in segs:
        try:
            net = ipaddress.IPv4Network(s, strict=False)
        except Exception:
            continue
        if net.prefixlen > 24:
            continue
        base = int(net.network_address)
        count = 1 << (24 - net.prefixlen)
        for i in range(count):
            out.append(base + i * 256)
    return out


def u32_to_ip(v):
    return str(ipaddress.IPv4Address(v))


def build_targets(segs, subnets, tail_count, seed=None):
    base24 = expand_slash24(segs)
    if not base24:
        return []
    rnd = random.Random(seed)
    pick = rnd.sample(base24, min(subnets, len(base24)))
    tails = TAILS[:tail_count]
    targets = []
    for bn in pick:
        for t in tails:
            targets.append(u32_to_ip(bn + t))
    return targets


# ---------------- 第一级：TCP 延迟 ----------------

async def tcp_probe(ip, port=443, timeout=0.9, rounds=3, gap=0.05):
    ok = 0
    times = []
    for _ in range(rounds):
        t0 = time.perf_counter()
        writer = None
        try:
            reader, writer = await asyncio.wait_for(
                asyncio.open_connection(ip, port), timeout=timeout
            )
            dt = (time.perf_counter() - t0) * 1000.0
            ok += 1
            times.append(dt)
        except Exception:
            pass
        finally:
            if writer is not None:
                try:
                    writer.close()
                except Exception:
                    pass
        await asyncio.sleep(gap)
    if ok == 0:
        return {"ip": ip, "ok": 0, "loss": 100.0, "min": None, "avg": None}
    return {
        "ip": ip,
        "ok": ok,
        "loss": round((rounds - ok) / rounds * 100.0, 0),
        "min": round(min(times), 1),
        "avg": round(sum(times) / len(times), 1),
    }


async def run_tcp(targets, timeout, rounds, concurrency, progress=True):
    sem = asyncio.Semaphore(concurrency)
    done = 0
    total = len(targets)
    lock = asyncio.Lock()

    async def worker(ip):
        nonlocal done
        async with sem:
            r = await tcp_probe(ip, timeout=timeout, rounds=rounds)
        if progress:
            async with lock:
                done += 1
                if done % 50 == 0 or done == total:
                    print(f"  TCP {done}/{total}", file=sys.stderr, flush=True)
        return r

    return await asyncio.gather(*(worker(t) for t in targets))


# ---------------- 第二级：TLS + 下载 ----------------

def download_probe(ip, host="speed.cloudflare.com", nbytes=6_000_000, timeout=10.0):
    """直连指定 IP，用正确 SNI 拉取数据，返回 (mbps, tls_ms, bytes)。"""
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE

    tls_ms = None
    total = 0
    body_started = False
    t0 = time.perf_counter()

    try:
        with socket.create_connection((ip, 443), timeout=timeout) as sock:
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            t_hand = time.perf_counter()
            with ctx.wrap_socket(sock, server_hostname=host) as ss:
                tls_ms = round((time.perf_counter() - t_hand) * 1000.0, 1)
                req = (
                    f"GET /__down?bytes={nbytes} HTTP/1.1\r\n"
                    f"Host: {host}\r\n"
                    "User-Agent: cfbench/1.0\r\n"
                    "Accept: */*\r\n"
                    "Connection: close\r\n\r\n"
                )
                ss.sendall(req.encode())
                t_body = None
                while True:
                    chunk = ss.recv(65536)
                    if not chunk:
                        break
                    if not body_started:
                        idx = chunk.find(b"\r\n\r\n")
                        if idx >= 0:
                            body_started = True
                            if t_body is None:
                                t_body = time.perf_counter()
                            total += len(chunk) - idx - 4
                    else:
                        if t_body is None:
                            t_body = time.perf_counter()
                        total += len(chunk)
                    if time.perf_counter() - t0 > timeout:
                        break
                    if total >= nbytes:
                        break
                t_end = time.perf_counter()
    except Exception:
        return {"mbps": None, "tls_ms": tls_ms, "bytes": total}

    if not body_started or total <= 0:
        return {"mbps": None, "tls_ms": tls_ms, "bytes": total}

    elapsed = max(t_end - (t_body or t0), 1e-6)
    mbps = round(total * 8 / elapsed / 1e6, 2)
    return {"mbps": mbps, "tls_ms": tls_ms, "bytes": total}


async def run_download(ips, concurrency=8, nbytes=6_000_000, timeout=10.0):
    sem = asyncio.Semaphore(concurrency)

    async def worker(ip):
        async with sem:
            r = await asyncio.to_thread(download_probe, ip, "speed.cloudflare.com", nbytes, timeout)
        return {"ip": ip, **r}

    return await asyncio.gather(*(worker(i) for i in ips))


# ---------------- 主流程 ----------------

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", choices=["tcp", "full"], default="full")
    ap.add_argument("--subnets", type=int, default=200, help="抽多少个 /24")
    ap.add_argument("--tails", type=int, default=2, help="每个 /24 取几个尾号")
    ap.add_argument("--top", type=int, default=24, help="进入下载测速的候选数")
    ap.add_argument("--keep", type=int, default=15, help="最终保留条数")
    ap.add_argument("--timeout", type=float, default=0.9, help="TCP 单轮超时(秒)")
    ap.add_argument("--rounds", type=int, default=3, help="TCP 轮数")
    ap.add_argument("--concurrency", type=int, default=80)
    ap.add_argument("--bytes", type=int, default=6_000_000, help="下载测速字节数")
    ap.add_argument("--dl-timeout", type=float, default=10.0)
    ap.add_argument("--region", default="jiaxing")
    ap.add_argument("--isp", default="")
    ap.add_argument("--out", default="result.json")
    ap.add_argument("--seed", type=int, default=None)
    args = ap.parse_args()

    started = datetime.now(timezone.utc)
    segs, seg_src = fetch_segments()
    targets = build_targets(segs, args.subnets, args.tails, args.seed)
    print(f"官方段来源: {seg_src}  段数: {len(segs)}  候选: {len(targets)}", file=sys.stderr)

    t_start = time.perf_counter()
    tcp = asyncio.run(run_tcp(targets, args.timeout, args.rounds, args.concurrency))
    alive = [r for r in tcp if r["ok"] > 0]
    alive.sort(key=lambda r: (r["loss"], r["avg"]))
    print(f"可达 {len(alive)}/{len(targets)}，耗时 {time.perf_counter()-t_start:.1f}s", file=sys.stderr)

    final = []
    if args.mode == "full" and alive:
        pool = alive[: args.top]
        dl = asyncio.run(run_download([r["ip"] for r in pool], concurrency=8,
                                      nbytes=args.bytes, timeout=args.dl_timeout))
        dmap = {d["ip"]: d for d in dl}
        for r in pool:
            d = dmap.get(r["ip"], {})
            final.append({**r, "mbps": d.get("mbps"), "tls_ms": d.get("tls_ms")})
        # 有速度的按速度排，没测出速度的按延迟排在后面
        final.sort(key=lambda x: (x.get("mbps") is None, -(x.get("mbps") or 0), x["avg"]))
    else:
        final = alive[: args.keep]

    result = {
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "elapsed_sec": round(time.perf_counter() - t_start, 1),
        "region": args.region,
        "isp": args.isp,
        "origin_host": socket.gethostname(),
        "mode": args.mode,
        "segments_source": seg_src,
        "candidates": len(targets),
        "alive": len(alive),
        "best": final[: args.keep],
    }

    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)

    print(f"\n结果已写入 {args.out}", file=sys.stderr)
    print(f"{'IP':<18}{'丢包':>6}{'平均ms':>9}{'Mbps':>9}")
    for r in result["best"]:
        print(f"{r['ip']:<18}{str(r['loss']):>6}{str(r['avg']):>9}{str(r.get('mbps') or '-'):>9}")


if __name__ == "__main__":
    main()