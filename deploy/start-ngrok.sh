#!/bin/sh
# Put the coach on its public ngrok address, behind the gate password. Run ON THE NAS with sudo:
#
#   sudo ./start-ngrok.sh your-name.ngrok-free.dev
#
# This makes the sign-in page reachable from the internet. Undo with: sudo ./stop-ngrok.sh
# Needs two fields in the 1Password item that holds APP_PASSWORD: NGROK_AUTHTOKEN and
# NGROK_GATE_PASSWORD (20+ letters and digits). No value is printed or written to disk here.
set -eu
cd "$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)"
fail() { printf '%s\n' "STOPPED: $1" >&2; exit 1; }
DOMAIN=${1:?Give your ngrok domain, for example your-name.ngrok-free.dev}
case $DOMAIN in *[!a-z0-9.-]*|.*|-*) fail "give the bare domain, without https:// or a path." ;; esac
for needed in nas-ngrok.compose.yml ngrok/run.sh ngrok/policy.yml ngrok/ngrok.yml stop-ngrok.sh .env.app.references .secrets/onepassword-token; do
  test -f "$needed" || fail "$needed is missing. Nothing was changed."
done

command -v curl >/dev/null || fail "curl is needed to check the link. Nothing was changed."

# Point at two more fields of the item that already holds the app password.
line=$(grep -m1 '^APP_PASSWORD=' .env.app.references) || fail "no APP_PASSWORD reference to copy the 1Password item from."
value=${line#APP_PASSWORD=}
quote=
case $value in
  \"*) quote=\"; value=${value#\"}; value=${value%\"} ;;
  \'*) quote=\'; value=${value#\'}; value=${value%\'} ;;
esac
case $value in op://*/*/*) ;; *) fail "the APP_PASSWORD reference is not an op:// reference." ;; esac
umask 077
for name in NGROK_AUTHTOKEN NGROK_GATE_PASSWORD; do
  printf '%s\n' "$name=${quote}${value%/*}/$name${quote}"
done > .env.ngrok.references

OP_SERVICE_ACCOUNT_TOKEN=$(cat .secrets/onepassword-token)
export OP_SERVICE_ACCOUNT_TOKEN
export NGROK_DOMAIN="$DOMAIN"
./bin/op run --env-file .env.ngrok.references -- sh -eu -c '
  unset OP_SERVICE_ACCOUNT_TOKEN
  compose() { docker compose -f nas-ngrok.compose.yml "$@"; }
  fail() { compose down >/dev/null 2>&1 || true; printf "%s\n" "STOPPED: $1 The public link is off." >&2; exit 1; }
  status() { curl -sS -o /dev/null -w "%{http_code}" -m 10 -H "ngrok-skip-browser-warning: 1" "$@" "https://$NGROK_DOMAIN/login" 2>/dev/null || true; }
  compose up -d --force-recreate || fail "the ngrok container did not start."
  # Fail closed: the link stays up only if strangers are refused and the gate password works.
  tries=0
  until [ "$(status)" = 401 ]; do
    [ "$(status)" != 200 ] || fail "the page opened without the gate password."
    tries=$((tries + 1))
    [ "$tries" -lt 15 ] || fail "ngrok did not answer as expected. Check: docker logs amoregymbro-ngrok-ngrok-1."
    sleep 2
  done
  # The password reaches curl through a pipe, not its command line.
  opened=$(printf "user = \"friend:%s\"\n" "$NGROK_GATE_PASSWORD" | status -K -)
  [ "$opened" = 200 ] || fail "the gate password did not open the sign-in page (HTTP $opened)."
'
printf '%s\n' "LIVE: https://$DOMAIN (gate user: friend). Strangers get 401. Turn it off with: sudo ./stop-ngrok.sh"
