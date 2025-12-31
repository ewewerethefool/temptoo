#!/usr/bin/env python3
"""
Complete Magnum + Basen Bridge
- Actively polls PT100 during gaps (configurable interval)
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
import logging
import os
from collections import deque
from datetime import datetime
from pathlib import Path

import serial
import websockets
from bleak import BleakScanner, BleakClient

try:
    import yaml
    YAML_AVAILABLE = True
except ImportError:
    YAML_AVAILABLE = False
    print("WARNING: PyYAML not installed, using default config", file=sys.stderr)

# ---------------------------------------------------------------------------
# Configuration Loading
# ---------------------------------------------------------------------------

def load_config():
    """Load configuration from YAML file or use defaults."""
    default_config = {
        'serial': {'port': '/dev/ttyUSB0', 'baudrate': 19200},
        'websocket': {'host': '0.0.0.0', 'port': 8765, 'history_size': 200},
        'mqtt': {'broker': '192.168.1.235', 'port': 1883},
        'pt100': {
            'enabled': True,
            'poll_interval_seconds': 5,
            'gap_threshold_seconds': 0.5,
        },
        'basen': {
            'enabled': True,
            'ble_name_substring': "TP_BS-HWC-G100-2",
            'poll_interval_seconds': 1.0,
            'reconnect_delay_seconds': 10,
            'connect_timeout_seconds': 20,
            'max_reconnect_attempts': 5,
            'bluetooth_restart_interval_minutes': 15,
        },
        'logging': {
            'level': "DEBUG",
            'file': '/tmp/complete_bridge_debug.log',
            'console': True
        }
    }
    
    config_paths = [
        Path(__file__).parent / 'bridge_config.yaml',
        Path.home() / 'bridge_config.yaml',
        Path('/etc/complete_bridge/config.yaml')
    ]
    
    if YAML_AVAILABLE:
        for config_path in config_paths:
            if config_path.exists():
                try:
                    with open(config_path) as f:
                        user_config = yaml.safe_load(f)
                        # Merge with defaults
                        for section in default_config:
                            if section in user_config:
                                default_config[section].update(user_config[section])
                        print(f"Loaded config from: {config_path}", file=sys.stderr)
                        break
                except Exception as e:
                    print(f"Error loading {config_path}: {e}", file=sys.stderr)
    
    return default_config

CONFIG = load_config()

# ---------------------------------------------------------------------------
# Logging Configuration
# ---------------------------------------------------------------------------

# Force all logging to stdout to be captured by shell redirection
logging.basicConfig(
    level=getattr(logging, CONFIG['logging']['level'].upper(), logging.DEBUG),
    format='%(asctime)s.%(msecs)03d [%(levelname)s] [%(name)s] %(message)s',
    datefmt='%Y-%m-%d %H:%M:%S',
    stream=sys.stdout  # Explicitly direct to stdout
)
# Get a logger for this module
logger = logging.getLogger(__name__)

# Redirect the root logger's handlers to stdout as well
for handler in logging.root.handlers[:]:
    logging.root.removeHandler(handler)
logging.root.addHandler(logging.StreamHandler(sys.stdout))

logger.info(f"Logging configured. Level: {CONFIG['logging']['level']}. All output to stdout.")
logger.info(f"Configuration loaded: PT100 poll interval={CONFIG['pt100']['poll_interval_seconds']}s")

def hex_dump(data: bytes, prefix: str = "") -> str:
    """Format bytes as hex string for logging."""
    return f"{prefix}{data.hex()}"

# MQTT support
try:
    import paho.mqtt.client as mqtt
    MQTT_AVAILABLE = True
except ImportError:
    MQTT_AVAILABLE = False
    logger.info(json.dumps({"warning": "paho-mqtt not installed"}))

# ---------------------------------------------------------------------------
# Configuration (loaded from CONFIG)
# ---------------------------------------------------------------------------

# Serial
SERIAL_PORT = CONFIG['serial']['port']
SERIAL_BAUD = CONFIG['serial']['baudrate']

# WebSocket
WS_HOST = CONFIG['websocket']['host']
WS_PORT = CONFIG['websocket']['port']
WS_HISTORY = CONFIG['websocket']['history_size']

# MQTT
MQTT_BROKER = CONFIG['mqtt']['broker']
MQTT_PORT = CONFIG['mqtt']['port']

# PT100 Polling
PT100_ENABLED = CONFIG['pt100']['enabled']
PT100_POLL_INTERVAL = CONFIG['pt100']['poll_interval_seconds']
PT100_GAP_THRESHOLD = CONFIG['pt100']['gap_threshold_seconds']

# Basen BLE
BASEN_ENABLED = CONFIG['basen']['enabled']
BASEN_NAME_SUBSTRING = CONFIG['basen']['ble_name_substring']
BASEN_POLL_INTERVAL = CONFIG['basen']['poll_interval_seconds']
BASEN_RECONNECT_DELAY = CONFIG['basen']['reconnect_delay_seconds']
BASEN_CONNECT_TIMEOUT = CONFIG['basen']['connect_timeout_seconds']
BASEN_MAX_RECONNECT_ATTEMPTS = CONFIG['basen']['max_reconnect_attempts']
BASEN_BLUETOOTH_RESTART_INTERVAL = CONFIG['basen']['bluetooth_restart_interval_minutes']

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

# PT100 queries - try different types to get C1 status
# PT100 query packets
PT100_QUERY_C0 = bytes.fromhex("00002892641e281600739b840050000000100000c0")  # Gets C2 config (0x10 at byte 17)
PT100_QUERY_C1 = bytes.fromhex("00002892641e281600739b840050000000100000c1")  # Gets C2 config (0x10 at byte 17)
PT100_QUERY_C2 = bytes.fromhex("00002892641e281600739b840050000000100000c2")  # Try for C3 daily
PT100_QUERY_MAGIC = bytes.fromhex("00002892641e281600739b840050000000080000c1")  # MAGIC 0x08 at byte 17 - should get C1 status!
PT100_QUERY = PT100_QUERY_MAGIC  # Use MAGIC query

# ---------------------------------------------------------------------------
# Global state
# ---------------------------------------------------------------------------

CLIENTS = set()
WS_HISTORY_BUFFER = deque(maxlen=WS_HISTORY)
METRIC_LAST = {}
METRIC_LAST_TS = {}

mqtt_client = None

# State for PT100 kWh calculation
PT100_KWH_TOTAL = 0.0
LAST_PT100_POWER_TS = None

# State for Generator kWh calculation
GENERATOR_KWH_TOTAL = 0.0
LAST_AC_IN_POWER_TS = None

# State for Battery kWh calculation
BATTERY_KWH_CHARGED = 0.0
BATTERY_KWH_DISCHARGED = 0.0
LAST_BATTERY_POWER_TS = None


# ---------------------------------------------------------------------------
# MQTT Setup
# ---------------------------------------------------------------------------

def setup_mqtt():
    """Setup MQTT connection and Home Assistant discovery with permanent IDs."""
    global mqtt_client
    
    if not MQTT_AVAILABLE:
        return
    
    # --- Permanent Device Identifiers ---
    # These IDs are constant and should never change. They form a stable contract
    # with Home Assistant, preventing the creation of duplicate devices.
    DEVICE_ID_INVERTER = "magnum_inverter_01"
    DEVICE_ID_PT100 = "magnum_pt100_01"
    DEVICE_ID_BASEN = "basen_bms_01"
    # ---

    mqtt_client = mqtt.Client()
    mqtt_client.connect(MQTT_BROKER, MQTT_PORT, 60)
    mqtt_client.loop_start()
    
    logger.info("Setting up MQTT with permanent Home Assistant entity IDs.")

    # PT100 discovery - ALL sensors
    pt100_sensors = {
        "battery_voltage": ("Battery Voltage", "V", "voltage"),
        "pv_voltage": ("PV Voltage", "V", "voltage"),
        "battery_amps": ("Battery Current", "A", "current"),
        "power_w": ("Power", "W", "power"),
        "target_voltage": ("Target Voltage", "V", "voltage"),
        "pt100_energy": ("Energy", "kWh", "energy"),
        "charge_time": ("Charge Time", "min", None),
        "mode": ("Charge Mode", None, None),
        "regulation": ("Regulation Mode", None, None),
        "relay_state": ("Relay State", None, None),
        "alarm_state": ("Alarm State", None, None),
        "fan_on": ("Fan On", None, None),
        "day": ("Day/Night", None, None),
        "battery_temp": ("Battery Temp", "°C", "temperature"),
        "inductor_temp": ("Inductor Temp", "°C", "temperature"),
        "fet_temp": ("FET Temp", "°C", "temperature"),
        "fault": ("Fault", None, None),
    }
    
    for key, (name, unit, device_class) in pt100_sensors.items():
        unique_id = f"{DEVICE_ID_PT100}_{key}"
        config = {
            "name": f"PT100 {name}",
            "state_topic": f"magnum/pt100/{key}",
            "unique_id": unique_id,
            "device": {
                "identifiers": [DEVICE_ID_PT100],
                "name": "Magnum PT100 Solar Charger",
                "manufacturer": "Magnum Energy"
            }
        }
        if unit:
            config["unit_of_measurement"] = unit
        if device_class:
            config["device_class"] = device_class
            # For the HA Energy dashboard, power sensors need "measurement"
            # and energy sensors need "total_increasing".
            if device_class == "power":
                config["state_class"] = "measurement"
            elif device_class == "energy":
                config["state_class"] = "total_increasing"
            elif device_class in ["voltage", "current", "temperature", "frequency"]:
                config["state_class"] = "measurement"
        
        mqtt_client.publish(f"homeassistant/sensor/{unique_id}/config", json.dumps(config), retain=True)
        # Publish initial value for energy sensor
        if key == "pt100_energy":
            mqtt_client.publish(config["state_topic"], "0.0", retain=True)
            logger.info("Published initial value for PT100 Energy sensor.")
    
    # Inverter discovery - ALL sensors
    inv_sensors = {
        "vdc": ("Battery Voltage", "V", "voltage"),
        "adc": ("Battery Current", "A", "current"),
        "vac_out": ("AC Output Voltage", "V", "voltage"),
        "vac_in": ("AC Input Voltage", "V", "voltage"),
        "aac_out": ("AC Output Current", "A", "current"),
        "aac_in": ("AC Input Current", "A", "current"),
        "dc_power": ("DC Power", "W", "power"),
        "ac_out_power": ("AC Output Power", "W", "power"),
        "ac_in_power": ("AC Input Power", "W", "power"),
        "hz": ("Frequency", "Hz", "frequency"),
        "bat_temp": ("Battery Temp", "°C", "temperature"),
        "tfmr": ("Transformer Temp", "°C", "temperature"),
        "fet": ("FET Temp", "°C", "temperature"),
        "mode": ("Mode", None, None),
        "fault": ("Fault", None, None),
    }
    
    for key, (name, unit, device_class) in inv_sensors.items():
        unique_id = f"{DEVICE_ID_INVERTER}_{key}"
        config = {
            "name": f"Inverter {name}",
            "state_topic": f"magnum/inverter/{key}",
            "unique_id": unique_id,
            "device": {
                "identifiers": [DEVICE_ID_INVERTER],
                "name": "Magnum Inverter",
                "manufacturer": "Magnum Energy",
                "model": "MS4448PAE"
            }
        }
        if unit:
            config["unit_of_measurement"] = unit
        if device_class:
            config["device_class"] = device_class
            # For the HA Energy dashboard, power sensors need "measurement"
            # and energy sensors need "total_increasing".
            if device_class == "power":
                config["state_class"] = "measurement"
            elif device_class in ["voltage", "current", "temperature", "frequency"]:
                config["state_class"] = "measurement"
        
        mqtt_client.publish(f"homeassistant/sensor/{unique_id}/config", json.dumps(config), retain=True)

    # Special sensor for Generator Energy (Grid Consumption)
    gen_kwh_unique_id = f"{DEVICE_ID_INVERTER}_generator_kwh"
    gen_kwh_config = {
        "name": "Generator Energy",
        "state_topic": "magnum/inverter/generator_kwh",
        "unique_id": gen_kwh_unique_id,
        "device": {
            "identifiers": [DEVICE_ID_INVERTER],
            "name": "Magnum Inverter",
            "manufacturer": "Magnum Energy",
            "model": "MS4448PAE"
        },
        "unit_of_measurement": "kWh",
        "device_class": "energy",
        "state_class": "total_increasing" # This is key for the energy dashboard
    }
    mqtt_client.publish(f"homeassistant/sensor/{gen_kwh_unique_id}/config", json.dumps(gen_kwh_config), retain=True)
    mqtt_client.publish(gen_kwh_config["state_topic"], "0.0", retain=True) # Publish initial value
    logger.info("Published MQTT config for Generator Energy sensor.")
    
    # Basen BMS discovery - ALL sensors
    basen_sensors = {
        "soc_pct": ("State of Charge", "%", "battery"),
        "pack_voltage_v": ("Pack Voltage", "V", "voltage"),
        "current_a": ("Current", "A", "current"),
        "power_w": ("Power", "W", "power"),
        "power_w_raw": ("Power Raw", "W", "power"),
        "temp_avg_c": ("Average Temperature", "°C", "temperature"),
        "temp_ambient_c": ("Ambient Temperature", "°C", "temperature"),
        "temp_mosfet_c": ("MOSFET Temperature", "°C", "temperature"),
        "soh_pct": ("State of Health", "%", None),
        "remaining_capacity_ah": ("Remaining Capacity", "Ah", "energy_storage"),
        "nominal_capacity_ah": ("Nominal Capacity", "Ah", "energy_storage"),
        "cycle_count": ("Cycle Count", None, None),
        "cell_count": ("Cell Count", None, None),
        "charge_mosfet_on": ("Charge MOSFET", None, None),
        "discharge_mosfet_on": ("Discharge MOSFET", None, None),
        "alarm_bits": ("Alarm Bits", None, None),
    }
    
    for key, (name, unit, device_class) in basen_sensors.items():
        # Determine topic group based on key
        if key in ["remaining_capacity_ah", "nominal_capacity_ah", "cycle_count", "cell_count"]:
            topic_group = "info"
        elif key in ["charge_mosfet_on", "discharge_mosfet_on", "alarm_bits"]:
            topic_group = "mosfet" # Grouping alarm bits with mosfet status
        else:
            topic_group = "status"

        unique_id = f"{DEVICE_ID_BASEN}_{key}"
        config = {
            "name": f"Basen {name}",
            "state_topic": f"basen/{topic_group}/{key}",
            "unique_id": unique_id,
            "device": {
                "identifiers": [DEVICE_ID_BASEN],
                "name": "Basen Battery BMS",
                "manufacturer": "Basen",
                "model": "TP_BS-HWC-G100-2"
            }
        }
        if unit:
            config["unit_of_measurement"] = unit
        if device_class:
            config["device_class"] = device_class
            # Power sensors for the energy dashboard need state_class: measurement
            if key == 'power_w':
                config["state_class"] = "measurement"
            elif key == 'power_w_raw':
                config["state_class"] = "measurement"
            else:
                config["state_class"] = "measurement"
        
        mqtt_client.publish(f"homeassistant/sensor/{unique_id}/config", json.dumps(config), retain=True)
    
    # Basen temperature sensors (4 sensors)
    for i in range(1, 5):
        unique_id = f"{DEVICE_ID_BASEN}_temp_sensor_{i}"
        config = {
            "name": f"Basen Temperature Sensor {i}",
            "state_topic": f"basen/temp/sensor_{i}_c",
            "unique_id": unique_id,
            "unit_of_measurement": "°C",
            "device_class": "temperature",
            "state_class": "measurement",
            "device": {
                "identifiers": [DEVICE_ID_BASEN],
                "name": "Basen Battery BMS",
                "manufacturer": "Basen",
                "model": "TP_BS-HWC-G100-2"
            }
        }
        mqtt_client.publish(f"homeassistant/sensor/{unique_id}/config", json.dumps(config), retain=True)
    
    # Basen individual cell voltages (16 cells)
    for i in range(1, 17):
        unique_id = f"{DEVICE_ID_BASEN}_cell_{i}_voltage"
        config = {
            "name": f"Basen Cell {i} Voltage",
            "state_topic": f"basen/cell/{i}/voltage_v",
            "unique_id": unique_id,
            "unit_of_measurement": "V",
            "device_class": "voltage",
            "state_class": "measurement",
            "device": {
                "identifiers": [DEVICE_ID_BASEN],
                "name": "Basen Battery BMS",
                "manufacturer": "Basen",
                "model": "TP_BS-HWC-G100-2"
            }
        }
        mqtt_client.publish(f"homeassistant/sensor/{unique_id}/config", json.dumps(config), retain=True)

    # Basen Energy Sensors for HA Energy Dashboard
    basen_energy_sensors = {
        "energy_charged_kwh": ("Energy Charged", "kWh", "energy"),
        "energy_discharged_kwh": ("Energy Discharged", "kWh", "energy"),
    }

    for key, (name, unit, device_class) in basen_energy_sensors.items():
        unique_id = f"{DEVICE_ID_BASEN}_{key}"
        config = {
            "name": f"Basen {name}",
            "state_topic": f"basen/energy/{key}",
            "unique_id": unique_id,
            "device": {
                "identifiers": [DEVICE_ID_BASEN],
                "name": "Basen Battery BMS",
                "manufacturer": "Basen",
                "model": "TP_BS-HWC-G100-2"
            },
            "unit_of_measurement": unit,
            "device_class": device_class,
            "state_class": "total_increasing" # Critical for energy dashboard
        }
        mqtt_client.publish(f"homeassistant/sensor/{unique_id}/config", json.dumps(config), retain=True)
        # Initialize energy sensors to 0.0 to prevent "unavailable" state
        if device_class == "energy":
            mqtt_client.publish(config["state_topic"], "0.0", retain=True)
            logger.info(f"Published initial value for Basen Energy sensor: {key}")

    logger.info(json.dumps({"mqtt": "connected", "broker": MQTT_BROKER}))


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
        logger.info(f"[broadcast] JSON error: {e}")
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
            logger.debug(f"[mqtt] Published {topic} = {value}")
        except Exception as e:
            logger.error(f"[mqtt] Publish error on topic {topic}: {e}")


def publish_metric(metric_id, value):
    """Publish metric to both WebSocket and MQTT."""
    global GENERATOR_KWH_TOTAL, LAST_AC_IN_POWER_TS
    global BATTERY_KWH_CHARGED, BATTERY_KWH_DISCHARGED, LAST_BATTERY_POWER_TS
    global PT100_KWH_TOTAL, LAST_PT100_POWER_TS

    # Store in state
    METRIC_LAST[metric_id] = value
    current_ts = time.time()
    METRIC_LAST_TS[metric_id] = current_ts
    
    # --- Invert Basen Power for Home Assistant ---
    # HA expects positive for discharge, negative for charge.
    # Basen provides the opposite. We must invert it before publishing.
    ha_value = value
    if metric_id == "basen.status.power_w":
        ha_value = -value
        # Publish the raw (non-inverted) value to its own metric for UI/charting
        publish_mqtt("basen/status/power_w_raw", value)
        if main_loop:
            asyncio.run_coroutine_threadsafe(broadcast(["basen.status.power_w_raw", value]), main_loop)
    # ---

    # --- Calculate Generator kWh ---
    if metric_id == "magnum.INV_ac_in_power":
        ac_in_power = float(value)
        if LAST_AC_IN_POWER_TS is not None and ac_in_power > 0:
            # Time delta in hours
            time_delta_h = (current_ts - LAST_AC_IN_POWER_TS) / 3600.0
            # Energy in kWh
            energy_kwh = (ac_in_power * time_delta_h) / 1000.0
            GENERATOR_KWH_TOTAL += energy_kwh
            
            # Publish the new total
            publish_mqtt("magnum/inverter/generator_kwh", round(GENERATOR_KWH_TOTAL, 4))
            logger.debug(f"Updated Generator kWh: {GENERATOR_KWH_TOTAL:.4f} kWh")

        LAST_AC_IN_POWER_TS = current_ts
    # ---

    # --- Calculate PT100 kWh ---
    if metric_id == "pt100.power_w":
        pt100_power = float(value)
        if LAST_PT100_POWER_TS is not None and pt100_power > 0:
            time_delta_h = (current_ts - LAST_PT100_POWER_TS) / 3600.0
            energy_kwh = (pt100_power * time_delta_h) / 1000.0
            PT100_KWH_TOTAL += energy_kwh
            
            publish_mqtt("magnum/pt100/pt100_energy", round(PT100_KWH_TOTAL, 4))
            logger.debug(f"Updated PT100 Energy: {PT100_KWH_TOTAL:.4f} kWh")

        LAST_PT100_POWER_TS = current_ts
    # ---

    # --- Calculate Battery kWh ---
    if metric_id == "basen.status.power_w":
        # Use the *original* non-inverted value for logic
        battery_power = float(value) 
        if LAST_BATTERY_POWER_TS is not None:
            time_delta_h = (current_ts - LAST_BATTERY_POWER_TS) / 3600.0
            energy_kwh = abs(battery_power * time_delta_h) / 1000.0

            # Logic based on original Basen values:
            # Negative power from Basen BMS = Discharging
            # Positive power from Basen BMS = Charging
            if battery_power < 0: # Discharging
                BATTERY_KWH_DISCHARGED += energy_kwh
                publish_mqtt("basen/energy/energy_discharged_kwh", round(BATTERY_KWH_DISCHARGED, 4))
                logger.debug(f"Updated Battery kWh Discharged: {BATTERY_KWH_DISCHARGED:.4f} kWh")
            elif battery_power > 0: # Charging
                BATTERY_KWH_CHARGED += energy_kwh
                publish_mqtt("basen/energy/energy_charged_kwh", round(BATTERY_KWH_CHARGED, 4))
                logger.debug(f"Updated Battery kWh Charged: {BATTERY_KWH_CHARGED:.4f} kWh")

        LAST_BATTERY_POWER_TS = current_ts
    # ---

    # WebSocket: [metric_id, value]
    # Schedule the broadcast coroutine on the running event loop
    if main_loop:
        asyncio.run_coroutine_threadsafe(broadcast([metric_id, ha_value]), main_loop)
    
    # MQTT: topic based on metric_id
    parts = metric_id.split(".")
    if parts[0] == "magnum":
        if len(parts) >= 2 and parts[1].startswith("INV_"):
            # magnum.INV_vdc -> magnum/inverter/vdc
            key = parts[1][4:].lower()  # Remove "INV_" prefix
            publish_mqtt(f"magnum/inverter/{key}", ha_value)
        elif parts[1].startswith("PT_"):
            # magnum.PT_battery_voltage -> magnum/pt100/battery_voltage
            key = parts[1][3:]  # Remove "PT_" prefix
            publish_mqtt(f"magnum/pt100/{key}", ha_value)
    elif parts[0] == "basen":
        # basen.status.pack_voltage_v -> basen/status/pack_voltage_v
        topic = "/".join(parts)
        publish_mqtt(topic, ha_value)
    elif parts[0] == "pt100":
        # pt100.battery_voltage -> magnum/pt100/battery_voltage  
        publish_mqtt(f"magnum/{metric_id.replace('.', '/')}", ha_value)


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
    logger.debug(f"[inverter] parse_inverter_packet called with len={len(packet)} hex={packet.hex()}")
    
    if len(packet) != 21:
        logger.warning(f"[inverter] Wrong length: {len(packet)} expected 21 | hex={packet.hex()}")
        return None
    
    # Must end with 0x00 for inverter
    if packet[20] != 0x00:
        logger.warning(f"[inverter] Doesn't end with 0x00: 0x{packet[20]:02x} | hex={packet.hex()}")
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
        
        # Extract all values
        vdc = vals[2] / 10.0  # Voltage needs /10
        adc = float(vals[3])  # Current is already in amps (no division needed)
        
        # Sanity checks - reject impossible values
        if not (0 <= vdc <= 100):  # Battery voltage should be 0-100V for 48V system
            logger.warning(f"[inverter] REJECTED: Bad vdc={vdc}V (raw={vals[2]})")
            return None
        
        if not (-200 <= adc <= 200):  # DC current should be -200A to +200A max
            logger.warning(f"[inverter] REJECTED: Bad adc={adc}A (raw={vals[3]})")
            return None
        
        if not (0 <= vals[4] <= 300):  # AC output voltage 0-300V
            logger.warning(f"[inverter] REJECTED: Bad VACout={vals[4]}V")
            return None
        
        if not (0 <= vals[15] <= 100):  # AC output current 0-100A
            logger.warning(f"[inverter] REJECTED: Bad AACout={vals[15]}A")
            return None
        
        data = {
            "INV_vdc": vdc,
            "INV_adc": adc,
            "INV_vac_out": vals[4],
            "INV_vac_in": vals[5],
            "INV_bat_temp": vals[9],
            "INV_tfmr": vals[10],
            "INV_fet": vals[11],
            "INV_mode": vals[0],
            "INV_fault": vals[1],
            "INV_aac_in": vals[14],
            "INV_aac_out": vals[15],
            "INV_hz": vals[16] / 10.0,
            "INV_dc_power": round(vdc * adc, 1),
            "INV_ac_out_power": round(vals[4] * vals[15], 1),
            "INV_ac_in_power": round(vals[5] * vals[14], 1),
        }
        
        logger.debug(f"[inverter] DECODED: vdc={vdc:.1f}V adc={adc:.1f}A dc_power={data['INV_dc_power']:.1f}W mode={vals[0]} model={model} | raw={packet.hex()}")
        
        return data
        
    except Exception as e:
        logger.error(f"[inverter] Parse error: {e}", exc_info=True)
        logger.debug(f"[inverter] Failed packet hex: {packet.hex()}")
        return None


def parse_pt100_c1_packet(packet):
    """Parse PT100 C1 status packet - 16 bytes."""
    if len(packet) != 16 or packet[0] != 0xC1:
        return None
    
    # Log raw hex for debugging
    logger.debug(f"[magnum] PT100_C1 RAW HEX: {packet.hex()}")
    
    try:
        # Format: 'BBBBHhHBBBBBB' per pymagnum
        vals = struct.unpack('>BBBBHhHBBBBBB', packet)
        
        logger.debug(f"[magnum] PT100_C1 UNPACKED: vals[4]={vals[4]} vals[5]={vals[5]} vals[6]={vals[6]}")
        
        # Multiplier for 48V system
        multiplier = 4
        
        data = {
            "mode": vals[1],
            "battery_voltage": vals[4] * multiplier / 10.0,
            "pv_voltage": vals[5] * multiplier / 10.0,
            "battery_amps": vals[6] / 10.0,  # NO multiplier on amps!
            "charge_time": vals[10] / 10.0,
        }
        
        logger.debug(f"[magnum] PT100_C1 DECODED: bat_v={data['battery_voltage']}V bat_a={data['battery_amps']}A pv_v={data['pv_voltage']}V")
        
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
        logger.error(f"[remote] Parse error: {e}")
        return None


def identify_packet(packet: bytearray, log_raw: bool = True) -> tuple[str, dict]:
    """Identify and parse packet. If log_raw=True, logs all raw packets."""
    if log_raw:
        logger.debug(f"[RAW_PACKET] len={len(packet)} first=0x{packet[0]:02X} last=0x{packet[-1]:02X} hex={packet.hex()}")
    """
    Identify and parse Magnum network packet with strict validation.
    Each packet type has specific start byte, length, and end byte requirements.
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
    
    # ========================================================================
    # INVERTER: Length=21 or 22, End=0x00, Model byte check
    # According to pymagnum: 21 or 22 byte packets ending in 0x00 with valid model are inverter
    # MS4448PAE sends 22-byte packets, first byte can be 0x00, 0x01, or 0x40
    # ========================================================================
    if (plen == 21 or plen == 22) and last == 0x00:
        # Use normalized packet (truncated to 21 if needed)
        logger.debug(f"[IDENTIFY] Potential INVERTER: len={plen} first=0x{first:02X} last=0x00")
        
        # Check model byte (byte 14 in 21-byte packet)
        model_byte = normalized_packet[14] if len(normalized_packet) > 14 else 0
        logger.debug(f"[IDENTIFY] Model byte at [14] = 0x{model_byte:02X} ({model_byte})")
        
        # MS4024 family models: 0x69, 0x6A, 0x6B, 0x72, 0x73
        if model_byte in (0x69, 0x6A, 0x6B, 0x72, 0x73):
            logger.debug(f"[IDENTIFY] Matched INVERTER: model {model_byte}")
            parsed = parse_inverter_packet(normalized_packet)
            if parsed:
                return ("INV", parsed)
            logger.warning(f"[IDENTIFY] INVERTER model matched but parse failed")
        else:
            logger.debug(f"[IDENTIFY] Not inverter model, likely REMOTE_00")
        return ("UNKNOWN", {})
    
    # ========================================================================
    # PT100 C1 Status: Start=0xC1, Length=16
    # ========================================================================
    if plen == 16 and first == 0xC1:
        logger.debug(f"[IDENTIFY] Matched PT100_C1 pattern")
        # Log raw hex
        logger.debug(f"[magnum] PT100_C1 RAW HEX: {packet.hex()}")
        
        try:
            # Correct format from pymagnum: 'BBBBHhHBBBBBB'
            # Bytes 0-3: header bytes
            # Bytes 4-5: H (unsigned short) = battery voltage raw
            # Bytes 6-7: h (signed short) = battery amps raw
            # Bytes 8-9: H (unsigned short) = PV voltage raw
            # Bytes 10-15: individual bytes
            vals = struct.unpack('>BBBBHhHBBBBBB', normalized_packet)
            
            logger.debug(f"[magnum] PT100_C1 UNPACKED (shorts): [4]={vals[4]} [5]={vals[5]} [6]={vals[6]} [7]={vals[7]} [8]={vals[8]}")
            
            # From pymagnum pt100device.py:
            # vals[4] = battery voltage (uint16 / 10)
            # vals[5] = battery amps (int16 / 10) - signed!
            # vals[6] = PV voltage (uint16 / 10)
            # vals[7] = charge time (byte / 10 minutes)
            # vals[8] = target battery voltage (byte / 10 * multiplier)
            
            multiplier = 4  # 48V system
            
            bat_v = vals[4] / 10.0  # NO multiplier - already in volts
            bat_a = vals[5] / 10.0  # NO multiplier on amps!
            pv_v = vals[6] / 10.0   # NO multiplier - already in volts
            charge_time = vals[7] / 10.0
            target_v = vals[8] / 10.0 * multiplier
            
            # Sanity checks for PT100
            if not (0 <= bat_v <= 100):  # Battery voltage 0-100V for 48V system
                logger.info(f"[magnum] PT100 REJECTED: Bad bat_v={bat_v}V (raw={vals[4]})")
                return ("UNKNOWN", {})
            
            if not (-100 <= bat_a <= 100):  # PT100 max is 100A
                logger.info(f"[magnum] PT100 REJECTED: Bad bat_a={bat_a}A (raw={vals[5]})")
                return ("UNKNOWN", {})
            
            if not (0 <= pv_v <= 200):  # PV voltage 0-200V max
                logger.info(f"[magnum] PT100 REJECTED: Bad pv_v={pv_v}V (raw={vals[6]})")
                return ("UNKNOWN", {})
            
            # Calculate power
            power_w = bat_v * bat_a
            
            # Extract additional fields from bytes 9-12
            byte_9 = vals[9]
            relay_state = byte_9 & 0x01
            alarm_state = (byte_9 >> 1) & 0x01
            fan_on = (byte_9 >> 3) & 0x01
            day = (byte_9 >> 4) & 0x01
            
            # Temperatures (bytes 10-12)
            byte_10 = vals[10]
            if byte_10 == 0x97 or byte_10 == 0x98:
                bat_temp = None  # Short or open circuit
            else:
                bat_temp = float(byte_10)
            
            inductor_temp = float(vals[11])
            fet_temp = float(vals[12])
            
            # Fault from byte 3 upper bits
            fault = vals[3] >> 3
            
            logger.debug(f"[magnum] PT100_C1 DECODED: bat_v={bat_v}V bat_a={bat_a}A pv_v={pv_v}V power={power_w:.0f}W target_v={target_v}V temps={bat_temp}/{inductor_temp}/{fet_temp}C | raw={packet.hex()}")
            
            return ("PT_C1", {
                "PT_battery_voltage": bat_v,
                "PT_battery_amps": bat_a,
                "PT_pv_voltage": pv_v,
                "PT_power_w": power_w,
                "PT_charge_time": charge_time,
                "PT_target_voltage": target_v,
                "PT_mode": vals[2] & 0x0F,  # Lower 4 bits
                "PT_regulation": (vals[2] >> 4) & 0x0F,  # Upper 4 bits
                "PT_relay_state": relay_state,
                "PT_alarm_state": alarm_state,
                "PT_fan_on": fan_on,
                "PT_day": day,
                "PT_battery_temp": bat_temp,
                "PT_inductor_temp": inductor_temp,
                "PT_fet_temp": fet_temp,
                "PT_fault": fault,
            })
        except Exception as e:
            logger.info(f"[magnum] PT100_C1 parse error: {e}")
            return ("PT_C1", {})
    
    # ========================================================================
    # PT100 C2 Config: Start=0xC2, Length=13
    # ========================================================================
    elif plen == 13 and first == 0xC2:
        try:
            # Log raw hex for debugging
            logger.debug(f"[magnum] PT100 C2 RAW HEX: {normalized_packet.hex()}")
            
            # Decode using pymagnum format: 'BBHHBBBBBBB'
            vals = struct.unpack('>BBHHBBBBBBB', normalized_packet)
            
            # vals[0] = 0xC2 packet type
            # vals[1] = address (0)
            # vals[2] = lifetime_kwhrs * 10
            # vals[3] = resettable_kwhrs * 10  
            # vals[4] = ground_fault_current
            # vals[5] = stacker_info and nominal_battery_voltage
            # vals[6] = dip_switches
            # vals[7] = revision * 10
            # vals[8] = output_current_rating
            # vals[9] = input_voltage_rating / 10
            # vals[10] = unknown
            
            nominal_v_bits = vals[5] & 0x03
            if nominal_v_bits == 0:
                nominal_battery_v = 12.0
            else:
                nominal_battery_v = float(nominal_v_bits * 24.0)
            
            return ("PT_C2", {
                "PT_lifetime_kwh": vals[2] * 10,
                "PT_resettable_kwh": vals[3] / 10.0,
                "PT_ground_fault_current": vals[4],
                "PT_stacker_info": vals[5] >> 2,
                "PT_nominal_battery_voltage": nominal_battery_v,
                "PT_dip_switches": format(vals[6], '08b'),
                "PT_revision": vals[7] / 10.0,
                "PT_output_current_rating": vals[8],
                "PT_input_voltage_rating": vals[9] * 10,
                "PT_raw_hex": normalized_packet.hex(),
            })
        except Exception as e:
            logger.info(f"[magnum] PT100 C2 parse error: {e}")
            return ("PT_C2", {"error": str(e)})
    
    # ========================================================================
    # REMOTE packets: Start=0x00/0x40/0xC0/0xD0/0x80/0x11, Length=21, Various end bytes
    # ========================================================================
    elif plen == 21 and first in [0x00, 0x40, 0xC0, 0xD0, 0x80, 0x11]:
        # REMOTE packets have specific end bytes that indicate subtype
        end_byte = last
        if end_byte in [0xA0, 0xA1, 0xA2, 0xA3, 0xA4, 0x80, 0x11, 0xD0, 0xC0, 0x00]:
            # Don't try to parse inverter packets here
            if end_byte == 0x00:
                model_byte = packet[14] if len(packet) > 14 else 0
                if model_byte in (0x69, 0x6A, 0x6B, 0x72, 0x73):
                    return ("UNKNOWN", {}) # It's an inverter packet, let the main handler get it
            
            parsed = parse_remote_packet(packet)
            if parsed:
                return (f"REMOTE_{end_byte:02X}", parsed)
        return ("UNKNOWN", {})
    
    # ========================================================================
    # BMK Battery Monitor: Start=0x81, Length=18
    # ========================================================================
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
    
    logger.debug(f"[IDENTIFY] UNKNOWN packet: len={plen} first=0x{first:02X} last=0x{last:02X}")
    return ("UNKNOWN", {})


