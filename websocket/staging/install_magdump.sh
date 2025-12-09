#!/bin/bash
# Install magdump on stallion-2 and restart bridge

set -euo pipefail

MAGDUMP_SRC="/home/jimmy/pymagnum/magnum/magdump.py"
MAGDUMP_LINK="/usr/local/bin/magdump"
SERVICE="websocket-bridge"

red() { echo -e "\033[31m$*\033[0m"; }
green() { echo -e "\033[32m$*\033[0m"; }
yellow() { echo -e "\033[33m$*\033[0m"; }

req_root() {
  if [[ $EUID -ne 0 ]]; then
    red "Please run as root: sudo bash $0"
    exit 1
  fi
}

install_magdump() {
  # Create wrapper that uses the pymagnum venv's magdump
  cat > "$MAGDUMP_LINK" <<'EOF'
#!/bin/bash
exec /home/jimmy/.venvs/pymagnum/bin/magdump "$@"
EOF
  
  chmod +x "$MAGDUMP_LINK"
  
  green "Installed magdump wrapper: $MAGDUMP_LINK"
}

verify_magdump() {
  if command -v magdump &>/dev/null; then
    green "magdump is now available: $(which magdump)"
    green "Wrapper contents:"
    cat "$MAGDUMP_LINK" || true
  else
    red "magdump not in PATH"
    exit 1
  fi
}

restart_bridge() {
  systemctl restart "$SERVICE"
  sleep 2
  systemctl status "$SERVICE" --no-pager || true
}

main() {
  req_root
  install_magdump
  verify_magdump
  restart_bridge
  green "Done! Check logs: journalctl -u $SERVICE -f"
}

main "$@"
