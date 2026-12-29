#!/bin/sh
# Container entrypoint: fill the templates in memory, check them, then start the one endpoint.
set -eu
umask 077
fail() { printf '%s\n' "STOPPED: $1" >&2; exit 1; }
# A plain alphabet keeps the value from changing the YAML or policy expressions around it.
case ${NGROK_GATE_PASSWORD:-} in
  ''|*[!A-Za-z0-9_-]*) fail "the gate password may use only letters, digits, - and _." ;;
esac
[ "${#NGROK_GATE_PASSWORD}" -ge 20 ] && [ "${#NGROK_GATE_PASSWORD}" -le 100 ] || fail "the gate password needs 20 to 100 characters."
case ${NGROK_DOMAIN:-} in
  ''|*[!a-z0-9.-]*) fail "the ngrok domain is missing or malformed." ;;
esac
[ -n "${NGROK_AUTHTOKEN:-}" ] || fail "the ngrok authtoken is missing."
# Shell builtins only, so the password never appears in a process list.
while IFS= read -r line; do
  case $line in
    *__GATE_PASSWORD__\"*) printf '%s%s%s\n' "${line%%__GATE_PASSWORD__*}" "$NGROK_GATE_PASSWORD" "${line#*__GATE_PASSWORD__}" ;;
    *) printf '%s\n' "$line" ;;
  esac
done < /config/policy.yml > /tmp/policy.yml
while IFS= read -r line; do
  case $line in
    *__DOMAIN__*) printf '%s%s%s\n' "${line%%__DOMAIN__*}" "$NGROK_DOMAIN" "${line#*__DOMAIN__}" ;;
    *) printf '%s\n' "$line" ;;
  esac
done < /config/ngrok.yml > /tmp/ngrok.yml
unset NGROK_GATE_PASSWORD
ngrok config check --config /tmp/ngrok.yml
exec ngrok start --config /tmp/ngrok.yml hero-academy
