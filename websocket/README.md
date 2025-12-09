# IveGotThePower WebSocket Bridge v2.0

Modular WebSocket bridge for streaming Basen battery and Magnum inverter metrics to ESP32 display and TimescaleDB.

## Features

- **Modular Architecture**: Clean separation of sources, protocols, database, and metrics
- **TimescaleDB Integration**: Time-series database with continuous aggregates and retention policies
- **Streaming Replication**: Sync data from RPi4 collector to workstation for analysis
- **Exponential Backoff**: Robust connection handling with automatic retry for spotty connections
- **Health Monitoring**: System status tracking, stale metric detection, source health
- **Pattern-Based Configuration**: Metric-specific settings using pattern matching
- **Batch Database Writes**: Efficient bulk inserts for high-frequency data

## Architecture

```
websocket/
├── config.yaml              # Central configuration
├── requirements.txt         # Python dependencies
├── sql/                     # Database setup scripts
│   ├── 01_setup_timescaledb.sql
│   └── 02_setup_replication.sql
└── bridge/                  # Main bridge package
    ├── __init__.py
    ├── bridge.py           # Main orchestrator
    ├── config.py           # Configuration loader
    ├── database.py         # TimescaleDB interface
    ├── metrics.py          # Metric store with change detection
    ├── health.py           # Health monitoring
    ├── sources/            # Data source modules
    │   ├── __init__.py
    │   ├── magnum.py       # Magnum inverter via magdump
    │   └── basen.py        # Basen battery via BLE
    └── protocols/          # Protocol parsers
        ├── __init__.py
        └── tian.py         # Tian Power BMS protocol
```

## Data Flow

```
┌─────────────┐     BLE      ┌──────────────────┐
│   Basen     ├─────────────►│  Basen Source    │
│  Battery    │   Tian       │  (basen.py)      │
└─────────────┘   Protocol   └────────┬─────────┘
                                      │
┌─────────────┐    Serial     ┌──────▼──────────┐      ┌──────────────┐
│   Magnum    ├──────────────►│ Magnum Source   ├─────►│ Metric Store │
│  Inverter   │   magdump     │  (magnum.py)    │      │ (metrics.py) │
└─────────────┘               └────────┬─────────┘      └──────┬───────┘
                                      │                        │
                              ┌───────▼────────┐       ┌──────▼────────┐
                              │ Health Monitor │       │  WebSocket    │
                              │  (health.py)   │       │    Server     │
                              └────────────────┘       └───────┬───────┘
                                                               │
                      ┌────────────────────────────────────────┼─────────┐
                      │                                        │         │
              ┌───────▼────────┐                       ┌──────▼──────┐  │
              │  TimescaleDB   │                       │    ESP32    │  │
              │   (Primary)    │                       │   Display   │  │
              │   RPi4         │                       └─────────────┘  │
              └───────┬────────┘                                        │
                      │ Streaming Replication                   ┌───────▼──────┐
              ┌───────▼────────┐                                │   Grafana    │
              │  TimescaleDB   │                                │  Dashboard   │
              │   (Replica)    │                                └──────────────┘
              │  Workstation   │
              └────────────────┘
```

## Installation

### 1. System Dependencies

**On RPi4 (Primary Data Collector):**

```bash
# Install PostgreSQL and TimescaleDB
sudo apt update
sudo apt install -y postgresql postgresql-contrib
sudo apt install -y gnupg postgresql-common apt-transport-https lsb-release wget

# Add TimescaleDB repository
echo "deb https://packagecloud.io/timescale/timescaledb/debian/ $(lsb_release -c -s) main" | sudo tee /etc/apt/sources.list.d/timescaledb.list
wget --quiet -O - https://packagecloud.io/timescale/timescaledb/gpgkey | sudo apt-key add -
sudo apt update

# Install TimescaleDB
sudo apt install -y timescaledb-2-postgresql-14
sudo timescaledb-tune --quiet --yes

# Install Python 3.8+ and pip
sudo apt install -y python3 python3-pip python3-venv

# Install BLE libraries for Basen
sudo apt install -y bluez libbluetooth-dev

# Install magdump (if not already installed)
# git clone https://github.com/username/magdump.git
# cd magdump && make && sudo make install
```

**On Workstation (Replica):**

