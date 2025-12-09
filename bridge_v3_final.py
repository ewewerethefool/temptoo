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

import websockets
from bleak import BleakScanner, BleakClient
import paho.mqtt.client as mqtt

# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------

WS_HOST = "0.0.0.0"
WS_PORT = 8765
WS_HISTORY = 200  # recent messages (for new clients)

# Verbose low-level BLE TX / notify logging to WebSocket
DEBUG_VERBOSE = False

# ---------------------------------------------------------------------------
# MQTT configuration
# ---------------------------------------------------------------------------

MQTT_HOST = "127.0.0.1"
MQTT_PORT = 1883

# ---------------------------------------------------------------------------
# Magnum / serial reader configuration
# ---------------------------------------------------------------------------

MAGNUM_SERIAL_READER_CMD = [
    "/home/jimmy/.venvs/magws/bin/python3",
    "/home/jimmy/magnum_serial_reader.py",
    "--device",
    "/dev/serial/by-id/usb-1a86_USB_Serial-if00-port0",
    "--interval",
    "5",
]

# Keys we want from the serial reader's JSON output
MAGNUM_METRIC_KEYS = [
    "INV_vdc",
    "INV_adc",
    "INV_dc_power",
    "INV_VACout",
    "INV_VACin",
    "INV_AACout",
    "INV_AACin",
    "INV_ac_out_power",
    "INV_ac_in_power",
    "INV_Hz",
    "INV_fet",
    "INV_tfmr",
    "INV_mode_text",
    "PT_address",
    "PT_mode",
    "PT_mode_text",
    "PT_regulation",
    "PT_regulation_text",
    "PT_fault",
    "PT_fault_text",
    "PT_battery",
    "PT_battery_amps",
    "PT_pv_voltage",
    "PT_charge_time",
    "PT_target_battery_voltage",
    "PT_relay_state",
    "PT_alarm_state",
    "PT_fan_on",
    "PT_day",
    "PT_battery_temperature",
    "PT_temp_inductor",
    "PT_temp_fet",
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


async def broadcast(message):
    """Send a message (dict or list) to all connected WS clients and store in history."""
    WS_HISTORY_BUFFER.append(message)

    # Publish to MQTT if it's a metric
    if isinstance(message, list) and len(message) == 2:
        metric_id, value = message
        try:
            # Publish the metric value
            topic = f"homeassistant/sensor/{metric_id.replace('.', '_')}/state"
            mqtt_client.publish(topic, str(value))

            # Publish the auto-discovery config
            source, *rest = metric_id.split('.')
            device_name = source.capitalize()
            unique_id = metric_id.replace('.', '_')
            
            config_topic = f"homeassistant/sensor/{unique_id}/config"
            config_payload = {
                "name": metric_id,
                "state_topic": topic,
                "unique_id": unique_id,
                "device": {
                    "identifiers": [source],
                    "name": device_name,
                    "manufacturer": "IveGotThePower"
                }
            }
            # Add unit of measurement for specific metrics
            if metric_id.endswith(('_v', '_vdc', '_vac')):
                config_payload["unit_of_measurement"] = "V"
            elif metric_id.endswith(('_a', '_adc', '_aac')):
                config_payload["unit_of_measurement"] = "A"
            elif metric_id.endswith('_w'):
                config_payload["unit_of_measurement"] = "W"
            elif metric_id.endswith(('_c', '_temp')):
                config_payload["unit_of_measurement"] = "°C"
            elif metric_id.endswith('_pct'):
                config_payload["unit_of_measurement"] = "%"
            elif metric_id.endswith('_hz'):
                config_payload["unit_of_measurement"] = "Hz"

            mqtt_client.publish(config_topic, json.dumps(config_payload), retain=True)

        except Exception as e:
            print(f"[MQTT] Error publishing metric {metric_id}: {e}", file=sys.stderr)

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


async def ws_handler(ws) -> None:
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
        })

        async for _ in ws:
            # Client commands could be handled here later
            pass
    finally:
        CLIENTS.discard(ws)
        await broadcast({
            "source": "BRIDGE",
            "event": "ws_client_disconnected",
            "addr": str(addr),
        })


