/**
 * cf-edge-probe — 在 Cloudflare 边缘实测优选 IP
 *
 * 核心思路：Worker 在「访客落地的那个机房」里执行（这是 Workers 的固有行为），
 * 所以在这里发起的探测，测的就是「你的机房 → 候选 IP」的真实往返，
 * 而不是 GitHub runner 在美国测出来的假数据。
 *
 * 路由
 *   GET /              可视化页面（显示你的 colo / ASN，可一键测一轮）
 *   GET /trace         纯文本，等价 CF 的 /cdn-cgi/trace
 *   GET /pool?n=40     返回当前机房已测好的 IP 列表（txt 或 &format=json）
 *   GET /probe?chunk=0 对候选池的一块做实测，结果并入当前机房的池子
 *   GET /stats         各机房池子概况
 *
 * 绑定
 *   KV: CF_POOL        必填
 *   env CANDIDATES_URL 可选，默认取 cf-ip-pool 的 ip.txt
 */

const DEFAULT_CANDIDATES_URL =
  'https://raw.githubusercontent.com/such757/cf-ip-pool/main/ip.txt';
const KEY_CANDIDATES = 'candidates';
const CANDIDATES_TTL = 6 * 3600;
const POOL_TTL = 12 * 3600;
const PROBE_TIMEOUT = 1500;
const CHUNK_SIZE = 40;
const CONCURRENCY = 8;

export default {
  async fetch(request, env, ctx) {
    const url = new URL(request.url);
    const path = url.pathname.replace(/\/+$/, '') || '/';

    try {
      if (path === '/') return handleIndex(request, env);
      if (path === '/trace') return handleTrace(request);
      if (path === '/pool') return handlePool(request, env);
      if (path === '/probe') return handleProbe(request, env);
      if (path === '/stats') return handleStats(request, env);
      return json(
        {
          ok: false,
          error: 'not found',
          routes: ['/', '/trace', '/pool', '/probe', '/stats'],
        },
        404
      );
    } catch (e) {
      return json({ ok: false, error: String((e && e.message) || e) }, 500);
    }
  },

  // 定时预热候选池。cron 落点固定在某一个机房，所以只做缓存刷新，不做测速。
  async scheduled(event, env, ctx) {
    ctx.waitUntil(
      loadCandidates(env, true).catch(() => {})
    );
  },
};

/* ------------------------------ 工具 ------------------------------ */

function json(obj, status = 200) {
  return new Response(JSON.stringify(obj, null, 2), {
    status,
    headers: {
      'content-type': 'application/json; charset=utf-8',
      'cache-control': 'no-store',
      'access-control-allow-origin': '*',
    },
  });
}

function text(body, extra = {}) {
  return new Response(body, {
    headers: {
      'content-type': 'text/plain; charset=utf-8',
      'cache-control': 'no-store',
      'access-control-allow-origin': '*',
      ...extra,
    },
  });
}

function edgeInfo(request) {
  const cf = (request && request.cf) || {};
  return {
    colo: cf.colo || null,
    country: cf.country || null,
    city: cf.city || null,
    region: cf.region || null,
    asn: cf.asn || null,
    asOrganization: cf.asOrganization || null,
    httpProtocol: cf.httpProtocol || null,
    tlsVersion: cf.tlsVersion || null,
    clientTcpRtt: typeof cf.clientTcpRtt === 'number' ? cf.clientTcpRtt : null,
    timezone: cf.timezone || null,
  };
}

function clampInt(v, min, max, dflt) {
  const n = parseInt(v, 10);
  if (Number.isNaN(n)) return dflt;
  return Math.min(max, Math.max(min, n));
}

async function mapLimit(items, limit, fn) {
  const out = new Array(items.length);
  let cursor = 0;
  const runners = [];
  const n = Math.max(1, Math.min(limit, items.length));
  for (let i = 0; i < n; i++) {
    runners.push(
      (async () => {
        while (true) {
          const idx = cursor++;
          if (idx >= items.length) return;
          out[idx] = await fn(items[idx], idx);
        }
      })()
    );
  }
  await Promise.all(runners);
  return out;
}

/* --------------------------- 候选 IP 来源 --------------------------- */

