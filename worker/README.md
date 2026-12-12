# cf-edge-probe

在 Cloudflare 边缘实测优选 IP 的 Worker。**测速点就是访客自己落地的那个机房**，不是美国机房。

## 它解决什么问题

GitHub 托管 runner 永远在欧美，测出来的 colo 只有 `IAD` / `MSP` / `LAX`，对国内线路没有参考价值。

Workers 有个特性正好用得上：**代码在离访客最近的机房执行**。所以：

```
你 → cf-edge-probe → 该机房内的 fetch → 候选 IP
```

测出来的 RTT 是「你的机房 → 候选 IP」的真实往返。`request.cf.colo` 又告诉了我们这是哪个机房，于是每个机房各攒一份池子，互不干扰。

## 接口

| 路由 | 说明 |
|---|---|
| `GET /` | 可视化页面，显示你的 colo / ASN，一键测一轮 |
| `GET /trace` | 纯文本，等价 CF 的 `/cdn-cgi/trace` |
| `GET /pool?n=40` | 返回当前机房已测好的 IP，一行一个；`&format=json` 返回明细 |
| `GET /probe` | 对候选池的一块做实测，结果并入当前机房池子 |
| `GET /stats` | 各机房池子概况 |

参数：

- `/probe?size=40` —— 本次测多少个（上限 40，免费版子请求只有 50 个）
- `/probe?chunk=0` —— 指定测第几块；不传则自动轮转
- `/probe?full=1` —— 一次测 240 个（需要 Paid 计划，免费版会被 50 子请求上限截断）
- `/pool?colo=NRT` —— 手动指定机房（默认取你自己落地的）
- `/pool?n=100` —— 取多少条（上限 240）

## 为什么用 HTTP/80 而不是 HTTPS

Workers 的 `fetch()` 没法指定 SNI。按 IP 直连做 HTTPS，SNI 就等于那个 IP，证书必然不匹配，一定失败。

所以探测走 `http://<ip>/cdn-cgi/trace`：**只要能拿到任何 HTTP 响应（200 或 403 都算），就证明这个 IP 在当前机房是活的**。RTT 也是真实的三次握手 + 首字节时间。

如果想顺带读到候选 IP 自己的 colo，CF 在 `/cdn-cgi/trace` 里会返回 `colo=XXX`，代码会解析并存到 `seenColo` 字段。

## 分块轮转（免费版的关键设计）

免费版每次请求最多 50 个子请求，而候选池有 240 个 IP。做法是：

- 每次 `/probe` 只测 40 个
- 把进度指针 `next` 存进 KV
- 下次访问自动接着测下一块
- 6 轮之后 240 个全覆盖

配合页面上的按钮点几次，或让客户端定时打 `/probe`，池子很快就填满了。已测出的结果在 12 小时内有效，不会重复测。

## 部署

```powershell
npm i -g wrangler
wrangler login

cd worker
wrangler kv namespace create CF_POOL     # 把输出的 id 填进 wrangler.toml
wrangler deploy
```

然后把自定义域名绑上，例如 `cf.8.65577577.xyz`。

详细步骤（含 Dashboard 图形界面方式、KV 绑定、报错对照表）见 [`docs/cloudflare-deploy.md`](../docs/cloudflare-deploy.md)。

## 接到 CFNext

把 `https://<你的域名>/pool?n=40` 当成普通订阅源加进 `preferredDomains` 即可——它返回的就是一行一个 IP。

⚠️ 注意：`preferredIPs` 一旦写非空值，会把 `preferredDomains` 全部清空，两者不要混用。

## 客户端用法

```yaml
proxy-groups:
  - name: CF-Auto
    type: url-test
    url: https://www.gstatic.com/generate_204
    interval: 300
    tolerance: 50
    proxies: [CF-01, CF-02, CF-03, CF-04, CF-05]
```

Worker 给的池子已经按机房里测出的 RTT 排过序，客户端 url-test 再筛一遍就是「你这张网 + 这个机房」的最优解。

## 成本

免费版够用：10 万请求/天、KV 10 万读/1000 写每天。一次 `/probe` 只写 1 次 KV，一天点 40 次才碰到写入上限。

测速等待属于网络 IO，不计入 CPU 时间，所以不会触发 10ms 的 CPU 限制。