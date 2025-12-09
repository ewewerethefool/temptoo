# WebSocket Bridge v2.0 - Transfer Instructions

This directory contains the new modular WebSocket bridge. Follow these steps to deploy on your RPi4.

## Quick Deployment

### 1. Transfer Files to RPi4

From your development machine, run:

```bash
cd /home/jimmy/Arduino/ivegotthepower/websocket

# Transfer entire websocket directory to RPi4
scp -r ../websocket jimmy@192.168.1.235:/tmp/websocket-bridge-v2

# Or use rsync for faster transfer:
rsync -av --progress ../websocket/ jimmy@192.168.1.235:/tmp/websocket-bridge-v2/

# Or create a tarball and transfer:
cd /home/jimmy/Arduino/ivegotthepower
tar czf websocket-bridge-v2.tar.gz websocket/
scp websocket-bridge-v2.tar.gz jimmy@192.168.1.235:/tmp/
# On RPi4: tar xzf /tmp/websocket-bridge-v2.tar.gz -C /tmp/ && mv /tmp/websocket /tmp/websocket-bridge-v2
```

### 2. Deploy on RPi4

SSH into your RPi4:

```bash
ssh jimmy@192.168.1.235
```

Then run the deployment script:

```bash
cd /tmp/websocket-bridge-v2
sudo bash deploy.sh
```

### 3. Configure the Bridge

Edit the configuration file:

```bash
sudo nano /opt/websocket-bridge/config.yaml
```

Update these critical settings:
- `database.password` - Your PostgreSQL password
- `basen.device_name` - Your actual Basen device name or address
- `magnum.device` - Your serial port (check with `ls /dev/ttyUSB*`)

### 4. Setup Database

If TimescaleDB isn't already installed:

```bash
# Install PostgreSQL and TimescaleDB
sudo apt update
sudo apt install -y postgresql timescaledb-2-postgresql-14
sudo timescaledb-tune --quiet --yes
sudo systemctl restart postgresql
```

Initialize the database:

```bash
# Create database
sudo -u postgres psql -c "CREATE DATABASE ivegotthepower;"

# Run setup script
sudo -u postgres psql ivegotthepower < /opt/websocket-bridge/01_setup_timescaledb.sql

# Set a secure password
sudo -u postgres psql ivegotthepower -c "ALTER USER bridge_user WITH PASSWORD 'your_secure_password';"
```

Update the password in config.yaml:

```bash
sudo nano /opt/websocket-bridge/config.yaml
# Change: password: "your_secure_password"
```

### 5. Start the Bridge

```bash
# Start the service
sudo systemctl start websocket-bridge

# Check status
sudo systemctl status websocket-bridge

# View live logs
sudo journalctl -u websocket-bridge -f

# Enable auto-start on boot
sudo systemctl enable websocket-bridge
```

### 6. Verify Operation

Check that data is flowing:

```bash
# Check WebSocket server is listening
netstat -tuln | grep 8765

# Check database has data
psql ivegotthepower -U bridge_user -h localhost -c "SELECT COUNT(*) FROM metrics.raw;"

# View latest metrics
psql ivegotthepower -U bridge_user -h localhost -c "SELECT * FROM metrics.latest LIMIT 10;"

# Check source connection status (in logs)
sudo journalctl -u websocket-bridge -n 100 | grep -i "connected\|failed"
```

## Optional: Setup Replication to Workstation

If you want to replicate data to your workstation for analysis:

### On RPi4 (Primary):

```bash
# Create replication user
sudo -u postgres psql ivegotthepower < /opt/websocket-bridge/02_setup_replication.sql

# Edit PostgreSQL config
sudo nano /etc/postgresql/14/main/postgresql.conf
# Add:
# wal_level = replica
# max_wal_senders = 3
# listen_addresses = '*'

# Edit pg_hba.conf (replace 192.168.1.0/24 with your network)
sudo nano /etc/postgresql/14/main/pg_hba.conf
# Add:
# host replication replicator 192.168.1.0/24 md5

# Restart PostgreSQL
sudo systemctl restart postgresql
```

