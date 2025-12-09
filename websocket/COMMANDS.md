# Quick Command Reference

## On Your Development Machine (Local)

### 1. Verify Everything is Ready
```bash
cd /home/jimmy/Arduino/ivegotthepower/websocket
python3 verify.py
```

### 2. Transfer Files to RPi4
```bash
# Using rsync (recommended)
rsync -av --progress /home/jimmy/Arduino/ivegotthepower/websocket/ jimmy@192.168.1.235:/tmp/websocket-bridge-v2/

# Or using scp
scp -r /home/jimmy/Arduino/ivegotthepower/websocket jimmy@192.168.1.235:/tmp/websocket-bridge-v2

# Or create a tarball and transfer manually
cd /home/jimmy/Arduino/ivegotthepower
tar czf websocket-bridge-v2.tar.gz websocket/
# Then copy via USB stick or:
scp websocket-bridge-v2.tar.gz jimmy@192.168.1.235:/tmp/
# On RPi4: tar xzf /tmp/websocket-bridge-v2.tar.gz -C /tmp/ && mv /tmp/websocket /tmp/websocket-bridge-v2
```

## On RPi4 (192.168.1.235)

### 3. Deploy the Bridge
```bash
# SSH into RPi4
ssh jimmy@192.168.1.235

# Run deployment
cd /tmp/websocket-bridge-v2
sudo bash deploy.sh
```

### 4. Configure Database
```bash
# Install TimescaleDB (if not already installed)
sudo apt update
sudo apt install -y postgresql timescaledb-2-postgresql-14
sudo timescaledb-tune --quiet --yes
sudo systemctl restart postgresql

# Create database
sudo -u postgres psql -c "CREATE DATABASE ivegotthepower;"

# Run setup script
sudo -u postgres psql ivegotthepower < /opt/websocket-bridge/01_setup_timescaledb.sql

# Set password
sudo -u postgres psql ivegotthepower -c "ALTER USER bridge_user WITH PASSWORD 'YourSecurePassword123';"
```

### 5. Configure Bridge
```bash
# Edit config
sudo nano /opt/websocket-bridge/config.yaml

# Update these settings:
# - database.password: "YourSecurePassword123"
# - basen.device_name: "your-basen-device-name"
# - magnum.device: "/dev/ttyUSB0"  (check with: ls /dev/ttyUSB*)
```

### 6. Start and Monitor
```bash
# Start the bridge
sudo systemctl start websocket-bridge

# Check status
sudo systemctl status websocket-bridge

# View logs (Ctrl+C to exit)
sudo journalctl -u websocket-bridge -f

# If all looks good, enable auto-start
sudo systemctl enable websocket-bridge
```

### 7. Verify It's Working
```bash
# Check WebSocket server is listening
netstat -tuln | grep 8765

# Check database has data (wait 30 seconds after start)
psql ivegotthepower -U bridge_user -h localhost -c "SELECT COUNT(*) FROM metrics.raw;"
# Password: YourSecurePassword123

# View latest metrics
psql ivegotthepower -U bridge_user -h localhost -c "SELECT * FROM metrics.latest LIMIT 20;"

# Check if sources are connected (in logs)
sudo journalctl -u websocket-bridge -n 100 | grep -E "connected|Connected"
```

## Common Commands

### View Logs
```bash
# Live logs
sudo journalctl -u websocket-bridge -f

# Last 100 lines
sudo journalctl -u websocket-bridge -n 100

# Since boot
sudo journalctl -u websocket-bridge -b
```

### Control Service
```bash
# Start
sudo systemctl start websocket-bridge

# Stop
sudo systemctl stop websocket-bridge

# Restart
sudo systemctl restart websocket-bridge

# Status
sudo systemctl status websocket-bridge

# Enable auto-start
sudo systemctl enable websocket-bridge

# Disable auto-start
sudo systemctl disable websocket-bridge
```

### Database Queries
```bash
# Connect to database
psql ivegotthepower -U bridge_user -h localhost

# Then run queries:
# SELECT * FROM metrics.latest;
# SELECT * FROM metrics.last_24h;
# SELECT COUNT(*) FROM metrics.raw;
```

### Troubleshooting
```bash
# Check Magnum serial port
ls -l /dev/ttyUSB*
magdump /dev/ttyUSB0  # Test manually

# Check Basen BLE
hciconfig  # Check Bluetooth adapter
sudo bluetoothctl
> scan on
> devices

# Check PostgreSQL
sudo systemctl status postgresql
psql ivegotthepower -U bridge_user -h localhost -c "SELECT NOW();"

# Check Python modules
/opt/websocket-bridge/venv/bin/python -c "import websockets, asyncpg, bleak, yaml; print('OK')"

# System resources
top -p $(pgrep -f "python.*bridge.bridge")
```

## Rollback to Old Bridge
```bash
# Stop new bridge
sudo systemctl stop websocket-bridge
sudo systemctl disable websocket-bridge

# Find and restart old bridge
ps aux | grep magnum_basen
# Or manually start old script
```

## Optional: Setup Replication to Workstation

See `02_setup_replication.sql` for detailed instructions.

Quick version:
```bash
# On RPi4
sudo -u postgres psql ivegotthepower < /opt/websocket-bridge/02_setup_replication.sql
# Then edit postgresql.conf and pg_hba.conf as noted in the script

# On workstation
sudo -u postgres pg_basebackup -h 192.168.1.235 -D /var/lib/postgresql/14/main -U replicator -P -v -R -X stream -C -S workstation_slot
sudo systemctl start postgresql
```
