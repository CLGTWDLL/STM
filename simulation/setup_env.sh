#!/usr/bin/env bash
set -euo pipefail
project_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
conda_bin="${STM_CONDA_BIN:-/home/lhh/miniconda3/condabin/conda}"
stm_prefix="${STM_CONDA_PREFIX:-/home/lhh/miniconda3/envs/stm_sim}"
command=create
if [[ -f "$stm_prefix/conda-meta/history" ]]; then
    command=install
fi
"$conda_bin" "$command" --prefix "$stm_prefix" --override-channels --channel conda-forge --yes \
    ngspice 'python>=3.10,<3.15' numpy scipy matplotlib-base pandas fonttools
STM_CONDA_BIN="$conda_bin" "$stm_prefix/bin/python" "$project_dir/src/verify_environment.py"
