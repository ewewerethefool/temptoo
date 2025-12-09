-- Streaming Replication Setup
-- Configure streaming replication from RPi4 (primary) to workstation (replica)

-- ============================================================================
-- PART 1: Primary Server Setup (RPi4)
-- Run these commands on the PRIMARY server (data collector)
-- ============================================================================

-- Create replication user
CREATE USER replicator WITH REPLICATION ENCRYPTED PASSWORD 'change_me_in_production';

-- Grant connection privileges
GRANT CONNECT ON DATABASE ivegotthepower TO replicator;

-- Configure pg_hba.conf (add these lines)
-- Edit /etc/postgresql/*/main/pg_hba.conf:
--
-- # Replication connections from workstation
-- host    replication     replicator      192.168.1.0/24          md5
-- host    replication     replicator      ::1/128                 md5

-- Configure postgresql.conf (modify these settings)
-- Edit /etc/postgresql/*/main/postgresql.conf:
--
-- # Replication settings
-- wal_level = replica
-- max_wal_senders = 3
-- max_replication_slots = 3
-- wal_keep_size = 1GB  # Or wal_keep_segments = 64 for older PostgreSQL
-- hot_standby = on
-- synchronous_commit = off  # For performance, use 'on' for strict consistency
--
-- # Connection settings (allow remote connections)
-- listen_addresses = '*'  # Or specific IP: '192.168.1.xxx'
--
-- # Optional: WAL archiving for point-in-time recovery
-- # archive_mode = on
-- # archive_command = 'cp %p /var/lib/postgresql/wal_archive/%f'

-- Create replication slot (prevents WAL deletion while replica is down)
SELECT pg_create_physical_replication_slot('workstation_slot');

-- Verify replication slot created
SELECT slot_name, slot_type, active FROM pg_replication_slots;

-- Reload configuration (or restart PostgreSQL)
-- sudo systemctl reload postgresql
-- OR: SELECT pg_reload_conf();

-- ============================================================================
-- PART 2: Replica Server Setup (Workstation)
-- Run these commands on the REPLICA server (monitoring/analysis)
-- ============================================================================

-- On the workstation, stop PostgreSQL if running
-- sudo systemctl stop postgresql

-- Remove existing data directory (BACKUP FIRST if needed!)
-- sudo rm -rf /var/lib/postgresql/*/main/*

-- Create base backup from primary using pg_basebackup
-- Replace 192.168.1.235 with your RPi4 IP address
-- 
-- sudo -u postgres pg_basebackup \
--     -h 192.168.1.235 \
--     -D /var/lib/postgresql/14/main \
--     -U replicator \
--     -P -v \
--     -R \
--     -X stream \
--     -C -S workstation_slot

-- The -R flag creates standby.signal and postgresql.auto.conf automatically
-- If using PostgreSQL < 12, create recovery.conf instead:
--
-- standby_mode = 'on'
-- primary_conninfo = 'host=192.168.1.235 port=5432 user=replicator password=your_password'
-- primary_slot_name = 'workstation_slot'
-- restore_command = 'cp /var/lib/postgresql/wal_archive/%f %p'  # If using WAL archiving

-- For PostgreSQL >= 12, verify postgresql.auto.conf contains:
-- primary_conninfo = 'host=192.168.1.235 port=5432 user=replicator password=your_password'
-- primary_slot_name = 'workstation_slot'

-- Verify standby.signal file exists
-- ls /var/lib/postgresql/*/main/standby.signal

-- Start PostgreSQL on replica
-- sudo systemctl start postgresql

-- ============================================================================
-- PART 3: Verification
-- ============================================================================

-- On PRIMARY (RPi4), check replication status:
SELECT 
    client_addr,
    state,
    sent_lsn,
    write_lsn,
    flush_lsn,
    replay_lsn,
    sync_state,
    backend_start
FROM pg_stat_replication;

-- Should show workstation connected with state='streaming'

-- Check replication lag:
SELECT 
    CASE WHEN pg_last_wal_receive_lsn() = pg_last_wal_replay_lsn()
        THEN 0
        ELSE EXTRACT (EPOCH FROM now() - pg_last_xact_replay_timestamp())
    END AS lag_seconds;

-- On REPLICA (workstation), verify it's in recovery mode:
SELECT pg_is_in_recovery();
-- Should return 't' (true)

-- Check replication lag on replica:
SELECT 
    now() - pg_last_xact_replay_timestamp() AS replication_lag;

