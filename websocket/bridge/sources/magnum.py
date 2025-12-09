#!/usr/bin/env python3
"""Magnum inverter data source via magdump subprocess."""

import asyncio
import json
import logging
import time
from typing import Dict, Any, Optional, Callable, Union
from datetime import datetime

logger = logging.getLogger("bridge.sources.magnum")


class MagnumSource:
    """Magnum inverter data source with connection management."""
    
    def __init__(self, config: Dict[str, Any], callback: Callable):
        self.config = config
        self.callback = callback  # Function to call with new metrics
        
        self.device = config.get('device', '/dev/ttyUSB0')
        self.poll_interval = config.get('poll_interval', 5)
        # For long listen_duration, command_timeout must be longer than listen_duration
        listen_duration = config.get('listen_duration', 0)
        default_timeout = max(listen_duration + 30, 15) if listen_duration > 0 else 10
        self.command_timeout = config.get('command_timeout', default_timeout)
        self.process_timeout = config.get('process_timeout', default_timeout + 5)
        
        # Exponential backoff settings
        retry = config.get('retry', {})
        self.initial_backoff = retry.get('initial_backoff', 1)
        self.max_backoff = retry.get('max_backoff', 60)
        self.backoff_multiplier = retry.get('multiplier', 2)
        
        # State tracking
        self.process: Optional[asyncio.subprocess.Process] = None
        self.connected = False
        self.consecutive_failures = 0
        self.current_backoff = self.initial_backoff
        self.last_success = None
        self.last_error = None
        
        self._task = None
        self._watchdog_task = None
        self._last_process_start = None
        
        # Configuration change detection
        self._pt100_config_baseline = {}
        self._config_change_detected = False
    
    def _reset_backoff(self):
        """Reset backoff timer after successful operation."""
        self.consecutive_failures = 0
        self.current_backoff = self.initial_backoff
    
    def _check_pt100_config_changes(self, data: Dict[str, Any]):
        """Monitor PT-100 configuration for unexpected changes."""
        # Watch critical configuration fields from C2 packets
        config_fields = {
            'PT_nominal_battery_voltage': 'Nominal Battery Voltage',
            'PT_lifetime_kwhrs': 'Lifetime kWh',
            'PT_model': 'Model',
            'PT_output_current_rating': 'Output Current Rating'
        }
        
        for field, name in config_fields.items():
            if field in data:
                value = data[field]
                
                # Initialize baseline on first reading
                if field not in self._pt100_config_baseline:
                    self._pt100_config_baseline[field] = value
                    logger.info(f"PT-100 Config Baseline Set: {name} = {value}")
                # Detect changes
                elif self._pt100_config_baseline[field] != value:
                    old_value = self._pt100_config_baseline[field]
                    logger.error(f"⚠️ PT-100 CONFIGURATION CHANGED! {name}: {old_value} → {value}")
                    logger.error(f"⚠️ THIS MAY INDICATE ACCIDENTAL WRITE COMMAND!")
                    self._config_change_detected = True
                    # Update baseline to new value
                    self._pt100_config_baseline[field] = value

    
    def _increase_backoff(self):
        """Increase backoff timer after failure."""
        self.consecutive_failures += 1
        self.current_backoff = min(
            self.current_backoff * self.backoff_multiplier,
            self.max_backoff
        )
        logger.warning(f"Magnum connection failed {self.consecutive_failures} times, "
                      f"backing off {self.current_backoff}s")
    
    async def _start_process(self) -> bool:
        """Start magdump subprocess."""
        try:
            # Build command with device and interval
            cmd = [
                self.config.get('command', 'magdump'),
                '--device', self.device,
                '--interval', str(self.poll_interval),
                '--allinone'
            ]
            
            # Add listen_duration if specified (for magnum_direct.py)
            if 'listen_duration' in self.config:
                cmd.extend(['--listen-duration', str(self.config['listen_duration'])])
            
            logger.info(f"Starting magdump: {' '.join(cmd)}")
            
            self.process = await asyncio.create_subprocess_exec(
                *cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            
            self._last_process_start = time.time()
            self.connected = True
            logger.info("Magdump process started successfully")
            return True
            
        except Exception as e:
            logger.error(f"Failed to start magdump: {e}")
            self.last_error = str(e)
            self.connected = False
            return False
    
    async def _stop_process(self):
        """Stop magdump subprocess."""
        if self.process:
            try:
                self.process.terminate()
                await asyncio.wait_for(self.process.wait(), timeout=5)
            except asyncio.TimeoutError:
                logger.warning("Magdump did not terminate, killing")
                self.process.kill()
            except Exception as e:
                logger.error(f"Error stopping magdump: {e}")
            finally:
                self.process = None
                self.connected = False
    
    def _parse_magdump_line(self, line: str) -> Optional[Dict[str, Union[float, str]]]:
        """Parse a line from magdump output (JSON format)."""
        try:
            # Try to parse as JSON first
            data = json.loads(line.strip())
            
            # Check for status/heartbeat/debug messages (log but don't send as metrics)
            if 'status' in data:
                logger.info(f"Magnum status: {data}")
                return None
            if 'heartbeat' in data or 'debug' in data:
                logger.debug(f"Magnum heartbeat/debug: {data}")
                return None
            
            # Check if this is flat format from magnum_direct.py
            if 'INV_vdc' in data or 'INV_adc' in data or 'PT_battery' in data:
                logger.info(f"Received Magnum data with {len(data)} fields")
                # Flat format - metrics at root level
                metrics = {}
                
                # Get metric keys from config, or use defaults
                metric_keys = self.config.get('metric_keys', [
                    'INV_AACin', 'INV_AACout', 'INV_Hz', 'INV_VACin', 'INV_VACout',
                    'INV_adc', 'INV_fet', 'INV_tfmr', 'INV_vdc',
                    'PT_battery', 'PT_battery_amps', 'PT_pv_voltage', 'PT_charge_time',
                    'PT_battery_temperature', 'PT_inductor_temperature', 'PT_fet_temperature',
                    'PT_mode_text', 'PT_regulation_text', 'PT_fault_text'
                ])
                
                for key in metric_keys:
                    if key in data:
                        value = data[key]
                        # Convert numeric values to float
                        if isinstance(value, (int, float)):
                            metrics[f'magnum.{key}'] = float(value)
                        # Keep text values as strings
                        elif isinstance(value, str):
                            metrics[f'magnum.{key}'] = value
                
                # Monitor PT-100 configuration changes (C2 packet data)
                self._check_pt100_config_changes(data)
                
                return metrics if metrics else None
            
            # Extract metrics from nested structure (original magdump format)
            if 'data' in data and isinstance(data['data'], list) and len(data['data']) > 0:
                log_data = data['data'][0].get('data', {})
                
                # Extract only the metrics we care about
                metrics = {}
                metric_map = {
                    'INV_AACin': 'magnum.INV_AACin',
                    'INV_AACout': 'magnum.INV_AACout',
                    'INV_Hz': 'magnum.INV_Hz',
                    'INV_VACin': 'magnum.INV_VACin',
                    'INV_VACout': 'magnum.INV_VACout',
                    'INV_adc': 'magnum.INV_adc',
                    'INV_fet': 'magnum.INV_fet',
                    'INV_tfmr': 'magnum.INV_tfmr',
                    'INV_vdc': 'magnum.INV_vdc',
                }
                
                for key, metric_name in metric_map.items():
                    if key in log_data:
                        metrics[metric_name] = float(log_data[key])
                
                return metrics if metrics else None
            
            return None
            
        except json.JSONDecodeError:
            # Fall back to key=value parsing for compatibility
            try:
                if '=' not in line:
                    return None
                
                key, value_str = line.strip().split('=', 1)
                
                try:
                    value = float(value_str)
                except ValueError:
                    return {f"magnum.status.{key.lower()}": value_str}
                
                metric_name = f"magnum.status.{key.lower()}"
                return {metric_name: value}
                
            except Exception as e:
                logger.debug(f"Failed to parse magdump line '{line}': {e}")
                return None
        except Exception as e:
            logger.error(f"Error parsing magdump JSON: {e}")
            return None
    
    async def _read_output(self):
        """Read and parse magdump output."""
        if not self.process or not self.process.stdout:
            return
        
        try:
            # Read with timeout to detect stalled process
            line_bytes = await asyncio.wait_for(
                self.process.stdout.readline(),
                timeout=self.command_timeout
            )
            
            # Check if process died
            if not line_bytes:
                if self.process.returncode is not None:
                    logger.error(f"Process exited with code {self.process.returncode}")
                    # Try to read stderr
                    if self.process.stderr:
                        try:
                            stderr_data = await asyncio.wait_for(self.process.stderr.read(1000), timeout=0.1)
                            if stderr_data:
                                logger.error(f"stderr: {stderr_data.decode('utf-8', errors='ignore')}")
                        except:
                            pass
                # EOF - process terminated
                logger.warning("Magdump process terminated unexpectedly")
                self.connected = False
                return
            
            line = line_bytes.decode('utf-8', errors='ignore')
            metrics = self._parse_magdump_line(line)
            
            if metrics:
                # Update timestamp and send to callback
                self.last_success = time.time()
                await self.callback('magnum', metrics)
                self._reset_backoff()
            
        except asyncio.TimeoutError:
            logger.warning(f"Magdump read timeout after {self.command_timeout}s")
            self.last_error = "Read timeout"
            self.connected = False
        except Exception as e:
            logger.error(f"Error reading magdump output: {e}")
            self.last_error = str(e)
            self.connected = False
    
    async def _process_watchdog(self):
        """Monitor process health and restart if needed."""
        while True:
            try:
                await asyncio.sleep(self.process_timeout)
                
                if not self.process or self.process.returncode is not None:
                    # Process not running
                    if self.connected:
                        logger.warning("Magdump process died")
                        self.connected = False
                    continue
                
                # Check if we've received data recently
                if self.last_success:
                    age = time.time() - self.last_success
                    if age > self.process_timeout:
                        logger.warning(f"No data from magdump for {age:.1f}s, restarting")
                        await self._stop_process()
                        self.connected = False
                
            except Exception as e:
                logger.error(f"Watchdog error: {e}")
    
    async def collection_loop(self):
        """Main collection loop with exponential backoff."""
        logger.info("Magnum source started")
        
        while True:
            try:
                # Try to connect if not connected
                if not self.connected:
                    success = await self._start_process()
                    
                    if not success:
                        self._increase_backoff()
                        await asyncio.sleep(self.current_backoff)
                        continue
                
                # Read data from process
                await self._read_output()
                
                # If still connected, wait for poll interval
                if self.connected:
                    await asyncio.sleep(self.poll_interval)
                else:
                    # Connection lost, backoff before retry
                    self._increase_backoff()
                    await self._stop_process()
                    await asyncio.sleep(self.current_backoff)
                
            except Exception as e:
                logger.error(f"Magnum collection error: {e}")
                self.last_error = str(e)
                self.connected = False
                self._increase_backoff()
                await self._stop_process()
                await asyncio.sleep(self.current_backoff)
    
    def start(self):
        """Start collection task."""
        if self._task is None or self._task.done():
            self._task = asyncio.create_task(self.collection_loop())
            self._watchdog_task = asyncio.create_task(self._process_watchdog())
            logger.info("Magnum collection task started")
    
    async def stop(self):
        """Stop collection task."""
        logger.info("Stopping Magnum source")
        
        # Cancel tasks
        if self._task and not self._task.done():
            self._task.cancel()
        if self._watchdog_task and not self._watchdog_task.done():
            self._watchdog_task.cancel()
        
        # Stop process
        await self._stop_process()
    
    def get_status(self) -> Dict[str, Any]:
        """Get current source status."""
        return {
            'connected': self.connected,
            'consecutive_failures': self.consecutive_failures,
            'current_backoff': self.current_backoff,
            'last_success': self.last_success,
            'last_error': self.last_error,
        }
