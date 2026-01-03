#!/usr/bin/env python3
"""
Complete Magnum + Basen Bridge
- Actively polls PT100 during 6-second gaps (500ms detection)
- Passively captures Magnum inverter packets  
- Polls Basen BMS via BLE
- Publishes to MQTT (Home Assistant) and WebSocket (ESP32 UI)
"""

import asyncio
import json
import sys
import time
import struct
import traceback
import os
from collections import deque
from datetime import datetime

import serial
import websockets
from bleak import BleakScanner, BleakClient

# MQTT support
try:
    import paho.mqtt.client as mqtt
    MQTT_AVAILABLE = True
except ImportError:
    MQTT_AVAILABLE = False
    print(json.dumps({"warning": "paho-mqtt not installed"}), file=sys.stderr)

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

# Serial
SERIAL_PORT = "/dev/ttyUSB0"  # Direct device path
SERIAL_BAUD = 19200

# WebSocket
WS_HOST = "0.0.0.0"
WS_PORT = 8765
WS_HISTORY = 200

# MQTT
MQTT_BROKER = "192.168.1.235"
MQTT_PORT = 1883

# Basen BLE
BASEN_NAME_SUBSTRING = "TP_BS-HWC-G100-2"
BASEN_POLL_INTERVAL = 1.0
BASEN_RECONNECT_DELAY = 10

UUID_FF01 = "0000ff01-0000-1000-8000-00805f9b34fb"
UUID_FF02 = "0000ff02-0000-1000-8000-00805f9b34fb"
UUID_FF03 = "0000ff03-0000-1000-8000-00805f9b34fb"

TIAN_REQUESTS = {
    "STATUS":        bytes.fromhex("55 04 83 aa"),
    "GENERAL_INFO":  bytes.fromhex("55 04 84 aa"),
    "MOSFET_STATUS": bytes.fromhex("55 04 85 aa"),
    "TEMPERATURES":  bytes.fromhex("55 04 87 aa"),
    "CELL_V_1_8":    bytes.fromhex("55 04 88 aa"),
    "CELL_V_9_16":   bytes.fromhex("55 04 89 aa"),
}

TIAN_POLL_SEQUENCE = ["STATUS", "GENERAL_INFO", "MOSFET_STATUS", "TEMPERATURES", "CELL_V_1_8", "CELL_V_9_16"]

TIAN_FRAME_NAMES = {
    0x83: "STATUS",
    0x84: "GENERAL_INFO",
    0x85: "MOSFET_STATUS",
    0x87: "TEMPERATURES",
    0x88: "CELL_V_1_8",
    0x89: "CELL_V_9_16",
}

# PT100 working query
PT100_QUERY = bytes.fromhex("00002892641e281600739b840050000000100000c0")

# ---------------------------------------------------------------------------
# Global state
# ---------------------------------------------------------------------------

CLIENTS = set()
WS_HISTORY_BUFFER = deque(maxlen=WS_HISTORY)
METRIC_LAST = {}
METRIC_LAST_TS = {}

# State for accumulating energy - will be persisted to a file
ENERGY_STATE = {
    "basen_charge_total_kwh": 0.0,
    "basen_discharge_total_kwh": 0.0,
    "generator_total_kwh": 0.0,
    "home_total_kwh": 0.0,
    "solar_total_kwh": 0.0,
}
ENERGY_STATE_FILE = "/home/jimmy/Arduino/ivegotthepower/power_bridge/energy_state.json"

mqtt_client = None


# ---------------------------------------------------------------------------
# State Persistence
# ---------------------------------------------------------------------------

def save_energy_state():
    """Save the energy state to a file."""
    try:
        with open(ENERGY_STATE_FILE, "w") as f:
            json.dump(ENERGY_STATE, f)
    except Exception as e:
        print(f"[state] Error saving state: {e}", file=sys.stderr)

def load_energy_state():
    """Load the energy state from a file."""
    global ENERGY_STATE
    try:
        if os.path.exists(ENERGY_STATE_FILE):
            with open(ENERGY_STATE_FILE, "r") as f:
                loaded_state = json.load(f)
                ENERGY_STATE["basen_charge_total_kwh"] = loaded_state.get("basen_charge_total_kwh", 0.0)
                ENERGY_STATE["basen_discharge_total_kwh"] = loaded_state.get("basen_discharge_total_kwh", 0.0)
                ENERGY_STATE["generator_total_kwh"] = loaded_state.get("generator_total_kwh", 0.0)
                ENERGY_STATE["home_total_kwh"] = loaded_state.get("home_total_kwh", 0.0)
                ENERGY_STATE["solar_total_kwh"] = loaded_state.get("solar_total_kwh", 0.0)
                print(f"[state] Loaded energy state: {ENERGY_STATE}", file=sys.stderr)
    except Exception as e:
        print(f"[state] Error loading state: {e}", file=sys.stderr)


