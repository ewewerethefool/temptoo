#!/bin/bash
# Deployment script for WebSocket Bridge v2.0
# Run this script on the RPi4 to deploy the new bridge

set -e

DEPLOY_DIR="/opt/websocket-bridge"
SERVICE_NAME="websocket-bridge"

echo "=== WebSocket Bridge v2.0 Deployment ==="
echo

# Check if running as root
if [ "$EUID" -ne 0 ]; then 
    echo "Please run with sudo: sudo bash deploy.sh"
    exit 1
fi

# Stop old bridge if running
echo "Stopping old bridge processes..."
pkill -f magnum_basen_ws_bridge.py || true
systemctl stop $SERVICE_NAME 2>/dev/null || true

# Create deployment directory
echo "Creating deployment directory..."
mkdir -p $DEPLOY_DIR

# Copy files (assuming you've already transferred them to RPi4)
echo "Copying bridge files..."
if [ -d "bridge" ]; then
    cp -r bridge $DEPLOY_DIR/
    cp config.yaml $DEPLOY_DIR/
    cp requirements.txt $DEPLOY_DIR/
    cp sql/*.sql $DEPLOY_DIR/ 2>/dev/null || true
else
    echo "Error: bridge/ directory not found. Transfer files to RPi4 first."
    exit 1
fi

# Create virtual environment
echo "Setting up Python virtual environment..."
cd $DEPLOY_DIR
python3 -m venv venv
source venv/bin/activate
pip install --upgrade pip
pip install -r requirements.txt

# Create config backup
if [ -f "config.yaml" ]; then
    echo "Backing up config..."
    cp config.yaml config.yaml.bak
fi

# Create systemd service
echo "Creating systemd service..."
cat > /etc/systemd/system/$SERVICE_NAME.service << EOF
[Unit]
Description=WebSocket Bridge for IveGotThePower v2.0
After=network.target postgresql.service bluetooth.service
Wants=postgresql.service bluetooth.service

[Service]
Type=simple
User=$SUDO_USER
WorkingDirectory=$DEPLOY_DIR
Environment="PATH=$DEPLOY_DIR/venv/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"
ExecStart=$DEPLOY_DIR/venv/bin/python -m bridge.bridge
Restart=always
RestartSec=10
StandardOutput=journal
StandardError=journal

# Resource limits
MemoryLimit=512M
CPUQuota=50%

[Install]
WantedBy=multi-user.target
EOF

# Reload systemd
echo "Reloading systemd..."
systemctl daemon-reload

# Set permissions
echo "Setting permissions..."
chown -R $SUDO_USER:$SUDO_USER $DEPLOY_DIR

echo
echo "=== Deployment Complete ==="
echo
echo "Next steps:"
echo "1. Edit config: nano $DEPLOY_DIR/config.yaml"
echo "2. Setup database: sudo -u postgres psql ivegotthepower < $DEPLOY_DIR/01_setup_timescaledb.sql"
echo "3. Update database password: psql ivegotthepower -c \"ALTER USER bridge_user WITH PASSWORD 'your_password';\""
echo "4. Update config with password: nano $DEPLOY_DIR/config.yaml"
echo "5. Start service: sudo systemctl start $SERVICE_NAME"
echo "6. Check status: sudo systemctl status $SERVICE_NAME"
echo "7. View logs: sudo journalctl -u $SERVICE_NAME -f"
echo "8. Enable auto-start: sudo systemctl enable $SERVICE_NAME"
echo
