#!/usr/bin/env python3
"""
Unified Magnum + Basen WebSocket bridge (option C: one metric per WS message).

WebSocket server: 0.0.0.0:8765

Message format for metrics (change-only):

    ["basen.status.pack_voltage_v", 52.04]
    ["basen.cell.9.voltage_v", 3.255]
    ["magnum.INV_vdc", 53.2]

Other control/status messages (scan, errors, etc.) are still JSON objects
with fields like {"source": "BASEN", "event": "scan_start", ...}, but the
ESP UI can ignore anything that is not a JSON array of length 2.
"""

import asyncio
import json
import sys
import time
import traceback
from collections import deque
from datetime import datetime, timezone
import functools

import websockets
from websockets import exceptions
from bleak import BleakScanner, BleakClient
import aiomqtt

# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------

WS_HOST = "0.0.0.0"
WS_PORT = 8765
WS_HISTORY = 200  # recent messages (for new clients)
METRIC_FORCE_UPDATE_INTERVAL = 240  # 4 minutes

# Verbose low-level BLE TX / notify logging to WebSocket
DEBUG_VERBOSE = False

# ---------------------------------------------------------------------------
# Magnum / magdump configuration
# ---------------------------------------------------------------------------

MAGDUMP_CMD = [
    "/home/jimmy/.venvs/magws/bin/magdump",
    "--device",
    "/dev/serial/by-id/usb-1a86_USB_Serial-if00-port0",
    "--interval",
    "5",
    "--allinone",
]

# Keys we want from log_data["data"]
MAGNUM_METRIC_KEYS = [
    "INV_AACin",
    "INV_AACout",
    "INV_Hz",
    "INV_VACin",
    "INV_VACout",
    "INV_adc",
    "INV_fault",
    "INV_fault_text",
    "INV_fet",
    "INV_tfmr",
    "INV_vdc",
]

# ---------------------------------------------------------------------------
# BASEN / Tian BLE configuration
# ---------------------------------------------------------------------------

BASEN_NAME_SUBSTRING = "TP_BS-HWC-G100-2"

UUID_FF01 = "0000ff01-0000-1000-8000-00805f9b34fb"  # notifications (0x55 frames)
UUID_FF02 = "0000ff02-0000-1000-8000-00805f9b34fb"  # write / commands
UUID_FF03 = "0000ff03-0000-1000-8000-00805f9b34fb"  # small acks (0x0119, etc.)

# Tian poll commands: 0x55 0x04 <frame_type> 0xaa
TIAN_REQUESTS = {
    "STATUS":        bytes.fromhex("55 04 83 aa"),
    "GENERAL_INFO":  bytes.fromhex("55 04 84 aa"),
    "MOSFET_STATUS": bytes.fromhex("55 04 85 aa"),
    "TEMPERATURES":  bytes.fromhex("55 04 87 aa"),
    "CELL_V_1_8":    bytes.fromhex("55 04 88 aa"),
    "CELL_V_9_16":   bytes.fromhex("55 04 89 aa"),
}

# Poll order
TIAN_POLL_SEQUENCE = [
    "STATUS",
    "GENERAL_INFO",
    "MOSFET_STATUS",
    "TEMPERATURES",
    "CELL_V_1_8",
    "CELL_V_9_16",
]

TIAN_FRAME_NAMES = {
    0x81: "MANUFACTURER_1_16",
    0x82: "HARDWARE_VERSION",
    0x83: "STATUS",
    0x84: "GENERAL_INFO",
    0x85: "MOSFET_STATUS",
    0x87: "TEMPERATURES",
    0x88: "CELL_V_1_8",
    0x89: "CELL_V_9_16",
    0x90: "LOCATION_1_16",
    0x91: "LOCATION_17_32",
    0x94: "OWNER_1_16",
    0x95: "OWNER_17_32",
}

BASEN_POLL_INTERVAL = 0.1      # seconds between Tian poll commands
BASEN_RECONNECT_DELAY = 3.0    # seconds after disconnect/error before rescan

# ---------------------------------------------------------------------------
# Metric-level change tracking (BASEN + MAGNUM)
# ---------------------------------------------------------------------------

# Global last-known values and timestamps for each metric id
_METRIC_LAST = {}
_METRIC_LAST_TS = {}


