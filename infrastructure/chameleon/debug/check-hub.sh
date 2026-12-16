#!/usr/bin/env bash
# Checks whether this computer can reach the DFTracer tutorial hub, and writes a short report
# that you can send to the instructors.
#
#   bash check-hub.sh https://129-114-109-237.sslip.io             # network checks only
#   bash check-hub.sh https://129-114-109-237.sslip.io alice       # also log in as alice
#
# With a username it asks for the access code (it is not echoed or written to the report),
# logs in, starts your server if needed and checks the live connection JupyterLab uses.
# Needs only bash and curl (macOS, Linux, Windows with Git Bash or WSL).

HUB=${1:-}
USER_NAME=${2:-}
if [ -z "$HUB" ]; then
  echo "usage: bash check-hub.sh HUB_URL [USERNAME]" >&2
  exit 2
fi
HUB=${HUB%/}
case "$HUB" in http://*|https://*) ;; *) HUB="https://$HUB" ;; esac
HOST=$(printf '%s' "$HUB" | sed -E 's#^https?://##; s#[:/].*$##')
REPORT="dftracer-hub-check-$(date +%Y%m%d-%H%M%S).txt"
TMP=$(mktemp -d 2>/dev/null || mktemp -d -t hubcheck)
JAR="$TMP/cookies"
trap 'rm -rf "$TMP"' EXIT
FAILS=0

say()  { printf '%s\n' "$*" | tee -a "$REPORT"; }
pass() { say "  PASS  $*"; }
fail() { say "  FAIL  $*"; FAILS=$((FAILS + 1)); }
info() { say "        $*"; }
CURL=(curl -sS --connect-timeout 10 --max-time 30)

say "DFTracer hub check  $(date -u +%Y-%m-%dT%H:%M:%SZ)"
say "hub:    $HUB"
say "system: $(uname -srm 2>/dev/null)"
say "curl:   $(curl --version 2>/dev/null | head -1 | cut -d' ' -f1-2)"
PROXIES=$(env | grep -iE '^(https?|all)_proxy=' | cut -d= -f1 | tr '\n' ' ')
say "proxy:  ${PROXIES:-none set}"
say ""

# 1. Name lookup. a-b-c-d.sslip.io must resolve to a.b.c.d.
say "1. Name lookup"
WANT=$(printf '%s' "$HOST" | sed -nE 's/^([0-9]+)-([0-9]+)-([0-9]+)-([0-9]+)\.sslip\.io$/\1.\2.\3.\4/p')
GOT=$( { getent ahostsv4 "$HOST" 2>/dev/null || getent hosts "$HOST" 2>/dev/null; } | awk '{print $1; exit}')
[ -z "$GOT" ] && GOT=$(dscacheutil -q host -a name "$HOST" 2>/dev/null | awk '/ip_address:/{print $2; exit}')
[ -z "$GOT" ] && GOT=$(nslookup "$HOST" 2>/dev/null | awk '/^Name:/{n=1} n && /^Address/{print $NF; exit}')
if [ -z "$GOT" ]; then
  fail "could not look up $HOST"
  info "Try another network (phone hotspot). Some DNS filters block sslip.io names."
elif [ -n "$WANT" ] && [ "$GOT" != "$WANT" ]; then
  fail "$HOST resolved to $GOT, expected $WANT (DNS filter or proxy in the way?)"
else
  pass "$HOST -> $GOT"
fi

# 2. HTTPS: reachable, certificate trusted, hub healthy.
say "2. HTTPS connection"
OUT=$("${CURL[@]}" -o /dev/null -w '%{http_code} %{time_connect} %{time_appconnect} %{time_total}' "$HUB/hub/health" 2>"$TMP/err")
read -r CODE T_CONN T_TLS T_ALL <<<"$OUT"
if [ "$CODE" = 200 ]; then
  pass "hub healthy (connect ${T_CONN}s, TLS ${T_TLS}s, total ${T_ALL}s)"
else
  fail "hub health returned '${CODE:-nothing}': $(head -1 "$TMP/err")"
  if "${CURL[@]}" -k -o /dev/null "$HUB/hub/health" 2>/dev/null; then
    ISSUER=$(curl -sv -k --max-time 15 "$HUB/hub/health" 2>&1 -o /dev/null | grep -i 'issuer:' | head -1 | sed 's/^[* ]*//')
    info "It works when the certificate is not checked, so something on this network replaces"
    info "the hub's certificate (a company proxy or antivirus). $ISSUER"
  else
    info "Cannot connect to $HOST from this network (firewall?). Try another network."
  fi
fi

