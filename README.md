# Cloudflare 边缘 IP 优选（通用版）

![ip.txt 最后测速](https://img.shields.io/github/last-commit/such757/cf-ip-jiaxing?label=ip.txt%20%E6%9C%80%E5%90%8E%E6%B5%8B%E9%80%9F&color=22c55e)

自动实测、自动更新、**按机房分组**的 Cloudflare 边缘 IP 候选池。不绑定任何一家运营商，电信 / 联通 / 移动 / 海外线路都能用。

<!-- STATUS:START -->
> 自动生成，请勿手工编辑此区块。

✅ **最近一次测速**：2026-12-12 09:59 UTC（北京时间 17:59）　·　每 6 小时自动重测一次（北京时间 08:23 / 14:23 / 20:23 / 02:23）

| 项目 | 值 |
|---|---|
| 实测地点 | Hong Kong |
| 运营商 | AS13335 Cloudflare, Inc. |
| 最近更新 | 2026-12-12T09:59:03Z |
| 测速模式 | full |
| 候选 / 可达 | 240 / 167 |
| 输出条数 | 16 |
| 机房筛选 | 未筛选（全球） |
| 机房分布 | FAIL 88、SIN 46、HKG 28、NRT 2、DUB 1、ICN 1、MRS 1 |

**按机房分组的候选池**（按你自己实际落地的机房取，剩下的交给客户端 url-test）

| 机房 | 条数 | 文件 |
|---|---|---|
| `SIN` | 10 | `ip/SIN.txt` |
| `UNKNOWN` | 10 | `ip/UNKNOWN.txt` |
| `HKG` | 10 | `ip/HKG.txt` |
| `NRT` | 2 | `ip/NRT.txt` |
| `ICN` | 1 | `ip/ICN.txt` |
| `MRS` | 1 | `ip/MRS.txt` |
| `DUB` | 1 | `ip/DUB.txt` |

**延迟与速度 Top 10**

| # | IP | 机房 | 丢包 | 平均延迟 | 下载 |
|---|---|---|---|---|---|
| 1 | `104.22.33.1` | - | 0.0% | 1.4 ms | 12.64 Mbps |
| 2 | `172.64.183.200` | - | 0.0% | 1.3 ms | 9.25 Mbps |
| 3 | `104.19.140.200` | - | 0.0% | 1.3 ms | 8.37 Mbps |
| 4 | `162.158.114.200` | - | 0.0% | 1.3 ms | 5.24 Mbps |
| 5 | `104.19.140.1` | SIN | 0.0% | 1.3 ms | 4.42 Mbps |
| 6 | `108.162.222.1` | SIN | 0.0% | 1.4 ms | 3.25 Mbps |
| 7 | `108.162.222.200` | - | 0.0% | 1.1 ms | 3.21 Mbps |
| 8 | `172.67.59.200` | - | 0.0% | 1.3 ms | 2.91 Mbps |
| 9 | `104.24.254.1` | SIN | 0.0% | 1.2 ms | 2.76 Mbps |
| 10 | `104.25.116.1` | SIN | 0.0% | 2.5 ms | 2.64 Mbps |

订阅地址（纯 IP 列表）：
`https://raw.githubusercontent.com/<owner>/<repo>/main/ip.txt`
<!-- STATUS:END -->


---

## 先讲清楚一件事：为什么没有"全球通用最优 IP"

选 Cloudflare 优选 IP 时最常见的误解，是以为存在一份"对所有人都最快"的列表。不存在。

`104.x` / `172.67.x` / `162.159.x` 这些地址是 **anycast**——同一个 IP 在全球 300+ 个机房同时宣告。你连它落到哪个机房（`colo`），取决于**你所在的网络到 Cloudflare 的 BGP 路径**，跟 IP 本身无关。

同一批 IP，实测差异：

| 测速点 | 落点机房 |
|---|---|
| 美国洛杉矶（GitHub runner） | LAX 205 条、SEA 2 条，亚洲 0 |
| 浙江嘉兴（移动） | NRT 187 条、HKG 29 条、SIN 4 条 |

**同一个 IP，在美国测落洛杉矶，在嘉兴测落东京。** 所以任何"全局最优"列表都是伪命题，真正的最优只能由你所在网络里的测量点给出。

本仓库的定位因此是：**产出一份带机房标注的候选池，把最后一次筛选交给你的客户端在本地做。**

---

## 怎么用

### 三个产物，按场景选

| 文件 | 内容 | 适合谁 |
|---|---|---|
| `ip.txt` | 本次实测综合最优（含速度排序） | 图省事，直接丢给客户端 |
| `ip-asia.txt` | 只含亚洲机房（HKG/NRT/KIX/ICN/TPE/SIN/KHH/BKK…） | 中国大陆用户，跨境链路通常落东京或香港 |
| `ip/<COLO>.txt` | 按机房分组，每组十余条 | 知道自己落哪个机房，想精准取一组做 url-test |

```
https://raw.githubusercontent.com/such757/cf-ip-jiaxing/main/ip.txt
https://raw.githubusercontent.com/such757/cf-ip-jiaxing/main/ip-asia.txt
https://raw.githubusercontent.com/such757/cf-ip-jiaxing/main/ip/HKG.txt
https://raw.githubusercontent.com/such757/cf-ip-jiaxing/main/ip/NRT.txt
```

国内直连 `raw.githubusercontent.com` 不稳，可套 jsDelivr：

```
https://cdn.jsdelivr.net/gh/such757/cf-ip-jiaxing@main/ip-asia.txt
```

### 客户端二次筛选（关键一步）

不要把 `ip.txt` 直接写死成单个节点。正确做法是让客户端在一组 IP 里跑 `url-test`，它测的才是**你这条线**的真实速度：

```yaml
proxy-groups:
  - name: CF-Auto
    type: url-test
    url: https://www.gstatic.com/generate_204
    interval: 300
    tolerance: 50
    proxies: [CF-01, CF-02, CF-03, CF-04, CF-05]
```

`interval` 300 秒、`tolerance` 50ms，避免节点来回抖动。

### 想让它变成"对你最优"

GitHub runner 在洛杉矶，测出来的机房必然是美国的。如果你要自己线路的排序，在**自己的网络里**跑一次即可，两个脚本都走同一套 `data/latest.json → ip.txt` 管道：

```sh
# 软路由 / Linux
python3 scripts/cfbench.py --subnets 240 --tails 2 --top 24 --keep 18 \
  --colo-allow "" --pool-per-colo 12 --out data/latest.json
python3 scripts/build.py --latest data/latest.json --ip ip.txt --readme README.md
```

```powershell
# Windows
python scripts\cfbench.py --subnets 240 --tails 2 --top 24 --keep 18 --pool-per-colo 12 --out data\latest.json
python scripts\build.py --latest data\latest.json --ip ip.txt --readme README.md
```

跑完看 `data/latest.json` 里的 `origin_info`（自动探测你的出口 IP / ASN / 城市）和 `colo_dist`（你这条线实际落到哪些机房）。

> 注意：跑测速时**别开全局代理 / TUN**。如果流量被透明代理接走，你测到的是代理节点的质量，不是自己宽带的质量——表现为机房跟着节点跳动、带宽被卡在节点上限。

---

## 测速逻辑

三级，先粗筛再精测：

1. **候选池**：拉 Cloudflare 官方 `ips-v4` 段，随机抽 N 个 `/24`，每个取若干尾号（`.1` `.200` `.100` …），组成几百个候选。
2. **TCP 443 握手**：每 IP 测 3 轮，统计丢包与 RTT。80 并发，几百个 IP 十几秒。
3. **机房探测**：对每个可达 IP 请求 `/cdn-cgi/trace` 读 `colo=`，拿到实际落点，并按机房分组。
4. **TLS + 下载**：取延迟最好的一批，用正确 SNI（`speed.cloudflare.com`）直连拉 4MB，算 Mbps。

排序刻意偏向"能跑满带宽"，因为优选 IP 的实际用途是承载流量，纯最低延迟的 IP 经常带宽很差。

机房白名单可随时指定：

```sh
python3 scripts/cfbench.py --colo-allow "HKG,NRT,KIX,ICN,TPE,SIN" --out result.json
```

留空 = 全机房分池输出（默认，通用模式）。

---

## 自动化

- 每 6 小时：`such757/pp` 的 `trigger-cf-ip-bench` 调 API 触发本仓库 `publish.yml`（本仓库自带 `schedule`，但 GitHub 对低频 cron 的注册不稳定，故用外部触发兜底）。
- `publish.yml` 跑完自动提交 `ip.txt` / `ip-asia.txt` / `ip/<COLO>.txt` / `README.md` / `data/latest.json`。
- `cfnext-check`：每次 bench 完成后校验订阅是否已跟上最新 IP。
- 手动触发：仓库页 → **Actions** → `bench-and-publish` → **Run workflow**，可临时改 `subnets` / `top` / `keep` / `colo`。

---

## 用这些 IP 时的两个坑

1. **Host / SNI 必须对**。优选 IP 只是把连接引到某个 CF 边缘节点，TLS 的 SNI 和 HTTP 的 Host 仍要是你的节点域名，否则 CF 回 400 或落到错误路由。
2. **IP 会漂**。CF 的边缘调度一直在变，今天最优的 IP 一周后可能变差。静态列表寿命通常只有几天，这也是必须定时实测的原因。

---

## 目录

```
.github/workflows/publish.yml   每 6h 自动测速 + 生成产物 + 提交
.github/workflows/report-cfnext.yml  bench 完成后校验订阅跟随情况
.github/workflows/probe.yml     GitHub cron 注册状态的哨兵
scripts/cfbench.py              测速核心（纯标准库）：TCP / colo / 下载
scripts/build.py                由 latest.json 生成 ip.txt / ip-asia.txt / ip/<COLO>.txt / README
data/latest.json                最近一次实测明细（含 colo_dist、pools、origin_info）
ip.txt                          综合最优
ip-asia.txt                     亚洲机房汇总
ip/<COLO>.txt                   按机房分组
```

---

## PAT 权限

如果用外部方式推结果，fine-grained token 只授权这一个仓库，权限勾 **Contents: Read and write**。不要用 classic token 的全仓库写权限。