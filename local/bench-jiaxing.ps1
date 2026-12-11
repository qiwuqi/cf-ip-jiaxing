# bench-jiaxing.ps1
# ---------------------------------------------------------------
# 在【嘉兴本地网络】实测 Cloudflare 边缘 IP，并把结果推回 GitHub。
# 不需要 Python，PowerShell 7 直接跑。
#
# 首次使用：
#   1) 复制 config.example.json 为 config.json，填好 repo 和 token
#   2) 直接运行： pwsh -File bench-jiaxing.ps1
#   3) 挂到计划任务：见 README「部署」
#
# token 需要 Contents: Read and write 权限（fine-grained PAT 即可），
# 只勾这一个仓库，别用 classic token 的全仓库权限。
# ---------------------------------------------------------------

param(
  [string]$ConfigPath = (Join-Path $PSScriptRoot 'config.json'),
  [int]$Subnets      = 200,
  [int]$Tails        = 2,
  [int]$Top          = 16,
  [int]$Keep         = 12,
  [int]$TimeoutMs    = 900,
  [int]$Rounds       = 3,
  [int]$Throttle     = 80,
  [int]$Bytes        = 6000000,
  [int]$DlTimeoutSec = 10,
  [switch]$NoPush,
  [switch]$TcpOnly
)

$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'

function Write-Step($m) { Write-Host "[$(Get-Date -Format 'HH:mm:ss')] $m" }

# ---------- 配置 ----------
$cfg = @{ repo = ''; token = ''; branch = 'main'; region = 'jiaxing'; isp = '' }
if (Test-Path $ConfigPath) {
  $raw = Get-Content $ConfigPath -Raw -Encoding UTF8 | ConvertFrom-Json
  foreach ($p in $raw.PSObject.Properties) { $cfg[$p.Name] = $p.Value }
}
if (-not $cfg.token -and $env:GITHUB_TOKEN) { $cfg.token = $env:GITHUB_TOKEN }

# ---------- 1. 官方段 ----------
$segs = @()
try {
  $txt = (Invoke-WebRequest 'https://www.cloudflare.com/ips-v4' -TimeoutSec 15 -UseBasicParsing).Content
  $segs = ($txt -split "`n") | ForEach-Object { $_.Trim() } | Where-Object { $_ -match '^\d+\.\d+\.\d+\.\d+/\d+$' }
} catch { }
if (-not $segs -or $segs.Count -eq 0) {
  $segs = @('104.16.0.0/13','104.24.0.0/14','172.64.0.0/13','162.158.0.0/15','188.114.96.0/20','190.93.240.0/20','198.41.128.0/17','197.234.240.0/22')
  Write-Step "取官方段失败，使用内置段"
} else { Write-Step "官方段 $($segs.Count) 条" }

# ---------- 2. 生成候选 ----------
function ConvertTo-U32([byte[]]$b) {
  ([uint32]$b[0] -shl 24) -bor ([uint32]$b[1] -shl 16) -bor ([uint32]$b[2] -shl 8) -bor [uint32]$b[3]
}
function U32ToIp([uint32]$v) {
  "$([byte]($v -shr 24)).$([byte](($v -shr 16) -band 255)).$([byte](($v -shr 8) -band 255)).$([byte]($v -band 255))"
}

$all24 = New-Object System.Collections.Generic.List[uint32]
foreach ($s in $segs) {
  $p = $s.Split('/'); $len = [int]$p[1]
  if ($len -gt 24) { continue }
  $v = ConvertTo-U32 ([System.Net.IPAddress]::Parse($p[0]).GetAddressBytes())
  $n = [int][math]::Pow(2, 24 - $len)
  for ($i = 0; $i -lt $n; $i++) { $all24.Add([uint32]($v + $i * 256)) }
}
$tailsPool = @(1, 200, 100, 50, 250, 10, 2, 150, 3, 4, 5, 6, 7, 8, 9, 20) | Select-Object -First $Tails
$pick = $all24 | Get-Random -Count ([Math]::Min($Subnets, $all24.Count))
$targets = New-Object System.Collections.Generic.List[string]
foreach ($bn in $pick) {
  foreach ($t in $tailsPool) { $targets.Add((U32ToIp ([uint32]($bn + $t)))) }
}
Write-Step "候选 $($targets.Count) 个（$($pick.Count) 个 /24 × $Tails 尾号）"