def now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat()


def _metric_tol(metric_id: str) -> float:
    """Return numeric tolerance for a given metric id."""
    # Cell voltages: jitter of a few mV is fine
    if ".cell." in metric_id and metric_id.endswith(".voltage_v"):
        return 0.005  # 5 mV
    # Pack / DC bus voltages
    if metric_id.endswith("pack_voltage_v") or metric_id.endswith("vdc"):
        return 0.01  # 10 mV
    # Currents (A)
    if (
        "current_a" in metric_id
        or metric_id.endswith("adc")
        or "AAC" in metric_id
    ):
        return 0.1
    # Temperatures (deg C)
    if metric_id.endswith("_c") or metric_id.endswith("_temp"):
        return 0.2
    # Everything else: exact change
    return 0.0


def _metric_min_interval(metric_id: str) -> float:
    """Minimum seconds between updates for a metric (rate limiting)."""
    # Cell voltages: slow-moving, don't need >0.5 Hz
    if ".cell." in metric_id and metric_id.endswith(".voltage_v"):
        return 2.0
    # High-level status / Magnum values: ~2 Hz max
    if metric_id.startswith("basen.status.") or metric_id.startswith("magnum."):
        return 0.5
    return 0.5


def _metric_round(metric_id: str, value):
    """Apply simple rounding to reduce jitter for floats."""
    if not isinstance(value, (int, float)):
        return value
    f = float(value)
    # Cell voltages to 3 decimals
    if ".cell." in metric_id and metric_id.endswith(".voltage_v"):
        return round(f, 3)
    # Pack / DC voltages
    if metric_id.endswith("pack_voltage_v") or metric_id.endswith("vdc"):
        return round(f, 2)
    # Currents
    if (
        "current_a" in metric_id
        or metric_id.endswith("adc")
        or "AAC" in metric_id
    ):
        return round(f, 2)

    # Power (W) — whole numbers only
    if metric_id.endswith("power_w"):
        return int(round(f))
    # Temperatures
    if metric_id.endswith("_c") or metric_id.endswith("_temp"):
        return round(f, 1)
    return value


def _metric_changed(metric_id: str, new_value, now_ts: float) -> bool:
    """Return True if this metric should be broadcast."""
    new_value = _metric_round(metric_id, new_value)

    old_value = _METRIC_LAST.get(metric_id)
    last_ts = _METRIC_LAST_TS.get(metric_id)

    # First time -> always broadcast
    if old_value is None or last_ts is None:
        return True

    # Force update if it's been too long
    if now_ts - last_ts > METRIC_FORCE_UPDATE_INTERVAL:
        return True

    # Rate limiting
    min_interval = _metric_min_interval(metric_id)
    if now_ts - last_ts < min_interval:
        # Too soon, unless it's a large change
        if isinstance(old_value, (int, float)) and isinstance(new_value, (int, float)):
            tol = _metric_tol(metric_id)
            if abs(float(new_value) - float(old_value)) <= tol:
                return False
        else:
            if old_value == new_value:
                return False

    # Numeric comparison with tolerance
    if isinstance(old_value, (int, float)) and isinstance(new_value, (int, float)):
        tol = _metric_tol(metric_id)
        return abs(float(new_value) - float(old_value)) > tol

    return old_value != new_value


# ---------------------------------------------------------------------------
# WebSocket plumbing
# ---------------------------------------------------------------------------

CLIENTS = set()
WS_HISTORY_BUFFER = deque(maxlen=WS_HISTORY)


async def broadcast(message, client=None):
    """Send a message (dict or list) to all connected WS clients and store in history."""
    WS_HISTORY_BUFFER.append(message)

    # Also publish to MQTT if it's a metric update and a client is provided
    if client and isinstance(message, list) and len(message) == 2:
        metric_id, value = message
        if "." in metric_id:
            source, unique_id_part = metric_id.split(".", 1)
            unique_id_ha = unique_id_part.replace('.', '_')
            await publish_mqtt_metric(client, source, unique_id_ha, value)

    if not CLIENTS:
        return
    try:
        data = json.dumps(message, separators=(",", ":"))
    except Exception as e:
        print("[bridge] Failed to JSON-encode message:", e, file=sys.stderr)
        print("  message:", message, file=sys.stderr)
        return

    dead = []
    for ws in list(CLIENTS):
        try:
            await ws.send(data)
        except Exception:
            dead.append(ws)
    for ws in dead:
        CLIENTS.discard(ws)


