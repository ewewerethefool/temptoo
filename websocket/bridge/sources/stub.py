#!/usr/bin/env python3
"""Stub test source emitting fake metrics for UI validation."""

import asyncio
import logging
import random
from typing import Callable, Dict
from datetime import datetime

logger = logging.getLogger("bridge.sources.stub")


class StubSource:
    """Emits realistic test metrics for display validation."""
    
    def __init__(self, config: Dict, callback: Callable):
        self.config = config
        self.callback = callback
        self.enabled = config.get('enabled', False)
        self.interval = config.get('interval', 5)
        self.running = False
        self.task = None
        
        # Simulated metric ranges
        self.voltage_base = 52.0
        self.current_base = 15.0
        self.soc = 85.0
        self.temp = 25.0
    
    def start(self):
        """Start the stub collection task."""
        if not self.enabled:
            logger.info("Stub source disabled")
            return
        
        logger.info("Starting stub source")
        self.running = True
        self.task = asyncio.create_task(self._collection_loop())
    
    async def stop(self):
        """Stop the stub collection task."""
        if not self.enabled:
            return
        
        logger.info("Stopping stub source")
        self.running = False
        if self.task:
            self.task.cancel()
            try:
                await self.task
            except asyncio.CancelledError:
                pass
    
    async def _collection_loop(self):
        """Main collection loop."""
        logger.info("Stub collection task started")
        
        while self.running:
            try:
                await asyncio.sleep(self.interval)
                
                # Generate test metrics with realistic variation
                self.voltage_base += random.uniform(-0.5, 0.5)
                self.voltage_base = max(48.0, min(58.0, self.voltage_base))
                
                self.current_base += random.uniform(-2.0, 2.0)
                self.current_base = max(0.0, min(50.0, self.current_base))
                
                self.soc += random.uniform(-0.5, 0.5)
                self.soc = max(0.0, min(100.0, self.soc))
                
                self.temp += random.uniform(-0.2, 0.2)
                self.temp = max(20.0, min(35.0, self.temp))
                
                metrics = {
                    'test.battery.voltage': round(self.voltage_base, 2),
                    'test.battery.current': round(self.current_base, 2),
                    'test.battery.soc': round(self.soc, 1),
                    'test.battery.temp': round(self.temp, 1),
                    'test.battery.power': round(self.voltage_base * self.current_base, 1),
                    'test.inverter.voltage': round(120.0 + random.uniform(-2, 2), 1),
                    'test.inverter.freq': round(60.0 + random.uniform(-0.1, 0.1), 2),
                    'test.timestamp': datetime.utcnow().timestamp(),
                }
                
                await self.callback('stub', metrics)
                logger.debug(f"Emitted {len(metrics)} test metrics")
                
            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.error(f"Stub source error: {e}")
                await asyncio.sleep(5)
        
        logger.info("Stub collection task stopped")