async def magnum_serial_task():
    """
    Continuously passively monitor the Magnum bus.
    Uses pymagnum's packet identification logic but with our own serial reading.
    No subprocess, no timing issues - just constant listening.
    """
    
    logger.info(f"[magnum] Task started - continuous passive monitoring")
    
    while True:
        try:
            logger.info(f"[magnum] Opening serial port {SERIAL_PORT}")
            await broadcast({"source": "MAGNUM", "event": "connecting"})
            
            # Open serial port with short timeout for packet boundary detection
            ser = serial.Serial(SERIAL_PORT, SERIAL_BAUD, timeout=0.005)
            
            logger.info(f"[magnum] Connected, listening for packets...")
            await broadcast({"source": "MAGNUM", "event": "connected"})
            
            packet = bytearray()
            loop_count = 0
            packet_count = 0
            last_poll_time = 0  # Force first poll after 30 seconds
            last_packet_time = time.time()
            pt100_poll_count = 0
            gap_detected = False
            
            while True:
                loop_count += 1
                if loop_count % 20 == 0:
                    await asyncio.sleep(0)  # Yield to other tasks
                
                if loop_count % 500 == 0:
                    logger.info(f"[magnum] Still listening... (loop {loop_count})")
                
                # Read available data
                chunk = ser.read(100)
                
                if chunk:
                    packet.extend(chunk)
                    last_packet_time = time.time()  # Traffic detected, reset gap timer
                    gap_detected = False
                else:
                    # Timeout = end of packet OR gap period
                    current_time = time.time()
                    gap_duration = current_time - last_packet_time
                    
                    # Check if we should poll PT100:
                    # 1. PT100 enabled in config
                    # 2. Gap of threshold or more (silence detected)
                    # 3. Haven't polled since last interval
                    # 4. Haven't detected gap already in this silence period
                    if (PT100_ENABLED and
                        gap_duration >= PT100_GAP_THRESHOLD and 
                        not gap_detected and 
                        (current_time - last_poll_time) >= PT100_POLL_INTERVAL):
                        
                        gap_detected = True  # Mark this silence period as used
                        pt100_poll_count += 1
                        
                        logger.info(f"[magnum] Gap detected ({gap_duration:.1f}s), polling PT100 with MAGIC 0x08 packet (poll #{pt100_poll_count})...")
                        logger.info(f"[magnum] Sending: {PT100_QUERY_MAGIC.hex()}")
                        
                        # Send PT100 poll command with MAGIC 0x08 byte
                        ser.write(PT100_QUERY_MAGIC)
                        ser.flush()
                        last_poll_time = current_time
                        
                        # Brief wait for PT100 to respond
                        await asyncio.sleep(0.03)
                        continue
                    
                    if len(packet) > 0:
                        packet_count += 1
                        
                        # Identify and parse
                        ptype, data = identify_packet(packet)
                        
                        if ptype != "UNKNOWN" and data:
                            # Log packets for debugging
                            if packet_count <= 10 or packet_count % 50 == 0:
                                logger.info(f"[magnum] #{packet_count} {ptype}: {len(data)} metrics")
                            
                            # Publish metrics to MQTT with proper topic prefixes
                            for key, value in data.items():
                                if isinstance(value, (int, float)):
                                    # Determine topic prefix based on key
                                    if key.startswith("PT_"):
                                        topic = f"magnum.{key}"  # Keep PT_ prefix
                                    elif key.startswith("INV_"):
                                        topic = f"magnum.{key}"  # Keep INV_ prefix
                                    elif key.startswith("REMOTE_"):
                                        topic = f"magnum.{key}"  # Keep REMOTE_ prefix
                                    elif key.startswith("BMK_"):
                                        topic = f"magnum.{key}"  # Keep BMK_ prefix
                                    else:
                                        topic = f"magnum.{key}"
                                    
                                    if packet_count <= 2:  # Debug first packets
                                        logger.info(f"[magnum]   {topic} = {value}")
                                    
                                    publish_metric(topic, value)
                            
                            # Broadcast to WebSocket
                            await broadcast({
                                "source": "MAGNUM",
                                "type": ptype,
                                "data": data
                            })
                        
                        packet = bytearray()
        
        except Exception as e:
            await broadcast({"source": "MAGNUM", "event": "error", "error": str(e)})
            logger.error(f"[magnum] {e}")
            traceback.print_exc()
            await asyncio.sleep(5)


