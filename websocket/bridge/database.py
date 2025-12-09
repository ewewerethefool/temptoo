#!/usr/bin/env python3
"""Database interface for metrics storage."""

import asyncio
import logging
from typing import Dict, Any, Optional, List, Tuple
from datetime import datetime

try:
    import asyncpg
    HAS_ASYNCPG = True
except ImportError:
    HAS_ASYNCPG = False

logger = logging.getLogger("bridge.database")


class DatabaseManager:
    """Manages database connection and metric storage."""
    
    def __init__(self, config: Dict[str, Any]):
        self.config = config
        self.pool: Optional[asyncpg.Pool] = None
        self.enabled = config.get('enabled', False)
        self.db_type = config.get('type', 'timescaledb')
        
        if self.enabled and not HAS_ASYNCPG:
            logger.error("Database enabled but asyncpg not installed. Run: pip install asyncpg")
            self.enabled = False
    
    async def connect(self):
        """Establish database connection pool."""
        if not self.enabled:
            logger.info("Database storage disabled")
            return
        
        try:
            self.pool = await asyncpg.create_pool(
                host=self.config.get('host', 'localhost'),
                port=self.config.get('port', 5432),
                database=self.config.get('database', 'powermetrics'),
                user=self.config.get('user', 'bridge'),
                password=self.config.get('password', ''),
                min_size=2,
                max_size=10,
                command_timeout=10.0,
            )
            logger.info("Database connection pool established")
            
            # Initialize schema if needed
            await self._init_schema()
            
        except Exception as e:
            logger.error(f"Failed to connect to database: {e}")
            self.enabled = False
    
    async def disconnect(self):
        """Close database connection pool."""
        if self.pool:
            await self.pool.close()
            logger.info("Database connection pool closed")
    
    async def _init_schema(self):
        """Initialize database schema if not exists."""
        if not self.pool:
            return
        
        try:
            async with self.pool.acquire() as conn:
                # Create TimescaleDB extension if using TimescaleDB
                if self.db_type == 'timescaledb':
                    await conn.execute("CREATE EXTENSION IF NOT EXISTS timescaledb CASCADE;")
                
                # Create metrics_raw table
                await conn.execute("""
                    CREATE TABLE IF NOT EXISTS metrics_raw (
                        time        TIMESTAMPTZ NOT NULL,
                        metric_id   TEXT NOT NULL,
                        value       DOUBLE PRECISION,
                        source      TEXT,
                        quality     SMALLINT DEFAULT 0
                    );
                """)
                
                # Create hypertable if TimescaleDB
                if self.db_type == 'timescaledb':
                    try:
                        await conn.execute("""
                            SELECT create_hypertable('metrics_raw', 'time', 
                                if_not_exists => TRUE);
                        """)
                    except Exception:
                        pass  # Hypertable already exists
                
                # Create indexes
                await conn.execute("""
                    CREATE INDEX IF NOT EXISTS idx_metrics_raw_metric_time 
                    ON metrics_raw (metric_id, time DESC);
                """)
                
                # Set retention policy
                retention_days = self.config.get('raw_retention_days', 7)
                if self.db_type == 'timescaledb':
                    await conn.execute(f"""
                        SELECT add_retention_policy('metrics_raw', 
                            INTERVAL '{retention_days} days',
                            if_not_exists => TRUE);
                    """)
                
                # Create continuous aggregates if enabled
                if self.config.get('enable_aggregates', True):
                    await self._create_aggregates(conn)
                
                logger.info("Database schema initialized")
                
        except Exception as e:
            logger.error(f"Failed to initialize schema: {e}")
    
    async def _create_aggregates(self, conn):
        """Create continuous aggregate views."""
        try:
            # 1-minute aggregates
            await conn.execute("""
                CREATE MATERIALIZED VIEW IF NOT EXISTS metrics_1min
                WITH (timescaledb.continuous) AS
                SELECT
                    time_bucket('1 minute', time) AS bucket,
                    metric_id,
                    avg(value) as avg_value,
                    min(value) as min_value,
                    max(value) as max_value,
                    count(*) as samples,
                    source
                FROM metrics_raw
                GROUP BY bucket, metric_id, source
                WITH NO DATA;
            """)
            
            # Add refresh policy for 1-minute view
            await conn.execute("""
                SELECT add_continuous_aggregate_policy('metrics_1min',
                    start_offset => INTERVAL '2 minutes',
                    end_offset => INTERVAL '10 seconds',
                    schedule_interval => INTERVAL '1 minute',
                    if_not_exists => TRUE);
            """)
            
            # 1-hour aggregates
            await conn.execute("""
                CREATE MATERIALIZED VIEW IF NOT EXISTS metrics_1hour
                WITH (timescaledb.continuous) AS
                SELECT
                    time_bucket('1 hour', bucket) AS bucket,
                    metric_id,
                    avg(avg_value) as avg_value,
                    min(min_value) as min_value,
                    max(max_value) as max_value,
                    sum(samples) as samples,
                    source
                FROM metrics_1min
                GROUP BY bucket, metric_id, source
                WITH NO DATA;
            """)
            
            # Add refresh policy for 1-hour view
            await conn.execute("""
                SELECT add_continuous_aggregate_policy('metrics_1hour',
                    start_offset => INTERVAL '2 hours',
                    end_offset => INTERVAL '1 minute',
                    schedule_interval => INTERVAL '1 hour',
                    if_not_exists => TRUE);
            """)
            
            logger.info("Continuous aggregates created")
            
        except Exception as e:
            logger.warning(f"Failed to create aggregates (may already exist): {e}")
    
    async def store_metric(self, metric_id: str, value: Any, 
                          source: str = None, quality: int = 0,
                          timestamp: datetime = None):
        """Store a single metric value."""
        if not self.enabled or not self.pool:
            return
        
        if timestamp is None:
            timestamp = datetime.utcnow()
        
        try:
            async with self.pool.acquire() as conn:
                await conn.execute("""
                    INSERT INTO metrics_raw (time, metric_id, value, source, quality)
                    VALUES ($1, $2, $3, $4, $5)
                """, timestamp, metric_id, float(value), source, quality)
        except Exception as e:
            logger.error(f"Failed to store metric {metric_id}: {e}")
    
    async def store_metrics_batch(self, metrics: List[Tuple[str, Any, str, int, datetime]]):
        """Store multiple metrics in a batch."""
        if not self.enabled or not self.pool or not metrics:
            return
        
        try:
            async with self.pool.acquire() as conn:
                await conn.executemany("""
                    INSERT INTO metrics_raw (time, metric_id, value, source, quality)
                    VALUES ($1, $2, $3, $4, $5)
                """, [(m[4], m[0], float(m[1]), m[2], m[3]) for m in metrics])
        except Exception as e:
            logger.error(f"Failed to store batch of {len(metrics)} metrics: {e}")
    
    async def get_latest_metrics(self) -> Dict[str, Tuple[Any, datetime]]:
        """Get latest value for all metrics."""
        if not self.enabled or not self.pool:
            return {}
        
        try:
            async with self.pool.acquire() as conn:
                rows = await conn.fetch("""
                    SELECT DISTINCT ON (metric_id) 
                        metric_id, value, time
                    FROM metrics_raw
                    ORDER BY metric_id, time DESC
                """)
                return {row['metric_id']: (row['value'], row['time']) for row in rows}
        except Exception as e:
            logger.error(f"Failed to get latest metrics: {e}")
            return {}
    
    async def get_metric_history(self, metric_id: str, 
                                 hours: int = 24) -> List[Tuple[datetime, float]]:
        """Get historical data for a metric."""
        if not self.enabled or not self.pool:
            return []
        
        try:
            async with self.pool.acquire() as conn:
                rows = await conn.fetch("""
                    SELECT time, value
                    FROM metrics_raw
                    WHERE metric_id = $1
                      AND time > NOW() - INTERVAL '$2 hours'
                    ORDER BY time ASC
                """, metric_id, hours)
                return [(row['time'], row['value']) for row in rows]
        except Exception as e:
            logger.error(f"Failed to get history for {metric_id}: {e}")
            return []