### On Workstation (Replica):

```bash
# Install PostgreSQL + TimescaleDB (same version as RPi4)
sudo apt install postgresql timescaledb-2-postgresql-14

# Stop PostgreSQL
sudo systemctl stop postgresql

# Remove existing data (BACKUP FIRST if needed!)
sudo rm -rf /var/lib/postgresql/14/main/*

# Clone from primary (replace IP with your RPi4)
sudo -u postgres pg_basebackup \
    -h 192.168.1.235 \
    -D /var/lib/postgresql/14/main \
    -U replicator \
    -P -v -R -X stream -C -S workstation_slot

# Start PostgreSQL
sudo systemctl start postgresql

# Verify replication
psql ivegotthepower -c "SELECT pg_is_in_recovery();"
# Should return 't' (true)
```

## Troubleshooting

### Bridge won't start

```bash
# Check logs for errors
sudo journalctl -u websocket-bridge -n 50

# Check Python dependencies
/opt/websocket-bridge/venv/bin/python -c "import websockets, asyncpg, bleak, yaml"

# Check config syntax
/opt/websocket-bridge/venv/bin/python -c "import yaml; yaml.safe_load(open('/opt/websocket-bridge/config.yaml'))"
```

### Magnum connection issues

```bash
# Check serial port exists
ls -l /dev/ttyUSB*

# Check permissions
sudo usermod -aG dialout $USER
# Then logout/login

# Test magdump manually
magdump /dev/ttyUSB0
```

### Basen BLE not connecting

```bash
# Check Bluetooth adapter
hciconfig

# Scan for device
sudo bluetoothctl
> scan on
> devices
# Look for your Basen device

# Check BLE permissions
sudo setcap cap_net_raw+ep /opt/websocket-bridge/venv/lib/python*/site-packages/bleak/*
```

### Database connection failed

```bash
# Check PostgreSQL is running
sudo systemctl status postgresql

# Test connection
psql ivegotthepower -U bridge_user -h localhost
# Enter password from config.yaml

# Check if TimescaleDB is loaded
psql ivegotthepower -c "SELECT extname FROM pg_extension WHERE extname = 'timescaledb';"
```

## Rollback to Old Bridge

If you need to rollback:

```bash
# Stop new bridge
sudo systemctl stop websocket-bridge
sudo systemctl disable websocket-bridge

# Start old bridge (adjust path as needed)
cd /path/to/old/bridge
python3 magnum_basen_ws_bridge.py
```

## Monitoring

### Check system health

```bash
# View bridge status
sudo systemctl status websocket-bridge

# CPU/Memory usage
top -p $(pgrep -f "python.*bridge.bridge")

# Network connections
sudo netstat -anp | grep python

# Database size
psql ivegotthepower -c "SELECT pg_size_pretty(pg_database_size('ivegotthepower'));"
```

### View metrics

```bash
# Latest values
psql ivegotthepower -U bridge_user -h localhost -c "SELECT * FROM metrics.latest ORDER BY metric_id;"

# Count metrics in last hour
psql ivegotthepower -U bridge_user -h localhost -c "SELECT COUNT(*) FROM metrics.raw WHERE time > NOW() - INTERVAL '1 hour';"

# Check for stale sources
psql ivegotthepower -U bridge_user -h localhost -c "
SELECT metric_id, time, NOW() - time AS age 
FROM metrics.latest 
WHERE time < NOW() - INTERVAL '5 minutes';"
```

## Performance Tuning

If you experience issues:

```yaml
# In config.yaml, adjust:

database:
  batch_size: 50        # Reduce if memory constrained
  flush_interval: 10    # Increase to reduce DB writes

basen:
  poll_interval: 0.5    # Increase to reduce BLE traffic

magnum:
  poll_interval: 10     # Increase to reduce serial traffic
```

## Support

Check logs for detailed error messages:

```bash
# Bridge logs
sudo journalctl -u websocket-bridge -f

# PostgreSQL logs
sudo tail -f /var/log/postgresql/postgresql-14-main.log

# System logs
sudo dmesg | tail -50
```
