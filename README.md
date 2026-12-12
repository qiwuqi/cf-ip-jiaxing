# Cloudflare 边缘 IP 优选（通用版）

![ip.txt 最后测速](https://img.shields.io/github/last-commit/such757/cf-ip-pool?label=ip.txt%20%E6%9C%80%E5%90%8E%E6%B5%8B%E9%80%9F&color=22c55e)

自动实测、自动更新、**按机房分组**的 Cloudflare 边缘 IP 候选池。不绑定任何一家运营商，电信 / 联通 / 移动 / 海外线路都能用。

> 📘 **[Cloudflare 部署详细说明](docs/cloudflare-deploy.md)** —— Pages / Workers 从零部署，含 KV 绑定、构建命令、报错对照表
> 🧪 **[cf-edge-probe Worker](worker/)** —— 在你自己的落地机房里实测，解决「GitHub runner 拿不到亚洲机房」的问题
> 📥 订阅：`https://raw.githubusercontent.com/such757/cf-ip-pool/main/ip.txt`

<!-- STATUS:START -->
> 自动生成，请勿手工编辑此区块。

✅ **最近一次测速**：2026-12-12 18:13（北京时间）　·　每 6 小时自动重测（北京时间 01:20 / 07:20 / 13:20 / 19:20）

| 项目 | 值 |
|---|---|
| 实测地点 | Boydton |
| 运营商 | AS8075 Microsoft Corporation |
| 最近更新 | 2026-12-12 18:13（北京时间） |
| 测速模式 | full |
| 候选 / 可达 | 720 / 327 |
| 输出条数 | 240 |
| 机房筛选 | 未筛选（全球） |
| 机房分布 | IAD 297、FAIL 30 |

**按机房分组的候选池**（按你自己实际落地的机房取，剩下的交给客户端 url-test）

| 机房 | 条数 | 文件 |
|---|---|---|
| `UNKNOWN` | 12 | `ip/UNKNOWN.txt` |
| `IAD` | 12 | `ip/IAD.txt` |

**延迟与速度 Top 10**

| # | IP | 机房 | 丢包 | 平均延迟 | 下载 |
|---|---|---|---|---|---|
| 1 | `172.66.137.1` | IAD | 0.0% | 8.1 ms | 1034.14 Mbps |
| 2 | `104.17.3.200` | IAD | 0.0% | 6.3 ms | 1025.72 Mbps |
| 3 | `172.66.150.200` | IAD | 0.0% | 6.4 ms | 1010.64 Mbps |
| 4 | `104.27.118.200` | IAD | 0.0% | 10.0 ms | 1007.31 Mbps |
| 5 | `104.19.89.200` | IAD | 0.0% | 8.9 ms | 1005.77 Mbps |
| 6 | `104.21.29.1` | IAD | 0.0% | 8.2 ms | 999.35 Mbps |
| 7 | `104.25.64.200` | IAD | 0.0% | 8.5 ms | 990.41 Mbps |
| 8 | `104.25.222.200` | IAD | 0.0% | 6.3 ms | 986.56 Mbps |
| 9 | `104.26.10.100` | IAD | 0.0% | 8.4 ms | 986.53 Mbps |
| 10 | `104.18.84.200` | IAD | 0.0% | 9.9 ms | 985.05 Mbps |

订阅地址（纯 IP 列表）：
`https://raw.githubusercontent.com/such757/cf-ip-pool/main/ip.txt`
<!-- STATUS:END -->







---

## 先讲清楚一件事：为什么没有"全球通用最优 IP"

选 Cloudflare 优选 IP 时最常见的误解，是以为存在一份"对所有人都最快"的列表。不存在。

`104.x` / `172.67.x` / `162.159.x` 这些地址是 **anycast**——同一个 IP 在全球 300+ 个机房同时宣告。你连它落到哪个机房（`colo`），取决于**你所在的网络到 Cloudflare 的 BGP 路径**，跟 IP 本身无关。

同一批 IP，实测差异：

| 测速点 | 落点机房 |
|---|---|
| 美国洛杉矶（GitHub runner） | LAX 205 条、SEA 2 条，亚洲 0 |
| 中国大陆（移动线路） | NRT 187 条、HKG 29 条、SIN 4 条 |

**同一个 IP，在美国测落洛杉矶，在国内测落东京。** 所以任何"全局最优"列表都是伪命题，真正的最优只能由你所在网络里的测量点给出。

本仓库的定位因此是：**产出一份带机房标注的候选池，把最后一次筛选交给你的客户端在本地做。**

---

## 怎么用

### 三个产物，按场景选

| 文件 | 内容 | 适合谁 |
|---|---|---|
| `ip.txt` | 本次实测综合最优（含速度排序） | 图省事，直接丢给客户端 |
| `ip-asia.txt` | 只含亚洲机房（HKG/NRT/KIX/ICN/TPE/SIN/KHH/BKK…）；**只有测速点落在亚洲时才会生成**，欧美 runner 跑出来是空文件（404） | 亚洲测速点产出的结果 |
| `ip/<COLO>.txt` | 按机房分组，每组十余条 | 知道自己落哪个机房，想精准取一组做 url-test |

```
https://raw.githubusercontent.com/such757/cf-ip-pool/main/ip.txt
https://raw.githubusercontent.com/such757/cf-ip-pool/main/ip-asia.txt
https://raw.githubusercontent.com/such757/cf-ip-pool/main/ip/HKG.txt
https://raw.githubusercontent.com/such757/cf-ip-pool/main/ip/NRT.txt
```

国内直连 `raw.githubusercontent.com` 不稳，可套 jsDelivr：

```
https://cdn.jsdelivr.net/gh/such757/cf-ip-pool@main/ip-asia.txt
```

### 客户端二次筛选（关键一步）

不要把 `ip.txt` 直接写死成单个节点。正确做法是让客户端在一组 IP 里跑 `url-test`，它测的才是**你这条线**的真实速度。

`ip.txt` 现在有 240 条，全塞进客户端会让 url-test 一次测 240 个、很重。建议随机抽 20–40 个建组：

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

GitHub 托管 runner 跑在欧美云机房（本轮实测是 Azure 美国 Des Moines），测出来的机房必然是那边的，所以 `ip.txt` 里那份"速度排序"是**机房视角**，不是你的视角。如果你要自己线路的排序，在**自己的网络里**跑一次即可，两个脚本都走同一套 `data/latest.json → ip.txt` 管道：

```sh
# 软路由 / Linux
python3 scripts/cfbench.py --subnets 240 --tails 3 --top 240 --keep 240 \
  --colo-allow "" --pool-per-colo 12 --out data/latest.json
python3 scripts/build.py --latest data/latest.json --ip ip.txt --readme README.md
```

```powershell
# Windows
python scripts\cfbench.py --subnets 240 --tails 3 --top 240 --keep 240 --pool-per-colo 12 --out data\latest.json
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

---

## 想要「亚洲专属、按运营商分池」

GitHub 托管 runner 在欧美云机房，测出来的 colo 永远是 `IAD` / `MSP` 这类，`ip-asia.txt` 不会生成。这是物理限制，不是配置问题。

要拿到真正属于亚洲机房的池子，用仓库里的 Worker：`cf-edge-probe` 在**访客自己落地的那个机房**执行探测，`request.cf.colo` 同时告诉它是哪个机房，于是每个机房各攒一份池子。

- 代码：[`worker/`](worker/)　·　说明：[`worker/README.md`](worker/README.md)
- 部署文档：[`docs/cloudflare-deploy.md`](docs/cloudflare-deploy.md)

接口一眼看懂：

```
GET https://<你的域名>/          你的 colo / ASN
GET https://<你的域名>/probe     测一块（40 个，免费版子请求上限内）
GET https://<你的域名>/pool?n=40 当前机房实测池，一行一个 IP
```