# ---------------------------------------------------------------------------
# Basen BLE task
# ---------------------------------------------------------------------------

def _u16(b):
    return int.from_bytes(b, "big", signed=False)

def _s16(b):
    return int.from_bytes(b, "big", signed=True)

def _parse_tian_frame(buf):
    """Parse Tian 20-byte frame."""
    if len(buf) != 20 or buf[0] != 0x55 or buf[1] != 0x14 or buf[-1] != 0xAA:
        logger.warning(f"[basen] Invalid Tian frame received: {buf.hex()}")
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
        frame["current_a"] = _s16(payload[10:12]) / 100 # Corrected key
        frame["soh_pct"] = float(_u16(payload[14:16]))
        frame["power_w"] = frame["pack_voltage_v"] * frame["current_a"]
    
    # GENERAL_INFO
    elif ft == 0x84 and len(payload) >= 16:
        frame["cell_count"] = payload[0]
        frame["temperature_sensors"] = payload[1]
        frame["nominal_capacity_ah"] = _u16(payload[2:4]) / 100
        frame["remaining_capacity_ah"] = _u16(payload[4:6]) / 100
        frame["cycle_count"] = _u16(payload[6:8])
        # alarm_bits are in bytes 8-9
        frame["alarm_bits"] = _u16(payload[8:10])

    # MOSFET_STATUS
    elif ft == 0x85 and len(payload) >= 12:
        status_bits = _u16(payload[0:2])
        frame["charge_mosfet_on"] = 1 if (status_bits & 0b1) else 0
        frame["discharge_mosfet_on"] = 1 if (status_bits & 0b10) else 0
        frame["mosfet_status_bits"] = status_bits
    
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
    
    logger.debug(f"[basen] Parsed Tian frame: {frame}")
    return frame