async def ws_handler(ws, client) -> None:
    """
    Handle a single WebSocket client.

    For metrics, messages look like:
        ["basen.status.pack_voltage_v", 52.04]

    Other messages (scan, errors, etc.) are objects.
    """
    addr = ws.remote_address
    CLIENTS.add(ws)
    try:
        # Send hello
        await ws.send(json.dumps({
            "source": "BRIDGE",
            "event": "hello",
            "msg": "Magnum/Basen bridge ready",
        }))
        
        # Send current state snapshot: all known metric values
        for metric_id, value in _METRIC_LAST.items():
            await ws.send(json.dumps([metric_id, value]))
        
        # Then send recent history (for control messages and recent changes)
        for msg in WS_HISTORY_BUFFER:
            await ws.send(json.dumps(msg))

        await broadcast({
            "source": "BRIDGE",
            "event": "ws_client_connected",
            "addr": str(addr),
        }, client)

        async for _ in ws:
            # Client commands could be handled here later
            pass
    except websockets.exceptions.ConnectionClosedError:
        print(f"[bridge] WS client disconnected: {addr}")
    finally:
        CLIENTS.discard(ws)
        await broadcast({
            "source": "BRIDGE",
            "event": "ws_client_disconnected",
            "addr": str(addr),
        }, client)


# ---------------------------------------------------------------------------
# Magnum handling
# ---------------------------------------------------------------------------

async def handle_magnum_line(line: str, client) -> None:
    """Decode a single line from magdump (JSON or plain text) and broadcast."""
    line = line.strip()
    if not line:
        return

    # Try to parse JSON
    if line.startswith("{") and line.endswith("}"):
        try:
            obj = json.loads(line)
        except Exception:
            await broadcast({"source": "MAGNUM_RAW", "line": line}, client)
            return

        obj.setdefault("source", "MAGNUM")
        await broadcast(obj, client)

        # Derive change-only metrics from log_data
        if obj.get("device") == "MAGNUM":
            data_list = obj.get("data") or []
            for entry in data_list:
                if entry.get("device") != "log_data":
                    continue
                d = entry.get("data") or {}
                now_ts = time.time()
                for k in MAGNUM_METRIC_KEYS:
                    if k not in d:
                        continue
                    metric_id = f"magnum.{k}"
                    val = d[k]
                    if _metric_changed(metric_id, val, now_ts):
                        rounded = _metric_round(metric_id, val)
                        _METRIC_LAST[metric_id] = rounded
                        _METRIC_LAST_TS[metric_id] = now_ts
                        # Option C: one metric per message
                        await broadcast([metric_id, rounded], client)
                
                # Derived: DC power
                adc = d.get("INV_adc")
                vdc = d.get("INV_vdc")
                if adc is not None and vdc is not None:
                    power_w = adc * vdc
                    metric_id = "magnum.INV_power_w"
                    if _metric_changed(metric_id, power_w, now_ts):
                        rounded = _metric_round(metric_id, power_w)
                        _METRIC_LAST[metric_id] = rounded
                        _METRIC_LAST_TS[metric_id] = now_ts
                        await broadcast([metric_id, rounded], client)
        return

    # Not JSON -> treat as raw line
    await broadcast({"source": "MAGNUM_RAW", "line": line}, client)


async def magnum_task(client):
    """Run magdump in a loop and forward its output."""
    print("[bridge] Starting magnum_task.")
    while True:
        cmd_str = " ".join(MAGDUMP_CMD)
        await broadcast({
            "source": "MAGNUM_RAW",
            "line": f"starting magdump: {cmd_str}",
        }, client)

        try:
            proc = await asyncio.create_subprocess_exec(
                *MAGDUMP_CMD,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
            )
        except FileNotFoundError:
            await broadcast({
                "source": "MAGNUM_RAW",
                "line": "Error: magdump command not found",
            }, client)
            await asyncio.sleep(10)
            continue
        except Exception as e:
            await broadcast({
                "source": "MAGNUM_RAW",
                "line": f"Error starting magdump: {e!r}",
            }, client)
            await asyncio.sleep(10)
            continue

        try:
            assert proc.stdout is not None
            async for raw in proc.stdout:
                try:
                    line = raw.decode("utf-8", errors="replace").rstrip()
                except Exception:
                    continue
                await handle_magnum_line(line, client)
        except Exception:
            print("[bridge] ERROR while reading magdump output:", file=sys.stderr)
            traceback.print_exc()
        finally:
            rc = await proc.wait()
            await broadcast({
                "source": "MAGNUM_RAW",
                "line": f"magdump exited with rc={rc}",
            }, client)
            await asyncio.sleep(5)


