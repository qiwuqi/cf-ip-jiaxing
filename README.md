# cf-ip-jiaxing

![ip.txt 最后测速](https://img.shields.io/github/last-commit/such757/cf-ip-jiaxing?label=ip.txt%20%E6%9C%80%E5%90%8E%E6%B5%8B%E9%80%9F&color=22c55e)

面向**嘉兴移动**宽带的 Cloudflare 边缘 IP 优选，自动实测、自动更新、仓库直接当订阅源。

`ip.txt` 就是最新结果，一行一个 IP，可直接喂给客户端 / CFNext 的自定义优选。

<!-- STATUS:START -->
> 自动生成，请勿手工编辑此区块。

✅ **最近一次测速**：2026-12-12 09:51 UTC（北京时间 17:51）　·　每 6 小时自动重测一次（北京时间 08:23 / 14:23 / 20:23 / 02:23）

| 项目 | 值 |
|---|---|
| 实测地点 | github-actions |
| 运营商 | GitHub runner |
| 最近更新 | 2026-12-12T09:51:32Z |
| 测速模式 | full |
| 候选 / 可达 | 480 / 226 |
| 输出条数 | 18 |
| 机房筛选 | ⚠️ 指定 BKK/CGK/HKG/ICN/KHH/KIX/MNL/NRT/SIN/TPE，但本次 0 命中，已回退全球结果 |
| 机房分布 | LAX 205、FAIL 19、SEA 2 |

**延迟与速度 Top 10**

| # | IP | 机房 | 丢包 | 平均延迟 | 下载 |
|---|---|---|---|---|---|
| 1 | `162.159.1.200` | LAX | 0.0% | 9.9 ms | 607.34 Mbps |
| 2 | `172.64.50.200` | LAX | 0.0% | 9.6 ms | 600.58 Mbps |
| 3 | `104.25.171.200` | LAX | 0.0% | 9.2 ms | 593.23 Mbps |
| 4 | `104.24.244.200` | LAX | 0.0% | 9.7 ms | 593.15 Mbps |
| 5 | `104.16.200.1` | LAX | 0.0% | 9.7 ms | 590.32 Mbps |
| 6 | `104.24.2.200` | LAX | 0.0% | 9.7 ms | 588.26 Mbps |
| 7 | `104.25.132.1` | LAX | 0.0% | 9.7 ms | 586.36 Mbps |
| 8 | `104.17.49.200` | LAX | 0.0% | 9.9 ms | 586.12 Mbps |
| 9 | `104.19.209.1` | LAX | 0.0% | 9.7 ms | 583.06 Mbps |
| 10 | `104.18.101.1` | LAX | 0.0% | 9.9 ms | 578.23 Mbps |

订阅地址（纯 IP 列表）：
`https://raw.githubusercontent.com/such757/cf-ip-jiaxing/main/ip.txt`
<!-- STATUS:END -->









---

## 数据来源与局限（必读）

现在这套是**全自动**的：GitHub Actions 每 6 小时自己测速、自己生成 `ip.txt`、自己提交回仓库，不需要你开机、不需要 PAT。

但要说清楚一件事：**runner 在 GitHub 机房（美西 / 欧洲），不在嘉兴。**

| 它测到的是 | 它测不到的是 |
|---|---|
| 哪些 CF 边缘 IP 真的活着（443 可达） | 中国移动出口到 CF 的跨境链路质量 |
| 机房视角下的握手延迟与下载带宽 | 你家宽带尖峰时段的丢包与抖动 |

所以 `ip.txt` 的正确用法是**当候选池**，不是当"终极答案"：让客户端（mihomo / OpenClash 的 `url-test`、`fallback`、`load-balance`）在这十几条 IP 上做第二轮本地筛选，它测的才是你这条线的真实速度。

如果你想让服务器直接吐出"嘉兴实测"的排序，把 `local/bench-jiaxing.ps1` 或 `local/router-install.sh` 挂到本机/软路由上定时跑即可——两者都走同一套 `data/latest.json → ip.txt` 管道，谁最后写入谁生效。

---

## 测速逻辑

分两级，先粗筛再精测：

1. **候选池**：拉 Cloudflare 官方 `ips-v4` 段，随机抽 N 个 `/24`，每个取若干常见尾号（`.1` `.200` `.100` …），组成几百个候选。
2. **TCP 443 握手**：每个 IP 测 3 轮，统计丢包与平均/最小 RTT。约 80 并发，几百个 IP 十几秒跑完。
3. **TLS + 下载**：取延迟最好的一批，用正确的 SNI（`speed.cloudflare.com`）直连该 IP 拉 6MB，算出 Mbps。
4. **排序**：先按有没有测出速度，再按速度降序，最后按延迟；输出前 10~15 个。

排序刻意偏向"能跑满带宽"，因为优选 IP 的实际用途是承载流量，纯最低延迟的 IP 经常带宽很差。

---

## 默认：什么都不用部署

推上去之后 Actions 会按 cron 自己跑。想立刻拿到第一份数据：仓库页 → **Actions** → `bench-and-publish` → **Run workflow**。

## 可选：本机 / 软路由实测（想按自己线路排序时）

### 方式 A：软路由（7×24 开机）

在你的 iStoreOS 上执行（把仓库里的 `scripts` 和 `local` 传上去）：

```sh
# 在电脑上
scp -r scripts local root@192.168.100.1:/tmp/cf-ip-src

# 登录软路由
ssh root@192.168.100.1
sh /tmp/cf-ip-src/local/router-install.sh
```

脚本会自动：装 `python3-light`/`python3-openssl` → 部署到 `/root/cf-ip` → 问你要仓库名和 PAT → 立刻跑一次 → 装 cron 每 2 小时跑一次。

日志：`tail -f /root/cf-ip/data/bench.log`

### 方式 B：Windows 本机

```powershell
cd local
copy config.example.json config.json
notepad config.json      # 填 repo / token / isp
pwsh -File bench-jiaxing.ps1
```

跑到计划任务里（每 2 小时）：

```powershell
$act = New-ScheduledTaskAction -Execute 'pwsh.exe' `
  -Argument '-NoProfile -File "C:\path\to\local\bench-jiaxing.ps1"'
$trg = New-ScheduledTaskTrigger -Once -At (Get-Date) -RepetitionInterval (New-TimeSpan -Hours 2)
Register-ScheduledTask -TaskName 'CF-IP-Jiaxing' -Action $act -Trigger $trg -RunLevel Highest
```

注意：**跑测速时别开全局代理**。脚本用 TCP 直连，本身不走系统代理，但如果你开了 TUN/全局模式，路由会被劫持，测出来的是节点质量而不是你宽带的质量。

### 方式 C：手动跑一次

```sh
python3 scripts/cfbench.py --subnets 200 --top 16 --keep 12 --out result.json
GITHUB_TOKEN=xxx GITHUB_REPO=qiwuqi/cf-ip-jiaxing python3 scripts/publish.py result.json
```

---

## PAT 权限

fine-grained token，只授权这一个仓库，权限勾 **Contents: Read and write**。不要用 classic token 的全仓库写权限。

token 只存在本地 `config.json` / 软路由 `config.env`，不进仓库（已在 `.gitignore`）。

---

## 订阅地址

```
https://raw.githubusercontent.com/qiwuqi/cf-ip-jiaxing/main/ip.txt
```

国内直连 raw.githubusercontent.com 经常不稳，建议自己套一层（Cloudflare Worker 反代、或 jsDelivr）：

```
https://cdn.jsdelivr.net/gh/qiwuqi/cf-ip-jiaxing@main/ip.txt
```

---

## 用这些 IP 时的两个坑

1. **Host / SNI 必须对**。优选 IP 只是把连接引到某个 CF 边缘节点，TLS 握手时的 SNI 和 HTTP 的 Host 仍然要是你节点域名，否则 CF 会回 400 或落到错误的路由。
2. **IP 会漂**。CF 的边缘调度一直在变，今天最优的 IP 一周后可能变差。这也是必须做定时实测的原因——静态列表的寿命通常只有几天。

---

## 目录

```
.github/workflows/publish.yml   每 6h 自动测速 + 生成 ip.txt + 提交（主链路）
.github/workflows/verify.yml    每 6h 剔除死 IP
scripts/cfbench.py              测速核心（纯标准库）
scripts/publish.py              结果推回 GitHub
scripts/build.py                由 latest.json 生成 ip.txt 与 README 状态块
scripts/verify.py               存活性校验
local/bench-jiaxing.ps1         Windows 一键：测速 + 推送
local/router-install.sh         iStoreOS 部署 + cron
data/latest.json                最近一次实测明细
ip.txt                          订阅源
```
