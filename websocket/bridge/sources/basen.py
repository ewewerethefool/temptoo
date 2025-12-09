#!/usr/bin/env python3
"""Basen battery BLE data source using corrected Tian Power protocol."""

import asyncio
import logging
import time
from typing import Dict, Any, Optional, Callable
from bleak import BleakClient, BleakScanner
from bleak.exc import BleakError

logger = logging.getLogger("bridge.sources.basen")


# Tian protocol commands (working format from old bridge)
TIAN_COMMANDS = {
    "STATUS":        bytes.fromhex("55 04 83 aa"),
    "GENERAL_INFO":  bytes.fromhex("55 04 84 aa"),
    "MOSFET_STATUS": bytes.fromhex("55 04 85 aa"),
    "TEMPERATURES":  bytes.fromhex("55 04 87 aa"),
    "CELL_V_1_8":    bytes.fromhex("55 04 88 aa"),
    "CELL_V_9_16":   bytes.fromhex("55 04 89 aa"),
}

TIAN_POLL_SEQUENCE = [
    "STATUS",
    "GENERAL_INFO",
    "MOSFET_STATUS",
    "TEMPERATURES",
    "CELL_V_1_8",
    "CELL_V_9_16",
]

TIAN_FRAME_NAMES = {
    0x83: "STATUS",
    0x84: "GENERAL_INFO",
    0x85: "MOSFET_STATUS",
    0x87: "TEMPERATURES",
    0x88: "CELL_V_1_8",
    0x89: "CELL_V_9_16",
}


def _u16(b: bytes) -> int:
    """Parse unsigned 16-bit big-endian."""
    return int.from_bytes(b, "big", signed=False)


def _s16(b: bytes) -> int:
    """Parse signed 16-bit big-endian."""
    return int.from_bytes(b, "big", signed=True)


def _parse_tian_frame(buf: bytes) -> Optional[Dict[str, Any]]:
    """Parse 20-byte Tian frame: 55 14 <type> <16 payload bytes> aa"""
    if len(buf) != 20:
        return None
    if buf[0] != 0x55 or buf[1] != 0x14 or buf[-1] != 0xAA:
        return None
    
    frame_type = buf[2]
    payload = buf[3:19]
    
    frame = {
        "frame_type": frame_type,
        "frame_name": TIAN_FRAME_NAMES.get(frame_type),
    }
    
    # STATUS (0x83)
    if frame_type == 0x83 and len(payload) >= 16:
        frame["soc_pct"] = float(_u16(payload[0:2]))
        frame["pack_voltage_v"] = _u16(payload[2:4]) / 100
        frame["temp_avg_c"] = _u16(payload[4:6]) / 10
        frame["temp_ambient_c"] = _u16(payload[6:8]) / 10
        frame["temp_mosfet_c"] = _u16(payload[8:10]) / 10
        frame["pack_current_a"] = _s16(payload[10:12]) / 100
        frame["soh_pct"] = float(_u16(payload[14:16]))
    
    # GENERAL_INFO (0x84)
    elif frame_type == 0x84 and len(payload) >= 16:
        frame["cell_count"] = payload[0]
        frame["temperature_sensors"] = payload[1]
        frame["nominal_capacity_ah"] = _u16(payload[2:4]) / 100
        frame["remaining_capacity_ah"] = _u16(payload[4:6]) / 100
        frame["cycle_count"] = _u16(payload[6:8])
        frame["voltage_status_bits"] = _u16(payload[8:10])
        frame["current_status_bits"] = _u16(payload[10:12])
        frame["temp_status_bits"] = _u16(payload[12:14])
        frame["alarm_bits"] = _u16(payload[14:16])
    
    # MOSFET_STATUS (0x85)
    elif frame_type == 0x85 and len(payload) >= 12:
        frame["mosfet_status_bits"] = _u16(payload[0:2])
        frame["high_alarm_bits"] = _u16(payload[6:8])
        frame["low_alarm_bits"] = _u16(payload[8:10])
        frame["balancing_bits"] = _u16(payload[10:12])
    
    # TEMPERATURES (0x87)
    elif frame_type == 0x87:
        temps = []
        for i in range(0, min(16, len(payload)), 2):
            v = _s16(payload[i:i+2])
            temps.append(v / 10 if v != 0 else None)
        frame["temps_c"] = temps
    
    # CELL VOLTAGES (0x88, 0x89)
    elif frame_type in (0x88, 0x89):
        cells = []
        for i in range(0, min(16, len(payload)), 2):
            v = _u16(payload[i:i+2])
            cells.append(v / 1000 if v != 0 else None)
        frame["cell_voltages_v"] = cells
    
    return frame


