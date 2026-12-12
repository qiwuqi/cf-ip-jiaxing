name: cfnext-check
# 每次 bench-and-publish 跑完，自动校验 CFNext 面板的订阅里是否已经用上最新 IP。
# 面板的 preferredDomains 已指向本仓库 ip.txt，每次生成订阅会实时拉取，本身即自动跟随；
# 本任务只做「体检」：订阅里能匹配到新 IP 就通过，匹配不到就报红提醒。
# 不登录、不改配置，因此不会顶掉你的面板登录态，也不依赖密码。
on:
  workflow_run:
    workflows: ['bench-and-publish']
    types: [completed]
  workflow_dispatch:

permissions:
  contents: read

concurrency:
  group: cfnext-check
  cancel-in-progress: false

jobs:
  check:
    runs-on: ubuntu-latest
    timeout-minutes: 10
    steps:
      - uses: actions/checkout@v4

      - name: fetch subscription
        env:
          SUB_URL: https://8.65577577.xyz/32887051-28c7-88d8-a888-57f806b66b18/sub/clash
        run: |
          set -e
          curl -sS -m 60 --retry 2 -A "Mozilla/5.0" "$SUB_URL" -o sub.yaml
          echo "subscription bytes: $(wc -c < sub.yaml)"
          head -n 1 sub.yaml

      - name: compare first 6 ips
        run: |
          set -e
          hit=0
          for ip in $(head -n 6 ip.txt); do
            if grep -q -- "$ip" sub.yaml; then echo "HIT  $ip"; hit=$((hit+1)); else echo "MISS $ip"; fi
          done
          echo "matched $hit of 6"
          test "$hit" -ge 3

      - name: summary
        if: always()
        run: |
          echo "### CFNext 订阅跟随检查" >> "$GITHUB_STEP_SUMMARY"
          echo "ip.txt: $(grep -c . ip.txt) 条 / 订阅: $(wc -c < sub.yaml 2>/dev/null || echo 0) 字节" >> "$GITHUB_STEP_SUMMARY"
