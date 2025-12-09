-- TimescaleDB Setup Script
-- Initialize database schema with hypertables and continuous aggregates

-- Create database (run as postgres superuser)
-- CREATE DATABASE ivegotthepower;
-- \c ivegotthepower

-- Enable TimescaleDB extension
CREATE EXTENSION IF NOT EXISTS timescaledb;

-- Create bridge user and grant permissions
CREATE USER bridge_user WITH PASSWORD 'change_me_in_production';
GRANT CONNECT ON DATABASE ivegotthepower TO bridge_user;

-- Create schema for metrics
CREATE SCHEMA IF NOT EXISTS metrics;
GRANT USAGE ON SCHEMA metrics TO bridge_user;
GRANT CREATE ON SCHEMA metrics TO bridge_user;

-- Raw metrics table (will be converted to hypertable)
CREATE TABLE IF NOT EXISTS metrics.raw (
    time TIMESTAMPTZ NOT NULL,
    metric_id TEXT NOT NULL,
    value DOUBLE PRECISION NOT NULL,
    source TEXT
);

-- Create hypertable (partition by time)
SELECT create_hypertable('metrics.raw', 'time', 
    chunk_time_interval => INTERVAL '1 day',
    if_not_exists => TRUE
);

-- Create indexes for efficient queries
CREATE INDEX IF NOT EXISTS idx_raw_metric_time 
    ON metrics.raw (metric_id, time DESC);

CREATE INDEX IF NOT EXISTS idx_raw_source_time 
    ON metrics.raw (source, time DESC);

-- Grant permissions on table
GRANT SELECT, INSERT, UPDATE, DELETE ON metrics.raw TO bridge_user;

-- 1-minute continuous aggregate
CREATE MATERIALIZED VIEW IF NOT EXISTS metrics.metrics_1min
WITH (timescaledb.continuous) AS
SELECT 
    time_bucket('1 minute', time) AS bucket,
    metric_id,
    source,
    AVG(value) AS avg_value,
    MIN(value) AS min_value,
    MAX(value) AS max_value,
    COUNT(*) AS sample_count
FROM metrics.raw
GROUP BY bucket, metric_id, source
WITH NO DATA;

-- Grant permissions on view
GRANT SELECT ON metrics.metrics_1min TO bridge_user;

-- Refresh policy for 1-minute aggregate (refresh every 1 minute, lag 1 minute)
SELECT add_continuous_aggregate_policy('metrics.metrics_1min',
    start_offset => INTERVAL '1 hour',
    end_offset => INTERVAL '1 minute',
    schedule_interval => INTERVAL '1 minute',
    if_not_exists => TRUE
);

-- 1-hour continuous aggregate
CREATE MATERIALIZED VIEW IF NOT EXISTS metrics.metrics_1hour
WITH (timescaledb.continuous) AS
SELECT 
    time_bucket('1 hour', time) AS bucket,
    metric_id,
    source,
    AVG(value) AS avg_value,
    MIN(value) AS min_value,
    MAX(value) AS max_value,
    COUNT(*) AS sample_count
FROM metrics.raw
GROUP BY bucket, metric_id, source
WITH NO DATA;

-- Grant permissions on view
GRANT SELECT ON metrics.metrics_1hour TO bridge_user;

-- Refresh policy for 1-hour aggregate (refresh every 30 minutes, lag 1 hour)
SELECT add_continuous_aggregate_policy('metrics.metrics_1hour',
    start_offset => INTERVAL '1 week',
    end_offset => INTERVAL '1 hour',
    schedule_interval => INTERVAL '30 minutes',
    if_not_exists => TRUE
);

-- Retention policy: keep raw data for 7 days
SELECT add_retention_policy('metrics.raw', 
    INTERVAL '7 days',
    if_not_exists => TRUE
);

-- Retention policy: keep 1-minute aggregates for 30 days
SELECT add_retention_policy('metrics.metrics_1min',
    INTERVAL '30 days',
    if_not_exists => TRUE
);

-- Retention policy: keep 1-hour aggregates for 1 year
SELECT add_retention_policy('metrics.metrics_1hour',
    INTERVAL '1 year',
    if_not_exists => TRUE
);

-- Compression policy: compress chunks older than 1 day
ALTER TABLE metrics.raw SET (
    timescaledb.compress,
    timescaledb.compress_segmentby = 'metric_id,source'
);

SELECT add_compression_policy('metrics.raw', 
    INTERVAL '1 day',
    if_not_exists => TRUE
);

-- Create helper views for common queries

-- Latest values for all metrics
CREATE OR REPLACE VIEW metrics.latest AS
SELECT DISTINCT ON (metric_id)
    metric_id,
    time,
    value,
    source
FROM metrics.raw
ORDER BY metric_id, time DESC;

GRANT SELECT ON metrics.latest TO bridge_user;

-- Hourly summary for last 24 hours
CREATE OR REPLACE VIEW metrics.last_24h AS
SELECT 
    bucket,
    metric_id,
    source,
    avg_value,
    min_value,
    max_value,
    sample_count