function normalizeIps(body) {
  const seen = new Set();
  const ips = [];
  for (const raw of String(body).split(/\r?\n/)) {
    const s = raw.trim();
    if (!/^\d{1,3}(\.\d{1,3}){3}$/.test(s)) continue;
    if (seen.has(s)) continue;
    seen.add(s);
    ips.push(s);
  }
  return ips;
}

async function loadCandidates(env, force = false) {
  if (env && env.CF_POOL) {
    if (!force) {
      const cached = await env.CF_POOL.get(KEY_CANDIDATES, { type: 'json' });
      if (cached && Array.isArray(cached.ips) && cached.ips.length) {
        return cached.ips;
      }
    }
  }

  const src = (env && env.CANDIDATES_URL) || DEFAULT_CANDIDATES_URL;
  const res = await fetch(src, {
    headers: { 'user-agent': 'cf-edge-probe/1.0' },
  });
  if (!res.ok) throw new Error('候选源返回 ' + res.status);
  const ips = normalizeIps(await res.text());
  if (!ips.length) throw new Error('候选源里没有合法 IP');

  if (env && env.CF_POOL) {
    await env.CF_POOL.put(
      KEY_CANDIDATES,
      JSON.stringify({ ips, at: Date.now() }),
      { expirationTtl: CANDIDATES_TTL }
    );
  }
  return ips;
}

/* ----------------------------- 探测原语 ----------------------------- */
/**
 * 用 HTTP/80 打候选 IP 的 /cdn-cgi/trace。
 * 不能用 HTTPS：Workers 没法指定 SNI，按 IP 建连必然证书不匹配。
 * 只要拿到任何 HTTP 响应，就证明这个 IP 在当前机房是活的（403 也算活）。
 */
async function probeIp(ip, timeoutMs) {
  const t0 = Date.now();
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), timeoutMs);
  try {
    const res = await fetch('http://' + ip + '/cdn-cgi/trace', {
      signal: ctrl.signal,
      redirect: 'manual',
      headers: { 'user-agent': 'cf-edge-probe/1.0' },
    });
    const ms = Date.now() - t0;
    let seenColo = null;
    try {
      const body = await res.text();
      const m = /(?:^|\n)colo=([A-Z]{3})/.exec(body);
      if (m) seenColo = m[1];
    } catch (e) {
      /* 404/403 页面读不出 colo 也没关系，能响应就是活的 */
    }
    return { ip, alive: true, ms, status: res.status, seenColo };
  } catch (e) {
    return {
      ip,
      alive: false,
      ms: Date.now() - t0,
      status: 0,
      error: (e && e.name) || 'error',
    };
  } finally {
    clearTimeout(timer);
  }
}

/* ----------------------------- 各路由 ----------------------------- */

async function handleTrace(request) {
  const i = edgeInfo(request);
  const lines = [
    'colo=' + (i.colo || '-'),
    'country=' + (i.country || '-'),
    'city=' + (i.city || '-'),
    'asn=' + (i.asn || '-'),
    'org=' + (i.asOrganization || '-'),
    'http=' + (i.httpProtocol || '-'),
    'tls=' + (i.tlsVersion || '-'),
    'rtt=' + (i.clientTcpRtt == null ? '-' : i.clientTcpRtt),
  ];
  return text(lines.join('\n') + '\n');
}

