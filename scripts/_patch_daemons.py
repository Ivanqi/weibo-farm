"""一次性补丁：把「证据卡 + 账号核验」挂成第 8 个常驻，并给 cascade 加 --max-age-h。

跑完即可删。每处替换都断言命中。
"""
import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[1]
p = ROOT / "scripts" / "daemons.sh"
s = p.read_text(encoding="utf-8")

pairs = [
    # 1. alive 判定
    ('''alive_comments() { pid_alive comments || [ -n "$(pid_of 'scripts.comment_watch')" ]; }''',
     '''alive_comments() { pid_alive comments || [ -n "$(pid_of 'scripts.comment_watch')" ]; }
# 证据卡与账号核验：每个对象 40~80 个请求，不能待在 monitor 主循环里
# （实测 monitor 排队占一轮 60~80%）。单独一个进程，按自己的节奏补。
alive_cards()   { pid_alive cards || [ -n "$(pid_of 'scripts.cards_watch')" ]; }'''),

    # 2. cascade 只采 6 小时内的帖
    ('''  nohup "$PY" -u -m scripts.cascade_watch --loop --every 300 --n 45 --gap 240 --window 6 --young 3 \\''',
     '''  nohup "$PY" -u -m scripts.cascade_watch --loop --every 300 --n 45 --gap 240 --window 6 --young 3 --max-age-h 6 \\'''),

    # 3. start_cards 函数
    ('''cmd_status() {''',
     '''start_cards() {
  rm -f data/.cards_stop
  nohup bash -c '
    cd "'"$PWD"'" || exit 1
    source scripts/env.sh
    for i in $(seq 1 5000); do
      if [ -f data/.cards_stop ]; then rm -f data/.cards_stop; break; fi
      timeout 1500 "$PY" -u -m scripts.cards_watch --once 2>&1
      echo "--- $(date "+%m-%d %H:%M:%S") 睡 900 秒"
      sleep 900
    done
  ' >> "$CARD_LOG" 2>&1 < /dev/null &
  echo $! > "$(pidfile cards)"
  echo "  → cards（证据卡 + 核验）已启动（日志 $CARD_LOG）"
}

cmd_status() {'''),

    # 4. status 行
    ('''  printf "%-14s %-6s %s\\n" "comments" "$(alive_comments && echo 在跑 || echo 停了)" "$(code_age comments)"''',
     '''  printf "%-14s %-6s %s\\n" "comments" "$(alive_comments && echo 在跑 || echo 停了)" "$(code_age comments)"
  printf "%-14s %-6s %s\\n" "cards" "$(alive_cards && echo 在跑 || echo 停了)" "$(code_age cards)"'''),

    # 5. stop 分支
    ('''      comments) touch data/.comments_stop; echo "  → 评论采样收到 .comments_stop，本轮结束后退出" ;;''',
     '''      comments) touch data/.comments_stop; echo "  → 评论采样收到 .comments_stop，本轮结束后退出" ;;
      cards) touch data/.cards_stop; echo "  → 证据卡进程收到 .cards_stop，本轮结束后退出" ;;'''),

    # 6. 全停循环
    ('''  for name in monitor cascade hot stream event threads comments; do''',
     '''  for name in monitor cascade hot stream event threads comments cards; do'''),

    # 7. is_stale 分派
    ('''    comments) alive_comments || return 1 ;;''',
     '''    comments) alive_comments || return 1 ;;
    cards)   alive_cards   || return 1 ;;'''),

    # 8. ensure 补启
    ('''  alive_comments || { start_comments; n=$((n+1)); }''',
     '''  alive_comments || { start_comments; n=$((n+1)); }
  alive_cards    || { start_cards;    n=$((n+1)); }'''),
]

for old, new in pairs:
    assert old in s, f"找不到锚点：{old.splitlines()[0][:70]!r}"
    s = s.replace(old, new, 1)

# 日志变量
assert 'CAS_LOG=' in s, "找不到日志变量定义"
s = s.replace('CAS_LOG=', 'CARD_LOG="$LOGDIR/cards.log"\nCAS_LOG=', 1)

p.write_text(s, encoding="utf-8")
print("ok daemons.sh")