# ---------------------------------------------------------------------------
# MQTT Setup
# ---------------------------------------------------------------------------

def setup_mqtt():
    """Setup MQTT connection and Home Assistant discovery."""
    global mqtt_client
    
    if not MQTT_AVAILABLE:
        return
    
    mqtt_client = mqtt.Client()
    mqtt_client.connect(MQTT_BROKER, MQTT_PORT, 60)
    mqtt_client.loop_start()
    
    # PT100 discovery - ALL sensors
    pt100_sensors = {
        "battery_voltage": ("Battery Voltage", "V", "voltage"),
        "pv_voltage": ("PV Voltage", "V", "voltage"),
        "battery_amps": ("Battery Current", "A", "current"),
        "target_voltage": ("Target Voltage", "V", "voltage"),
        "kwh": ("Solar Production", "kWh", "energy"),
        "charge_time": ("Charge Time", "min", None),
        "mode": ("Charge Mode", None, None),
    }
    
    for key, (name, unit, device_class) in pt100_sensors.items():
        config = {
            "name": f"PT100 {name}",
            "state_topic": f"magnum/pt100/{key}",
            "unique_id": f"pt100_{key}",
            "device": {
                "identifiers": ["magnum_pt100"],
                "name": "Magnum PT100 Solar Charger",
                "manufacturer": "Magnum Energy"
            }
        }
        if unit:
            config["unit_of_measurement"] = unit
        if device_class:
            config["device_class"] = device_class
            if device_class == "energy":
                config["state_class"] = "total_increasing"
            else:
                config["state_class"] = "measurement"
        
        mqtt_client.publish(f"homeassistant/sensor/pt100_{key}/config", json.dumps(config), retain=True)
    
    # Inverter discovery - ALL sensors
    inv_sensors = {
        "vdc": ("Battery Voltage", "V", "voltage"),
        "adc": ("Battery Current", "A", "current"),
        "vacout": ("AC Output Voltage", "V", "voltage"),
        "vacin": ("AC Input Voltage", "V", "voltage"),
        "aacout": ("AC Output Current", "A", "current"),
        "aacin": ("AC Input Current", "A", "current"),
        "power_w": ("Power", "W", "power"),
        "hz": ("Frequency", "Hz", "frequency"),
        "bat_temp": ("Battery Temp", "°C", "temperature"),
        "tfmr_temp": ("Transformer Temp", "°C", "temperature"),
        "fet_temp": ("FET Temp", "°C", "temperature"),
        "mode": ("Mode", None, None),
        "fault": ("Fault", None, None),
        "model": ("Model", None, None),
        "generator_kwh": ("Generator Energy", "kWh", "energy"),
    }
    
    for key, (name, unit, device_class) in inv_sensors.items():
        config = {
            "name": f"Inverter {name}",
            "state_topic": f"magnum/inverter/{key}",
            "unique_id": f"magnum_inv_{key}",
            "device": {
                "identifiers": ["magnum_inverter"],
                "name": "Magnum Inverter",
                "manufacturer": "Magnum Energy",
                "model": "MS4448PAE"
            }
        }
        if unit:
            config["unit_of_measurement"] = unit
        if device_class:
            config["device_class"] = device_class
            if device_class == "power":
                config["state_class"] = "measurement"
        
        mqtt_client.publish(f"homeassistant/sensor/magnum_inv_{key}/config", json.dumps(config), retain=True)

    # Basen BMS discovery
    basen_sensors = {
        "status/pack_voltage_v": ("Pack Voltage", "V", "voltage"),
        "status/current_a": ("Pack Current", "A", "current"),
        "status/power_w": ("Pack Power", "W", "power"),
        "status/soc_pct": ("State of Charge", "%", "battery"),
        "status/temp_avg_c": ("Average Temperature", "°C", "temperature"),
        "info/remaining_capacity_ah": ("Remaining Capacity", "Ah", None),
        "energy/charged": ("Energy Charged", "kWh", "energy"),
        "energy/discharged": ("Energy Discharged", "kWh", "energy"),
    }

    for key, (name, unit, device_class) in basen_sensors.items():
        config = {
            "name": f"Basen {name}",
            "state_topic": f"basen/{key}",
            "unique_id": f"basen_{key.replace('/', '_')}",
            "device": {
                "identifiers": ["basen_bms"],
                "name": "Basen Battery BMS",
                "manufacturer": "Basen"
            }
        }
        if unit:
            config["unit_of_measurement"] = unit
        if device_class:
            config["device_class"] = device_class
            if device_class in ["power", "voltage", "current", "battery", "temperature"]:
                config["state_class"] = "measurement"
            if device_class == "energy":
                config["state_class"] = "total_increasing"

        mqtt_client.publish(f"homeassistant/sensor/basen_{key.replace('/', '_')}/config", json.dumps(config), retain=True)

    # Home Consumption Sensor (Calculated by this bridge)
    config = {
        "name": "Home Energy Consumption",
        "state_topic": "homeassistant/sensor/home_consumption/state",
        "unique_id": "home_energy_consumption_kwh",
        "device_class": "energy",
        "unit_of_measurement": "kWh",
        "state_class": "total_increasing",
        "icon": "mdi:home-lightning-bolt",
        "device": {
            "identifiers": ["power_system_agg"],
            "name": "Power System",
            "manufacturer": "Custom"
        }
    }
    mqtt_client.publish("homeassistant/sensor/home_consumption_kwh/config", json.dumps(config), retain=True)


    print(json.dumps({"mqtt": "connected", "broker": MQTT_BROKER}), file=sys.stderr)


