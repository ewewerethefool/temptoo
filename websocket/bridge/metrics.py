#!/usr/bin/env python3
"""Metric tracking, filtering, and change detection."""

import time
import fnmatch
import logging
from typing import Dict, Any, Optional, Tuple
from datetime import datetime

logger = logging.getLogger("bridge.metrics")


class MetricStore:
    """Manages metric values with change detection and filtering."""
    
    def __init__(self, config: Dict[str, Any]):
        self.config = config
        self._last_values: Dict[str, Any] = {}
        self._last_timestamps: Dict[str, float] = {}
        self._metric_configs: Dict[str, Dict[str, Any]] = {}
        
        # Parse metric patterns from config
        self._load_patterns()
    
    def _load_patterns(self):
        """Load metric configuration patterns."""
        defaults = self.config.get('defaults', {})
        patterns = self.config.get('patterns', {})
        
        # Store as list of (pattern, config) tuples for matching
        self._patterns = []
        for pattern, cfg in patterns.items():
            merged = {**defaults, **cfg}
            self._patterns.append((pattern, merged))
        
        self._defaults = defaults
    
    def _get_metric_config(self, metric_id: str) -> Dict[str, Any]:
        """Get configuration for a metric by matching patterns."""
        if metric_id in self._metric_configs:
            return self._metric_configs[metric_id]
        
        # Try to match patterns
        for pattern, config in self._patterns:
            if fnmatch.fnmatch(metric_id, pattern):
                self._metric_configs[metric_id] = config
                return config
        
        # Use defaults
        self._metric_configs[metric_id] = self._defaults.copy()
        return self._defaults
    
    def _get_tolerance(self, metric_id: str) -> float:
        """Get numeric tolerance for a metric."""
        cfg = self._get_metric_config(metric_id)
        return cfg.get('tolerance', 0.0)
    
    def _get_min_interval(self, metric_id: str) -> float:
        """Get minimum interval between updates."""
        cfg = self._get_metric_config(metric_id)
        return cfg.get('min_interval', 0.5)
    
    def _round_value(self, metric_id: str, value: Any) -> Any:
        """Round value according to metric configuration."""
        if not isinstance(value, (int, float)):
            return value
        
        cfg = self._get_metric_config(metric_id)
        decimals = cfg.get('round_decimals', 2)
        
        return round(float(value), decimals)
    
    def should_broadcast(self, metric_id: str, new_value: Any, 
                        now_ts: float = None) -> bool:
        """Determine if metric should be broadcast based on change and rate."""
        if now_ts is None:
            now_ts = time.time()
        
        # Round the value first
        new_value = self._round_value(metric_id, new_value)
        
        old_value = self._last_values.get(metric_id)
        last_ts = self._last_timestamps.get(metric_id)
        
        # First time -> always broadcast
        if old_value is None or last_ts is None:
            return True
        
        # Check rate limiting
        min_interval = self._get_min_interval(metric_id)
        time_since_last = now_ts - last_ts
        
        if time_since_last < min_interval:
            # Too soon, check if change is significant
            if isinstance(old_value, (int, float)) and isinstance(new_value, (int, float)):
                tol = self._get_tolerance(metric_id)
                if abs(float(new_value) - float(old_value)) <= tol:
                    return False
            else:
                if old_value == new_value:
                    return False
        
        # Compare values with tolerance
        if isinstance(old_value, (int, float)) and isinstance(new_value, (int, float)):
            tol = self._get_tolerance(metric_id)
            return abs(float(new_value) - float(old_value)) > tol
        
        return old_value != new_value
    
    def update(self, metric_id: str, value: Any, now_ts: float = None) -> Tuple[Any, bool]:
        """
        Update metric value if changed.
        
        Returns:
            (rounded_value, changed) tuple
        """
        if now_ts is None:
            now_ts = time.time()
        
        rounded = self._round_value(metric_id, value)
        changed = self.should_broadcast(metric_id, rounded, now_ts)
        
        if changed:
            self._last_values[metric_id] = rounded
            self._last_timestamps[metric_id] = now_ts
        
        return (rounded, changed)
    
    def get(self, metric_id: str) -> Optional[Any]:
        """Get current value of a metric."""
        return self._last_values.get(metric_id)
    
    def get_all(self) -> Dict[str, Any]:
        """Get all current metric values."""
        return self._last_values.copy()
    
    def get_timestamp(self, metric_id: str) -> Optional[float]:
        """Get timestamp of last update for a metric."""
        return self._last_timestamps.get(metric_id)
    
    def get_age(self, metric_id: str) -> Optional[float]:
        """Get age in seconds since last update."""
        ts = self._last_timestamps.get(metric_id)
        if ts is None:
            return None
        return time.time() - ts
    
    def get_stale_metrics(self, threshold: float = 60.0) -> Dict[str, float]:
        """Get metrics that haven't been updated in threshold seconds."""
        now = time.time()
        stale = {}
        
        for metric_id, last_ts in self._last_timestamps.items():
            age = now - last_ts
            if age > threshold:
                stale[metric_id] = age
        
        return stale
    
    def mark_quality(self, metric_id: str, quality: int):
        """Mark quality of a metric (0=good, 1=stale, 2=interpolated)."""
        # Could be extended to track quality separately
        pass