async def basen_scan():
    """Scan for the Basen BMS and return its MAC address."""
    logger.info(f"[basen] Scanning for BLE devices with name containing '{BASEN_NAME_SUBSTRING}'...")
    await broadcast({"source": "BASEN", "event": "scanning"})
    
    device = await BleakScanner.find_device_by_name(BASEN_NAME_SUBSTRING, timeout=15.0)
    
    if device:
        logger.info(f"[basen] Found device: {device.name} ({device.address})")
        await broadcast({"source": "BASEN", "event": "found", "mac": device.address, "name": device.name})
        return device.address
    else:
        logger.warning(f"[basen] No device found matching '{BASEN_NAME_SUBSTRING}'.")
        await broadcast({"source": "BASEN", "event": "not_found"})
        return None

async def basen_task():
    """Main BASEN BLE loop: scan, connect, poll Tian frames, emit metrics."""
    loop = asyncio.get_running_loop()

    # Notification handler for FF01 (Tian frames)
    def on_ff01(_, data):
        """Handle Tian frame notification."""
        frame = _parse_tian_frame(data)
        if not frame:
            return

        # STATUS frame
        if frame.get("frame_name") == "STATUS":
            publish_metric("basen.status.soc_pct", frame.get("soc_pct"))
            publish_metric("basen.status.pack_voltage_v", frame.get("pack_voltage_v"))
            publish_metric("basen.status.current_a", frame.get("current_a"))
            publish_metric("basen.status.power_w", frame.get("power_w"))
            publish_metric("basen.status.temp_avg_c", frame.get("temp_avg_c"))
            publish_metric("basen.status.temp_ambient_c", frame.get("temp_ambient_c"))
            publish_metric("basen.status.temp_mosfet_c", frame.get("temp_mosfet_c"))
            publish_metric("basen.status.soh_pct", frame.get("soh_pct"))

        # GENERAL_INFO frame
        elif frame.get("frame_name") == "GENERAL_INFO":
            publish_metric("basen.info.cell_count", frame.get("cell_count"))
            publish_metric("basen.info.temperature_sensors", frame.get("temperature_sensors"))
            publish_metric("basen.info.nominal_capacity_ah", frame.get("nominal_capacity_ah"))
            publish_metric("basen.info.remaining_capacity_ah", frame.get("remaining_capacity_ah"))
            publish_metric("basen.info.cycle_count", frame.get("cycle_count"))
            publish_metric("basen.info.alarm_bits", frame.get("alarm_bits"))

        # MOSFET_STATUS frame
        elif frame.get("frame_name") == "MOSFET_STATUS":
            publish_metric("basen.mosfet.charge_mosfet_on", frame.get("charge_mosfet_on"))
            publish_metric("basen.mosfet.discharge_mosfet_on", frame.get("discharge_mosfet_on"))

        # TEMPERATURES frame
        elif frame.get("frame_name") == "TEMPERATURES":
            temps = frame.get("temps_c", [])
            for i, temp in enumerate(temps):
                if temp is not None:
                    publish_metric(f"basen.temp.sensor_{i+1}_c", temp)

        # CELL_V frames
        elif frame.get("frame_name") in ("CELL_V_1_8", "CELL_V_9_16"):
            voltages = frame.get("cell_voltages_v", [])
            offset = frame.get("cell_offset", 0)
            for i, v in enumerate(voltages):
                if v is not None:
                    publish_metric(f"basen.cell.{i+1+offset}.voltage_v", v)

    # Optional: FF03 notifications (small ack frames)
    def on_ff03(_, data: bytes):
        logger.debug(f"[basen] Received FF03 ack: {data.hex()}")
        pass  # Ignore acks
    
    while True:
        mac = await basen_scan()
        if not mac:
            await asyncio.sleep(BASEN_RECONNECT_DELAY)
            continue
        
        await broadcast({"source": "BASEN", "event": "connecting", "mac": mac})
        
        try:
            async with BleakClient(mac) as client:
                await broadcast({
                    "source": "BASEN",
                    "event": "connected",
                    "mac": mac,
                })

                # Force service discovery once
                try:
                    _ = client.services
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

main_loop = None

async def main():
    """Start all tasks."""
    global main_loop
    main_loop = asyncio.get_running_loop()
    
    # Setup MQTT
    setup_mqtt()
    
    # Start WebSocket server
    logger.info(f"[bridge] WebSocket server on {WS_HOST}:{WS_PORT}")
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


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("\n[bridge] Interrupted by user", file=sys.stderr)