async function handleProbe(request, env) {
  const url = new URL(request.url);
  const info = edgeInfo(request);
  const colo = (url.searchParams.get('colo') || info.colo || 'UNKNOWN').toUpperCase();

  const chunkSize = clampInt(url.searchParams.get('size'), 1, CHUNK_SIZE, CHUNK_SIZE);
  const forceAll = url.searchParams.get('full') === '1';

  const all = await loadCandidates(env);
  const totalChunks = Math.ceil(all.length / chunkSize);
  let chunkIdx = clampInt(url.searchParams.get('chunk'), 0, Math.max(0, totalChunks - 1), -1);

  // 没指定 chunk 就轮转：每次访问测下一块，几轮覆盖完整个候选池
  const prev = env && env.CF_POOL ? await env.CF_POOL.get('pool:' + colo, { type: 'json' }) : null;
  if (chunkIdx < 0) {
    chunkIdx = prev && typeof prev.next === 'number' ? prev.next % totalChunks : 0;
  }

  let slice;
  if (forceAll) {
    slice = all.slice(0, 240);
  } else {
    const start = chunkIdx * chunkSize;
    slice = all.slice(start, start + chunkSize);
  }

  const results = await mapLimit(slice, CONCURRENCY, (ip) => probeIp(ip, PROBE_TIMEOUT));

  // 合并进当前机房的池子
  const items = new Map();
  if (prev && Array.isArray(prev.items)) {
    for (const o of prev.items) if (o && o.ip) items.set(o.ip, o);
  }

  const now = Date.now();
  for (const r of results) {
    if (!r.alive) {
      const old = items.get(r.ip);
      if (old && (old.fails || 0) >= 1) items.delete(r.ip);
      else items.set(r.ip, { ip: r.ip, alive: false, fails: (old && old.fails) || 0 ? 2 : 1, at: now });
      continue;
    }
    items.set(r.ip, {
      ip: r.ip,
      alive: true,
      ms: r.ms,
      status: r.status,
      seenColo: r.seenColo,
      fails: 0,
      at: now,
    });
  }

  const merged = Array.from(items.values())
    .filter((o) => o.alive)
    .sort((a, b) => (a.ms || 9999) - (b.ms || 9999))
    .slice(0, 240);

  const payload = {
    colo,
    at: now,
    items: merged,
    next: forceAll ? 0 : (chunkIdx + 1) % totalChunks,
    chunks: totalChunks,
    chunkSize,
  };

  if (env && env.CF_POOL) {
    await env.CF_POOL.put('pool:' + colo, JSON.stringify(payload), {
      expirationTtl: POOL_TTL,
    });
  }

  const ranked = results
    .slice()
    .sort((a, b) => (a.alive === b.alive ? (a.ms || 9999) - (b.ms || 9999) : a.alive ? -1 : 1));

  return json({
    ok: true,
    colo,
    asn: info.asn,
    asOrganization: info.asOrganization,
    probed: results.length,
    alive: results.filter((r) => r.alive).length,
    chunk: chunkIdx,
    chunks: totalChunks,
    next: forceAll ? 0 : (chunkIdx + 1) % totalChunks,
    pool_size: merged.length,
    best: merged.slice(0, 10).map((o) => o.ip),
    results: ranked,
  });
}

async function handlePool(request, env) {
  const url = new URL(request.url);
  const info = edgeInfo(request);
  const colo = (url.searchParams.get('colo') || info.colo || 'UNKNOWN').toUpperCase();
  const n = clampInt(url.searchParams.get('n'), 1, 240, 40);
  const format = (url.searchParams.get('format') || 'txt').toLowerCase();

  let pool = null;
  if (env && env.CF_POOL) {
    pool = await env.CF_POOL.get('pool:' + colo, { type: 'json' });
  }

  const headers = {
    'x-edge-colo': colo,
    'access-control-allow-origin': '*',
    'cache-control': 'no-store',
  };

  if (pool && Array.isArray(pool.items) && pool.items.length) {
    const ips = pool.items.slice(0, n).map((o) => o.ip);
    if (format === 'json') return json({ colo, cold: false, measured_at: pool.at, pool_size: pool.items.length, ips });
    return text(ips.join('\n') + '\n', headers);
  }

  // 冷启动：还没测过，先给静态候选，别让客户端空转
  let fallback = [];
  try {
    fallback = (await loadCandidates(env)).slice(0, n);
  } catch (e) {
    return json({ ok: false, error: 'no pool and candidates unavailable: ' + String(e.message || e) }, 503);
  }
  if (format === 'json') return json({ colo, cold: true, hint: '访问 /probe 生成实测池', ips: fallback });
  return text(fallback.join('\n') + '\n', { ...headers, 'x-pool-cold': '1' });
}

async function handleStats(request, env) {
  if (!env || !env.CF_POOL) return json({ ok: false, error: 'KV 未绑定：CF_POOL' }, 500);
  const list = await env.CF_POOL.list({ prefix: 'pool:', limit: 100 });
  const rows = [];
  for (const k of list.keys) {
    const v = await env.CF_POOL.get(k.name, { type: 'json' });
    rows.push({
      colo: k.name.replace('pool:', ''),
      count: v && Array.isArray(v.items) ? v.items.length : 0,
      measured_at: v ? v.at : null,
    });
  }
  rows.sort((a, b) => b.count - a.count);
  return json({ ok: true, cols: rows.length, cols_detail: rows });
}

