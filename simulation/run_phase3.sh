#!/usr/bin/env bash
set -euo pipefail
project_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
stm_prefix="${STM_CONDA_PREFIX:-/home/lhh/miniconda3/envs/stm_sim}"
export PYTHONDONTWRITEBYTECODE=1

if [[ ! -x "$stm_prefix/bin/python" || ! -x "$stm_prefix/bin/ngspice" ]]; then
    "$project_dir/setup_env.sh"
fi

for stage in tia_dc_check ads8685 piezo_clarity figures summary; do
    printf 'Phase 3 %s\n' "$stage"
    "$stm_prefix/bin/python" "$project_dir/src/phase3_$stage.py"
done
