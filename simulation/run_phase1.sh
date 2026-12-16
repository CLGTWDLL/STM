#!/usr/bin/env bash
set -euo pipefail
project_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
stm_prefix="${STM_CONDA_PREFIX:-/home/lhh/miniconda3/envs/stm_sim}"
export PYTHONDONTWRITEBYTECODE=1

if [[ ! -x "$stm_prefix/bin/python" || ! -x "$stm_prefix/bin/ngspice" ]]; then
    "$project_dir/setup_env.sh"
else
    "$stm_prefix/bin/python" "$project_dir/src/verify_environment.py"
fi

for step in fetch_models prepare_ngspice_models extract_circuit_truth verify_power verify_models; do
    "$stm_prefix/bin/python" "$project_dir/src/$step.py"
done
