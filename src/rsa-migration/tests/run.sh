#!/usr/bin/env bash
#
# Purpose: Run exact-version HTTPS checks with a human-readable report.
# Usage: ./run.sh
#        ./run.sh CONFIG.json
#        ./run.sh --help

set -euo pipefail

main() {
  local script_dir venv
  script_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
  venv="$script_dir/.venv"

  if [[ "$#" -eq 0 ]]; then
    if [[ ! -f "$script_dir/endpoints.local.json" ]]; then
      printf '❌ Setup failed: %s was not found.\n' \
        "$script_dir/endpoints.local.json" >&2
      printf 'Copy endpoints.example.json to endpoints.local.json and add your deployed endpoints.\n' >&2
      return 2
    fi
    set -- "$script_dir/endpoints.local.json"
  fi

  if [[ ! -x "$venv/bin/python" ]]; then
    if ! command -v python3 >/dev/null 2>&1 ||
      ! python3 -c 'import sys; sys.exit(sys.version_info < (3, 10))'; then
      printf '❌ Setup failed: Python 3.10 or newer is required.\n' >&2
      return 2
    fi
    case "${1-}" in
      -h|--help) exec python3 "$script_dir/tls_probe.py" "$@" ;;
    esac
    printf '▶️  Creating .venv (no packages to install)\n' >&2
    if ! python3 -m venv --without-pip "$venv"; then
      printf '❌ Setup failed: could not create .venv. Check Python venv support and directory permissions.\n' >&2
      return 2
    fi
  fi

  exec "$venv/bin/python" "$script_dir/tls_probe.py" "$@"
}

main "$@"