# ---------------------------------------------------------------------------
# Tian frame parsing (Basen)
# ---------------------------------------------------------------------------

def _u16(b: bytes) -> int:
    return int.from_bytes(b, "big", signed=False)


def _s16(b: bytes) -> int:
    return int.from_bytes(b, "big", signed=True)


def _parse_tian_payload(ft: int, p: bytes):
    f = {}
    # STATUS
    if ft == 0x83 and len(p) >= 16:
        f["soc_pct"] = float(_u16(p[0:2]))
        f["pack_voltage_v"] = _u16(p[2:4]) / 100
        f["temp_avg_c"] = _u16(p[4:6]) / 10
        f["temp_ambient_c"] = _u16(p[6:8]) / 10
        f["temp_mosfet_c"] = _u16(p[8:10]) / 10
        f["pack_current_a"] = _s16(p[10:12]) / 100
        f["unknown_0"] = _s16(p[12:14])
        f["soh_pct"] = float(_u16(p[14:16]))
    # GENERAL_INFO
    elif ft == 0x84 and len(p) >= 16:
        f["cell_count"] = p[0]
        f["temperature_sensors"] = p[1]
        f["nominal_capacity_ah"] = _u16(p[2:4]) / 100
        f["remaining_capacity_ah"] = _u16(p[4:6]) / 100
        f["cycle_count"] = _u16(p[6:8])
        f["voltage_status_bits"] = _u16(p[8:10])
        f["current_status_bits"] = _u16(p[10:12])
        f["temp_status_bits"] = _u16(p[12:14])
        f["alarm_bits"] = _u16(p[14:16])
    # MOSFET_STATUS
    elif ft == 0x85 and len(p) >= 12:
        f["mosfet_status_bits"] = _u16(p[0:2])
        f["unknown_0"] = _u16(p[2:4])
        f["unknown_1"] = _u16(p[4:6])
        f["high_alarm_bits"] = _u16(p[6:8])
        f["low_alarm_bits"] = _u16(p[8:10])
        f["balancing_bits"] = _u16(p[10:12])
    # TEMPERATURES
    elif ft == 0x87:
        temps = []
        for i in range(0, min(16, len(p)), 2):
            v = _s16(p[i:i+2])
            temps.append(v / 10 if v != 0 else None)
        f["temps_c"] = temps
    # CELL_V_*
    elif ft in (0x88, 0x89, 0x8A):
        cells = []
        for i in range(0, min(16, len(p)), 2):
            v = _u16(p[i:i+2])
            cells.append(v / 1000 if v != 0 else None)
        f["cell_voltages_v"] = cells
    # Text frames
    elif ft in (0x81, 0x82, 0x90, 0x91, 0x94, 0x95):
        text = bytes(p).rstrip(b"\x00").decode("ascii", "replace")
        f["text"] = text
    return f


def _parse_tian_frame(buf: bytes):
    if len(buf) != 20:
        return None
    if buf[0] != 0x55 or buf[1] != 0x14 or buf[-1] != 0xAA:
        return None
    ft = buf[2]
    payload = buf[3:19]
    out = {
        "frame_type": ft,
        "frame_name": TIAN_FRAME_NAMES.get(ft),
    }
    out.update(_parse_tian_payload(ft, payload))
    return out


