#!/usr/bin/env bash
# Wait until peer GPU jobs release the shared UIC LLM, then flock and run.
#
# Peers (any one blocks start):
#   - policy tracker: python …/run_discovery.py
#   - Woccon ingest / Phase 3 validate: drive_ingest.py
#
# When already on UIC, set UIC_LLM_WAIT_REMOTE=0 (local pgrep only).
# SSH probe failures are retried as "unknown" — they do NOT count as busy.
set -euo pipefail
POLL_SEC="${UIC_LLM_WAIT_POLL_SEC:-60}"
MAX_WAIT_SEC="${UIC_LLM_WAIT_MAX_SEC:-86400}"
LOCK_FILE="${UIC_LLM_LOCK_FILE:-/tmp/woccon_uic_llm.lock}"
SSH_KEY="${INGEST_SSH_KEY:-$HOME/.ssh/uic-learning-deploy}"
SSH_HOST="${INGEST_SSH_HOST:-100.71.124.8}"
SSH_USER="${INGEST_SSH_USER:-info@urbanindigenouscollective.org}"
# 1 = also SSH to UIC for pgrep (Mac-side waiters). 0 = local only (UIC waiters).
WAIT_REMOTE="${UIC_LLM_WAIT_REMOTE:-1}"

_local_gpu_busy_reason() {
  # Bracket trick so pgrep does not match this script / ssh probe command lines.
  if pgrep -f 'python[^ ]* .*run_discovery\.py' >/dev/null 2>&1 \
    || pgrep -f '[r]un_discovery\.py' >/dev/null 2>&1; then
    echo "local:run_discovery"
    return 0
  fi
  if pgrep -f '[d]rive_ingest\.py' >/dev/null 2>&1; then
    echo "local:drive_ingest"
    return 0
  fi
  return 1
}

_remote_gpu_busy_reason() {
  [[ "$WAIT_REMOTE" == "0" ]] && return 1
  [[ ! -f "$SSH_KEY" ]] && return 1
  local out
  out="$(ssh -i "$SSH_KEY" -o ConnectTimeout=15 -o StrictHostKeyChecking=accept-new \
    "${SSH_USER}@${SSH_HOST}" \
    'wsl -e bash -lc "pgrep -f \"[r]un_discovery\\.py\" >/dev/null 2>&1 && echo discovery; pgrep -f \"[d]rive_ingest\\.py\" >/dev/null 2>&1 && echo ingest; true"' \
    2>/dev/null || echo "__ssh_fail__")"
  if [[ "$out" == "__ssh_fail__" ]]; then
    echo "remote:ssh_unknown"
    return 0
  fi
  if [[ "$out" == *discovery* ]]; then
    echo "remote:run_discovery"
    return 0
  fi
  if [[ "$out" == *ingest* ]]; then
    echo "remote:drive_ingest"
    return 0
  fi
  return 1
}

_gpu_busy_reason() {
  local reason
  if reason="$(_local_gpu_busy_reason)"; then
    echo "$reason"
    return
  fi
  if reason="$(_remote_gpu_busy_reason)"; then
    echo "$reason"
    return
  fi
  echo "idle"
}

echo "=== $(date -Iseconds) waiting for UIC LLM idle (max ${MAX_WAIT_SEC}s, remote=${WAIT_REMOTE}) ==="
elapsed=0
ssh_unknown_streak=0
while true; do
  reason="$(_gpu_busy_reason)"
  if [[ "$reason" == "idle" ]]; then
    break
  fi
  if [[ "$reason" == "remote:ssh_unknown" ]]; then
    # Do not treat probe failures as a busy peer — keep waiting, but do not
    # burn the whole max-wait budget on a dead SSH path.
    ssh_unknown_streak=$((ssh_unknown_streak + 1))
    echo "  $(date -Iseconds) GPU status unknown (SSH probe failed); sleep ${POLL_SEC}s (streak=${ssh_unknown_streak})"
    if [[ "$ssh_unknown_streak" -ge 30 ]]; then
      echo "ERROR: SSH probe failed ${ssh_unknown_streak} times — fix connectivity or set UIC_LLM_WAIT_REMOTE=0 on UIC" >&2
      exit 1
    fi
  else
    ssh_unknown_streak=0
    if [[ "$elapsed" -ge "$MAX_WAIT_SEC" ]]; then
      echo "Timeout waiting for LLM idle after ${MAX_WAIT_SEC}s (last: $reason)" >&2
      exit 1
    fi
    echo "  $(date -Iseconds) GPU busy ($reason); sleep ${POLL_SEC}s"
  fi
  date -Iseconds >"${PHASE3_VALIDATE_HEARTBEAT:-data/backups/phase3_qwen_validation.heartbeat}" 2>/dev/null || true
  sleep "$POLL_SEC"
  if [[ "$reason" != "remote:ssh_unknown" ]]; then
    elapsed=$((elapsed + POLL_SEC))
  fi
done

echo "=== $(date -Iseconds) acquiring GPU lock ${LOCK_FILE} ==="
exec 200>"$LOCK_FILE"
if ! flock -w "$MAX_WAIT_SEC" 200; then
  echo "Timeout waiting for GPU lock after ${MAX_WAIT_SEC}s" >&2
  exit 1
fi
echo "=== $(date -Iseconds) starting: $* ==="
exec "$@"