def _frame_to_metrics(frame: Dict[str, Any]) -> Dict[str, Any]:
    """Convert parsed frame to flat metric dictionary."""
    metrics = {}
    name = frame.get("frame_name")
    
    # STATUS
    if name == "STATUS":
        if "soc_pct" in frame:
            metrics["basen.status.soc_pct"] = frame["soc_pct"]
        if "pack_voltage_v" in frame:
            metrics["basen.status.pack_voltage_v"] = frame["pack_voltage_v"]
        if "pack_current_a" in frame:
            metrics["basen.status.current_a"] = frame["pack_current_a"]
        if "temp_avg_c" in frame:
            metrics["basen.status.temp_avg_c"] = frame["temp_avg_c"]
        if "temp_ambient_c" in frame:
            metrics["basen.status.temp_ambient_c"] = frame["temp_ambient_c"]
        if "temp_mosfet_c" in frame:
            metrics["basen.status.temp_mosfet_c"] = frame["temp_mosfet_c"]
        if "soh_pct" in frame:
            metrics["basen.status.soh_pct"] = frame["soh_pct"]
        
        # Derived power
        v = frame.get("pack_voltage_v")
        i = frame.get("pack_current_a")
        if v is not None and i is not None:
            metrics["basen.status.power_w"] = v * i
    
    # GENERAL_INFO
    elif name == "GENERAL_INFO":
        for key in ("cell_count", "temperature_sensors", "nominal_capacity_ah",
                    "remaining_capacity_ah", "cycle_count", "voltage_status_bits",
                    "current_status_bits", "temp_status_bits", "alarm_bits"):
            if key in frame:
                metrics[f"basen.info.{key}"] = frame[key]
    
    # MOSFET_STATUS
    elif name == "MOSFET_STATUS":
        for key in ("mosfet_status_bits", "high_alarm_bits", "low_alarm_bits", "balancing_bits"):
            if key in frame:
                metrics[f"basen.mosfet.{key}"] = frame[key]
    
    # TEMPERATURES
    elif name == "TEMPERATURES":
        temps = frame.get("temps_c") or []
        for idx, t in enumerate(temps, start=1):
            if t is not None:
                metrics[f"basen.temp.sensor_{idx}_c"] = t
    
    # CELL VOLTAGES
    elif name in ("CELL_V_1_8", "CELL_V_9_16"):
        cells = frame.get("cell_voltages_v") or []
        start_idx = 1 if name == "CELL_V_1_8" else 9
        for i, v in enumerate(cells, start=start_idx):
            if v is not None:
                metrics[f"basen.cell.{i}.voltage_v"] = v
    
    return metrics


