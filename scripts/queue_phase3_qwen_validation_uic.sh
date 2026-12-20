#!/usr/bin/env bash
# Deploy and queue Phase 3 Qwen validation on UIC (persists after Mac disconnect).
# Uses SSH stdin (bash -s) so nested quoting cannot kill the remote nohup.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

echo "=== Deploy to UIC ==="
./scripts/deploy_uic_ingest.sh

REMOTE_DIR="${INGEST_REMOTE_ROOT:-/root/WocconWaker}"
SSH_HOST="${INGEST_SSH_HOST:-100.71.124.8}"
SSH_USER="${INGEST_SSH_USER:-info@urbanindigenouscollective.org}"
SSH_KEY="${INGEST_SSH_KEY:-$HOME/.ssh/uic-learning-deploy}"

echo "=== Queue Phase 3 on UIC (local GPU wait + flock, then sequence) ==="
# shellcheck disable=SC2087
ssh -i "$SSH_KEY" -o StrictHostKeyChecking=accept-new "${SSH_USER}@${SSH_HOST}" \
  wsl -e bash -s <<EOF
set -euo pipefail
cd "${REMOTE_DIR}"
mkdir -p data/backups
chmod +x scripts/run_phase3_queued.sh scripts/run_phase3_validation_sequence.sh scripts/wait_for_uic_llm_idle.sh

PIDFILE=data/backups/phase3_qwen_validation.pid
LOG=data/backups/phase3_qwen_validation.log
if [[ -f "\$PIDFILE" ]]; then
  old="\$(cat "\$PIDFILE" 2>/dev/null || true)"
  if [[ -n "\$old" ]] && kill -0 "\$old" 2>/dev/null; then
    echo "Phase 3 already running on UIC (PID \$old). Log: \$LOG"
    exit 0
  fi
fi

# Already on UIC: pgrep locally; do not SSH back to ourselves.
export UIC_LLM_WAIT_REMOTE=0
export PHASE3_VALIDATE_LOG="\$LOG"
export PHASE3_VALIDATE_HEARTBEAT=data/backups/phase3_qwen_validation.heartbeat
export DRIVE_INGEST_FORCE_FULL="\${DRIVE_INGEST_FORCE_FULL:-1}"
export EXTRACT_PARALLEL_WORKERS="\${EXTRACT_PARALLEL_WORKERS:-2}"
export PDF_OCR_PARALLEL_WORKERS="\${PDF_OCR_PARALLEL_WORKERS:-2}"
export PYTHONUNBUFFERED=1
export DRIVE_STAGING_BASE="\${DRIVE_STAGING_BASE:-woccon_language/drive_staging_qwen_validate}"

nohup bash scripts/run_phase3_queued.sh >>"\$LOG" 2>&1 &
echo \$! >"\$PIDFILE"
echo "Queued Phase 3 on UIC PID \$(cat "\$PIDFILE")"
EOF

echo "Queued on UIC. Monitor:"
echo "  ssh -i ${SSH_KEY} ${SSH_USER}@${SSH_HOST} \"wsl -e bash -lc 'tail -f ${REMOTE_DIR}/data/backups/phase3_qwen_validation.log'\""