# ---------------------------------------------------------------------------
# Publishing helpers
# ---------------------------------------------------------------------------

async def broadcast(message):
    """Send to all WebSocket clients."""
    WS_HISTORY_BUFFER.append(message)
    if not CLIENTS:
        return
    
    try:
        data = json.dumps(message, separators=(",", ":"))
    except Exception as e:
        print(f"[broadcast] JSON error: {e}", file=sys.stderr)
        return
    
    dead = []
    for ws in list(CLIENTS):
        try:
            await ws.send(data)
        except Exception:
            dead.append(ws)
    for ws in dead:
        CLIENTS.discard(ws)


def publish_mqtt(topic, value):
    """Publish to MQTT if available."""
    if mqtt_client:
        try:
            mqtt_client.publish(topic, str(value))
        except Exception as e:
            print(f"[mqtt] Publish error: {e}", file=sys.stderr)


async def publish_metric(metric_id, value):
    """Publish metric to both WebSocket and MQTT."""
    # Store in state
    METRIC_LAST[metric_id] = value
    METRIC_LAST_TS[metric_id] = time.time()
    
    # WebSocket: [metric_id, value]
    await broadcast([metric_id, value])
    
    # MQTT: topic based on metric_id
    parts = metric_id.split(".")
    if parts[0] == "magnum":
        if len(parts) >= 2 and parts[1].startswith("INV_"):
            # magnum.INV_vdc -> magnum/inverter/vdc
            key = parts[1][4:].lower()  # Remove "INV_" prefix
            publish_mqtt(f"magnum/inverter/{key}", value)
        elif len(parts) >= 2 and parts[1].startswith("inverter_"):
            # magnum.inverter_generator_kwh -> magnum/inverter/generator_kwh
            key = parts[1][9:].lower()
            publish_mqtt(f"magnum/inverter/{key}", value)
        elif parts[1] == "PT":
            # magnum.PT_* -> magnum/pt100/*
            key = "_".join(parts[1:]).lower()
            publish_mqtt(f"magnum/pt100/{key}", value)
    elif parts[0] == "basen":
        # basen.status.pack_voltage_v -> basen/status/pack_voltage_v
        topic = "/".join(parts)
        publish_mqtt(topic, value)
    elif parts[0] == "pt100":
        # pt100.kwh -> magnum/pt100/kwh
        publish_mqtt(f"magnum/pt100/{parts[1]}", value)
    elif metric_id == "home.consumption_kwh":
        publish_mqtt("homeassistant/sensor/home_consumption/state", value)


# ---------------------------------------------------------------------------
# WebSocket handler
# ---------------------------------------------------------------------------

async def ws_handler(ws):
    """Handle WebSocket client connection."""
    addr = ws.remote_address
    CLIENTS.add(ws)
    try:
        await ws.send(json.dumps({"source": "BRIDGE", "event": "hello", "msg": "Complete bridge ready"}))
        
        # Send current state
        for metric_id, value in METRIC_LAST.items():
            await ws.send(json.dumps([metric_id, value]))
        
        # Send history
        for msg in WS_HISTORY_BUFFER:
            await ws.send(json.dumps(msg))
        
        await broadcast({"source": "BRIDGE", "event": "ws_client_connected", "addr": str(addr)})
        
        async for _ in ws:
            pass
    finally:
        CLIENTS.discard(ws)
        await broadcast({"source": "BRIDGE", "event": "ws_client_disconnected", "addr": str(addr)})


# ---------------------------------------------------------------------------
# Magnum serial task (PT100 + Inverter)
# ---------------------------------------------------------------------------

