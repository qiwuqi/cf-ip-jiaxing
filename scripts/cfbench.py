#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
cfbench.py —— Cloudflare 边缘 IP 实测优选（纯标准库，无第三方依赖）

三级测速：
  1) TCP 443 握手延迟（多轮，统计 min/avg/丢包）
  2) 机房（colo）探测：请求 /cdn-cgi/trace 读出实际响应机房
  3) 对延迟最好的一批做 TLS + HTTP 下载测速（SNI=speed.cloudflare.com）

用法：
  python3 cfbench.py --subnets 200 --tails 2 --top 30 --out result.json
  python3 cfbench.py --mode tcp          # 只测延迟，快
  python3 cfbench.py --colo-allow HKG,NRT,KIX,ICN,TPE,SIN   # 只要亚洲机房

注意：colo 由「测速机所在网络的 BGP 路径」决定，跟 IP 本身无关 ——
      同一个 IP，从不同城市连过去可能落到不同机房。所以 --colo-allow
      筛出来的"亚洲机房"只对当前这台测速机成立。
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
from collections import Counter
from datetime import datetime, timedelta, timezone

CST = timezone(timedelta(hours=8))

DEFAULT_SEGMENTS = [
    "104.16.0.0/13", "104.24.0.0/14", "172.64.0.0/13", "162.158.0.0/15",
    "188.114.96.0/20", "190.93.240.0/20", "198.41.128.0/17", "197.234.240.0/22",
]

TAILS = [1, 200, 100, 50, 250, 10, 2, 150, 3, 4, 5, 6, 7, 8, 9]

# 亚洲主要机房的 colo 代码（Cloudflare 用 IATA 机场码）
ASIA_COLOS = {
    "HKG", "NRT", "KIX", "ICN", "TPE", "SIN", "KHH",
    "BKK", "MNL", "CGK", "SGN", "HAN", "DEL", "BOM", "KUL", "CCU",
}


def detect_origin(timeout=8):
    """探测测速机自己的出口信息（IP / ASN / 地区），让产物自带"这是从哪测的"标签。"""
    try:
        req = urllib.request.Request(
            "https://ipinfo.io/json",
            headers={"User-Agent": "cfbench/1.0"},
        )
        d = json.loads(urllib.request.urlopen(req, timeout=timeout).read().decode())
        return {
            "ip": d.get("ip"),
            "org": d.get("org"),
            "asn": (d.get("org") or "").split(" ")[0] or None,
            "city": d.get("city"),
            "region": d.get("region"),
            "country": d.get("country"),
        }
    except Exception:
        return {}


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


# ---------------- 第二级：机房（colo）探测 ----------------

def colo_probe(ip, host="speed.cloudflare.com", timeout=6.0):
    """连上指定 IP，请求 /cdn-cgi/trace 读出响应机房。返回 (colo, ms)。"""
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    t0 = time.perf_counter()
    buf = b""
    try:
        with socket.create_connection((ip, 443), timeout=timeout) as sock:
            with ctx.wrap_socket(sock, server_hostname=host) as ss:
                req = (
                    "GET /cdn-cgi/trace HTTP/1.1\r\n"
                    f"Host: {host}\r\n"
                    "User-Agent: cfbench/1.0\r\n"
                    "Accept: */*\r\n"
                    "Connection: close\r\n\r\n"
                )
                ss.sendall(req.encode())
                while len(buf) < 8192:
                    chunk = ss.recv(4096)
                    if not chunk:
                        break
                    buf += chunk
    except Exception:
        return (None, None)
    ms = round((time.perf_counter() - t0) * 1000.0, 1)
    txt = buf.decode("utf-8", "ignore")
    for line in txt.splitlines():
        line = line.strip()
        if line.startswith("colo="):
            return (line[5:].strip(), ms)
    return (None, ms)


async def run_colo(ips, concurrency=24, timeout=6.0):
    sem = asyncio.Semaphore(concurrency)

    async def worker(ip):
        async with sem:
            colo, ms = await asyncio.to_thread(colo_probe, ip, "speed.cloudflare.com", timeout)
        return {"ip": ip, "colo": colo, "colo_ms": ms}

    return await asyncio.gather(*(worker(i) for i in ips))


