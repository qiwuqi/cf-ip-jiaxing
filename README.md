# cf-ip-jiaxing

面向**嘉兴移动**宽带的 Cloudflare 边缘 IP 优选，自动实测、自动更新、仓库直接当订阅源。

`ip.txt` 就是最新结果，一行一个 IP，可直接喂给客户端 / CFNext 的自定义优选。

<!-- STATUS:START -->
> 还没跑过实测。部署完本地定时任务后，这里会自动出现数据。
<!-- STATUS:END -->


---

## 为什么不能只靠 GitHub Actions

GitHub Actions 的 runner 在微软/亚马逊机房（美国、欧洲）。在那里测出的"最低延迟 IP"，反映的是机房到 Cloudflare 的距离，和你家宽带走的路由完全不是一回事。用它挑 IP，等于用一个跟你无关的网络在做决策。

所以这个仓库的分工是：

| 角色 | 跑在哪 | 干什么 |
|---|---|---|
| 实测端 | 你家网络（软路由 / Windows） | 真测嘉兴移动→CF 边缘的延迟与带宽，把结果推回仓库 |
| Actions `publish` | GitHub | 收到数据后生成 `ip.txt`、刷新状态表、超过 24h 未更新就告警 |
| Actions `verify` | GitHub | 每 6 小时剔除彻底连不上 443 的死 IP（这一步和位置无关，安全） |

真正决定"哪个 IP 对你最快"的，只有实测端。

---

## 测速逻辑

分两级，先粗筛再精测：

1. **候选池**：拉 Cloudflare 官方 `ips-v4` 段，随机抽 N 个 `/24`，每个取若干常见尾号（`.1` `.200` `.100` …），组成几百个候选。
2. **TCP 443 握手**：每个 IP 测 3 轮，统计丢包与平均/最小 RTT。约 80 并发，几百个 IP 十几秒跑完。
3. **TLS + 下载**：取延迟最好的一批，用正确的 SNI（`speed.cloudflare.com`）直连该 IP 拉 6MB，算出 Mbps。
4. **排序**：先按有没有测出速度，再按速度降序，最后按延迟；输出前 10~15 个。

排序刻意偏向"能跑满带宽"，因为优选 IP 的实际用途是承载流量，纯最低延迟的 IP 经常带宽很差。

---

## 部署

### 方式 A：软路由（推荐，7×24 开机）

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
.github/workflows/publish.yml   数据进来后生成 ip.txt / 刷新状态 / 过期告警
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