#!/usr/bin/env bash
# Store (or rotate) the Anthropic API key used by the page-reading runner on UIC.
# The key is typed at a hidden prompt, sent straight to UIC over SSH, and never echoed or saved
# on this machine. On UIC it lands in /opt/wocconwaker/secrets/anthropic-reader.env (root, 600),
# which only the runner reads; the bot's settings (.env) are not touched.
#
#   bash deploy/uic/store-anthropic-key.sh
set -euo pipefail

HOST="${UIC_SSH_HOST:-info@urbanindigenouscollective.org@100.71.124.8}"
SSH_KEY="${UIC_SSH_KEY:-$HOME/.ssh/uic-learning-deploy}"
DEST=/opt/wocconwaker/secrets/anthropic-reader.env

read -rsp "Anthropic API key (hidden): " K
echo
if [[ "$K" != sk-ant-* ]]; then
  echo "That doesn't look like an Anthropic API key (expected it to start with sk-ant-). Nothing saved." >&2
  exit 1
fi

printf 'ANTHROPIC_API_KEY=%s\n' "$K" | ssh -i "$SSH_KEY" -o BatchMode=yes "$HOST" \
  "wsl -u root -e bash -c \"umask 077; mkdir -p /opt/wocconwaker/secrets; cat > $DEST\""
unset K

ssh -i "$SSH_KEY" -o BatchMode=yes "$HOST" \
  "wsl -u root -e bash -c \"stat -c '%a %s' $DEST\"" | {
  read -r perms size
  echo "Saved on UIC: $DEST (permissions $perms, $size bytes)."
}
