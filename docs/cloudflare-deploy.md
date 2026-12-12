# Cloudflare 部署详细说明（Pages / Workers）

这份文档解决两件事：

1. 把 **CFNext**（Pages 项目）重新部署 / 迁移 / 修好
2. 把 **cf-edge-probe**（Worker）从零部署，含 KV 绑定、自定义域名

文末有一张报错对照表，覆盖你之前踩过的两个坑：`未绑定 KV 命名空间`、`检索此数据时出现问题`。

---

## 0. 先选形态：Pages 还是 Worker

| | Pages | Workers |
|---|---|---|
| 定位 | 静态站点 + 单文件后端（`_worker.js`） | 纯后端 / 边缘函数 |
| 入口约定 | 输出目录根部的 `_worker.js` | `main` 指定的 js 文件 |
| 免费额度 | 无限静态请求，Function 调用 10 万次/天 | 10 万请求/天 |
| 合适场景 | CFNext 这种「一个 js 全干完」的面板 | cf-edge-probe 这种纯 API |

**结论**：CFNext 继续用 Pages；cf-edge-probe 用 Worker。两者都能绑自定义域名、都能绑 KV。

⚠️ 一个容易忽略的点：**Pages 不是"上传个 zip 就行"**。Pages 只认构建产物目录里的 `_worker.js`，所以构建命令必须负责把源码/压缩包变成 `输出目录/_worker.js`。这是下面第 4 节的重点。

---

## 1. 前置准备

- Cloudflare 账号已添加你的域名（`8.65577577.xyz` 已经在 CF 里，说明这一步你早就做完了）
- 域名 NS 指向 Cloudflare（生效后 Domains 页面显示 **Active**）
- 记下两个东西，后面反复用：
  - **Account ID**：Dashboard 右侧栏 / `Workers & Pages` 概览页右下角
  - **Zone ID**：域名概览页右下角 API 区

免费额度对本项目完全够用：Worker 10 万请求/天、KV 10 万读/天 / 1000 写/天。

---

## 2. 部署 Worker —— Dashboard 图形界面方式（不装任何工具）

适合第一次部署，或临时改一版。

### 2.1 创建

1. 打开 <https://dash.cloudflare.com> → 左侧 **Workers & Pages**
2. **Create** → 选 **Workers** 标签 → **Create Worker**
3. 名字填 `cf-edge-probe` → **Deploy**
4. 进入 **Edit code**，把编辑器里的示例代码全选删掉，粘贴 `worker/src/index.js` 的全文
5. **Deploy**（右上角）

此时访问 `https://cf-edge-probe.<你的子域>.workers.dev/` 应该能看到一个页面，显示你当前的落地机房。

### 2.2 绑定 KV（必须做，否则 `/pool` `/probe` 会报错）

1. 先在 **Workers & Pages → KV** 里 **Create a namespace**，名字 `CF_POOL`
2. 回到 Worker → **Settings** → **Bindings** → **Add** → **KV Namespace**
   - Variable name：`CF_POOL`（**必须一字不差**，代码里用的就是这个名字）
   - KV namespace：选刚建的 `CF_POOL`
3. **Save**

### 2.3 环境变量（可选）

`Settings → Variables and Secrets`：

| 名称 | 值 | 说明 |
|---|---|---|
| `CANDIDATES_URL` | `https://raw.githubusercontent.com/such757/cf-ip-pool/main/ip.txt` | 不填则用代码里的默认值 |
| `POOL_TTL_HOURS` | `12` | 池子缓存时长 |

### 2.4 自定义域名

1. Worker → **Settings** → **Domains & Routes** → **Add** → **Custom domain**
2. 填 `cf.yourdomain.com`（或用现有域名的子域，例如 `cf.8.65577577.xyz`）
3. CF 会自动建 CNAME 并签发证书，几十秒生效

> 想用**根域**（`cf-ip.xyz` 这种）也可以，但该域名不能已有 A 记录指向别处。

### 2.5 定时任务

`Settings → Triggers → Cron Triggers → Add`：

```
20 */6 * * *
```

即 UTC 每 6 小时的第 20 分。换算北京时间是 **04:20 / 10:20 / 16:20 / 22:20**。

（cron 里的时间永远是 UTC，这一点改不了，写文档时按 UTC 填、按北京时间解释。）

---

## 3. 部署 Worker —— wrangler CLI 方式（推荐，可版本管理）

### 3.1 安装与登录

```powershell
npm i -g wrangler
wrangler login
```

会弹浏览器授权，点 **Allow** 即可。验证：

```powershell
wrangler whoami
```

### 3.2 建 KV 并拿到 id