def _basen_metrics_from_tian_frame(frame) -> dict:
    """Map a parsed Tian frame into metric_id -> value."""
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

        # Derived pack power (W) = V * A
        v = frame.get("pack_voltage_v")
        i = frame.get("pack_current_a")
        if v is not None and i is not None:
            metrics["basen.status.power_w"] = v * i

    # GENERAL_INFO
    elif name == "GENERAL_INFO":
        for key in (
            "cell_count",
            "temperature_sensors",
            "nominal_capacity_ah",
            "remaining_capacity_ah",
            "cycle_count",
            "voltage_status_bits",
            "current_status_bits",
            "temp_status_bits",
            "alarm_bits",
        ):
            if key in frame:
                metrics[f"basen.info.{key}"] = frame[key]

    # MOSFET_STATUS
    elif name == "MOSFET_STATUS":
        for key in (
            "mosfet_status_bits",
            "high_alarm_bits",
            "low_alarm_bits",
            "balancing_bits",
        ):
            if key in frame:
                metrics[f"basen.mosfet.{key}"] = frame[key]

    # TEMPERATURES
    elif name == "TEMPERATURES":
        temps = frame.get("temps_c") or []
        for idx, t in enumerate(temps, start=1):
            if t is None:
                continue
            metrics[f"basen.temp.sensor_{idx}_c"] = t

    # CELL_V_*: per-cell voltages
    elif name in ("CELL_V_1_8", "CELL_V_9_16"):
        cells = frame.get("cell_voltages_v") or []
        start_idx = 1 if name == "CELL_V_1_8" else 9
        for i, v in enumerate(cells, start=start_idx):
            if v is None:
                continue
            metrics[f"basen.cell.{i}.voltage_v"] = v

    return metrics


# ---------------------------------------------------------------------------
# BASEN BLE client task
# ---------------------------------------------------------------------------

async def basen_scan(client) -> str | None:
    """Scan for the BASEN/Tian BMS and return its MAC address (or None)."""
    await broadcast({"source": "BASEN", "event": "scan_start"}, client)
    print("[basen] Starting BLE scan...")
    try:
        # Increased timeout for better discovery
        devs = await BleakScanner.discover(timeout=10.0)
    except Exception as e:
        print(f"[basen] BLE scan error: {e}", file=sys.stderr)
        await broadcast({
            "source": "BASEN",
            "event": "scan_error",
            "error": repr(e),
        }, client)
        return None

    found_info = []
    mac = None
    print(f"[basen] Found {len(devs)} BLE devices.")
    for d in devs:
        name = d.name or ""
        addr = d.address or ""
        found_info.append({"name": name, "address": addr})
        print(f"[basen]  - Found device: {name} ({addr})")
        if BASEN_NAME_SUBSTRING in name:
            mac = addr
            print(f"[basen]  -> Matched Basen device: {mac}")

    await broadcast({
        "source": "BASEN",
        "event": "scan_done",
        "found": found_info,
    }, client)
    if not mac:
        print("[basen] Basen device not found in scan.")
    else:
        print(f"[basen] Basen device found at {mac}")
    return mac