# 3. The login page must be JupyterHub's, not a router or firewall block page.
say "3. Login page"
"${CURL[@]}" -o "$TMP/login.html" "$HUB/hub/login" 2>/dev/null
if grep -qi 'jupyterhub' "$TMP/login.html" 2>/dev/null; then
  pass "JupyterHub login page"
elif grep -qiE 'phishing|blocked|security|forbidden' "$TMP/login.html" 2>/dev/null; then
  fail "a block page came back instead of the hub: $(grep -oiE '<title>[^<]*' "$TMP/login.html" | head -1 | sed 's/<title>//')"
  info "Your router or network filter blocks the site. Use another network, or add an exception."
else
  fail "unexpected login page ($(wc -c <"$TMP/login.html" 2>/dev/null | tr -d ' ') bytes)"
fi
VERSION=$("${CURL[@]}" "$HUB/hub/api" 2>/dev/null | sed -nE 's/.*"version": *"([^"]+)".*/\1/p')
info "JupyterHub version: ${VERSION:-unknown}"

if [ -n "$USER_NAME" ]; then
  # 4. Log in with the access code.
  say "4. Log in as $USER_NAME"
  printf 'Access code (not shown): ' >&2
  read -rs CODE_IN; echo >&2
  "${CURL[@]}" -c "$JAR" -b "$JAR" -o /dev/null "$HUB/hub/login"
  XSRF=$(awk '$6=="_xsrf"{print $7}' "$JAR")
  OUT=$("${CURL[@]}" -c "$JAR" -b "$JAR" -o /dev/null -w '%{http_code} %{redirect_url}' \
    --data-urlencode "username=$USER_NAME" --data-urlencode "password=$CODE_IN" \
    --data-urlencode "_xsrf=$XSRF" "$HUB/hub/login?_xsrf=$XSRF")
  unset CODE_IN
  if [ "${OUT%% *}" = 302 ]; then
    pass "logged in"

    # 5. Your server: start it if needed and wait until it answers.
    say "5. Your JupyterLab server"
    "${CURL[@]}" -c "$JAR" -b "$JAR" -o /dev/null -L --max-time 60 "$HUB/hub/spawn/$USER_NAME"
    START=$(date +%s); CODE=""
    while [ $(( $(date +%s) - START )) -lt 300 ]; do
      # Opening Lab like a browser also finishes the server's own sign-in step.
      LAB=$("${CURL[@]}" -c "$JAR" -b "$JAR" -L -o /dev/null -w '%{http_code} %{url_effective}' "$HUB/user/$USER_NAME/lab")
      case "$LAB" in "200 $HUB/user/$USER_NAME/lab"*)
        CODE=$("${CURL[@]}" -c "$JAR" -b "$JAR" -o /dev/null -w '%{http_code}' "$HUB/user/$USER_NAME/api/status")
        [ "$CODE" = 200 ] && break ;;
      *) CODE=${LAB%% *} ;;
      esac
      sleep 10
    done
    if [ "$CODE" = 200 ]; then
      pass "server answers (ready after about $(( $(date +%s) - START ))s)"

      # 6. Kernels and terminals use WebSockets; some proxies and firewalls block them.
      say "6. Live connection (WebSocket)"
      XSRF=$(awk -v p="/user/$USER_NAME/" '$3==p && $6=="_xsrf"{print $7}' "$JAR")
      # The connection stays open after the handshake, so curl stops at its time limit.
      WS=$(curl -s --http1.1 --max-time 8 -b "$JAR" -o /dev/null -w '%{http_code}' \
        -H "Connection: Upgrade" -H "Upgrade: websocket" -H "Sec-WebSocket-Version: 13" \
        -H "Sec-WebSocket-Key: ZGZ0cmFjZXItaHViLWNoZWNr" -H "Origin: $HUB" \
        "$HUB/user/$USER_NAME/api/events/subscribe?_xsrf=$XSRF" 2>/dev/null)
      if [ "$WS" = 101 ]; then
        pass "WebSocket opened (notebook kernels and terminals will connect)"
      else
        fail "WebSocket refused (HTTP ${WS:-none}). Kernels and terminals will not connect from this network."
        info "Often a company proxy or VPN. Try another network or turn the VPN off."
      fi
    else
      fail "your server did not answer within 5 minutes (last HTTP $CODE)"
      info "Tell the instructors your username; they can see why from the admin page."
    fi
  else
    fail "login refused (HTTP ${OUT%% *}). Check the access code."
  fi
fi

say ""
if [ "$FAILS" = 0 ]; then
  say "All checks passed."
else
  say "$FAILS check(s) failed."
fi
say "Report saved to $(pwd)/$REPORT : send it to the instructors if you need help."
