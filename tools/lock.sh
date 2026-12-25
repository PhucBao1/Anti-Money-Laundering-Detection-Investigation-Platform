#!/usr/bin/env bash
# Regenerate the pinned dependency sets. Dev is resolved first and constrains every
# service, so tests and images run the same versions.
set -euo pipefail
cd "$(dirname "$0")/.."

UV=(uv pip compile --quiet --python-version 3.10
    --python-platform x86_64-unknown-linux-gnu --no-annotate --no-header)

mkdir -p requirements
{
  echo "--extra-index-url https://download.pytorch.org/whl/cpu"
  "${UV[@]}" pyproject.toml libs/fincrime_core/pyproject.toml --torch-backend cpu \
    --extra ingestion --extra serving --extra materializer --extra case_manager \
    --extra rag --extra pipelines --extra spark --extra ml --extra tools --extra dev
} > requirements/dev.lock.tmp
mv requirements/dev.lock.tmp requirements/dev.lock

constraints=$(mktemp --suffix=.txt)
trap 'rm -f "$constraints"' EXIT
grep -v '^--' requirements/dev.lock > "$constraints"

for service in ingestion_api model_serving case_manager feature_materializer; do
  dir="services/$service"
  # The local library is installed from source, so only its dependencies are pinned.
  grep -v '^-e' "$dir/requirements.txt" \
    | "${UV[@]}" - libs/fincrime_core/pyproject.toml --constraint "$constraints" > "$dir/requirements.lock"
done