async def basen_task(client):
    """Main BASEN BLE loop: scan, connect, poll Tian frames, emit metrics."""
    print("[bridge] Starting basen_task.")
    loop = asyncio.get_running_loop()

    # Notification handler for FF01 (Tian frames)
    def on_ff01(_, data):
        """Handle Tian frame notification."""
        frame = _parse_tian_frame(data)
        if not frame:
            return

        # Log GENERAL_INFO frames for debugging alarm_bits
        if frame.get("frame_name") == "GENERAL_INFO":
            print(f"[basen_debug] Received GENERAL_INFO frame: {frame}")

        # This is the fix: Process the frame and broadcast the metrics.
        metrics = _basen_metrics_from_tian_frame(frame)
        now_ts = time.time()
        for metric_id, value in metrics.items():
            if _metric_changed(metric_id, value, now_ts):
                rounded = _metric_round(metric_id, value)
                _METRIC_LAST[metric_id] = rounded
                _METRIC_LAST_TS[metric_id] = now_ts
                # Use loop.create_task to avoid blocking the notification handler
                loop.create_task(broadcast([metric_id, rounded], client))

    # Optional: FF03 notifications (small ack frames)
    def on_ff03(_, data: bytes):
        if DEBUG_VERBOSE:
            loop.create_task(broadcast({
                "source": "BASEN",
                "event": "notify_raw",
                "char": "ff03",
                "raw_hex": data.hex(),
                "len": len(data),
            }, client))

    while True:
        mac = await basen_scan(client)
        if not mac:
            await asyncio.sleep(BASEN_RECONNECT_DELAY)
            continue

        await broadcast({
            "source": "BASEN",
            "event": "connecting",
            "mac": mac,
        }, client)

        try:
            async with BleakClient(mac) as ble_client:
                await broadcast({
                    "source": "BASEN",
                    "event": "connected",
                    "mac": mac,
                }, client)

                # Force service discovery once
                try:
                    _ = ble_client.services
                except Exception as e:
                    print("[BASEN] get_services error:", e, file=sys.stderr)

                # Subscribe to Tian frames on FF01 + optional FF03
                await ble_client.start_notify(UUID_FF01, on_ff01)
                await ble_client.start_notify(UUID_FF03, on_ff03)

                idx = 0
                try:
                    while True:
                        name = TIAN_POLL_SEQUENCE[idx % len(TIAN_POLL_SEQUENCE)]
                        idx += 1
                        cmd = TIAN_REQUESTS[name]

                        try:
                            await ble_client.write_gatt_char(UUID_FF02, cmd, response=True)
                            if DEBUG_VERBOSE:
                                await broadcast({
                                    "source": "BASEN",
                                    "event": "tx",
                                    "req_name": name,
                                    "raw_hex": cmd.hex(),
                                }, client)
                        except Exception as e:
                            if DEBUG_VERBOSE:
                                await broadcast({
                                    "source": "BASEN",
                                    "event": "tx_error",
                                    "req_name": name,
                                    "error": repr(e),
                                }, client)
                            break  # reconnect

                        await asyncio.sleep(BASEN_POLL_INTERVAL)

                finally:
                    try:
                        await ble_client.stop_notify(UUID_FF01)
                    except Exception:
                        pass
                    try:
                        await ble_client.stop_notify(UUID_FF03)
                    except Exception:
                        pass

        except Exception as e:
            await broadcast({
                "source": "BASEN",
                "event": "fatal_error",
                "error": repr(e),
            }, client)

        await asyncio.sleep(BASEN_RECONNECT_DELAY)


# ---------------------------------------------------------------------------
# MQTT configuration
# ---------------------------------------------------------------------------
MQTT_BROKER_HOST = "192.168.1.235"
MQTT_BROKER_PORT = 1883
MQTT_CLIENT_ID = "magnum_basen_bridge"
HA_DISCOVERY_PREFIX = "homeassistant"
# ---------------------------------------------------------------------------
# Home Assistant MQTT Discovery
# ---------------------------------------------------------------------------

