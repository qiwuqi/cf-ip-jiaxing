#!/bin/sh
# router-install.sh —— 在 iStoreOS / OpenWrt 上部署"嘉兴移动实测 + 自动回推"
#
# 在软路由上跑（7x24 开机，比电脑靠谱）：
#   scp -r scripts local root@192.168.100.1:/tmp/cf-ip-src
#   ssh root@192.168.100.1 'sh /tmp/cf-ip-src/local/router-install.sh'
#
# 交互输入：GitHub 仓库（owner/name）、PAT、运营商名。
# 装完会写一条 cron，每 2 小时测一次并推送。

set -e

WORK=/root/cf-ip
SRC=$(cd "$(dirname "$0")/.." && pwd)

echo "== 1. 检查 python3 =="
if ! command -v python3 >/dev/null 2>&1; then
  echo "未找到 python3，尝试安装..."
  opkg update >/dev/null 2>&1 || true
  opkg install python3-light python3-openssl python3-codecs >/dev/null 2>&1 || \
    opkg install python3-light python3-openssl >/dev/null 2>&1 || true
fi

if ! command -v python3 >/dev/null 2>&1; then
  echo "!! python3 安装失败，请手动执行: opkg update && opkg install python3-light python3-openssl"
  exit 1
fi

if ! python3 -c "import ssl, urllib.request, asyncio" 2>/dev/null; then
  echo "!! python3 缺少 ssl/urllib 模块，尝试补装 python3-openssl"
  opkg install python3-openssl >/dev/null 2>&1 || true
  python3 -c "import ssl, urllib.request, asyncio" 2>/dev/null || {
    echo "!! 模块仍缺失，退出"; exit 1; }
fi
echo "python3 OK: $(python3 -V 2>&1)"

echo "== 2. 部署脚本 =="
mkdir -p "$WORK/scripts" "$WORK/data"
cp "$SRC/scripts/cfbench.py"  "$WORK/scripts/"
cp "$SRC/scripts/publish.py"  "$WORK/scripts/"
chmod +x "$WORK/scripts/"*.py

echo "== 3. 配置 =="
if [ -f "$WORK/config.env" ]; then
  echo "已有 $WORK/config.env，跳过输入（要改请直接编辑该文件）"
else
  printf "GitHub 仓库 (owner/name): "; read -r REPO
  printf "GitHub PAT (repo contents 读写): "; read -r TOKEN
  printf "运营商标注 [中国移动]: "; read -r ISP
  [ -z "$ISP" ] && ISP="中国移动"
  cat > "$WORK/config.env" <<EOF
GITHUB_TOKEN=$TOKEN
GITHUB_REPO=$REPO
GITHUB_BRANCH=main
CF_REGION=jiaxing
CF_ISP=$ISP
EOF
  chmod 600 "$WORK/config.env"
fi

echo "== 4. 运行脚本 =="
cat > "$WORK/run.sh" <<'EOF'
#!/bin/sh
. /root/cf-ip/config.env
cd /root/cf-ip
LOG=/root/cf-ip/data/bench.log
echo "=== $(date '+%F %T') start ===" >> "$LOG"
python3 scripts/cfbench.py \
  --mode full --subnets 160 --tails 2 --top 14 --keep 10 \
  --region "${CF_REGION:-jiaxing}" --isp "${CF_ISP:-}" \
  --out data/latest-local.json >> "$LOG" 2>&1
if [ -f data/latest-local.json ]; then
  python3 scripts/publish.py data/latest-local.json --archive >> "$LOG" 2>&1
  echo "=== $(date '+%F %T') done ===" >> "$LOG"
else
  echo "!! bench 无输出" >> "$LOG"
fi
# 只保留最近 500 行
tail -n 500 "$LOG" > "$LOG.tmp" && mv "$LOG.tmp" "$LOG"
EOF
chmod +x "$WORK/run.sh"

echo "== 5. 首次实测（约 1-2 分钟）=="
sh "$WORK/run.sh" || true
echo "--- 日志尾部 ---"
tail -n 25 "$WORK/data/bench.log" 2>/dev/null || true

echo "== 6. 安装 cron（每 2 小时）=="
CRON_LINE="7 */2 * * * /root/cf-ip/run.sh >/dev/null 2>&1"
if crontab -l 2>/dev/null | grep -q "/root/cf-ip/run.sh"; then
  echo "cron 已存在，跳过"
else
  (crontab -l 2>/dev/null; echo "$CRON_LINE") | crontab -
  echo "已写入: $CRON_LINE"
fi

echo
echo "完成。"
echo "  手动跑一次: sh $WORK/run.sh"
echo "  看日志:     tail -f $WORK/data/bench.log"
echo "  改配置:     vi $WORK/config.env"
echo "  取消定时:   crontab -l | grep -v cf-ip | crontab -"