async function handleIndex(request, env) {
  const info = edgeInfo(request);
  const page = buildHtml(info);
  return new Response(page, {
    headers: {
      'content-type': 'text/html; charset=utf-8',
      'cache-control': 'no-store',
    },
  });
}

function buildHtml(info) {
  const quote = (s) =>
    String(s == null ? '-' : s).replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
  const where = [info.country, info.city].filter(Boolean).join(' / ') || '-';

  return (
    '<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">' +
    '<meta name="viewport" content="width=device-width,initial-scale=1">' +
    '<title>cf-edge-probe</title><style>' +
    'body{font:15px/1.6 -apple-system,BlinkMacSystemFont,"Segoe UI",system-ui,sans-serif;max-width:780px;margin:0 auto;padding:32px 20px;color:#0f172a;background:#f8fafc}' +
    'h1{font-size:20px;margin:0 0 4px}.sub{color:#64748b;font-size:13px;margin-bottom:22px}' +
    '.card{background:#fff;border:1px solid #e2e8f0;border-radius:12px;padding:16px 18px;margin:0 0 16px}' +
    '.k{color:#64748b;font-size:13px}.v{font-size:15px;font-weight:600;font-family:ui-monospace,SFMono-Regular,Menlo,monospace}' +
    '.grid{display:grid;grid-template-columns:1fr 1fr;gap:12px 16px}' +
    'button{background:#0f172a;color:#fff;border:0;border-radius:8px;padding:9px 16px;font-size:14px;cursor:pointer}' +
    'button:disabled{opacity:.5;cursor:default}' +
    'pre{background:#0f172a;color:#e2e8f0;border-radius:10px;padding:14px;overflow:auto;font-size:12.5px;line-height:1.55;margin:12px 0 0}' +
    'a{color:#2563eb}' +
    '</style></head><body>' +
    '<h1>cf-edge-probe</h1><div class="sub">从你当前落地的 Cloudflare 机房实测优选 IP</div>' +
    '<div class="card"><div class="grid">' +
    '<div><div class="k">落点机房 colo</div><div class="v">' + quote(info.colo) + '</div></div>' +
    '<div><div class="k">运营商 ASN</div><div class="v">' + quote(info.asn) + '</div></div>' +
    '<div><div class="k">组织</div><div class="v" style="font-size:13px">' + quote(info.asOrganization) + '</div></div>' +
    '<div><div class="k">位置</div><div class="v" style="font-size:13px">' + quote(where) + '</div></div>' +
    '</div></div>' +
    '<div class="card"><div class="k">当前机房实测池 <span id="state"></span></div>' +
    '<button id="btn">测一轮（40 个）</button><pre id="out">加载中…</pre></div>' +
    '<div class="k">接口：<a href="/trace">/trace</a> · <a href="/pool?n=20">/pool?n=20</a> · <a href="/probe">/probe</a> · <a href="/stats">/stats</a></div>' +
    '<script>' +
    'var btn=document.getElementById("btn"),out=document.getElementById("out"),st=document.getElementById("state");' +
    'btn.onclick=function(){btn.disabled=true;st.textContent=" 测速中…";out.textContent="";' +
    'fetch("/probe").then(function(r){return r.json()}).then(function(j){' +
    'var s="",arr=j.results||[];for(var i=0;i<arr.length;i++){var x=arr[i];' +
    's+=(x.alive?"OK  ":"FAIL")+"  "+x.ip+(x.ms!=null?("   "+x.ms+" ms"):"")+"\\n";}' +
    'out.textContent=s||JSON.stringify(j,null,2);' +
    'st.textContent=" "+(j.colo||"")+" · 本次 "+(j.probed||0)+" 个 · 池内 "+(j.pool_size||0)+" 条";' +
    'btn.disabled=false;}).catch(function(e){out.textContent="错误: "+e;btn.disabled=false;});};' +
    'fetch("/pool?n=10&format=txt").then(function(r){return r.text()}).then(function(t){' +
    'if(t&&t.indexOf("<")!==0){out.textContent=t.trim();}});' +
    '</script></body></html>'
  );
}