#!/usr/bin/env bash
# hpc-sim — launch script
# Usage:
#   ./run.sh              # start dashboard (creates env + config if missing)
#   ./run.sh --setup      # setup only (no dashboard)
#   ./run.sh --tests      # run test suite
#   ./run.sh --config     # reconfigure HPC connection
set -euo pipefail

ENV_NAME="hpc-sim"
DB_FILE="cases.db"
CONFIG_FILE="config.json"
PORT=8080
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

# ── colours ───────────────────────────────────────────────────────────────────
green()  { echo -e "\033[0;32m$*\033[0m"; }
yellow() { echo -e "\033[0;33m$*\033[0m"; }
red()    { echo -e "\033[0;31m$*\033[0m"; }
bold()   { echo -e "\033[1m$*\033[0m"; }

# ── conda helper ──────────────────────────────────────────────────────────────
conda_run() {
    conda run -n "$ENV_NAME" --no-capture-output "$@"
}

env_exists() {
    conda env list | grep -qE "^${ENV_NAME}[[:space:]]"
}

# ── setup env ─────────────────────────────────────────────────────────────────
setup_env() {
    bold "=== Environment setup ==="
    if env_exists; then
        green "  conda env '$ENV_NAME' already exists"
    else
        yellow "  Creating conda env '$ENV_NAME' (Python 3.11)..."
        conda create -y -n "$ENV_NAME" python=3.11
        green "  Created."
    fi

    yellow "  Installing hpc-sim (dev + viewer + foam extras)..."
    conda_run pip install -e "${SCRIPT_DIR}[dev,viewer,foam]" -q
    green "  Dependencies installed."
}

# ── config wizard ─────────────────────────────────────────────────────────────
setup_config() {
    bold "\n=== HPC connection setup ==="
    if [[ -f "$SCRIPT_DIR/$CONFIG_FILE" && "${1:-}" != "--force" ]]; then
        green "  $CONFIG_FILE already exists — skipping (use --config to reconfigure)"
        return
    fi

    echo ""
    read -rp "  HPC host       [aqua.qut.edu.au]: " hpc_host
    hpc_host="${hpc_host:-aqua.qut.edu.au}"

    read -rp "  Username       [$USER]:            " username
    username="${username:-$USER}"

    read -rp "  Remote base    [/scratch/$username/hpc-sim]: " remote_base
    remote_base="${remote_base:-/scratch/$username/hpc-sim}"

    read -rp "  Local base     [$SCRIPT_DIR/local]: " local_base
    local_base="${local_base:-$SCRIPT_DIR/local}"

    read -rp "  Scheduler      [pbs] (pbs/slurm):  " scheduler
    scheduler="${scheduler:-pbs}"

    read -rp "  Queue/partition [workq]:            " queue
    queue="${queue:-workq}"

    read -rp "  OpenFOAM container wrapper (optional, e.g. OF9_RT.sh): " wrapper
    wrapper="${wrapper:-}"

    mkdir -p "$local_base"

    python3 - <<PYEOF
import json, pathlib
cfg = {
    "hpc_host": "$hpc_host",
    "username": "$username",
    "remote_base_dir": "$remote_base",
    "local_base_dir": "$local_base",
    "apptainer_wrapper": "$wrapper" if "$wrapper" else None,
    "scheduler": {
        "type": "$scheduler",
        "queue": "$queue",
        "default_ncpus": 6,
        "default_mem": "8GB",
        "default_walltime": "8:00:00",
        "gpu": False
    },
    "check_interval": 300,
    "max_retries": 3,
    "db_path": "$SCRIPT_DIR/$DB_FILE"
}
pathlib.Path("$SCRIPT_DIR/$CONFIG_FILE").write_text(json.dumps(cfg, indent=2))
print("  config.json written.")
PYEOF
    green "  Configuration saved."
}

# ── test SSH connection ────────────────────────────────────────────────────────
test_ssh() {
    if [[ ! -f "$SCRIPT_DIR/$CONFIG_FILE" ]]; then
        return
    fi
    host=$(python3 -c "import json; c=json.load(open('$SCRIPT_DIR/$CONFIG_FILE')); print(c['hpc_host'])")
    user=$(python3 -c "import json; c=json.load(open('$SCRIPT_DIR/$CONFIG_FILE')); print(c.get('username',''))")
    yellow "\n  Testing SSH connection to ${user}@${host}..."
    if ssh -o ConnectTimeout=5 -o BatchMode=yes "${user}@${host}" true 2>/dev/null; then
        green "  SSH OK"
    else
        yellow "  SSH not reachable (offline or key not set up). Dashboard will start in offline mode."
    fi
}

# ── run tests ─────────────────────────────────────────────────────────────────
run_tests() {
    bold "\n=== Running test suite ==="
    conda_run pytest "$SCRIPT_DIR/tests/" -x -q
}

# ── start dashboard ───────────────────────────────────────────────────────────
start_dashboard() {
    bold "\n=== Starting hpc-sim dashboard ==="
    green "  URL: http://localhost:$PORT"
    echo ""
    conda_run python "$SCRIPT_DIR/app/main.py" \
        --config "$SCRIPT_DIR/$CONFIG_FILE" \
        --db     "$SCRIPT_DIR/$DB_FILE" \
        --port   "$PORT"
}

# ── main ──────────────────────────────────────────────────────────────────────
cd "$SCRIPT_DIR"

case "${1:-}" in
    --setup)
        setup_env
        setup_config
        green "\nSetup complete. Run ./run.sh to start the dashboard."
        ;;
    --tests)
        setup_env
        run_tests
        ;;
    --config)
        setup_config --force
        ;;
    *)
        setup_env
        setup_config
        test_ssh
        start_dashboard
        ;;
esac
