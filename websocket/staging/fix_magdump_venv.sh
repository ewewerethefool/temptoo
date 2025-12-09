#!/bin/bash
# Quick fix for magdump - update wrapper to use venv

set -euo pipefail

green() { echo -e "\033[32m$*\033[0m"; }

# Update wrapper to use pymagnum venv
cat > /usr/local/bin/magdump <<'EOF'
#!/bin/bash
exec /home/jimmy/.venvs/pymagnum/bin/magdump "$@"
EOF

chmod +x /usr/local/bin/magdump

green "✓ Updated magdump wrapper to use pymagnum venv"

# Test it
if magdump --help &>/dev/null; then
    green "✓ magdump wrapper working!"
else
    echo "⚠ magdump test failed"
    exit 1
fi

# Restart bridge
systemctl restart websocket-bridge
sleep 2

green "✓ Bridge restarted"
green "Watch logs: journalctl -u websocket-bridge -f"