# ---------- 3. TCP 延迟 ----------
$sw0 = [System.Diagnostics.Stopwatch]::StartNew()
$lat = $targets | ForEach-Object -Parallel {
  $ip = $_; $to = $using:TimeoutMs; $rounds = $using:Rounds
  $ok = 0; $min = 99999.0; $sum = 0.0
  for ($r = 0; $r -lt $rounds; $r++) {
    $c = $null; $sw = [System.Diagnostics.Stopwatch]::StartNew()
    try {
      $c = [System.Net.Sockets.TcpClient]::new()
      $c.NoDelay = $true
      $ar = $c.BeginConnect($ip, 443, $null, $null)
      if ($ar.AsyncWaitHandle.WaitOne($to)) {
        $c.EndConnect($ar); $sw.Stop()
        $ms = $sw.Elapsed.TotalMilliseconds
        $ok++; $sum += $ms; if ($ms -lt $min) { $min = $ms }
      } else { $sw.Stop() }
    } catch { $sw.Stop() }
    finally { if ($c) { $c.Dispose() } }
    Start-Sleep -Milliseconds 50
  }
  [pscustomobject]@{
    ip   = $ip
    ok   = $ok
    loss = [int](($rounds - $ok) / $rounds * 100)
    min  = if ($ok -gt 0) { [math]::Round($min, 1) } else { 99999 }
    avg  = if ($ok -gt 0) { [math]::Round($sum / $ok, 1) } else { 99999 }
  }
} -ThrottleLimit $Throttle

$alive = $lat | Where-Object { $_.ok -gt 0 } | Sort-Object loss, avg, min
Write-Step "可达 $($alive.Count)/$($targets.Count)，延迟测试耗时 $([math]::Round($sw0.Elapsed.TotalSeconds,1))s"
if (-not $alive) { throw "一个 IP 都不通，检查本机网络/是否被代理劫持" }

# ---------- 4. TLS + 下载测速 ----------
function Test-Download([string]$ip, [int]$nbytes, [int]$timeoutSec) {
  $tcp = $null; $ssl = $null
  $tlsMs = $null; $bytes = 0
  try {
    $tcp = [System.Net.Sockets.TcpClient]::new()
    $tcp.NoDelay = $true
    $iar = $tcp.BeginConnect($ip, 443, $null, $null)
    if (-not $iar.AsyncWaitHandle.WaitOne(3000)) { return [pscustomobject]@{ ip=$ip; mbps=$null; tls_ms=$null; bytes=0 } }
    $tcp.EndConnect($iar)

    $callback = [System.Net.Security.RemoteCertificateValidationCallback]{ param($s, $cert, $chain, $errs) return $true }
    $ssl = [System.Net.Security.SslStream]::new($tcp.GetStream(), $false, $callback)
    $swTls = [System.Diagnostics.Stopwatch]::StartNew()
    $ssl.AuthenticateAsClient('speed.cloudflare.com')
    $swTls.Stop(); $tlsMs = [math]::Round($swTls.Elapsed.TotalMilliseconds, 1)

    $req = "GET /__down?bytes=$nbytes HTTP/1.1`r`nHost: speed.cloudflare.com`r`nUser-Agent: cfbench-ps/1.0`r`nAccept: */*`r`nConnection: close`r`n`r`n"
    $buf = [System.Text.Encoding]::ASCII.GetBytes($req)
    $ssl.Write($buf, 0, $buf.Length); $ssl.Flush()

    $read = New-Object byte[] 65536
    $headerDone = $false
    $bodySw = $null
    $limit = (Get-Date).AddSeconds($timeoutSec)
    while ((Get-Date) -lt $limit) {
      $n = $ssl.Read($read, 0, $read.Length)
      if ($n -le 0) { break }
      if (-not $headerDone) {
        $s = [System.Text.Encoding]::ASCII.GetString($read, 0, $n)
        $idx = $s.IndexOf("`r`n`r`n")
        if ($idx -ge 0) {
          $headerDone = $true
          $bodySw = [System.Diagnostics.Stopwatch]::StartNew()
          $bytes += ($n - $idx - 4)
        }
      } else {
        if (-not $bodySw) { $bodySw = [System.Diagnostics.Stopwatch]::StartNew() }
        $bytes += $n
      }
      if ($bytes -ge $nbytes) { break }
    }
    $mbps = $null
    if ($bodySw -and $bytes -gt 0) {
      $sec = [math]::Max($bodySw.Elapsed.TotalSeconds, 0.001)
      $mbps = [math]::Round($bytes * 8 / $sec / 1e6, 2)
    }
    return [pscustomobject]@{ ip=$ip; mbps=$mbps; tls_ms=$tlsMs; bytes=$bytes }
  } catch {
    return [pscustomobject]@{ ip=$ip; mbps=$null; tls_ms=$tlsMs; bytes=$bytes }
  } finally {
    if ($ssl) { $ssl.Dispose() }
    if ($tcp) { $tcp.Dispose() }
  }
}