# ---------------------------------------------------------------------------
# Magnum handling
# ---------------------------------------------------------------------------

async def handle_magnum_line(line: str) -> None:
    """Decode a single line from the serial reader (JSON or plain text) and broadcast."""
    line = line.strip()
    if not line:
        return

    # Try to parse JSON
    if line.startswith("{") and line.endswith("}"):
        try:
            obj = json.loads(line)
        except Exception:
            await broadcast({"source": "MAGNUM_RAW", "line": line})
            return

        # The serial reader wraps the data in a specific structure
        if obj.get("source") == "magdump" and "allinone" in obj:
            all_data = obj["allinone"][0] if obj["allinone"] else {}
            
            # Broadcast individual metrics
            now_ts = time.time()
            for key, val in all_data.items():
                if key not in MAGNUM_METRIC_KEYS:
                    continue
                
                metric_id = f"magnum.{key}"
                if _metric_changed(metric_id, val, now_ts):
                    rounded = _metric_round(metric_id, val)
                    _METRIC_LAST[metric_id] = rounded
                    _METRIC_LAST_TS[metric_id] = now_ts
                    await broadcast([metric_id, rounded])
            
            # Also broadcast the raw combined object for any legacy UI components
            await broadcast({
                "source": "MAGNUM",
                "device": "log_data",
                "data": all_data
            })

        else:
            # Forward other JSON as-is (e.g., error messages from the reader)
            obj.setdefault("source", "MAGNUM")
            await broadcast(obj)
        return

    # Not JSON -> treat as raw line
    await broadcast({"source": "MAGNUM_RAW", "line": line})


async def magnum_task():
    """Run the serial reader in a loop and forward its output."""
    while True:
        cmd_str = " ".join(MAGNUM_SERIAL_READER_CMD)
        await broadcast({
            "source": "MAGNUM_RAW",
            "line": f"starting magnum_serial_reader: {cmd_str}",
        })

        try:
            proc = await asyncio.create_subprocess_exec(
                *MAGNUM_SERIAL_READER_CMD,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
            )
        except FileNotFoundError:
            await broadcast({
                "source": "MAGNUM_RAW",
                "line": "Error: magnum_serial_reader.py command not found",
            })
            await asyncio.sleep(10)
            continue
        except Exception as e:
            await broadcast({
                "source": "MAGNUM_RAW",
                "line": f"Error starting magnum_serial_reader: {e!r}",
            })
            await asyncio.sleep(10)
            continue

        try:
            assert proc.stdout is not None
            async for raw in proc.stdout:
                try:
                    line = raw.decode("utf-8", errors="replace").rstrip()
                except Exception:
                    continue
                await handle_magnum_line(line)
        except Exception:
            print("[bridge] ERROR while reading magnum_serial_reader output:", file=sys.stderr)
            traceback.print_exc()
        finally:
            rc = await proc.wait()
            await broadcast({
                "source": "MAGNUM_RAW",
                "line": f"magnum_serial_reader exited with rc={rc}",
            })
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

async def basen_scan() -> str | None:
    """Scan for the BASEN/Tian BMS and return its MAC address (or None)."""
    await broadcast({"source": "BASEN", "event": "scan_start"})
    try:
        devs = await BleakScanner.discover(timeout=5.0)
    except Exception as e:
        await broadcast({
            "source": "BASEN",
            "event": "scan_error",
            "error": repr(e),
        })
        return None

    found_info = []
    mac = None
    for d in devs:
        name = d.name or ""
        addr = d.address or ""
        found_info.append({"name": name, "address": addr})
        if BASEN_NAME_SUBSTRING in name:
            mac = addr

    await broadcast({
        "source": "BASEN",
        "event": "scan_done",
        "found": found_info,
    })
    return mac