def parse_inverter_packet(packet):
    """Parse 21-byte Magnum inverter packet."""
    if len(packet) != 21:
        print(f"[inverter] Wrong length: {len(packet)}", file=sys.stderr)
        return None
    
    # Must end with 0x00 for inverter
    if packet[20] != 0x00:
        print(f"[inverter] Doesn't end with 0x00: {packet[20]:02x}", file=sys.stderr)
        return None
    
    try:
        # Big-endian unpacking per pymagnum: 'BBhhBBBBBBBBBBBBhb'
        # Indices: 0=mode, 1=fault, 2=vdc_raw, 3=adc_raw, 4=vac_out, 5=vac_in,
        #          6=invled, 7=chgled, 8=revision, 9=bat_temp, 10=tfmr_temp, 11=fet_temp,
        #          12=model, 13=stackmode, 14=aac_in, 15=aac_out, 16=hz_raw
        vals = struct.unpack('>BBhhBBBBBBBBBBBBhb', packet)
        
        # Model is at unpacked index 12 (byte 14 in packet)
        model = vals[12]
        
        # MS4024 family models
        if model not in (0x69, 0x6A, 0x6B, 0x72, 0x73):
            return None
        
        # Extract all values (vdc is already in correct units, no multiplier needed)
        vdc = vals[2] / 10.0  # Already correct for 48V system
        adc = vals[3]
        
        data = {
            "vdc": vdc,
            "adc": adc,
            "vac_out": vals[4],
            "vac_in": vals[5],
            "bat_temp": vals[9],
            "tfmr_temp": vals[10],
            "fet_temp": vals[11],
            "mode": vals[0],
            "fault": vals[1],
            "aac_in": vals[14],
            "aac_out": vals[15],
            "hz": vals[16] / 10.0,
            "dc_power": round(vdc * adc, 1),
            "ac_out_power": round(vals[4] * vals[15], 1),
            "ac_in_power": round(vals[5] * vals[14], 1),
        }
        
        return data
        
    except Exception as e:
        print(f"[inverter] Parse error: {e}", file=sys.stderr)
        return None


def parse_pt100_c1_packet(packet):
    """Parse PT100 C1 status packet - 16 bytes."""
    if len(packet) != 16 or packet[0] != 0xC1:
        return None
    
    try:
        # Format: 'BBBBHhHBBBBBB' per pymagnum
        vals = struct.unpack('>BBBBHhHBBBBBB', packet)
        
        # Multiplier for 48V system
        multiplier = 4
        
        data = {
            "mode": vals[1],
            "battery_voltage": vals[4] * multiplier / 10.0,
            "pv_voltage": vals[5] * multiplier / 10.0,
            "battery_amps": vals[6] / 10.0,
            "charge_time": vals[10] / 10.0,
        }
        return data
    except Exception as e:
        print(f"[pt100] C1 parse error: {e}", file=sys.stderr)
        return None


def parse_pt100_c2_packet(packet):
    """Parse PT100 C2 config packet for target voltage."""
    if len(packet) < 13:
        return None
    if packet[0] != 0xC2:
        return None
    
    try:
        # Target voltage is bytes 2-3, LITTLE-ENDIAN, 0.1V units
        target_raw = struct.unpack('<H', packet[2:4])[0]
        target_voltage = (target_raw / 10.0) * 2  # 2x multiplier for 48V
        return target_voltage
    except Exception:
        return None


def parse_remote_packet(packet):
    """Parse ARC Remote packets (21 bytes, various end markers)."""
    if len(packet) != 21:
        return None
    
    first_byte = packet[0]
    last_byte = packet[20]
    
    # Skip if it's an inverter packet
    if last_byte == 0x00 and first_byte in (0x40, 0x50, 0x80):
        return None
    
    # Check for Remote packet types
    if last_byte not in (0xA0, 0xA1, 0xA2, 0xA3, 0xA4, 0x80, 0x00):
        return None
    
    try:
        # Base format: 'BBBBBbBBBBBBBB' + 7 more bytes
        # Key values: searchwatts, batterysize, absorb, chargeramps, ainput, etc.
        vals = struct.unpack('>BBBBBbBBBBBBBBBBBBBBB', packet)
        
        # Multiplier for 48V system
        multiplier = 4
        
        # Base remote data (common to all remote packets)
        searchwatts = vals[1]
        batterysize = vals[2] * 10
        absorb_raw = vals[3]
        
        # If absorb > 100, it's voltage, else it's battery type code
        if absorb_raw > 100:
            absorb = absorb_raw * multiplier / 10.0
            battype = 0
        else:
            absorb = 0
            battype = absorb_raw
        
        data = {
            "searchwatts": searchwatts,
            "batterysize": batterysize,
            "battype": battype,
            "chargeramps": vals[4],
            "ainput": vals[5],
            "lbco": vals[9] / 10.0,
            "vaccutout": vals[10],
            "vsfloat": vals[11] * multiplier / 10.0,
            "absorbtime": vals[13] / 10.0,
            "packet_type": f"REMOTE_0x{last_byte:02x}",
        }
        
        if absorb > 0:
            data["absorb"] = absorb
            veq_offset = vals[12] / 10.0
            data["vEQ"] = absorb + veq_offset
        
        # Type-specific data
        if last_byte == 0xA0:
            data["runtime"] = vals[14]
            data["starttemp"] = vals[15] - 40
            data["startvdc"] = vals[16] * multiplier / 10.0
            data["quiettime"] = vals[17]
        elif last_byte == 0xA1:
            data["begintime"] = vals[14]
            data["stoptime"] = vals[15]
            data["vdcstop"] = vals[16] * multiplier / 10.0
            data["voltstartdelay"] = vals[17]
            data["voltstopdelay"] = vals[18]
            data["maxrun"] = vals[19]
        elif last_byte == 0xA2:
            data["socstart"] = vals[14]
            data["socstop"] = vals[15]
            data["ampstart"] = vals[16] - 128
            data["ampsstartdelay"] = vals[17]
            data["ampstop"] = vals[18]
            data["ampsstopdelay"] = vals[19]
        elif last_byte == 0x80:
            data["batteryefficiency"] = vals[16]
        
        return data
        
    except Exception as e:
        print(f"[remote] Parse error: {e}", file=sys.stderr)
        return None


