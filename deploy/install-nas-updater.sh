#!/bin/sh
# One-time setup ON THE NAS so an update no longer asks for the sudo password:
#
#   sudo sh install-nas-updater.sh [path-to-update-nas-coach.sh]     install or refresh
#   sudo sh install-nas-updater.sh --remove                          undo
#
# It installs a root-owned copy of update-nas-coach.sh and one sudoers rule that lets the NAS login
# run exactly that copy, on exactly one bundle path, without a password. Nothing else becomes
# passwordless. What this grants: whoever can log in to the NAS as that user (for example with the
# Mac's SSH key) can replace the coach app's code. Remove it with --remove if that stops being OK.
set -eu

SBIN=${AMORE_SBIN:-/usr/local/sbin}
SUDOERS_DIR=${AMORE_SUDOERS_DIR:-/etc/sudoers.d}
SUDOERS_MAIN=${AMORE_SUDOERS_MAIN:-/etc/sudoers}
TARGET=$SBIN/amore-update-coach
RULE=$SUDOERS_DIR/amore-coach-update
LOGIN=${SUDO_USER:-Joss}
BUNDLE=/home/$LOGIN/coach-bundle.tar

fail() { printf '%s\n' "STOPPED: $1" >&2; exit 1; }

[ "$(id -u)" = 0 ] || fail "run this with sudo. Nothing was changed."
case $LOGIN in
  root|*[!A-Za-z0-9_-]*|'') fail "run this with sudo from your normal NAS login, not as root. Nothing was changed." ;;
esac

if [ "${1:-}" = "--remove" ]; then
  rm -f "$RULE" "$TARGET"
  printf '%s\n' "REMOVED. Updates ask for the sudo password again."
  exit 0
fi

SOURCE=${1:-/home/$LOGIN/update-nas-coach.sh}
test -f "$SOURCE" || fail "$SOURCE not found. Nothing was changed."
sh -n "$SOURCE" || fail "$SOURCE is not a valid script. Nothing was changed."
command -v visudo >/dev/null 2>&1 || fail "visudo is missing, so the rule cannot be checked. Nothing was changed."
grep -Eq "^[#@]includedir[[:space:]]+$SUDOERS_DIR/?[[:space:]]*$" "$SUDOERS_MAIN" \
  || fail "$SUDOERS_MAIN does not read $SUDOERS_DIR. Nothing was changed."

mkdir -p "$SBIN"
# A folder the login could write to would let it swap the script and run anything as root.
for folder in "$SBIN" "$(dirname "$SBIN")" "$SUDOERS_DIR"; do
  [ "$(stat -c '%U' "$folder")" = root ] || fail "$folder is not owned by root. Nothing was changed."
  case $(stat -c '%a' "$folder") in *[2367]) fail "$folder is writable by everyone. Nothing was changed." ;; esac
  if sudo -u "$LOGIN" test -w "$folder"; then fail "$LOGIN can write to $folder. Nothing was changed."; fi
done

draft=$(mktemp)
trap 'rm -f "$draft"' EXIT
printf '%s\n' "$LOGIN ALL=(root) NOPASSWD: $TARGET $BUNDLE, $TARGET $BUNDLE --with-trainer" > "$draft"
visudo -cf "$draft" >/dev/null || fail "the sudoers rule did not validate. Nothing was changed."

# Some systems ship files in sudoers.d that already fail the strict whole-system check (for example a
# README with the wrong mode). Only a check that passed before and fails now is this rule's fault.
before=0; visudo -c >/dev/null 2>&1 || before=1

install -o root -g root -m 0755 "$SOURCE" "$TARGET"
install -o root -g root -m 0440 "$draft" "$RULE"
if [ "$before" = 0 ] && ! visudo -c >/dev/null 2>&1; then
  rm -f "$RULE"; fail "sudoers failed its check with the new rule, so the rule was removed."
fi
# The real test: the login can now run the updater, and still nothing else, without a password.
if ! sudo -u "$LOGIN" sudo -n -l "$TARGET" "$BUNDLE" --with-trainer >/dev/null 2>&1; then
  rm -f "$RULE"; fail "the rule did not take effect for $LOGIN, so it was removed."
fi
if sudo -u "$LOGIN" sudo -n true >/dev/null 2>&1; then
  printf '%s\n' "Note: $LOGIN could already run other commands without a password before this change."
fi

printf '%s\n' "INSTALLED. $LOGIN can run $TARGET on $BUNDLE without a password. Undo: sudo sh $0 --remove"
