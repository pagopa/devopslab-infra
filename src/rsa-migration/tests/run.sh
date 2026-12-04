#!/usr/bin/env bash
#
# Purpose: Run parallel HTTPS/TLS posture checks and print a full TLS report.
# Usage:   ./run.sh [OPTIONS] [CONFIG.json]
#          ./run.sh --help
# Defaults: Uses endpoints.local.json next to this script when CONFIG.json is omitted.
# Prerequisites: Python 3.10+ with TLS 1.2 and TLS 1.3 support (optional: dig).
# Safety: Read-only HTTPS probes; does not modify Azure resources or Terraform state.
# Exit codes: 0 all checks matched; 1 failed/inconclusive check; 2 config/setup error.

set -euo pipefail

has_help_flag() {
  local arg
  for arg in "$@"; do
    case "$arg" in
      --) return 1 ;;
      -h|--help) return 0 ;;
    esac
  done
  return 1
}

ensure_venv() {
  local venv="$1"
  if [[ -x "$venv/bin/python" ]]; then
    return 0
  fi

  if ! command -v python3 >/dev/null 2>&1 ||
    ! python3 -c 'import sys; sys.exit(sys.version_info < (3, 10))'; then
    printf '❌ Setup failed: Python 3.10 or newer is required.\n' >&2
    return 2
  fi

  printf '▶️  Creating .venv (no packages to install)\n' >&2
  if ! python3 -m venv --without-pip "$venv"; then
    printf '❌ Setup failed: could not create .venv. Check Python venv support and directory permissions.\n' >&2
    return 2
  fi
}

main() {
  local script_dir venv probe_script default_config
  script_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
  venv="$script_dir/.venv"
  probe_script="$script_dir/tls_probe.py"
  default_config="$script_dir/endpoints.local.json"

  if [[ ! -f "$probe_script" ]]; then
    printf '❌ Setup failed: %s was not found.\n' "$probe_script" >&2
    return 2
  fi

  if has_help_flag "$@"; then
    if [[ -x "$venv/bin/python" ]]; then
      exec "$venv/bin/python" "$probe_script" "$@"
    fi
    if ! command -v python3 >/dev/null 2>&1; then
      printf '❌ Setup failed: Python 3.10 or newer is required.\n' >&2
      return 2
    fi
    exec python3 "$probe_script" "$@"
  fi

  if [[ "$#" -eq 0 && ! -f "$default_config" ]]; then
    printf '❌ Setup failed: %s was not found.\n' "$default_config" >&2
    printf 'Copy endpoints.example.json to endpoints.local.json and add your deployed endpoints.\n' >&2
    return 2
  fi

  ensure_venv "$venv"
  exec "$venv/bin/python" "$probe_script" "$@"
}

main "$@"