class BasenSource:
    """Basen battery BLE data source with corrected Tian protocol."""
    
    def __init__(self, config: Dict[str, Any], callback: Callable):
        self.config = config
        self.callback = callback
        
        self.device_name = config.get('name_substring', 'TP_BS-HWC-G100-2')
        self.poll_interval = config.get('poll_interval', 0.2)  # 200ms default
        self.reconnect_delay = config.get('reconnect_delay_initial', 3.0)
        
        # UUIDs
        self.uuid_ff01 = "0000ff01-0000-1000-8000-00805f9b34fb"  # notifications
        self.uuid_ff02 = "0000ff02-0000-1000-8000-00805f9b34fb"  # write
        self.uuid_ff03 = "0000ff03-0000-1000-8000-00805f9b34fb"  # acks
        
        # State
        self.client: Optional[BleakClient] = None
        self.connected = False
        self.last_success = None
        self.last_error = None
        
        self._task = None
        self._loop = None
    
    def _notification_handler(self, sender: int, data: bytes):
        """Handle BLE notifications (Tian frames)."""
        try:
            logger.info(f">>> BLE NOTIFICATION: {len(data)} bytes, hex={data.hex()}")
            
            frame = _parse_tian_frame(data)
            if not frame:
                logger.warning(f"Invalid frame (not 20 bytes or bad header): {data.hex()}")
                return
            
            logger.info(f">>> PARSED FRAME: {frame['frame_name']} ({frame['frame_type']:#04x})")
            
            metrics = _frame_to_metrics(frame)
            if metrics:
                logger.info(f">>> EXTRACTED {len(metrics)} METRICS: {list(metrics.keys())}")
                self.last_success = time.time()
                # Send to callback
                if self._loop:
                    self._loop.create_task(self.callback('basen', metrics))
            else:
                logger.warning(f"Frame {frame['frame_name']} produced no metrics")
                
        except Exception as e:
            logger.error(f">>> NOTIFICATION HANDLER ERROR: {e}", exc_info=True)
    
    async def _scan_for_device(self) -> Optional[str]:
        """Scan for Basen device and return MAC address."""
        logger.info(f"Scanning for '{self.device_name}'...")
        try:
            devices = await BleakScanner.discover(timeout=5.0)
            for dev in devices:
                if self.device_name in (dev.name or ""):
                    logger.info(f"Found device: {dev.name} ({dev.address})")
                    return dev.address
            logger.warning(f"Device '{self.device_name}' not found in scan")
            return None
        except Exception as e:
            logger.error(f"BLE scan error: {e}")
            return None
    
    async def collection_loop(self):
        """Main collection loop."""
        logger.info("Basen source started")
        self._loop = asyncio.get_running_loop()
        
        while True:
            try:
                # Scan for device
                mac = await self._scan_for_device()
                if not mac:
                    await asyncio.sleep(self.reconnect_delay)
                    continue
                
                logger.info(f"Connecting to {mac}...")
                
                # Try to force-disconnect any existing connection
                try:
                    temp_client = BleakClient(mac)
                    if await temp_client.is_connected():
                        await temp_client.disconnect()
                        await asyncio.sleep(0.5)
                except:
                    pass
                
                async with BleakClient(mac) as client:
                    logger.info("Connected to Basen battery")
                    
                    # Force service discovery (critical!)
                    try:
                        # Bleak 2.0+ - services property triggers discovery automatically
                        _ = client.services
                        logger.info("Service discovery completed")
                    except Exception as e:
                        logger.warning(f"Service discovery error: {e}")
                    
                    # Subscribe to notifications
                    await client.start_notify(self.uuid_ff01, self._notification_handler)
                    logger.info("Notifications enabled on FF01")
                    
                    # Optional: subscribe to FF03 for acks
                    try:
                        await client.start_notify(self.uuid_ff03, 
                            lambda s, d: logger.debug(f"FF03: {d.hex()}"))
                    except:
                        pass
                    
                    self.connected = True
                    logger.info("Connection fully established, starting polls")
                    
                    # Poll loop
                    idx = 0
                    try:
                        while True:
                            cmd_name = TIAN_POLL_SEQUENCE[idx % len(TIAN_POLL_SEQUENCE)]
                            cmd = TIAN_COMMANDS[cmd_name]
                            idx += 1
                            
                            logger.info(f">>> SENDING COMMAND: {cmd_name} = {cmd.hex()}")
                            await client.write_gatt_char(self.uuid_ff02, cmd, response=True)
                            logger.info(f">>> COMMAND SENT")
                            
                            await asyncio.sleep(self.poll_interval)
                            
                            # Check connection
                            if not client.is_connected:
                                logger.warning("BLE connection lost")
                                break
                    
                    finally:
                        # Cleanup notifications
                        try:
                            await client.stop_notify(self.uuid_ff01)
                        except:
                            pass
                        try:
                            await client.stop_notify(self.uuid_ff03)
                        except:
                            pass
                        self.connected = False
            
            except Exception as e:
                logger.error(f"Basen collection error: {e}", exc_info=True)
                self.last_error = str(e)
                self.connected = False
            
            logger.info(f"Reconnecting in {self.reconnect_delay}s...")
            await asyncio.sleep(self.reconnect_delay)
    
    def start(self):
        """Start collection task."""
        if self._task is None or self._task.done():
            self._task = asyncio.create_task(self.collection_loop())
            logger.info("Basen collection task started")
    
    def stop(self):
        """Stop collection task."""
        if self._task and not self._task.done():
            self._task.cancel()
