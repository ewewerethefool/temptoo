#!/usr/bin/env python3
"""Main WebSocket bridge orchestrator."""

import asyncio
import logging
import signal
import sys
import json
import time
from typing import Dict, Any, Set, Optional
from pathlib import Path
import paho.mqtt.client as mqtt

from websockets.server import WebSocketServerProtocol, serve
from websockets.exceptions import ConnectionClosed

# Import bridge modules
from .config import Config
from .database import DatabaseManager
from .metrics import MetricStore
from .health import HealthMonitor
from .sources.magnum import MagnumSource
from .sources.basen import BasenSource

logger = logging.getLogger("bridge")


class WebSocketBridge:
    """Main bridge coordinating data sources, database, and WebSocket server."""
    
    def __init__(self, config_path: str = "config.yaml"):
        # Load configuration
        self.config = Config(config_path)
        
        # Setup logging
        self._setup_logging()
        
        # Components
        self.db: Optional[DatabaseManager] = None
        self.metrics: Optional[MetricStore] = None
        self.health: Optional[HealthMonitor] = None
        self.magnum: Optional[MagnumSource] = None
        self.basen: Optional[BasenSource] = None
        
        # MQTT client
        self.mqtt_client = None
        
        # WebSocket state
        self.clients: Set[WebSocketServerProtocol] = set()
        self.server = None
        
        # Database batch buffer
        self.db_buffer = []
        self.db_buffer_size = self.config.database.get('batch_size', 100)
        self.db_flush_interval = self.config.database.get('flush_interval', 5)
        self._db_flush_task = None
        
        # Shutdown flag
        self.running = False
    
    def _setup_logging(self):
        """Configure logging based on config."""
        log_cfg = self.config.logging
        
        level = getattr(logging, log_cfg.get('level', 'INFO').upper())
        log_format = log_cfg.get('format', '%(asctime)s - %(name)s - %(levelname)s - %(message)s')
        
        logging.basicConfig(
            level=level,
            format=log_format,
            handlers=[logging.StreamHandler(sys.stdout)]
        )
        
        # File handler if specified
        if 'file' in log_cfg:
            file_handler = logging.FileHandler(log_cfg['file'])
            file_handler.setFormatter(logging.Formatter(log_format))
            logging.getLogger().addHandler(file_handler)
    
    def _calculate_energy_metrics(self, metrics: Dict[str, float]) -> Dict[str, float]:
        """Calculate cumulative energy metrics from power readings."""
        derived = {}
        
        # Initialize energy counters if not exists
        if not hasattr(self, '_energy_charged_kwh'):
            self._energy_charged_kwh = 0.0
            self._energy_discharged_kwh = 0.0
            self._generator_energy_kwh = 0.0
            self._last_energy_update = time.time()
        
        now = time.time()
        hours_elapsed = (now - self._last_energy_update) / 3600.0
        
        # Calculate energy from battery power (basen.status.power_w)
        power_key = 'basen.status.power_w'
        if power_key in metrics:
            power_w = metrics[power_key]
            
            if power_w > 0:  # Charging
                self._energy_charged_kwh += (power_w * hours_elapsed) / 1000.0
            elif power_w < 0:  # Discharging
                self._energy_discharged_kwh += (abs(power_w) * hours_elapsed) / 1000.0
        
        # Always publish energy counters (even if no power reading this cycle)
        derived['basen.energy_charged_kwh'] = round(self._energy_charged_kwh, 3)
        derived['basen.energy_discharged_kwh'] = round(self._energy_discharged_kwh, 3)
        
        # Calculate generator energy from inverter AC input power
        gen_power_key = 'magnum.INV_ac_in_power'
        if gen_power_key in metrics:
            gen_power_w = metrics[gen_power_key]
            # Create a clean generator power sensor for HA
            derived['magnum.generator_power_w'] = gen_power_w
            if gen_power_w > 0:  # Generator is running
                self._generator_energy_kwh += (gen_power_w * hours_elapsed) / 1000.0
            derived['magnum.generator_energy_kwh'] = round(self._generator_energy_kwh, 3)
        
        # Update timestamp for next calculation
        self._last_energy_update = now
        
        # Calculate solar power from PT-100: battery_amps × battery_voltage (not PV voltage!)
        # PT-100 output is already converted to battery voltage, so we use battery volts
        pt_amps_key = 'magnum.PT_battery_amps'
        pt_battery_v_key = 'magnum.PT_battery'
        if pt_amps_key in metrics and pt_battery_v_key in metrics:
            solar_power_w = round(metrics[pt_amps_key] * metrics[pt_battery_v_key], 1)
            derived['magnum.PT_solar_power_w'] = solar_power_w
        
        return derived
    
    async def _on_metric_update(self, source: str, metrics: Dict[str, float]):
        """Callback when source has new metrics."""
        try:
            # Calculate derived energy metrics
            derived_metrics = self._calculate_energy_metrics(metrics)
            all_metrics = {**metrics, **derived_metrics}
            
            # Always publish to MQTT (even if not changed for WebSocket)
            if self.mqtt_client and all_metrics:
                self._publish_to_mqtt(all_metrics)
            
            # Update metric store
            changed_metrics = {}
            if self.metrics:
                for name, value in metrics.items():
                    if self.metrics.should_broadcast(name, value):
                        self.metrics.update(name, value)
                        changed_metrics[name] = value
            
            # Broadcast to WebSocket clients if any changed
            if changed_metrics:
                await self._broadcast_metrics_individually(changed_metrics)
            
            # Add to database buffer
            for name, value in metrics.items():
                self.db_buffer.append((name, value))
            
            # Flush if buffer full
            if len(self.db_buffer) >= self.db_buffer_size:
                await self._flush_database_buffer()
            
            # Update health monitor
            if self.health:
                self.health.update_source_activity(source)
            
        except Exception as e:
            logger.error(f"Error processing metrics from {source}: {e}")
    
    async def _broadcast_metrics(self, metrics: Dict[str, float]):
        """Broadcast metrics to all connected WebSocket clients."""
        if not self.clients:
            return
        
        try:
            # Format as array of [name, value] pairs
            message = json.dumps([[name, value] for name, value in metrics.items()])
            
            # Send to all WebSocket clients
            disconnected = set()
            for client in self.clients:
                try:
                    await client.send(message)
                except Exception as e:
                    logger.warning(f"Failed to send to client: {e}")
                    disconnected.add(client)
            
            # Remove disconnected clients
            self.clients -= disconnected
            
        except Exception as e:
            logger.error(f"Broadcast error: {e}")
    
    async def _broadcast_health(self, health_data: Dict[str, Any]):
        """Broadcast health status to clients."""
        if not self.clients:
            return
        
        try:
            # Send as special health message
            import json
            message = json.dumps(health_data)
            
            disconnected = set()
            for client in self.clients:
                try:
                    await client.send(message)
                except Exception:
                    disconnected.add(client)
            
            self.clients -= disconnected
            
        except Exception as e:
            logger.error(f"Health broadcast error: {e}")
    
    async def _broadcast_metrics_individually(self, metrics: Dict[str, float]):
        """Broadcast metrics to all connected WebSocket clients, one message per metric."""
        if not self.clients:
            return

        disconnected = set()
        for name, value in metrics.items():
            try:
                # Format as [name, value]
                message = json.dumps([name, value])
                
                # Send to all WebSocket clients
                for client in self.clients:
                    try:
                        await client.send(message)
                    except Exception as e:
                        logger.warning(f"Failed to send to client: {e}")
                        disconnected.add(client)
            except Exception as e:
                logger.error(f"Broadcast error for metric {name}: {e}")

        # Remove disconnected clients
        if disconnected:
            self.clients -= disconnected
    
    def _publish_to_mqtt(self, metrics: Dict[str, float]):
        """Publish metrics to MQTT with Home Assistant auto-discovery."""
        if not self.mqtt_client:
            return
        
        # Approved sensor list - only publish these sensors to MQTT
        approved_sensors = {
            # BASEN BMS (34 sensors - added energy metrics)
            'basen.status.soc_pct', 'basen.status.pack_voltage_v', 'basen.status.current_a',
            'basen.status.power_w', 'basen.status.soh_pct', 'basen.status.temp_avg_c',
            'basen.status.temp_ambient_c', 'basen.status.temp_mosfet_c',
            'basen.energy_charged_kwh', 'basen.energy_discharged_kwh',
            'basen.cell.1_voltage_v', 'basen.cell.2_voltage_v', 'basen.cell.3_voltage_v',
            'basen.cell.4_voltage_v', 'basen.cell.5_voltage_v', 'basen.cell.6_voltage_v',
            'basen.cell.7_voltage_v', 'basen.cell.8_voltage_v', 'basen.cell.9_voltage_v',
            'basen.cell.10_voltage_v', 'basen.cell.11_voltage_v', 'basen.cell.12_voltage_v',
            'basen.cell.13_voltage_v', 'basen.cell.14_voltage_v', 'basen.cell.15_voltage_v',
            'basen.cell.16_voltage_v',
            'basen.temp.sensor_1_c', 'basen.temp.sensor_2_c', 'basen.temp.sensor_3_c',
            'basen.temp.sensor_4_c',
            'basen.info.nominal_capacity_ah', 'basen.info.remaining_capacity_ah',
            'basen.info.cycle_count', 'basen.info.alarm_bits',
            'basen.mosfet.high_alarm_bits', 'basen.mosfet.low_alarm_bits',
            'basen.mosfet.balancing_bits',
            # MAGNUM INVERTER (13 sensors - added power calculations)
            'magnum.INV_vdc', 'magnum.INV_adc', 'magnum.INV_dc_power',
            'magnum.INV_VACout', 'magnum.INV_VACin',
            'magnum.INV_AACout', 'magnum.INV_AACin', 'magnum.INV_Hz',
            'magnum.INV_ac_out_power', 'magnum.INV_ac_in_power',
            'magnum.INV_fet', 'magnum.INV_tfmr', 'magnum.INV_mode_text',
            # PT-100 CHARGE CONTROLLER (10 sensors - added solar power calculation)
            'magnum.PT_battery', 'magnum.PT_battery_amps', 'magnum.PT_pv_voltage',
            'magnum.PT_charge_time', 'magnum.PT_mode_text',
            'magnum.PT_temp_inductor', 'magnum.PT_temp_fet',
            'magnum.PT_lifetime_kwhrs', 'magnum.PT_ground_fault_current',
            'magnum.PT_solar_power_w',
            # DERIVED ENERGY METRICS (4 sensors - added generator power)
            'basen.energy_charged_kwh', 'basen.energy_discharged_kwh',
            'magnum.generator_energy_kwh', 'magnum.generator_power_w'
        }
        
        try:
            for key, value in metrics.items():
                # Skip if not in approved list
                if key not in approved_sensors:
                    continue
                    
                # Skip None values
                if value is None:
                    continue
                
                # Parse source and metric name from key (e.g., "basen.status.soc_pct")
                parts = key.split('.')
                if len(parts) >= 2:
                    source = parts[0]
                    metric_name = '_'.join(parts[1:])
                else:
                    source = "bridge"
                    metric_name = key
                
                # State topic
                topic = f"homeassistant/sensor/{source}_{metric_name}/state"
                self.mqtt_client.publish(topic, str(value))
                
                # Auto-discovery config (retained, only needs to be sent once)
                config_topic = f"homeassistant/sensor/{source}_{metric_name}/config"
                
                # Determine unit of measurement and device class
                unit = None
                device_class = None
                state_class = None
                lower_key = key.lower()
                
                # Check power BEFORE amp since ac_in_power contains both
                if "power" in lower_key or "_w" in lower_key:
                    unit = "W"
                    device_class = "power"
                    state_class = "measurement"
                elif "kwh" in lower_key:
                    unit = "kWh"
                    device_class = "energy"
                    state_class = "total_increasing"
                elif "volt" in lower_key or "_v" in lower_key:
                    unit = "V"
                    device_class = "voltage"
                    state_class = "measurement"
                elif "amp" in lower_key or "_a" in lower_key:
                    unit = "A"
                    device_class = "current"
                    state_class = "measurement"
                elif "temp" in lower_key or "tfmr" in lower_key or "fet" in lower_key:
                    unit = "°C"
                    device_class = "temperature"
                    state_class = "measurement"
                elif "soc" in lower_key or "_pct" in lower_key:
                    unit = "%"
                    device_class = "battery"
                    state_class = "measurement"
                elif "hz" in lower_key:
                    unit = "Hz"
                    device_class = "frequency"
                    state_class = "measurement"
                
                config = {
                    "name": f"{source.title()} {metric_name.replace('_', ' ').title()}",
                    "state_topic": topic,
                    "unique_id": f"{source}_{metric_name}",
                    "device": {
                        "identifiers": [source],
                        "name": source.title(),
                        "manufacturer": "IveGotThePower",
                        "model": "Power Monitor"
                    }
                }
                
                if unit:
                    config["unit_of_measurement"] = unit
                if device_class:
                    config["device_class"] = device_class
                if state_class:
                    config["state_class"] = state_class
                
                self.mqtt_client.publish(config_topic, json.dumps(config), retain=True)
                
        except Exception as e:
            logger.error(f"MQTT publish error: {e}")
    
    async def _flush_database_buffer(self):
        """Flush buffered metrics to database."""
        if not self.db_buffer or not self.db:
            return
        
        try:
            await self.db.store_metrics_batch(self.db_buffer)
            logger.debug(f"Flushed {len(self.db_buffer)} metrics to database")
            self.db_buffer.clear()
        except Exception as e:
            logger.error(f"Database flush error: {e}")
    
    async def _database_flush_loop(self):
        """Periodic database buffer flush."""
        while self.running:
            await asyncio.sleep(self.db_flush_interval)
            await self._flush_database_buffer()
    
    async def _handle_websocket_client(self, websocket: WebSocketServerProtocol):
        """Handle WebSocket client connection."""
        client_addr = websocket.remote_address
        logger.info(f"Client connected: {client_addr}")
        
        # Add to clients set
        self.clients.add(websocket)
        
        try:
            # Small delay to ensure client is ready
            await asyncio.sleep(0.1)
            
            # Send current metric snapshot to new client
            import json
            current_metrics = self.metrics.get_all() if self.metrics else {}
            if current_metrics:
                message = json.dumps([[name, value] for name, value in current_metrics.items()])
                await websocket.send(message)
                logger.info(f"Sent {len(current_metrics)} current metrics to {client_addr}")
            
            # Keep connection alive (we only send, don't receive)
            async for _ in websocket:
                pass  # Ignore any messages from client
                
        except ConnectionClosed:
            logger.info(f"Client disconnected: {client_addr}")
        except Exception as e:
            logger.error(f"Client error {client_addr}: {e}")
        finally:
            self.clients.discard(websocket)
    
    async def start(self):
        """Start the bridge."""
        logger.info("Starting WebSocket bridge")
        self.running = True
        
        # Initialize database
        logger.info("Initializing database...")
        self.db = DatabaseManager(self.config.database)
        await self.db.connect()
        await self.db._init_schema()
        
        # Initialize metric store
        logger.info("Initializing metric store...")
        self.metrics = MetricStore(self.config.get('metrics', {}))
        
        # Initialize health monitor
        logger.info("Initializing health monitor...")
        self.health = HealthMonitor(
            self.config.health,
            self.metrics,
            self._broadcast_health
        )
        
        # Initialize data sources
        logger.info("Initializing Magnum source...")
        self.magnum = MagnumSource(self.config.magnum, self._on_metric_update)
        
        logger.info("Initializing Basen source...")
        self.basen = BasenSource(self.config.basen, self._on_metric_update)
        
        # Initialize MQTT client
        logger.info("Initializing MQTT client...")
        try:
            self.mqtt_client = mqtt.Client()
            self.mqtt_client.connect("localhost", 1883, 60)
            self.mqtt_client.loop_start()
            logger.info("✓ MQTT connected")
        except Exception as e:
            logger.warning(f"MQTT connection failed: {e} (continuing without MQTT)")
            self.mqtt_client = None
        
        # Start WebSocket server
        ws_cfg = self.config.websocket
        host = ws_cfg.get('host', '0.0.0.0')
        port = ws_cfg.get('port', 8765)
        
        logger.info(f"Starting WebSocket server on {host}:{port}")
        self.server = await serve(
            self._handle_websocket_client,
            host,
            port
        )
        
        # Start data sources
        logger.info("Starting data sources...")
        self.magnum.start()
        self.basen.start()
        
        # Start health monitor
        self.health.start()
        
        # Start database flush task
        self._db_flush_task = asyncio.create_task(self._database_flush_loop())
        
        # Update health monitor with source references
        self.health.update_source_status('magnum', False)
        self.health.update_source_status('basen', False)
        
        logger.info("Bridge started successfully")
    
    async def stop(self):
        """Stop the bridge."""
        logger.info("Stopping WebSocket bridge")
        self.running = False
        
        # Stop data sources
        if self.magnum:
            await self.magnum.stop()
        if self.basen:
            await self.basen.stop()
        
        # Stop health monitor
        if self.health:
            self.health.stop()
        
        # Stop database flush task
        if self._db_flush_task:
            self._db_flush_task.cancel()
        
        # Flush remaining data
        await self._flush_database_buffer()
        
        # Close WebSocket server
        if self.server:
            self.server.close()
            await self.server.wait_closed()
        
        # Disconnect database
        if self.db:
            await self.db.disconnect()
        
        logger.info("Bridge stopped")
    
    async def run(self):
        """Run the bridge until interrupted."""
        await self.start()
        
        # Wait for interrupt
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            pass
        finally:
            await self.stop()


async def main():
    """Main entry point."""
    # Setup signal handlers
    bridge = WebSocketBridge()
    
    loop = asyncio.get_event_loop()
    
    def signal_handler(sig, frame):
        logger.info(f"Received signal {sig}, shutting down...")
        asyncio.create_task(bridge.stop())
        loop.stop()
    
    signal.signal(signal.SIGINT, signal_handler)
    signal.signal(signal.SIGTERM, signal_handler)
    
    # Run bridge
    await bridge.run()


if __name__ == "__main__":
    asyncio.run(main())
