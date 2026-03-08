#!/usr/bin/env bash
# hpc-sim — launch script
#
# Usage:
#   ./run.sh                              # start dashboard (default profile)
#   ./run.sh --profile configs/aqua.yaml  # use a specific HPC profile
#   ./run.sh --setup                      # create conda env only
#   ./run.sh --tests                      # run test suite
#   ./run.sh --port 8888                  # custom port
set -euo pipefail

ENV_NAME="hpc-sim"
DB_FILE="cases.db"
DEFAULT_PROFILE="configs/aqua.yaml"
PORT=8080
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROFILE=""

# ── colours ───────────────────────────────────────────────────────────────────
green()  { echo -e "\033[0;32m$*\033[0m"; }
yellow() { echo -e "\033[0;33m$*\033[0m"; }
bold()   { echo -e "\033[1m$*\033[0m"; }

# ── parse args ────────────────────────────────────────────────────────────────
SETUP_ONLY=false
TESTS_ONLY=false

while [[ $# -gt 0 ]]; do
    case "$1" in
        --profile) PROFILE="$2"; shift 2 ;;
        --port)    PORT="$2";    shift 2 ;;
        --setup)   SETUP_ONLY=true; shift ;;
        --tests)   TESTS_ONLY=true; shift ;;
        *) echo "Unknown option: $1"; exit 1 ;;
    esac
done

# ── resolve profile ───────────────────────────────────────────────────────────
if [[ -z "$PROFILE" ]]; then
    PROFILE="$SCRIPT_DIR/$DEFAULT_PROFILE"
fi
if [[ ! -f "$PROFILE" ]]; then
    yellow "Profile not found: $PROFILE"
    yellow "Available profiles:"
    ls "$SCRIPT_DIR/configs/"*.yaml 2>/dev/null | sed 's/^/  /' || echo "  (none)"
    echo ""
    echo "Usage: ./run.sh --profile configs/aqua.yaml"
    exit 1
fi

# ── conda helpers ─────────────────────────────────────────────────────────────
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
        green "  conda env '$ENV_NAME' exists"
    else
        yellow "  Creating conda env '$ENV_NAME' (Python 3.11)..."
        conda create -y -n "$ENV_NAME" python=3.11
        green "  Created."
    fi
    yellow "  Installing dependencies..."
    conda_run pip install -e "${SCRIPT_DIR}[dev,viewer,foam]" -q
    green "  Done."
}

# ── test SSH ──────────────────────────────────────────────────────────────────
test_ssh() {
    host=$(conda_run python -c "import yaml; c=yaml.safe_load(open('$PROFILE')); print(c['connection']['hpc_host'])")
    user=$(conda_run python -c "import yaml; c=yaml.safe_load(open('$PROFILE')); print(c['connection'].get('username',''))")
    yellow "\n  Testing SSH → ${user}@${host}..."
    if ssh -o ConnectTimeout=5 -o BatchMode=yes "${user}@${host}" true 2>/dev/null; then
        green "  SSH OK"
    else
        yellow "  SSH unreachable — dashboard starts in offline mode"
    fi
}

# ── run tests ─────────────────────────────────────────────────────────────────
run_tests() {
    bold "\n=== Test suite ==="
    conda_run pytest "$SCRIPT_DIR/tests/" -x -q
}

# ── start dashboard ───────────────────────────────────────────────────────────
start_dashboard() {
    bold "\n=== hpc-sim dashboard ==="
    green "  Profile : $PROFILE"
    green "  DB      : $SCRIPT_DIR/$DB_FILE"
    green "  URL     : http://localhost:$PORT"
    echo ""
    conda_run env PYTHONPATH="$SCRIPT_DIR" \
        python "$SCRIPT_DIR/app/main.py" \
            --config "$PROFILE" \
            --db     "$SCRIPT_DIR/$DB_FILE" \
            --port   "$PORT"
}

# ── main ──────────────────────────────────────────────────────────────────────
cd "$SCRIPT_DIR"

if $TESTS_ONLY; then
    setup_env
    run_tests
    exit 0
fi

if $SETUP_ONLY; then
    setup_env
    green "\nSetup complete. Run: ./run.sh --profile configs/aqua.yaml"
    exit 0
fi

setup_env
test_ssh
start_dashboard