# ---------------- 第三级：TLS + 下载 ----------------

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
    ap.add_argument("--region", default="auto")
    ap.add_argument("--isp", default="")
    ap.add_argument("--label", default="", help="测速点标签，留空则用探测到的 ASN")
    ap.add_argument("--colo-allow", default="", help="只保留这些机房（逗号分隔），留空=不筛")
    ap.add_argument("--colo-top", type=int, default=0, help="对延迟最好的 N 个探测机房，0=全部可达")
    ap.add_argument("--pool-per-colo", type=int, default=12, help="每个机房输出多少条候选")
    ap.add_argument("--out", default="result.json")
    ap.add_argument("--seed", type=int, default=None)
    args = ap.parse_args()

    started = datetime.now(timezone.utc)
    origin = detect_origin()
    region = args.region if (args.region and args.region != "auto") else (
        origin.get("city") or origin.get("region") or "unknown")
    isp = args.isp or origin.get("org") or ""
    label = args.label or origin.get("asn") or "default"
    print(f"测速点: {label} | {isp} | {region} | {origin.get('ip')}", file=sys.stderr)
    segs, seg_src = fetch_segments()
    targets = build_targets(segs, args.subnets, args.tails, args.seed)
    print(f"官方段来源: {seg_src}  段数: {len(segs)}  候选: {len(targets)}", file=sys.stderr)

    t_start = time.perf_counter()
    tcp = asyncio.run(run_tcp(targets, args.timeout, args.rounds, args.concurrency))
    alive = [r for r in tcp if r["ok"] > 0]
    alive.sort(key=lambda r: (r["loss"], r["avg"]))
    print(f"可达 {len(alive)}/{len(targets)}，耗时 {time.perf_counter()-t_start:.1f}s", file=sys.stderr)

    # ---- 机房探测 ----
    colo_dist = {}
    if alive:
        pool = alive if args.colo_top <= 0 else alive[: args.colo_top]
        print(f"探测机房: {len(pool)} 个候选", file=sys.stderr)
        cr = asyncio.run(run_colo([r["ip"] for r in pool]))
        cmap = {c["ip"]: c for c in cr}
        for r in pool:
            c = cmap.get(r["ip"]) or {}
            r["colo"] = c.get("colo")
            r["colo_ms"] = c.get("colo_ms")
        colo_dist = dict(Counter((c.get("colo") or "FAIL") for c in cr).most_common())
        print(f"机房分布: {colo_dist}", file=sys.stderr)

    # ---- 机房过滤 ----
    allow = {s.strip().upper() for s in args.colo_allow.split(",") if s.strip()}
    colo_fallback = False
    if allow and alive:
        matched = [r for r in alive if (r.get("colo") or "") in allow]
        print(f"机房筛选 {sorted(allow)} → 命中 {len(matched)}/{len(alive)}", file=sys.stderr)
        if matched:
            alive = matched
        else:
            colo_fallback = True
            print("⚠ 没有命中任何指定机房，回退到全球结果", file=sys.stderr)

    # 排序依据：优先用机房探测的真实往返时间。
    # TCP 握手在透明代理/网关劫持下会被本地接管成 1ms 级，不能用于排序。
    if any(r.get("colo_ms") for r in alive):
        alive.sort(key=lambda r: (r["loss"], r.get("colo_ms") or 9999))
    else:
        alive.sort(key=lambda r: (r["loss"], r["avg"]))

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

    # 按机房分组的候选池：客户端从自己实际落地的那个机房取 IP，
    # 再用 url-test 在本地选最快 —— 这一步才是真正"按运营商"的筛选。
    pools = {}
    for r in alive:
        c = r.get("colo") or "UNKNOWN"
        pools.setdefault(c, [])
        if len(pools[c]) < args.pool_per_colo:
            pools[c].append(r["ip"])

    result = {
        "generated_at": datetime.now(CST).strftime("%Y-%m-%dT%H:%M:%S+08:00"),
        "elapsed_sec": round(time.perf_counter() - t_start, 1),
        "label": label,
        "region": region,
        "isp": isp,
        "origin_info": origin,
        "origin_host": socket.gethostname(),
        "mode": args.mode,
        "segments_source": seg_src,
        "candidates": len(targets),
        "alive": len(tcp) - sum(1 for r in tcp if r["ok"] == 0),
        "colo_allow": sorted(allow),
        "colo_dist": colo_dist,
        "colo_fallback": colo_fallback,
        "pools": pools,
        "best": final[: args.keep],
    }

    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)

    print(f"\n结果已写入 {args.out}", file=sys.stderr)
    print(f"{'IP':<18}{'机房':>6}{'丢包':>6}{'平均ms':>9}{'Mbps':>9}")
    for r in result["best"]:
        print(f"{r['ip']:<18}{str(r.get('colo') or '-'):>6}{str(r['loss']):>6}"
              f"{str(r['avg']):>9}{str(r.get('mbps') or '-'):>9}")


if __name__ == "__main__":
    main()