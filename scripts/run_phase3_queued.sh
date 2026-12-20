#!/usr/bin/env bash
# Background worker: wait for peer GPU jobs, then run Phase 3 focused Qwen validation.
# On UIC, queue_phase3_qwen_validation_uic.sh sets UIC_LLM_WAIT_REMOTE=0.
set -uo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
if [[ -f "$ROOT/scripts/load_repo_env.sh" ]]; then
  set -a
  # shellcheck disable=SC1091
  source "$ROOT/scripts/load_repo_env.sh" "$ROOT"
  set +a
elif [[ -f "$ROOT/.env" ]]; then
  set -a
  # shellcheck disable=SC1091
  source "$ROOT/.env"
  set +a
fi

LOG="${PHASE3_VALIDATE_LOG:-data/backups/phase3_qwen_validation.log}"
HEARTBEAT="${PHASE3_VALIDATE_HEARTBEAT:-data/backups/phase3_qwen_validation.heartbeat}"
PIDFILE="${PHASE3_VALIDATE_PIDFILE:-data/backups/phase3_qwen_validation.pid}"

mkdir -p data/backups
echo "=== $(date -Iseconds) Phase 3 worker started (waiting for GPU idle, remote=${UIC_LLM_WAIT_REMOTE:-1}) ===" >>"$LOG"
date -Iseconds >"$HEARTBEAT"
echo $$ >"$PIDFILE"

cleanup() {
  local rc=$?
  if [[ -f "$PIDFILE" ]] && [[ "$(cat "$PIDFILE" 2>/dev/null || true)" == "$$" ]]; then
    rm -f "$PIDFILE"
  fi
  exit "$rc"
}
trap cleanup EXIT

if bash scripts/wait_for_uic_llm_idle.sh bash scripts/run_phase3_validation_sequence.sh >>"$LOG" 2>&1; then
  echo "=== $(date -Iseconds) Phase 3 complete ===" >>"$LOG"
  exit 0
fi
rc=$?
echo "=== $(date -Iseconds) Phase 3 failed rc=$rc ===" >>"$LOG"
exit "$rc"