def identify_packet(packet: bytearray) -> tuple[str, dict]:
    """
    Identify and parse Magnum network packet using pymagnum's logic.
    Returns (packet_type, parsed_data_dict)
    """
    if len(packet) == 0:
        return ("UNKNOWN", {})
    
    plen = len(packet)
    first = packet[0]
    last = packet[-1]
    
    # Normalize packet length (pymagnum does this) - BUT use original for identification
    normalized_packet = packet
    if len(packet) == 22:
        normalized_packet = packet[:21]
    elif len(packet) == 17:
        normalized_packet = packet[:16]
    
    # PT100 C1 Status (16 bytes, starts with 0xC1)
    if plen == 16 and first == 0xC1:
        try:
            vals = struct.unpack('>BBBBHhHBBBBBB', normalized_packet)
            return ("PT_C1", {
                "PT_battery_voltage": vals[4] / 10.0,
                "PT_pv_voltage": vals[5] / 10.0,
                "PT_battery_amps": vals[6] / 10.0,
                "PT_kwh": vals[7],
                "PT_charge_time": vals[8] * 256 + vals[9],
                "PT_mode": vals[10],
            })
        except:
            return ("PT_C1", {})
    
    # PT100 C2 Config (13 bytes, starts with 0xC2)
    elif plen == 13 and first == 0xC2:
        try:
            vals = struct.unpack('>BBHHBBBBBBB', normalized_packet)
            return ("PT_C2", {
                "PT_target_voltage": vals[2] / 10.0,
            })
        except:
            return ("PT_C2", {})
    
    # Inverter (22 bytes OR normalized to 21, check for valid model byte)
    elif plen == 22 or (plen == 21 and last == 0x00):
        try:
            vals = struct.unpack('>BBhhBBBBBBBBBBBBhb', normalized_packet)
            model = vals[12]  # Position 12 in unpacked struct
            # Valid inverter models from pymagnum
            valid_models = [0x06, 0x07, 0x08, 0x09, 0x0A, 0x0B, 0x0C, 0x0F, 0x14, 0x15,
                          0x19, 0x1E, 0x23, 0x24, 0x28, 0x2C, 0x2D, 0x2F, 0x35, 0x36,
                          0x37, 0x3B, 0x3F, 0x45, 0x4A, 0x5A, 0x5B, 0x67, 0x68, 0x69,
                          0x6A, 0x6B, 0x6F, 0x70, 0x72, 0x73, 0x74, 0x75]
            
            if model in valid_models:
                vdc = vals[2] / 10.0
                adc = float(vals[3])  # Already correct value, don't divide
                
                # Calculate AC power from raw values
                vac_in = float(vals[5])
                aac_in = float(vals[14])
                ac_in_power = vac_in * aac_in

                return ("INV", {
                    "INV_vdc": vdc,
                    "INV_adc": adc,
                    "INV_bat_temp": vals[9],
                    "INV_tfmr_temp": vals[10],
                    "INV_fet_temp": vals[11],
                    "INV_VACout": vals[4],
                    "INV_VACin": vac_in,
                    "INV_AACin": aac_in,
                    "INV_AACout": float(vals[15]),
                    "INV_Hz": vals[16] / 10.0,
                    "INV_power_w": vdc * abs(adc),
                    "INV_ac_in_power_w": ac_in_power,
                    "INV_mode": vals[0],
                    "INV_fault": vals[1],
                    "INV_model": model,
                })
        except:
            pass
    
    # ARC Remote packets (21 bytes, various end bytes, NOT model 0x73)
    elif plen == 21:
        end_byte = last
        if end_byte in [0xA0, 0xA1, 0xA2, 0xA3, 0xA4, 0x80, 0x11, 0xD0, 0xC0]:
            try:
                vals = struct.unpack('>BBBBBbBBBBBBBB', normalized_packet[:14])
                return (f"REMOTE_{end_byte:02X}", {
                    "REMOTE_gen_support_amps": vals[5],
                })
            except:
                pass
    
    # BMK (18 bytes, starts with 0x81)
    elif plen == 18 and first == 0x81:
        try:
            vals = struct.unpack('>BbHhHHhHHBB', normalized_packet)
            return ("BMK", {
                "BMK_volts": vals[2] / 10.0,
                "BMK_amps": vals[3] / 10.0,
                "BMK_soc": vals[5],
            })
        except:
            pass
    
    return ("UNKNOWN", {})


