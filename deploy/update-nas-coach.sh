#!/bin/sh
# Update the NAS coach from an uploaded source bundle, then recreate coach + Tailscale through the
# existing launcher. Run ON THE NAS with sudo, from anywhere:
#
#   sudo sh update-nas-coach.sh /home/Joss/bundle.tar [--with-trainer]
#
# The bundle is a tar of app/, Dockerfile, requirements.txt, entrypoint.sh and .dockerignore.
# --with-trainer also wires the optional read-only trainer login: it adds a TRAINER_PASSWORD
# reference beside the existing APP_PASSWORD reference (same 1Password item, field named
# TRAINER_PASSWORD) and checks privately that it resolves before any container is touched.
# No secret value is printed, stored in a file here, or passed as an argument.
set -eu

BASE=${AMOREGYMBRO_BASE:-/home/Joss/AmoreGymBro}
BUNDLE=${1:?Give the path of the uploaded bundle tar}
WITH_TRAINER=${2:-}
STAMP=$(date +%Y%m%d-%H%M%S)

fail() { printf '%s\n' "STOPPED: $1" >&2; exit 1; }

test -f "$BUNDLE" || fail "bundle not found. Nothing was changed."
# Work from a private copy, so the upload cannot be swapped between the checks and the unpacking.
UPLOAD=$BUNDLE
BUNDLE=$(mktemp)
trap 'rm -f "$BUNDLE"' EXIT
cat "$UPLOAD" > "$BUNDLE"
cd "$BASE" || fail "$BASE not found. Nothing was changed."
for needed in nas-coach.compose.yml nas-tailscale.compose.yml start-coach.sh .env.app.references source/app; do
  test -e "$needed" || fail "$BASE/$needed is missing. Nothing was changed."
done
tar -tf "$BUNDLE" app/main.py Dockerfile requirements.txt entrypoint.sh >/dev/null 2>&1 \
  || fail "the bundle is incomplete. Nothing was changed."
# This script can run as root without a password (see install-nas-updater.sh), so the bundle is
# untrusted input: plain files and folders only, with no absolute paths, "..", or links.
if tar -tf "$BUNDLE" 2>/dev/null | grep -Eq '^/|(^|/)\.\.(/|$)'; then
  fail "the bundle has an absolute or parent path. Nothing was changed."
fi
if tar -tvf "$BUNDLE" | grep -Evq '^[-d]'; then
  fail "the bundle has a link or special file. Nothing was changed."
fi

# Settings first, so a bad reference stops the update before the source or containers change.
cp -p nas-coach.compose.yml "nas-coach.compose.yml.before-$STAMP"
cp -p .env.app.references ".env.app.references.before-$STAMP"
restore_settings() {
  cp -p "nas-coach.compose.yml.before-$STAMP" nas-coach.compose.yml
  cp -p ".env.app.references.before-$STAMP" .env.app.references
}

if ! grep -q 'TRAINER_PASSWORD' nas-coach.compose.yml; then
  # Empty by default, so the trainer login stays off until a password reference exists.
  sed -i '/^      APP_SECRET:/a\      TRAINER_PASSWORD: ${TRAINER_PASSWORD:-}' nas-coach.compose.yml
  grep -q 'TRAINER_PASSWORD' nas-coach.compose.yml \
    || { restore_settings; fail "could not add TRAINER_PASSWORD to nas-coach.compose.yml. Settings restored."; }
fi

if [ "$WITH_TRAINER" = "--with-trainer" ]; then
  if ! grep -q '^TRAINER_PASSWORD=' .env.app.references; then
    line=$(grep -m1 '^APP_PASSWORD=' .env.app.references) \
      || { restore_settings; fail "no APP_PASSWORD reference to copy the 1Password item from. Settings restored."; }
    value=${line#APP_PASSWORD=}
    quote=
    case $value in
      \"*\") quote=\"; value=${value#\"}; value=${value%\"} ;;
      \'*\') quote=\'; value=${value#\'}; value=${value%\'} ;;
    esac
    case $value in
      op://*/*/*) ;;
      *) restore_settings; fail "APP_PASSWORD is not a 1Password reference. Settings restored." ;;
    esac
    printf '%s\n' "TRAINER_PASSWORD=${quote}${value%/*}/TRAINER_PASSWORD${quote}" >> .env.app.references
  fi
  # Resolve inside op run only: length and distinctness are checked without printing either value.
  OP_SERVICE_ACCOUNT_TOKEN=$(cat .secrets/onepassword-token)
  export OP_SERVICE_ACCOUNT_TOKEN
  if ! ./bin/op run --env-file .env.app.references -- sh -c \
      'unset OP_SERVICE_ACCOUNT_TOKEN; [ "${#TRAINER_PASSWORD}" -ge 10 ] && [ "$TRAINER_PASSWORD" != "$APP_PASSWORD" ]' >/dev/null 2>&1; then
    restore_settings
    fail "the trainer password did not resolve, is shorter than 10 characters, or equals the app password.
Add a field named TRAINER_PASSWORD to the same 1Password item as the app password, then run this again.
Settings restored; the running app was not touched."
  fi
  unset OP_SERVICE_ACCOUNT_TOKEN
fi

cp -a source "source.before-$STAMP"
tar --no-same-owner -xf "$BUNDLE" -C source app Dockerfile requirements.txt entrypoint.sh .dockerignore

docker tag amoregymbro-coach:local "amoregymbro-coach:before-$STAMP" 2>/dev/null || true
docker build -t amoregymbro-coach:local source \
  || fail "the image build failed. The running app was not touched; previous source is source.before-$STAMP."

# The launcher recreates coach and Tailscale together; never replace the coach alone.
./start-coach.sh || fail "the launcher failed. Check container health; rollback image is amoregymbro-coach:before-$STAMP."

rm -f "$UPLOAD"
printf '%s\n' "UPDATED. Rollback image: amoregymbro-coach:before-$STAMP. Previous source: $BASE/source.before-$STAMP."
