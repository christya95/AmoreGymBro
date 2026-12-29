#!/bin/sh
# Take the public ngrok link offline. Run ON THE NAS with sudo. The coach, MongoDB and Tailscale keep running.
set -eu
cd "$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)"
# Compose insists on these values even to stop; placeholders are enough.
NGROK_AUTHTOKEN=unused NGROK_GATE_PASSWORD=unused NGROK_DOMAIN=unused \
  docker compose -f nas-ngrok.compose.yml down
printf '%s\n' "OFF: the public link is down."