async def magnum_serial_task():
    """
    Continuously passively monitor the Magnum bus.
    Uses pymagnum's packet identification logic but with our own serial reading.
    No subprocess, no timing issues - just constant listening.
    """
    
    print(f"[magnum] Task started - continuous passive monitoring", file=sys.stderr)
    
    while True:
        try:
            print(f"[magnum] Opening serial port {SERIAL_PORT}", file=sys.stderr)
            await broadcast({"source": "MAGNUM", "event": "connecting"})
            
            # Open serial port with short timeout for packet boundary detection
            ser = serial.Serial(SERIAL_PORT, SERIAL_BAUD, timeout=0.005)
            
            print(f"[magnum] Connected, listening for packets...", file=sys.stderr)
            await broadcast({"source": "MAGNUM", "event": "connected"})
            
            packet = bytearray()
            loop_count = 0
            packet_count = 0
            
            while True:
                loop_count += 1
                if loop_count % 20 == 0:
                    await asyncio.sleep(0)  # Yield to other tasks
                
                # --- Energy Calculation ---
                # Run this every loop iteration for accuracy
                now = time.time()
                
                # Generator Energy (from AC_IN_POWER)
                gen_power = METRIC_LAST.get("magnum.inverter.ac_in_power_w", 0.0)
                if "magnum.inverter.ac_in_power_w" in METRIC_LAST_TS:
                    dt = now - METRIC_LAST_TS["magnum.inverter.ac_in_power_w"]
                    # Integrate power to get energy
                    gen_energy_kwh = (gen_power * dt) / (3600 * 1000)
                    if gen_energy_kwh > 0:
                        ENERGY_STATE["generator_total_kwh"] += gen_energy_kwh
                
                # Home Energy Consumption
                # Home = Solar + Inverter_AC_OUT - Battery_Charge
                # Note: Inverter power is positive when inverting (discharging batt)
                #       Battery power is positive when charging
                solar_power = METRIC_LAST.get("pt100.power_w", 0.0) # We need to create this metric
                inverter_power = METRIC_LAST.get("magnum.inverter.power_w", 0.0)
                battery_charge_power = max(0, METRIC_LAST.get("basen.status.power_w", 0.0))

                home_power = solar_power + inverter_power - battery_charge_power
                
                if "magnum.inverter.power_w" in METRIC_LAST_TS: # Use inverter as time reference
                    dt = now - METRIC_LAST_TS["magnum.inverter.power_w"]
                    home_energy_kwh = (home_power * dt) / (3600 * 1000)
                    if home_energy_kwh > 0:
                        ENERGY_STATE["home_total_kwh"] += home_energy_kwh

                # Publish cumulative energy values periodically
                if loop_count % 50 == 0: # Publish every ~250ms
                    await publish_metric("magnum.inverter_generator_kwh", round(ENERGY_STATE["generator_total_kwh"], 4))
                    await publish_metric("home.consumption_kwh", round(ENERGY_STATE["home_total_kwh"], 4))
                    # Also re-publish solar total for HA energy dashboard
                    solar_kwh = METRIC_LAST.get("pt100.kwh", 0.0)
                    if solar_kwh > ENERGY_STATE["solar_total_kwh"]:
                         ENERGY_STATE["solar_total_kwh"] = solar_kwh
                    await publish_metric("pt100.kwh", round(ENERGY_STATE["solar_total_kwh"], 4))


                if loop_count % 500 == 0:
                    print(f"[magnum] Still listening... (loop {loop_count})", file=sys.stderr)
                
                # Read available data
                chunk = ser.read(100)
                
                if chunk:
                    packet.extend(chunk)
                else:
                    # Timeout = end of packet
                    if len(packet) > 0:
                        packet_count += 1
                        
                        # Identify and parse
                        ptype, data = identify_packet(packet)
                        
                        if ptype != "UNKNOWN" and data:
                            # --- DIAGNOSTIC LOGGING ---
                            print(f"[magnum] RAW_DATA {ptype}: {data}", file=sys.stderr)
                            # --------------------------

                            # Log packets for debugging
                            if packet_count <= 10 or packet_count % 50 == 0:
                                print(f"[magnum] #{packet_count} {ptype}: {len(data)} metrics", file=sys.stderr)
                            
                            # Publish metrics to MQTT with proper topic prefixes
                            for key, value in data.items():
                                if isinstance(value, (int, float)):
                                    # Determine topic prefix based on key
                                    if key.startswith("PT_"):
                                        topic_key = key[3:].lower()
                                        # Corrected topic for solar kwh
                                        if topic_key == "pt_kwh":
                                            topic_key = "kwh"
                                        await publish_metric(f"pt100.{topic_key}", value)
                                    elif key.startswith("INV_"):
                                        topic_key = key[4:].lower()
                                        await publish_metric(f"magnum.inverter.{topic_key}", value)
                                    elif key.startswith("REMOTE_"):
                                        topic_key = key[7:].lower()
                                        await publish_metric(f"magnum.remote.{topic_key}", value)
                                    elif key.startswith("BMK_"):
                                        topic_key = key[4:].lower()
                                        await publish_metric(f"magnum.bmk.{topic_key}", value)
                                    else:
                                        await publish_metric(f"magnum.{key.lower()}", value)
                            
                            # Broadcast to WebSocket
                            await broadcast({
                                "source": "MAGNUM",
                                "type": ptype,
                                "data": data
                            })
                        
                        packet = bytearray()
        
        except Exception as e:
            await broadcast({"source": "MAGNUM", "event": "error", "error": str(e)})
            print(f"[magnum] ERROR: {e}", file=sys.stderr)
            traceback.print_exc()
            await asyncio.sleep(5)