```bash
# Same PostgreSQL + TimescaleDB installation as above
# Python dependencies for monitoring/dashboards
```

### 2. Python Environment

```bash
cd /home/jimmy/Arduino/ivegotthepower/websocket

# Create virtual environment
python3 -m venv venv
source venv/bin/activate

# Install dependencies
pip install -r requirements.txt
```

### 3. Database Setup

**On RPi4 (Primary):**

```bash
# Become postgres user
sudo -u postgres psql

# Create database
CREATE DATABASE ivegotthepower;
\c ivegotthepower

# Run setup script
\i sql/01_setup_timescaledb.sql

# Change password (IMPORTANT!)
ALTER USER bridge_user WITH PASSWORD 'your_secure_password_here';

# Exit psql
\q

# Setup replication (see sql/02_setup_replication.sql for detailed steps)
sudo -u postgres psql ivegotthepower < sql/02_setup_replication.sql
```

**On Workstation (Replica):**

```bash
# Follow replication setup in sql/02_setup_replication.sql
# Use pg_basebackup to clone primary database
sudo -u postgres pg_basebackup \
    -h 192.168.1.235 \
    -D /var/lib/postgresql/14/main \
    -U replicator \
    -P -v -R -X stream -C -S workstation_slot
```

### 4. Configuration

Edit `config.yaml`:

```yaml
# Update database credentials
database:
  host: "localhost"
  port: 5432
  user: "bridge_user"
  password: "your_secure_password_here"
  database: "ivegotthepower"

# Update Basen device name/address
basen:
  device_name: "basen-battery"  # Or your actual device name
  # device_address: "XX:XX:XX:XX:XX:XX"  # Optional: MAC address

# Update Magnum serial port
magnum:
  device: "/dev/ttyUSB0"  # Or your actual serial port
```

## Usage

### Run the Bridge

```bash
cd /home/jimmy/Arduino/ivegotthepower/websocket
source venv/bin/activate

# Run directly
python -m bridge.bridge

# Or run as module
python bridge/bridge.py
```

### Run as Systemd Service

Create `/etc/systemd/system/websocket-bridge.service`:

```ini
[Unit]
Description=WebSocket Bridge for IveGotThePower
After=network.target postgresql.service

[Service]
Type=simple
User=jimmy
WorkingDirectory=/home/jimmy/Arduino/ivegotthepower/websocket
Environment="PATH=/home/jimmy/Arduino/ivegotthepower/websocket/venv/bin"
ExecStart=/home/jimmy/Arduino/ivegotthepower/websocket/venv/bin/python -m bridge.bridge
Restart=always
RestartSec=10

[Install]
WantedBy=multi-user.target
```

Enable and start:

```bash
sudo systemctl daemon-reload
sudo systemctl enable websocket-bridge
sudo systemctl start websocket-bridge
sudo systemctl status websocket-bridge
```

View logs:

```bash
sudo journalctl -u websocket-bridge -f
```

## Configuration Reference

### Metric Patterns

The bridge uses pattern matching to configure metrics:

```yaml
metrics:
  patterns:
    - pattern: "basen.status.pack_voltage_v"
      tolerance: 0.01        # Broadcast if change > 0.01V
      rate_limit: 0.5        # Max once per 0.5s
      round_digits: 2
      
    - pattern: "basen.cells.*"
      tolerance: 0.001       # Cell voltages: 1mV sensitivity
      rate_limit: 1.0
      round_digits: 3
      
    - pattern: "magnum.status.*"
      tolerance: 0.1
      rate_limit: 5.0
      round_digits: 1
```

### Health Monitoring

Configurable thresholds:

```yaml
health:
  check_interval: 10              # Check every 10s
  metric_stale_threshold: 60      # Warn if no update for 60s
  broadcast_health_interval: 30   # Broadcast health every 30s
```

### Exponential Backoff

Connection retry configuration:

```yaml
magnum:
  retry:
    initial_backoff: 1    # Start with 1s delay
    max_backoff: 60       # Max 60s delay
    multiplier: 2         # Double delay each failure

basen:
  retry:
    initial_backoff: 2
    max_backoff: 60
    multiplier: 2
```

## Database Queries

### Latest Values

