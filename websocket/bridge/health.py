#!/usr/bin/env python3
"""Health monitoring and status tracking."""

import asyncio
import time
import logging
from typing import Dict, Any, Set
from datetime import datetime

logger = logging.getLogger("bridge.health")


class HealthMonitor:
    """Monitors system health and data source status."""
    
    def __init__(self, config: Dict[str, Any], metric_store, broadcast_func):
        self.config = config
        self.metric_store = metric_store
        self.broadcast = broadcast_func
        
        self.check_interval = config.get('check_interval', 10)
        self.stale_threshold = config.get('metric_stale_threshold', 60)
        self.broadcast_interval = config.get('broadcast_health_interval', 30)
        
        # Source health tracking
        self.sources: Dict[str, Dict[str, Any]] = {
            'basen': {
                'connected': False,
                'last_update': None,
                'reconnect_count': 0,
                'error_count': 0,
                'last_error': None,
            },
            'magnum': {
                'connected': False,
                'last_update': None,
                'reconnect_count': 0,
                'error_count': 0,
                'last_error': None,
                'consecutive_failures': 0,
            },
        }
        
        self._task = None
        self._last_broadcast = 0
    
    def update_source_status(self, source: str, connected: bool, 
                            error: str = None):
        """Update connection status for a source."""
        if source not in self.sources:
            return
        
        src = self.sources[source]
        
        # Track reconnects
        if connected and not src['connected']:
            src['reconnect_count'] += 1
            logger.info(f"{source} connected (reconnect #{src['reconnect_count']})")
        elif not connected and src['connected']:
            logger.warning(f"{source} disconnected")
        
        src['connected'] = connected
        
        if connected:
            src['last_update'] = time.time()
            src['consecutive_failures'] = 0
        
        if error:
            src['error_count'] += 1
            src['last_error'] = error
            src['consecutive_failures'] = src.get('consecutive_failures', 0) + 1
            logger.error(f"{source} error: {error}")
    
    def update_source_activity(self, source: str):
        """Update last activity timestamp for a source."""
        if source in self.sources:
            self.sources[source]['last_update'] = time.time()
    
    def get_source_status(self, source: str) -> Dict[str, Any]:
        """Get current status for a source."""
        return self.sources.get(source, {})
    
    def get_overall_health(self) -> Dict[str, Any]:
        """Get overall system health status."""
        now = time.time()
        
        # Count stale metrics
        stale_metrics = self.metric_store.get_stale_metrics(self.stale_threshold)
        
        # Check source health
        sources_status = {}
        all_connected = True
        
        for source, status in self.sources.items():
            last_update = status.get('last_update')
            age = now - last_update if last_update else None
            
            sources_status[source] = {
                'connected': status['connected'],
                'age_seconds': age,
                'reconnect_count': status['reconnect_count'],
                'error_count': status['error_count'],
                'consecutive_failures': status.get('consecutive_failures', 0),
            }
            
            if not status['connected']:
                all_connected = False
        
        return {
            'timestamp': datetime.utcnow().isoformat(),
            'all_sources_connected': all_connected,
            'sources': sources_status,
            'total_metrics': len(self.metric_store.get_all()),
            'stale_metrics': len(stale_metrics),
            'stale_metric_ids': list(stale_metrics.keys())[:10],  # First 10
        }
    
    async def health_check_loop(self):
        """Periodic health check and broadcast."""
        logger.info("Health monitor started")
        
        while True:
            try:
                await asyncio.sleep(self.check_interval)
                
                now = time.time()
                
                # Get health status
                health = self.get_overall_health()
                
                # Check for issues
                if health['stale_metrics'] > 0:
                    logger.warning(f"{health['stale_metrics']} stale metrics detected")
                
                for source, status in health['sources'].items():
                    if not status['connected']:
                        logger.warning(f"{source} is not connected")
                    elif status['age_seconds'] and status['age_seconds'] > self.stale_threshold:
                        logger.warning(f"{source} last update {status['age_seconds']:.1f}s ago")
                
                # Broadcast health periodically
                if now - self._last_broadcast >= self.broadcast_interval:
                    await self.broadcast({
                        'source': 'HEALTH',
                        'event': 'status',
                        **health
                    })
                    self._last_broadcast = now
                    
            except Exception as e:
                logger.error(f"Health check error: {e}")
    
    def start(self):
        """Start health monitoring task."""
        if self._task is None or self._task.done():
            self._task = asyncio.create_task(self.health_check_loop())
    
    def stop(self):
        """Stop health monitoring task."""
        if self._task and not self._task.done():
            self._task.cancel()
