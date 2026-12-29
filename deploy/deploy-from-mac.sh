#!/bin/sh
# Put a commit live on the NAS from this Mac, with no password prompts:
#
#   deploy/deploy-from-mac.sh [git-ref]        default: HEAD of the current checkout
#
# Needs the one-time setup in docs/nas-mongodb.md ("Deploy from the Mac"): SSH turned on in the NAS
# settings, this Mac's SSH key on the NAS, and install-nas-updater.sh run once on the NAS.
# It bundles committed files only, uploads them, runs the root-owned updater, and waits for the app.
set -eu

NAS=${AMORE_NAS:-Joss@192.168.2.49}
PORT=${AMORE_PORT:-8787}
REF=${1:-HEAD}
LOGIN=${NAS%@*}
HOST=${NAS#*@}
BUNDLE=/home/$LOGIN/coach-bundle.tar
UPDATER=/usr/local/sbin/amore-update-coach
FLAG=--with-trainer
[ "${AMORE_WITH_TRAINER:-1}" = 0 ] && FLAG=

fail() { printf '%s\n' "STOPPED: $1" >&2; exit 1; }
remote() { ssh -o BatchMode=yes -o ConnectTimeout=8 "$NAS" "$@"; }

cd "$(git rev-parse --show-toplevel)"
commit=$(git rev-parse --short "$REF^{commit}") || fail "$REF is not a commit here."
subject=$(git log -1 --format=%s "$commit")
git diff --quiet HEAD -- app Dockerfile requirements.txt entrypoint.sh .dockerignore 2>/dev/null \
  || printf '%s\n' "Note: uncommitted changes are not included. Deploying commit $commit as committed."

remote true 2>/dev/null || fail "could not log in to $NAS without a password.
Check that SSH is turned on in the NAS settings and that this Mac's SSH key is installed (ssh-copy-id $NAS). Nothing was changed."
# shellcheck disable=SC2086
remote "sudo -n -l $UPDATER $BUNDLE $FLAG" >/dev/null 2>&1 || fail "the NAS still asks for the sudo password.
Run the one-time setup in docs/nas-mongodb.md (install-nas-updater.sh). Nothing was changed."

printf '%s\n' "Deploying $commit ($subject) to $HOST ..."
git archive --format=tar "$commit" app Dockerfile requirements.txt entrypoint.sh .dockerignore \
  | remote "umask 077; cat > $BUNDLE" || fail "the upload failed. Nothing was changed."
# shellcheck disable=SC2086
remote "sudo -n $UPDATER $BUNDLE $FLAG" || fail "the update did not finish; read the lines above. The updater names the rollback image if it got that far."

tries=0
until curl -fsS -m 5 -o /dev/null "http://$HOST:$PORT/login"; do
  tries=$((tries + 1))
  [ "$tries" -ge 18 ] && fail "the update ran but http://$HOST:$PORT/login did not answer within 90 seconds. Check container health."
  sleep 5
done
printf '%s\n' "LIVE: commit $commit is running at http://$HOST:$PORT"
