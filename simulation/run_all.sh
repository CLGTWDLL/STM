#!/usr/bin/env bash
set -euo pipefail

project_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
stm_prefix="${STM_CONDA_PREFIX:-/home/lhh/miniconda3/envs/stm_sim}"
export PYTHONDONTWRITEBYTECODE=1

verify_only=0
if [[ "${1:-}" == "--verify-only" || "${1:-}" == "--skip-sim" ]]; then
    verify_only=1
fi

if [[ ! -x "$stm_prefix/bin/python" || ! -x "$stm_prefix/bin/ngspice" ]]; then
    "$project_dir/setup_env.sh"
fi

if [[ "$verify_only" -eq 0 ]]; then
    echo "=== [1/4] Running Phase 1: environment, circuit truth, TI model verification ==="
    "$project_dir/run_phase1.sh"

    echo "=== [2/4] Running Phase 2: ngspice TIA, sweeps, stability, piezo/BIAS & power ==="
    "$project_dir/run_phase2.sh"

    echo "=== [3/4] Running Phase 3: ADS8685, piezo clarity & publication figures ==="
    "$project_dir/run_phase3.sh"
else
    echo "=== Skipping Phases 1-3 simulations (--verify-only); rebuilding report & running audit ==="
fi

echo "=== [4/4] Building final Chinese report & running automated consistency audit ==="
"$stm_prefix/bin/python" "$project_dir/src/build_report.py"
"$stm_prefix/bin/python" "$project_dir/src/verify_report.py"
echo "=== ALL CHECKS PASSED ==="