```sql
-- All latest metrics
SELECT * FROM metrics.latest;

-- Specific metric
SELECT * FROM metrics.latest WHERE metric_id = 'basen.status.pack_voltage_v';
```

### Historical Data

```sql
-- Using helper function (uses appropriate aggregate)
SELECT * FROM metrics.get_history('basen.status.pack_voltage_v', 
    NOW() - INTERVAL '1 day', NOW(), '1 minute');

-- Raw data for last hour
SELECT time, value FROM metrics.raw
WHERE metric_id = 'basen.status.soc_percent'
  AND time > NOW() - INTERVAL '1 hour'
ORDER BY time;

-- 1-minute averages for last 24 hours
SELECT bucket, avg_value, min_value, max_value
FROM metrics.metrics_1min
WHERE metric_id = 'magnum.status.ac_in_volts'
  AND bucket > NOW() - INTERVAL '24 hours'
ORDER BY bucket;
```

### Replication Status

```sql
-- On primary (RPi4)
SELECT * FROM metrics.replication_status;

-- Check lag
SELECT 
    client_addr,
    pg_wal_lsn_diff(sent_lsn, replay_lsn) / 1024 AS lag_kb,
    state
FROM pg_stat_replication;
```

## Troubleshooting

### Magnum Connection Issues

Check logs for exponential backoff messages:

```bash
# If you see:
# "Magnum connection failed 5 times, backing off 32s"
# This is normal for spotty connections. The bridge will auto-reconnect.

# Verify magdump works manually:
magdump /dev/ttyUSB0

# Check serial permissions:
ls -l /dev/ttyUSB0
sudo usermod -aG dialout $USER  # Then logout/login
```

### Basen BLE Issues

```bash
# Check BLE adapter:
hciconfig

# Scan for devices:
sudo bluetoothctl
> scan on
> devices

# Check if device is connectable:
sudo gatttool -b XX:XX:XX:XX:XX:XX -I
> connect
```

### Database Connection

```bash
# Test connection:
psql -h localhost -U bridge_user -d ivegotthepower -c "SELECT NOW();"

# Check if TimescaleDB is loaded:
psql ivegotthepower -c "SELECT extname, extversion FROM pg_extension WHERE extname = 'timescaledb';"

# Verify hypertables:
psql ivegotthepower -c "SELECT * FROM timescaledb_information.hypertables;"
```

### Replication Not Working

```bash
# On primary, check replication status:
sudo -u postgres psql -c "SELECT * FROM pg_stat_replication;"

# Check replication slot:
sudo -u postgres psql -c "SELECT * FROM pg_replication_slots;"

# On replica, check recovery status:
sudo -u postgres psql -c "SELECT pg_is_in_recovery();"

# Check PostgreSQL logs:
sudo tail -f /var/log/postgresql/postgresql-14-main.log
```

## Migration from Old Bridge

To migrate from `magnum_basen_ws_bridge.py`:

1. Stop old bridge: `pkill -f magnum_basen_ws_bridge.py`
2. Setup new database and run migrations
3. Update config.yaml with your settings
4. Test new bridge: `python -m bridge.bridge`
5. Verify ESP32 still receives data
6. Setup systemd service for auto-start

The protocol is backwards compatible - ESP32 firmware doesn't need changes.

## Performance Notes

- **Batch writes**: Database writes buffered (default 100 metrics or 5s)
- **Change detection**: Only broadcasts metrics that changed significantly
- **Continuous aggregates**: Pre-computed summaries for fast queries
- **Compression**: Automatic compression of old data (>1 day)
- **Retention**: 7 days raw, 30 days 1-min, 1 year 1-hour

## Metric Naming Convention

All metrics follow the pattern: `<source>.<category>.<metric_name>`

Examples:
- `basen.status.pack_voltage_v` - Battery pack voltage
- `basen.cells.cell_1_v` - Individual cell voltage
- `basen.protection.cell_overvoltage` - Protection flag
- `magnum.status.ac_in_volts` - Inverter AC input
- `magnum.status.battery_voltage` - Inverter DC voltage

## Support

For issues, check logs:
- Bridge: `journalctl -u websocket-bridge -f`
- PostgreSQL: `/var/log/postgresql/postgresql-14-main.log`
- BLE: `journalctl -u bluetooth -f`

## License

Copyright 2024 - IveGotThePower Project