# Define sensors for Home Assistant discovery
# Based on MAGNUM_METRIC_KEYS and BASEN metrics
HA_SENSORS = {
    # Magnum Sensors
    "magnum.INV_AACin": {"name": "Magnum Inverter AC Amps In", "unit": "A", "class": "current", "icon": "mdi:current-ac"},
    "magnum.INV_AACout": {"name": "Magnum Inverter AC Amps Out", "unit": "A", "class": "current", "icon": "mdi:current-ac"},
    "magnum.INV_Hz": {"name": "Magnum Inverter Frequency", "unit": "Hz", "class": "frequency", "icon": "mdi:sine-wave"},
    "magnum.INV_VACin": {"name": "Magnum Inverter AC Volts In", "unit": "V", "class": "voltage", "icon": "mdi:flash"},
    "magnum.INV_VACout": {"name": "Magnum Inverter AC Volts Out", "unit": "V", "class": "voltage", "icon": "mdi:flash"},
    "magnum.INV_adc": {"name": "Magnum Inverter DC Amps", "unit": "A", "class": "current", "icon": "mdi:current-dc"},
    "magnum.INV_fault": {"name": "Magnum Inverter Fault", "icon": "mdi:alert-circle"},
    "magnum.INV_fault_text": {"name": "Magnum Inverter Fault Text"},
    "magnum.INV_fet": {"name": "Magnum Inverter FET Temp", "unit": "°C", "class": "temperature", "icon": "mdi:thermometer"},
    "magnum.INV_tfmr": {"name": "Magnum Inverter Transformer Temp", "unit": "°C", "class": "temperature", "icon": "mdi:thermometer"},
    "magnum.INV_vdc": {"name": "Magnum Inverter DC Volts", "unit": "V", "class": "voltage", "icon": "mdi:flash"},
    "magnum.INV_power_w": {"name": "Magnum Inverter DC Power", "unit": "W", "class": "power", "icon": "mdi:flash"},

    # Basen Status
    "basen.status.soc_pct": {"name": "Basen Pack SOC", "unit": "%", "class": "battery", "icon": "mdi:battery"},
    "basen.status.pack_voltage_v": {"name": "Basen Pack Voltage", "unit": "V", "class": "voltage", "icon": "mdi:flash"},
    "basen.status.current_a": {"name": "Basen Pack Current", "unit": "A", "class": "current", "icon": "mdi:current-dc"},
    "basen.status.power_w": {"name": "Basen Pack Power", "unit": "W", "class": "power", "icon": "mdi:flash"},
    "basen.status.temp_avg_c": {"name": "Basen Pack Temp Avg", "unit": "°C", "class": "temperature", "icon": "mdi:thermometer"},
    "basen.status.temp_ambient_c": {"name": "Basen Pack Temp Ambient", "unit": "°C", "class": "temperature", "icon": "mdi:thermometer"},
    "basen.status.temp_mosfet_c": {"name": "Basen Pack Temp Mosfet", "unit": "°C", "class": "temperature", "icon": "mdi:thermometer"},
    "basen.status.soh_pct": {"name": "Basen Pack SOH", "unit": "%", "icon": "mdi:battery-heart-variant"},

    # Basen Info
    "basen.info.cell_count": {"name": "Basen Cell Count", "icon": "mdi:counter"},
    "basen.info.temperature_sensors": {"name": "Basen Temp Sensor Count", "icon": "mdi:counter"},
    "basen.info.nominal_capacity_ah": {"name": "Basen Nominal Capacity", "unit": "Ah", "icon": "mdi:battery-plus"},
    "basen.info.remaining_capacity_ah": {"name": "Basen Remaining Capacity", "unit": "Ah", "icon": "mdi:battery"},
    "basen.info.cycle_count": {"name": "Basen Cycle Count", "icon": "mdi:recycle"},
    "basen.info.voltage_status_bits": {"name": "Basen Voltage Status Bits", "icon": "mdi:flash-alert"},
    "basen.info.current_status_bits": {"name": "Basen Current Status Bits", "icon": "mdi:current-dc"},
    "basen.info.temp_status_bits": {"name": "Basen Temp Status Bits", "icon": "mdi:thermometer-alert"},
    "basen.info.alarm_bits": {"name": "Basen Alarm Bits", "icon": "mdi:alarm-light"},

    # Basen MOSFET
    "basen.mosfet.mosfet_status_bits": {"name": "Basen Mosfet Status Bits", "icon": "mdi:gate"},
    "basen.mosfet.high_alarm_bits": {"name": "Basen Mosfet High Alarm Bits", "icon": "mdi:arrow-up-bold-box-outline"},
    "basen.mosfet.low_alarm_bits": {"name": "Basen Mosfet Low Alarm Bits", "icon": "mdi:arrow-down-bold-box-outline"},
    "basen.mosfet.balancing_bits": {"name": "Basen Mosfet Balancing Bits", "icon": "mdi:scale-balance"},
}

# Dynamically add cell and temp sensors
for i in range(1, 17):
    HA_SENSORS[f"basen.cell.{i}.voltage_v"] = {"name": f"Basen Cell {i} Voltage", "unit": "V", "class": "voltage"}
for i in range(1, 9):
    HA_SENSORS[f"basen.temp.sensor_{i}_c"] = {"name": f"Basen Temp Sensor {i}", "unit": "°C", "class": "temperature"}


