#!/usr/bin/env bash
# Prefer UIC for overnight Phase 3 waits — Mac-side waiters die on sleep.
# Set PHASE3_ALLOW_LOCAL=1 to force the old local nohup path.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

if [[ "${PHASE3_ALLOW_LOCAL:-0}" != "1" ]]; then
  echo "Phase 3 waiters must run on UIC (Mac sleep kills the queue)."
  echo "Delegating to scripts/queue_phase3_qwen_validation_uic.sh"
  echo "(Set PHASE3_ALLOW_LOCAL=1 to force a local Mac waiter — not recommended.)"
  exec bash "$ROOT/scripts/queue_phase3_qwen_validation_uic.sh"
fi

set -a
# shellcheck disable=SC1091
source "$ROOT/scripts/load_repo_env.sh" "$ROOT"
set +a

LOG="${PHASE3_VALIDATE_LOG:-data/backups/phase3_qwen_validation.log}"
PIDFILE="${PHASE3_VALIDATE_PIDFILE:-data/backups/phase3_qwen_validation.pid}"

mkdir -p data/backups

if [[ -f "$PIDFILE" ]]; then
  old_pid="$(cat "$PIDFILE" 2>/dev/null || true)"
  if [[ -n "$old_pid" ]] && kill -0 "$old_pid" 2>/dev/null; then
    echo "Phase 3 validation already running (PID $old_pid). Log: $LOG"
    exit 0
  fi
fi

export DRIVE_INGEST_FORCE_FULL="${DRIVE_INGEST_FORCE_FULL:-1}"
export EXTRACT_PARALLEL_WORKERS="${EXTRACT_PARALLEL_WORKERS:-2}"
export PDF_OCR_PARALLEL_WORKERS="${PDF_OCR_PARALLEL_WORKERS:-2}"
export OLLAMA_KEEP_ALIVE="${INGEST_OLLAMA_KEEP_ALIVE:-10m}"
export PYTHONUNBUFFERED=1
export DRIVE_STAGING_BASE="${DRIVE_STAGING_BASE:-woccon_language/drive_staging_qwen_validate}"
# Local Mac waiter still needs remote probe.
export UIC_LLM_WAIT_REMOTE="${UIC_LLM_WAIT_REMOTE:-1}"

nohup bash scripts/run_phase3_queued.sh >>"$LOG" 2>&1 &

echo $! >"$PIDFILE"
echo "Queued Phase 3 Qwen validation LOCAL (PID $(cat "$PIDFILE"))."
echo "WARNING: laptop sleep will kill this waiter. Prefer queue_phase3_qwen_validation_uic.sh"
echo "Monitor: tail -f $LOG"
