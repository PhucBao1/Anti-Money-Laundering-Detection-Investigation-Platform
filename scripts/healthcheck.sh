#!/usr/bin/env bash
# Health gate: wait until every service on the end-to-end path reports ready.
set -euo pipefail

TIMEOUT="${SMOKE_TIMEOUT:-120}"   # seconds to wait per endpoint

# name|readiness URL, on the ports published by compose.
ENDPOINTS=(
    "ingestion|http://localhost:${INGESTION_PORT:-8000}/ready"
    "scoring|http://localhost:${SCORING_PORT:-8002}/ready"
    "cases|http://localhost:${CASES_PORT:-8003}/ready"
)

wait_ready() {
    local name="$1" url="$2" deadline=$(( SECONDS + TIMEOUT ))
    printf '  %-10s ' "$name"
    while (( SECONDS < deadline )); do
        if curl -fsS -o /dev/null "$url" 2>/dev/null; then
            echo "ready"
            return 0
        fi
        printf '.'
        sleep 2
    done
    echo "TIMEOUT after ${TIMEOUT}s ($url)"
    return 1
}

echo "waiting for the platform to become ready:"
failed=0
for entry in "${ENDPOINTS[@]}"; do
    wait_ready "${entry%%|*}" "${entry##*|}" || failed=1
done

if (( failed )); then
    echo "platform did NOT come up cleanly — check 'make logs'"
    exit 1
fi
echo "platform is ready."