```powershell
wrangler kv namespace create CF_POOL
```

输出类似：

```
[[kv_namespaces]]
binding = "CF_POOL"
id = "a1b2c3d4e5f60718293a4b5c6d7e8f90"
```

把 `id` 抄进 `worker/wrangler.toml`。

### 3.3 填好 wrangler.toml

```toml
name = "cf-edge-probe"
main = "src/index.js"
compatibility_date = "2025-06-01"

[[kv_namespaces]]
binding = "CF_POOL"
id = "替换成上一步的 id"

[triggers]
crons = ["20 */6 * * *"]
```

### 3.4 部署

```powershell
cd worker
wrangler deploy
```

输出会给你 `https://cf-edge-probe.<子域>.workers.dev`。

### 3.5 本地调试

```powershell
cd worker
wrangler dev
```

> 本地环境下 `request.cf` 是空的，`/` 页面会显示 `colo: null`，这是正常的，线上才会有值。

### 3.6 看线上日志

```powershell
wrangler tail cf-edge-probe
```

---

## 4. 部署 CFNext（Pages）—— 重点在这一节

你之前遇到的两个报错都出在这里。

### 4.1 关键认知：Pages 只认 `_worker.js`

Pages 的 Functions 模式有固定约定：

| 你要的东西 | Pages 认的路径 |
|---|---|
| 单文件全功能（CFNext 就是） | `输出目录/_worker.js` |
| 多文件路由 | `输出目录/_worker.js` + `_routes.json` |
| 静态站点 | 输出目录里的 `index.html` 等 |

所以**构建命令的职责就是把源码或 zip 变成 `dist/_worker.js`**。两种写法二选一：

**A. 仓库里已有 `cfnext.js` 单文件（推荐）**

```bash
mkdir -p dist && cp cfnext.js dist/_worker.js
```

- Build command：`mkdir -p dist && cp cfnext.js dist/_worker.js`
- Build output directory：`dist`

**B. 上游只给 zip 包（比如从 release 下载）**

```bash
mkdir -p dist && curl -L -o /tmp/c.zip "$CFNEXT_ZIP_URL" && unzip -o /tmp/c.zip -d /tmp/src && cp /tmp/src/*.js dist/_worker.js
```

- Build command：上面一行
- Build output directory：`dist`
- 环境变量加 `CFNEXT_ZIP_URL` 指向 zip 直链

> 如果 zip 里不是单个 js，而是整个站点（含 `index.html`），那就不要用 Functions 模式，改成纯静态：Build command 留空或只做解压，输出目录指向解压后的文件夹。

### 4.2 创建项目

1. **Workers & Pages → Create → Pages → Connect to Git**
2. 选仓库 → 选分支 `main`
3. Framework preset：**None**
4. 按 4.1 填 Build command / Build output directory
5. **Save and Deploy**

第一次构建大概 1–2 分钟。

### 4.3 绑 KV —— 这是「未绑定 KV 命名空间，无法保存管理密码」的根因

CFNext 把管理密码和配置存在 KV 里。**没绑 KV，初始化页就会红字报错**。

1. 项目 → **Settings** → **Bindings** → **Add** → **KV namespace**
2. Variable name：`CFNEXT_KV`（**以 CFNext 源码里的 `env.XXX` 为准**，填错等于没绑）
3. KV namespace：选你要用的那个
4. **Save** → 回 **Deployments** → 最新一条右侧 **⋯ → Retry deployment**

> 绑定变更**不会自动生效**，必须重新部署一次。这点最容易漏。

### 4.4 设置环境变量

`Settings → Variables and Secrets`：

| 名称 | 用途 |
|---|---|
| `ADMIN_PASSWORD` 或面板初始化时填的密码 | 登录用 |
| `UUID` / 自定义路径前缀 | 决定 API 路径（你现在是 `32887051-...`） |

改完环境变量同样要 **Retry deployment**。

### 4.5 自定义域名

`Custom domains → Set up a custom domain` → 填 `8.65577577.xyz`。

因为域名已在 CF，会直接建好 CNAME 并签证书，状态从 `Initializing` 变 `Active` 通常 1–2 分钟。

### 4.6 「检索此数据时出现问题」是什么

这个提示出现在**创建 Pages 项目的表单页**，一般是下面三种之一：

| 现象 | 原因 | 处理 |
|---|---|---|
| 选完仓库、点下一步转圈后报错 | GitHub App 授权没覆盖该仓库 | GitHub → Settings → Applications → Cloudflare Pages → Configure → 勾上该仓库 |
| 报错且仓库列表为空 | 账号下没有可授权的仓库 / 授权过期 | 同上，重新授权 |
| 填了生产分支但报错 | 分支名写错（不是 `main` 或该分支不存在） | 改成实际默认分支名 |

