#!/bin/sh
set -eu
dir="$(cd "$(dirname "$0")" && pwd)"
lib="$dir/../../.runtime/survey-py311"
if [ -d "$lib" ]; then export PYTHONPATH="$lib"; fi
export OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 OMP_NUM_THREADS=4
exec python3 -B "$dir/generate.py" "$@"