async def basen_task():
    """Main BASEN BLE loop: scan, connect, poll Tian frames, emit metrics."""
    loop = asyncio.get_running_loop()

    # Notification handler for FF01 (Tian frames)
    def on_ff01(_, data: bytes):
        hexs = data.hex()
        frame = _parse_tian_frame(data)
        if not frame:
            if DEBUG_VERBOSE:
                loop.create_task(broadcast({
                    "source": "BASEN",
                    "event": "notify_raw",
                    "char": "ff01",
                    "raw_hex": hexs,
                    "len": len(data),
                }))
            return

        now_ts = time.time()

        per_metrics = _basen_metrics_from_tian_frame(frame)
        for metric_id, val in per_metrics.items():
            if _metric_changed(metric_id, val, now_ts):
                rounded = _metric_round(metric_id, val)
                _METRIC_LAST[metric_id] = rounded
                _METRIC_LAST_TS[metric_id] = now_ts
                # Option C: one metric per message
                loop.create_task(broadcast([metric_id, rounded]))

    # Optional: FF03 notifications (small ack frames)
    def on_ff03(_, data: bytes):
        if DEBUG_VERBOSE:
            loop.create_task(broadcast({
                "source": "BASEN",
                "event": "notify_raw",
                "char": "ff03",
                "raw_hex": data.hex(),
                "len": len(data),
            }))

    while True:
        mac = await basen_scan()
        if not mac:
            await asyncio.sleep(BASEN_RECONNECT_DELAY)
            continue

        await broadcast({
            "source": "BASEN",
            "event": "connecting",
            "mac": mac,
        })

        try:
            async with BleakClient(mac) as client:
                await broadcast({
                    "source": "BASEN",
                    "event": "connected",
                    "mac": mac,
                })

                # Force service discovery once
                try:
                    await client.get_services()
                except Exception as e:
                    print("[BASEN] get_services error:", e, file=sys.stderr)

                # Subscribe to Tian frames on FF01 + optional FF03
                await client.start_notify(UUID_FF01, on_ff01)
                await client.start_notify(UUID_FF03, on_ff03)

                idx = 0
                try:
                    while True:
                        name = TIAN_POLL_SEQUENCE[idx % len(TIAN_POLL_SEQUENCE)]
                        idx += 1
                        cmd = TIAN_REQUESTS[name]

                        try:
                            await client.write_gatt_char(UUID_FF02, cmd, response=True)
                            if DEBUG_VERBOSE:
                                await broadcast({
                                    "source": "BASEN",
                                    "event": "tx",
                                    "req_name": name,
                                    "raw_hex": cmd.hex(),
                                })
                        except Exception as e:
                            if DEBUG_VERBOSE:
                                await broadcast({
                                    "source": "BASEN",
                                    "event": "tx_error",
                                    "req_name": name,
                                    "error": repr(e),
                                })
                            break  # reconnect

                        await asyncio.sleep(BASEN_POLL_INTERVAL)

                finally:
                    try:
                        await client.stop_notify(UUID_FF01)
                    except Exception:
                        pass
                    try:
                        await client.stop_notify(UUID_FF03)
                    except Exception:
                        pass

        except Exception as e:
            await broadcast({
                "source": "BASEN",
                "event": "fatal_error",
                "error": repr(e),
            })

        await asyncio.sleep(BASEN_RECONNECT_DELAY)


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

async def main():
    # Set up MQTT client
    global mqtt_client
    mqtt_client = mqtt.Client()
    try:
        mqtt_client.connect(MQTT_HOST, MQTT_PORT, 60)
        mqtt_client.loop_start()
        print(f"[MQTT] Connected to broker at {MQTT_HOST}:{MQTT_PORT}")
    except Exception as e:
        print(f"[MQTT] Failed to connect to broker: {e}", file=sys.stderr)

    print(f"[bridge] WebSocket server on {WS_HOST}:{WS_PORT}")
    server = await websockets.serve(ws_handler, WS_HOST, WS_PORT)

    tasks = [
        asyncio.create_task(magnum_task(), name="magnum_task"),
        asyncio.create_task(basen_task(), name="basen_task"),
    ]

    try:
        await asyncio.gather(*tasks)
    finally:
        mqtt_client.loop_stop()
        server.close()
        await server.wait_closed()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("Bridge interrupted by user", file=sys.stderr)