$pool = @($alive | Select-Object -First $Top)
$best = @()
if (-not $TcpOnly) {
  Write-Step "对前 $($pool.Count) 个做下载测速（每个 $([math]::Round($Bytes/1e6,1))MB）"
  $dl = $pool | ForEach-Object -Parallel {
    $ip = $_.ip; $nb = $using:Bytes; $to = $using:DlTimeoutSec
    $tcp = $null; $ssl = $null; $tlsMs = $null; $bytes = 0; $bodySw = $null
    try {
      $tcp = [System.Net.Sockets.TcpClient]::new(); $tcp.NoDelay = $true
      $iar = $tcp.BeginConnect($ip, 443, $null, $null)
      if ($iar.AsyncWaitHandle.WaitOne(3000)) {
        $tcp.EndConnect($iar)
        $cb = [System.Net.Security.RemoteCertificateValidationCallback]{ param($s, $cert, $chain, $errs) return $true }
        $ssl = [System.Net.Security.SslStream]::new($tcp.GetStream(), $false, $cb)
        $sw = [System.Diagnostics.Stopwatch]::StartNew()
        $ssl.AuthenticateAsClient('speed.cloudflare.com')
        $sw.Stop(); $tlsMs = [math]::Round($sw.Elapsed.TotalMilliseconds, 1)
        $req = "GET /__down?bytes=$nb HTTP/1.1`r`nHost: speed.cloudflare.com`r`nUser-Agent: cfbench-ps/1.0`r`nAccept: */*`r`nConnection: close`r`n`r`n"
        $b = [System.Text.Encoding]::ASCII.GetBytes($req)
        $ssl.Write($b, 0, $b.Length); $ssl.Flush()
        $read = New-Object byte[] 65536; $hd = $false
        $limit = (Get-Date).AddSeconds($to)
        while ((Get-Date) -lt $limit) {
          $n = $ssl.Read($read, 0, $read.Length)
          if ($n -le 0) { break }
          if (-not $hd) {
            $s = [System.Text.Encoding]::ASCII.GetString($read, 0, $n)
            $idx = $s.IndexOf("`r`n`r`n")
            if ($idx -ge 0) { $hd = $true; $bodySw = [System.Diagnostics.Stopwatch]::StartNew(); $bytes += ($n - $idx - 4) }
          } else { if (-not $bodySw) { $bodySw = [System.Diagnostics.Stopwatch]::StartNew() }; $bytes += $n }
          if ($bytes -ge $nb) { break }
        }
      }
    } catch { } finally { if ($ssl) { $ssl.Dispose() }; if ($tcp) { $tcp.Dispose() } }
    $mbps = $null
    if ($bodySw -and $bytes -gt 0) {
      $sec = [math]::Max($bodySw.Elapsed.TotalSeconds, 0.001)
      $mbps = [math]::Round($bytes * 8 / $sec / 1e6, 2)
    }
    [pscustomobject]@{ ip=$ip; mbps=$mbps; tls_ms=$tlsMs; bytes=$bytes }
  } -ThrottleLimit 6

  $dmap = @{}
  foreach ($d in $dl) { $dmap[$d.ip] = $d }
  foreach ($r in $pool) {
    $d = $dmap[$r.ip]
    $best += [pscustomobject]@{ ip=$r.ip; ok=$r.ok; loss=$r.loss; min=$r.min; avg=$r.avg; mbps=$(if ($d) { $d.mbps } else { $null }); tls_ms=$(if ($d) { $d.tls_ms } else { $null }) }
  }
  $best = @($best | Sort-Object @{Expression={ if ($null -eq $_.mbps) { 1 } else { 0 } }}, @{Expression={ if ($null -eq $_.mbps) { 0 } else { -$_.mbps } }}, avg)
} else {
  $best = @($alive | Select-Object -First $Keep)
}

