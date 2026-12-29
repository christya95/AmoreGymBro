---
name: deploy-nas
description: Put the coach app live on the home NAS. Use when asked to deploy, push live, update the NAS, or ship the current branch.
---

# Deploy to the NAS

The app runs on the UGREEN NAS at `http://192.168.2.49:8787`. One script does the whole update from
this Mac: `deploy/deploy-from-mac.sh [git-ref]`. It needs no passwords once the one-time setup in
`docs/nas-mongodb.md` ("Deploy from the Mac") is done.

## Steps

1. Work out what to ship. Default is `HEAD` of the current checkout. If the user names a branch or
   says "what's on GitHub", run `git fetch` and pass `origin/<branch>`. Only committed files ship.
2. Say in one line which commit is going live (short hash and subject).
3. Run `deploy/deploy-from-mac.sh <ref>`. A build takes a few minutes; give it a long timeout.
4. Report the last line. `LIVE: ...` means the app answered after the update. `STOPPED: ...` means
   it did not finish: relay the reason as written.

## Rules

- Never type, ask for, or store a password. If the script says the NAS wants a password, the
  one-time setup is missing or SSH is off on the NAS: show the user the setup commands from
  `docs/nas-mongodb.md` and let them run those.
- Do not run `docker`, `sudo`, or the launcher on the NAS by hand, and never `--remove-orphans`.
  The updater recreates coach and Tailscale together through `start-coach.sh`.
- Do not edit files on the NAS. Changes go through a commit and this script.
- To roll back, deploy the previous commit: `deploy/deploy-from-mac.sh <older-ref>`.
- Secrets stay in 1Password. Never put a secret value in Git, a command line, or the chat.