-- View replication status:
SELECT 
    status,
    receive_start_lsn,
    receive_start_tli,
    received_lsn,
    received_tli,
    last_msg_send_time,
    last_msg_receipt_time
FROM pg_stat_wal_receiver;

-- ============================================================================
-- PART 4: Monitoring Queries
-- ============================================================================

-- Run on primary to monitor replication health
CREATE OR REPLACE VIEW metrics.replication_status AS
SELECT 
    client_addr AS replica_address,
    state,
    sync_state,
    CASE 
        WHEN state = 'streaming' THEN 'OK'
        WHEN state = 'catchup' THEN 'SYNCING'
        ELSE 'ERROR'
    END AS health,
    pg_wal_lsn_diff(sent_lsn, write_lsn) AS write_lag_bytes,
    pg_wal_lsn_diff(write_lsn, flush_lsn) AS flush_lag_bytes,
    pg_wal_lsn_diff(flush_lsn, replay_lsn) AS replay_lag_bytes,
    now() - backend_start AS connection_age
FROM pg_stat_replication;

GRANT SELECT ON metrics.replication_status TO bridge_user;

-- ============================================================================
-- PART 5: Read-Only Queries on Replica
-- ============================================================================

-- The replica is read-only by default. You can run SELECT queries but not
-- INSERT/UPDATE/DELETE. Use the replica for:
-- - Grafana dashboards
-- - Analysis queries
-- - Reporting
-- - Backups

-- Example: Check latest metrics on replica
-- SELECT * FROM metrics.latest LIMIT 10;

-- ============================================================================
-- PART 6: Failover (if primary fails)
-- ============================================================================

-- If RPi4 (primary) fails, promote workstation to primary:
-- On workstation (replica):
-- sudo -u postgres pg_ctl promote -D /var/lib/postgresql/14/main

-- Or using systemctl:
-- sudo -u postgres /usr/lib/postgresql/14/bin/pg_ctl promote -D /var/lib/postgresql/14/main

-- After promotion, the replica becomes a standalone primary and accepts writes.
-- To re-establish replication, you'll need to rebuild the old primary as a new replica.

-- ============================================================================
-- PART 7: Troubleshooting
-- ============================================================================

-- Primary: Check if replication slot is active
-- SELECT * FROM pg_replication_slots WHERE slot_name = 'workstation_slot';

-- Primary: Check if replicator user can connect
-- psql -h localhost -U replicator -d ivegotthepower -c "SELECT 1;"

-- Replica: Check PostgreSQL logs
-- sudo tail -f /var/log/postgresql/postgresql-*-main.log

-- Primary: Monitor WAL generation
-- SELECT pg_current_wal_lsn(), pg_walfile_name(pg_current_wal_lsn());

-- Replica: Check how far behind
-- SELECT 
--     pg_last_wal_receive_lsn() AS received,
--     pg_last_wal_replay_lsn() AS replayed,
--     pg_last_wal_receive_lsn() - pg_last_wal_replay_lsn() AS lag_bytes;

-- ============================================================================
-- NOTES:
-- ============================================================================
-- 
-- 1. Security: Change passwords in production!
-- 2. Network: Ensure firewall allows PostgreSQL port 5432
-- 3. Performance: Synchronous replication ('on') ensures data safety but adds latency
-- 4. Monitoring: Set up alerts for replication lag > 1 minute
-- 5. Backups: Take regular backups of primary even with replication
-- 6. Testing: Test failover procedure in non-production environment
-- 
-- Connection strings:
-- Primary (RPi4):     postgresql://bridge_user:password@192.168.1.235:5432/ivegotthepower
-- Replica (Workstation): postgresql://bridge_user:password@localhost:5432/ivegotthepower
-- 
-- ============================================================================

DO $$
BEGIN
    RAISE NOTICE 'Replication setup script complete!';
    RAISE NOTICE '';
    RAISE NOTICE 'Configuration checklist:';
    RAISE NOTICE '[ ] Created replication user on primary';
    RAISE NOTICE '[ ] Created replication slot on primary';
    RAISE NOTICE '[ ] Edited pg_hba.conf on primary';
    RAISE NOTICE '[ ] Edited postgresql.conf on primary';
    RAISE NOTICE '[ ] Reloaded/restarted PostgreSQL on primary';
    RAISE NOTICE '[ ] Ran pg_basebackup on replica';
    RAISE NOTICE '[ ] Started PostgreSQL on replica';
    RAISE NOTICE '[ ] Verified replication status';
    RAISE NOTICE '';
    RAISE NOTICE 'Verify with: SELECT * FROM pg_stat_replication;';
END $$;