# ---------------------------------------------------------------------------
# Basen BLE task
# ---------------------------------------------------------------------------

def _u16(b):
    return int.from_bytes(b, "big", signed=False)

def _s16(b):
    return int.from_bytes(b, "big", signed=True)

def parse_tian_frame(buf):
    """Parse Tian 20-byte frame."""
    if len(buf) != 20 or buf[0] != 0x55 or buf[1] != 0x14 or buf[-1] != 0xAA:
        return None
    
    ft = buf[2]
    payload = buf[3:19]
    frame = {"frame_type": ft, "frame_name": TIAN_FRAME_NAMES.get(ft)}
    
    # STATUS
    if ft == 0x83 and len(payload) >= 16:
        frame["soc_pct"] = float(_u16(payload[0:2]))
        frame["pack_voltage_v"] = _u16(payload[2:4]) / 100
        frame["temp_avg_c"] = _u16(payload[4:6]) / 10
        frame["temp_ambient_c"] = _u16(payload[6:8]) / 10
        frame["temp_mosfet_c"] = _u16(payload[8:10]) / 10
        frame["pack_current_a"] = _s16(payload[10:12]) / 100
        frame["soh_pct"] = float(_u16(payload[14:16]))
    
    # GENERAL_INFO
    elif ft == 0x84 and len(payload) >= 16:
        frame["cell_count"] = payload[0]
        frame["temperature_sensors"] = payload[1]
        frame["nominal_capacity_ah"] = _u16(payload[2:4]) / 100
        frame["remaining_capacity_ah"] = _u16(payload[4:6]) / 100
        frame["cycle_count"] = _u16(payload[6:8])
    
    # MOSFET_STATUS
    elif ft == 0x85 and len(payload) >= 12:
        frame["mosfet_status_bits"] = _u16(payload[0:2])
    
    # TEMPERATURES
    elif ft == 0x87:
        temps = []
        for i in range(0, min(8, len(payload)//2)):
            v = _s16(payload[i*2:i*2+2])
            temps.append(v / 10 if v != 0 else None)
        frame["temps_c"] = temps
    
    # CELL_V
    elif ft in (0x88, 0x89):
        cells = []
        for i in range(0, min(8, len(payload)//2)):
            v = _u16(payload[i*2:i*2+2])
            cells.append(v / 1000 if v != 0 else None)
        frame["cell_voltages_v"] = cells
        frame["cell_offset"] = 0 if ft == 0x88 else 8
    
    return frame


async def basen_task():
    """Basen BLE polling task."""
    
    print(f"[basen] Task started", file=sys.stderr)
    loop = asyncio.get_running_loop()
    
    async def basen_scan():
        """Scan for Basen BMS."""
        print(f"[basen] Scanning for BLE devices...", file=sys.stderr)
        try:
            devices = await BleakScanner.discover(timeout=10.0)
            print(f"[basen] Found {len(devices)} BLE devices", file=sys.stderr)
            for d in devices:
                if BASEN_NAME_SUBSTRING in (d.name or ""):
                    print(f"[basen] Found Basen BMS: {d.address}", file=sys.stderr)
                    return d.address
            print(f"[basen] No Basen device found", file=sys.stderr)
        except Exception as e:
            print(f"[basen] Scan error: {e}", file=sys.stderr)
            await broadcast({"source": "BASEN", "event": "scan_error", "error": str(e)})
        return None
    
    def on_ff01(_, data):
        """Handle Tian frame notification."""
        frame = parse_tian_frame(data)
        if not frame:
            return
        
        name = frame.get("frame_name")
        
        # Publish metrics
        if name == "STATUS":
            if "soc_pct" in frame:
                loop.create_task(publish_metric("basen.status.soc_pct", frame["soc_pct"]))
            if "pack_voltage_v" in frame:
                loop.create_task(publish_metric("basen.status.pack_voltage_v", frame["pack_voltage_v"]))
            if "pack_current_a" in frame:
                loop.create_task(publish_metric("basen.status.current_a", frame["pack_current_a"]))
            if "temp_avg_c" in frame:
                loop.create_task(publish_metric("basen.status.temp_avg_c", frame["temp_avg_c"]))
            
            # Derived power and energy
            v = frame.get("pack_voltage_v")
            i = frame.get("pack_current_a")
            if v is not None and i is not None:
                power = v * i
                loop.create_task(publish_metric("basen.status.power_w", round(power, 1)))
                
                # Energy calculation
                now = time.time()
                metric_id = "basen.status.power_w"
                if metric_id in METRIC_LAST_TS:
                    dt = now - METRIC_LAST_TS[metric_id]
                    # Riemann sum integration for energy (W -> kWh)
                    energy_kwh = (power * dt) / (3600 * 1000)

                    if power > 5: # Charging (with a 5W threshold)
                        ENERGY_STATE["basen_charge_total_kwh"] += energy_kwh
                        loop.create_task(publish_metric("basen.energy.charged", round(ENERGY_STATE["basen_charge_total_kwh"], 4)))
                    elif power < -5: # Discharging (with a 5W threshold)
                        ENERGY_STATE["basen_discharge_total_kwh"] -= energy_kwh # power is negative, so subtract to make it positive
                        loop.create_task(publish_metric("basen.energy.discharged", round(ENERGY_STATE["basen_discharge_total_kwh"], 4)))
                    
                    # Persist state periodically
                    if int(now) % 60 == 0:
                        save_energy_state()

        elif name == "GENERAL_INFO":
            if "cell_count" in frame:
                loop.create_task(publish_metric("basen.info.cell_count", frame["cell_count"]))
            if "remaining_capacity_ah" in frame:
                loop.create_task(publish_metric("basen.info.remaining_capacity_ah", frame["remaining_capacity_ah"]))
        
        elif name == "TEMPERATURES":
            temps = frame.get("temps_c", [])
            for idx, temp in enumerate(temps):
                if temp is not None:
                    loop.create_task(publish_metric(f"basen.temp.sensor_{idx+1}_c", temp))
        
        elif name in ("CELL_V_1_8", "CELL_V_9_16"):
            cells = frame.get("cell_voltages_v", [])
            offset = frame.get("cell_offset", 0)
            for idx, voltage in enumerate(cells):
                if voltage is not None:
                    cell_num = offset + idx + 1
                    loop.create_task(publish_metric(f"basen.cell.{cell_num}.voltage_v", voltage))
    
    def on_ff03(_, data):
        pass  # Ignore acks
    
    while True:
        mac = await basen_scan()
        if not mac:
            await asyncio.sleep(BASEN_RECONNECT_DELAY)
            continue
        
        await broadcast({"source": "BASEN", "event": "connecting", "mac": mac})
        
        try:
            async with BleakClient(mac) as client:
                await broadcast({"source": "BASEN", "event": "connected", "mac": mac})
                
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
                        except Exception:
                            break
                        
                        await asyncio.sleep(BASEN_POLL_INTERVAL)
                
                finally:
                    try:
                        await client.stop_notify(UUID_FF01)
                        await client.stop_notify(UUID_FF03)
                    except Exception:
                        pass
        
        except Exception as e:
            await broadcast({"source": "BASEN", "event": "error", "error": str(e)})
        
        await asyncio.sleep(BASEN_RECONNECT_DELAY)


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

async def main():
    """Start all tasks."""
    
    # Load persisted state on startup
    load_energy_state()

    # Setup MQTT
    setup_mqtt()
    
    # Start WebSocket server
    print(f"[bridge] WebSocket server on {WS_HOST}:{WS_PORT}", file=sys.stderr)
    server = await websockets.serve(ws_handler, WS_HOST, WS_PORT)
    
    # Start data tasks
    tasks = [
        asyncio.create_task(magnum_serial_task(), name="magnum"),
        asyncio.create_task(basen_task(), name="basen"),
    ]
    
    try:
        await asyncio.gather(*tasks)
    finally:
        server.close()
        await server.wait_closed()
        save_energy_state() # Save state on exit


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("\n[bridge] Interrupted by user", file=sys.stderr)
        save_energy_state()