$best = @($best | Select-Object -First $Keep)

# ---------- 5. 结果 ----------
$result = [ordered]@{
  generated_at   = (Get-Date).ToUniversalTime().ToString('yyyy-MM-ddTHH:mm:ssZ')
  elapsed_sec    = [math]::Round($sw0.Elapsed.TotalSeconds, 1)
  region         = $cfg.region
  isp            = $cfg.isp
  origin_host    = $env:COMPUTERNAME
  mode           = $(if ($TcpOnly) { 'tcp' } else { 'full' })
  segments_source= 'official'
  candidates     = $targets.Count
  alive          = $alive.Count
  best           = @($best | ForEach-Object {
      [ordered]@{ ip=$_.ip; ok=$_.ok; loss=$_.loss; min=$_.min; avg=$_.avg; mbps=$_.mbps; tls_ms=$_.tls_ms }
  })
}
$json = $result | ConvertTo-Json -Depth 6
$outFile = Join-Path $PSScriptRoot 'latest.json'
$json | Set-Content -Path $outFile -Encoding UTF8
Write-Step "结果写入 $outFile"

$best | Format-Table -AutoSize | Out-String -Width 200 | Write-Host

# ---------- 6. 推送 ----------
if ($NoPush) { Write-Step '-NoPush 已指定，跳过上传'; return }
if (-not $cfg.repo -or -not $cfg.token) {
  Write-Warning "config.json 未配置 repo/token，跳过上传"
  return
}

$apiBase = "https://api.github.com/repos/$($cfg.repo)/contents"
$headers = @{
  Authorization          = "Bearer $($cfg.token)"
  Accept                 = 'application/vnd.github+json'
  'X-GitHub-Api-Version' = '2022-11-28'
  'User-Agent'           = 'cfbench-ps/1.0'
}

function Get-Sha($path) {
  try {
    $u = "$apiBase/$path?ref=$($cfg.branch)"
    $r = Invoke-RestMethod -Uri $u -Headers $headers -Method Get -TimeoutSec 25
    return $r.sha
  } catch { return $null }
}
function Put-File($path, $content, $message) {
  $sha = Get-Sha $path
  $body = @{
    message = $message
    content = [Convert]::ToBase64String([System.Text.Encoding]::UTF8.GetBytes($content))
    branch  = $cfg.branch
  }
  if ($sha) { $body.sha = $sha }
  $j = $body | ConvertTo-Json -Depth 4
  return Invoke-RestMethod -Uri "$apiBase/$path" -Headers $headers -Method Put -Body $j -ContentType 'application/json' -TimeoutSec 30
}

$msg = "bench: $($cfg.region) $($best.Count) IPs @ $($result.generated_at)"
try {
  Put-File 'data/latest.json' $json $msg | Out-Null
  Write-Step "已更新 data/latest.json"

  $iptxt = (($best | ForEach-Object { $_.ip }) -join "`n") + "`n"
  Put-File 'ip.txt' $iptxt $msg | Out-Null
  Write-Step "已更新 ip.txt（$($best.Count) 条）"

  $stamp = $result.generated_at -replace '[-:]', ''
  Put-File "data/history/$stamp.json" $json $msg | Out-Null
  Write-Step "已归档 data/history/$stamp.json"
} catch {
  Write-Warning "上传失败: $($_.Exception.Message)"
}