FROM metrics.metrics_1hour
WHERE bucket > NOW() - INTERVAL '24 hours'
ORDER BY bucket DESC, metric_id;

GRANT SELECT ON metrics.last_24h TO bridge_user;

-- System status table for metadata
CREATE TABLE IF NOT EXISTS metrics.system_status (
    id SERIAL PRIMARY KEY,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    component TEXT NOT NULL,
    status TEXT NOT NULL,
    metadata JSONB
);

GRANT SELECT, INSERT, UPDATE ON metrics.system_status TO bridge_user;
GRANT USAGE, SELECT ON SEQUENCE metrics.system_status_id_seq TO bridge_user;

-- Alert/threshold table
CREATE TABLE IF NOT EXISTS metrics.alerts (
    id SERIAL PRIMARY KEY,
    metric_id TEXT NOT NULL,
    threshold_type TEXT NOT NULL,  -- 'min', 'max', 'rate'
    threshold_value DOUBLE PRECISION NOT NULL,
    severity TEXT NOT NULL,  -- 'info', 'warning', 'critical'
    enabled BOOLEAN DEFAULT true,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

GRANT SELECT, INSERT, UPDATE, DELETE ON metrics.alerts TO bridge_user;
GRANT USAGE, SELECT ON SEQUENCE metrics.alerts_id_seq TO bridge_user;

-- Alert log
CREATE TABLE IF NOT EXISTS metrics.alert_log (
    time TIMESTAMPTZ NOT NULL,
    alert_id INTEGER REFERENCES metrics.alerts(id),
    metric_id TEXT NOT NULL,
    value DOUBLE PRECISION NOT NULL,
    message TEXT
);

SELECT create_hypertable('metrics.alert_log', 'time',
    chunk_time_interval => INTERVAL '1 week',
    if_not_exists => TRUE
);

GRANT SELECT, INSERT ON metrics.alert_log TO bridge_user;

-- Summary statistics
COMMENT ON TABLE metrics.raw IS 'Raw time-series metrics from all sources';
COMMENT ON MATERIALIZED VIEW metrics.metrics_1min IS 'Pre-aggregated 1-minute statistics';
COMMENT ON MATERIALIZED VIEW metrics.metrics_1hour IS 'Pre-aggregated 1-hour statistics';
COMMENT ON VIEW metrics.latest IS 'Most recent value for each metric';
COMMENT ON VIEW metrics.last_24h IS 'Hourly summary for last 24 hours';

-- Create function to get metric history efficiently
CREATE OR REPLACE FUNCTION metrics.get_history(
    p_metric_id TEXT,
    p_start_time TIMESTAMPTZ DEFAULT NOW() - INTERVAL '1 day',
    p_end_time TIMESTAMPTZ DEFAULT NOW(),
    p_interval TEXT DEFAULT '1 minute'
)
RETURNS TABLE (
    time TIMESTAMPTZ,
    value DOUBLE PRECISION
) AS $$
BEGIN
    -- Use appropriate aggregate based on interval
    IF p_interval = '1 minute' OR p_interval = '1 min' THEN
        RETURN QUERY
        SELECT bucket AS time, avg_value AS value
        FROM metrics.metrics_1min
        WHERE metric_id = p_metric_id
          AND bucket BETWEEN p_start_time AND p_end_time
        ORDER BY bucket;
    ELSIF p_interval = '1 hour' OR p_interval = '1 hr' THEN
        RETURN QUERY
        SELECT bucket AS time, avg_value AS value
        FROM metrics.metrics_1hour
        WHERE metric_id = p_metric_id
          AND bucket BETWEEN p_start_time AND p_end_time
        ORDER BY bucket;
    ELSE
        -- Fall back to raw data
        RETURN QUERY
        SELECT r.time, r.value
        FROM metrics.raw r
        WHERE r.metric_id = p_metric_id
          AND r.time BETWEEN p_start_time AND p_end_time
        ORDER BY r.time;
    END IF;
END;
$$ LANGUAGE plpgsql;

GRANT EXECUTE ON FUNCTION metrics.get_history TO bridge_user;

-- Print setup summary
DO $$
BEGIN
    RAISE NOTICE 'TimescaleDB setup complete!';
    RAISE NOTICE 'Database: ivegotthepower';
    RAISE NOTICE 'User: bridge_user (remember to change password)';
    RAISE NOTICE 'Schema: metrics';
    RAISE NOTICE 'Tables: raw, system_status, alerts, alert_log';
    RAISE NOTICE 'Views: latest, last_24h';
    RAISE NOTICE 'Aggregates: metrics_1min (1-minute), metrics_1hour (1-hour)';
    RAISE NOTICE 'Retention: 7 days raw, 30 days 1-min, 1 year 1-hour';
    RAISE NOTICE '';
    RAISE NOTICE 'Next steps:';
    RAISE NOTICE '1. Change bridge_user password';
    RAISE NOTICE '2. Run 02_setup_replication.sql if setting up replication';
    RAISE NOTICE '3. Update config.yaml with connection details';
END $$;