实在不行就绕过 Git 集成，改用 **Direct Upload**：本地构建好 `dist/`，用 `wrangler pages deploy dist --project-name=cfnext` 直接推。这条路不依赖 GitHub App，最稳。

---

## 5. 验证清单

部署完逐条跑，全绿才算成功。

### 5.1 Worker 自检

```powershell
# 1) 看自己的落地机房和运营商
curl.exe -s https://cf-edge-probe.<子域>.workers.dev/ | ConvertFrom-Json

# 2) 纯文本 trace（等价于 CF 的 /cdn-cgi/trace）
curl.exe -s https://cf-edge-probe.<子域>.workers.dev/trace

# 3) 拉当前机房的池子（前 10 条）
curl.exe -s "https://cf-edge-probe.<子域>.workers.dev/pool?n=10"

# 4) 主动测一轮（40 个候选，8 并发）
curl.exe -s "https://cf-edge-probe.<子域>.workers.dev/probe" | ConvertFrom-Json
```

`/` 返回里几个字段的含义：

| 字段 | 含义 |
|---|---|
| `colo` | **你**请求落到的 CF 机房（`NRT` 东京 / `HKG` 香港 / `KIX` 大阪 …） |
| `asn` / `asOrganization` | 你的运营商（`AS9808 China Mobile` 这类） |
| `clientTcpRtt` | CF 测到的你到边缘的 TCP 往返，单位 ms |

### 5.2 Pages 自检

```powershell
curl.exe -s -o NUL -w "%{http_code}`n" https://8.65577577.xyz/77577
curl.exe -s -o NUL -w "%{http_code}`n" https://8.65577577.xyz/<UUID>/sub/clash
```

期望 `200`。订阅那条返回体应该是 YAML，首行形如：

```
# CFNext 订阅 v3.2.0 · 机房 XXX(地区) · 访客 CN · 节点 N 个
```

### 5.3 KV 是否真的写进去了

```powershell
wrangler kv key list --namespace-id=<你的 id>
```

应该能看到 `candidates`、`pool:NRT`、`pool:HKG` 这类 key。

---

## 6. 报错对照表

| 报错 / 现象 | 真正原因 | 处理 |
|---|---|---|
| `未绑定 KV 命名空间，无法保存管理密码` | Pages 没绑 KV，或绑了但没重新部署 | Settings → Bindings 加 KV → **Retry deployment** |
| `检索此数据时出现问题` | GitHub App 未授权该仓库 / 分支名错 | 重新授权 GitHub App，或改用 `wrangler pages deploy` |
| `Error 1101 Worker threw exception` | 代码里访问了 `undefined`（常见：没绑 KV 就 `env.CF_POOL.get`） | 先绑 KV；代码已做兜底，但绑定必须存在 |
| `Error 1015 Too many requests` | 短时间打太多次 `/probe` | 池子有 12 小时缓存，别反复手动触发 |
| `Error 1000 DNS points to prohibited IP` | 自定义域名还留着旧 A 记录 | 删掉该子域的 A/AAAA，只留 CF 自动建的 CNAME |
| 页面 502 / 522 | Pages 项目没部署成功（构建失败） | 看 Deployments 里那次构建的日志，重点看 Build command |
| 订阅 404 | UUID 路径填错，或 Pages 项目换了域名 | 对照面板里显示的 API 前缀 |
| Worker 部署报 `KV namespace not found` | `wrangler.toml` 里的 id 是别的账号的 | `wrangler kv namespace list` 核对 |

---

## 7. 关于「免费额度够不够」

| 资源 | 免费额度 | 本项目实际消耗 |
|---|---|---|
| Worker 请求 | 10 万/天 | 自己用，几十次/天 |
| Worker CPU | 10 ms/请求（免费） | 探测是网络等待，不计 CPU，实测几十 ms 峰值 |
| 子请求 | **50 个/请求**（免费） | 所以 `/probe` 默认一次只测 40 个，分块轮转 |
| KV 读 | 10 万/天 | 每次请求 1–2 次读 |
| KV 写 | **1000/天** | 每次 `/probe` 写 1 次，40 次探测/天封顶 |

结论：**完全够用**。唯一要注意的是「子请求 50 个上限」，所以代码里做了分块：一次访问测 40 个，下次访问接着测下一块，几轮下来整个候选池就被覆盖完了。

如果升级到 Paid（$5/月），子请求上限变 1000，可以加 `?full=1` 一次性测完 240 个。