def get_ha_config_payload(metric_id: str, sensor_info: dict) -> dict | None:
    """Generate the config payload for a single sensor."""
    if "." not in metric_id:
        return None
    
    source, unique_id_part = metric_id.split(".", 1)
    device_name = source.capitalize()
    
    # Replace dots with underscores for HA compatibility
    unique_id_ha = unique_id_part.replace('.', '_')
    
    state_topic = f"{HA_DISCOVERY_PREFIX}/sensor/{source}/{unique_id_ha}/state"
    
    payload = {
        "name": sensor_info.get("name", unique_id_part.replace("_", " ").title()),
        "unique_id": f"{MQTT_CLIENT_ID}_{source}_{unique_id_ha}",
        "state_topic": state_topic,
        "device": {
            "identifiers": [f"{MQTT_CLIENT_ID}_{source}"],
            "name": f"{device_name} Bridge",
            "manufacturer": "Bridge",
            "model": "Unified Bridge"
        }
    }
    if "unit" in sensor_info:
        payload["unit_of_measurement"] = sensor_info["unit"]
    if "class" in sensor_info:
        payload["device_class"] = sensor_info["class"]
    if "icon" in sensor_info:
        payload["icon"] = sensor_info["icon"]
        
    return payload

async def publish_mqtt_metric(client, device_name, sensor_name, value, attributes=None):
    """Publishes a metric to the appropriate MQTT topic."""
    topic = None
    try:
        topic = f"homeassistant/sensor/{device_name}/{sensor_name}/state"
        payload = value
        if attributes:
            # If attributes are provided, publish them as a JSON payload
            json_payload = {"value": value}
            json_payload.update(attributes)
            payload = json.dumps(json_payload)

        await client.publish(topic, payload=payload, qos=1, retain=False)
        # print(f"Published to {topic}: {payload}")
    except Exception as e:
        if topic:
            print(f"Error publishing to {topic}: {e}")
        else:
            print(f"Error publishing metric: {e}")


async def publish_ha_discovery(client):
    """Publishes the discovery information for all sensors to MQTT."""
    print("Publishing Home Assistant discovery topics...")
    for metric_id, sensor_info in HA_SENSORS.items():
        if "." not in metric_id:
            continue
        source, unique_id_part = metric_id.split(".", 1)
        unique_id_ha = unique_id_part.replace('.', '_')
        
        config_topic = f"{HA_DISCOVERY_PREFIX}/sensor/{source}/{unique_id_ha}/config"
        payload = get_ha_config_payload(metric_id, sensor_info)
        if payload:
            try:
                await client.publish(config_topic, payload=json.dumps(payload), qos=1, retain=True)
                # print(f"Published discovery for {unique_id}")
            except Exception as e:
                print(f"Error publishing discovery for {metric_id}: {e}")
    print("Home Assistant discovery topics published.")


async def force_update_task(client):
    """Periodically check for stale metrics and force-republish them."""
    print("[bridge] Starting force_update_task.")
    while True:
        await asyncio.sleep(30)  # Check every 30 seconds
        now_ts = time.time()
        # Create a copy of items to avoid issues with concurrent modification
        for metric_id, last_ts in list(_METRIC_LAST_TS.items()):
            if now_ts - last_ts > METRIC_FORCE_UPDATE_INTERVAL:
                last_value = _METRIC_LAST.get(metric_id)
                if last_value is not None:
                    print(f"[bridge] Forcing update for stale metric: {metric_id}")
                    # Republish and update timestamp
                    await broadcast([metric_id, last_value], client)
                    _METRIC_LAST_TS[metric_id] = now_ts


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

async def main():
    print("[bridge] Starting bridge...")
    print(f"[bridge] WebSocket server on {WS_HOST}:{WS_PORT}")
    
    try:
        async with aiomqtt.Client(hostname=MQTT_BROKER_HOST, port=MQTT_BROKER_PORT, identifier=MQTT_CLIENT_ID) as client:
            print("[mqtt] Connected to MQTT Broker!")
            await publish_ha_discovery(client)

            # Create a partial handler with the client
            handler = functools.partial(ws_handler, client=client)
            
            server = await websockets.serve(
                handler, WS_HOST, WS_PORT, ping_interval=20, ping_timeout=20
            )

            tasks = [
                asyncio.create_task(magnum_task(client), name="magnum_task"),
                asyncio.create_task(basen_task(client), name="basen_task"),
                asyncio.create_task(force_update_task(client), name="force_update_task"),
            ]
            print("[bridge] Created tasks.")

            try:
                await asyncio.gather(*tasks)
            finally:
                server.close()
                await server.wait_closed()
    except aiomqtt.MqttError as e:
        print(f"[mqtt] Could not connect to MQTT broker: {e}", file=sys.stderr)


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("Bridge interrupted by user", file=sys.stderr)
