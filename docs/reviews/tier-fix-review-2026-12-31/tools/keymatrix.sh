#!/usr/bin/env bash
# keymatrix.sh <red|green> <env names...> : start the x slot with each refused-key scenario and record what answers
SP=/c/Users/Admin/AppData/Local/Temp/claude/s/576883435400/scratchpad; cd $SP/tools
export PYTHONIOENCODING=utf-8 PYTHONUTF8=1
c=$1; shift
port=$([ $c = red ] && echo 8304 || echo 8204)
for n in "$@"; do
  echo "################ $c / $n"
  bash st.sh $c x "$n" "" up -d >/dev/null 2>&1
  ok=0
  for i in $(seq 1 24); do
    code=$(curl -s -o /dev/null -m 3 -w '%{http_code}' http://127.0.0.1:$port/health)
    [ "$code" = 200 ] && { ok=1; break; }
    st=$(docker inspect -f '{{.State.Status}} restarts={{.RestartCount}}' tier-14ba1c6a-$c-x-api 2>/dev/null)
    rc=$(docker inspect -f '{{.RestartCount}}' tier-14ba1c6a-$c-x-api 2>/dev/null)
    [ "${rc:-0}" -ge 2 ] && break
    sleep 5
  done
  echo "container: $(docker inspect -f '{{.State.Status}} restarts={{.RestartCount}} health={{if .State.Health}}{{.State.Health.Status}}{{end}}' tier-14ba1c6a-$c-x-api 2>/dev/null)  /health -> $(curl -s -o /dev/null -m 3 -w '%{http_code}' http://127.0.0.1:$port/health)"
  echo "last log line: $(docker logs tier-14ba1c6a-$c-x-api 2>&1 | grep -v '^INFO:' | tail -1 | cut -c1-230)"
  if [ $ok = 1 ]; then
    python cc.py http://127.0.0.1:$port | head -2 | cut -c1-260
    python keyprobe.py http://127.0.0.1:$port "$c-$n" "" 2>&1 | cut -c1-200
  fi
done
