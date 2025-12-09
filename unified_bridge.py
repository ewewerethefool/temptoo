#!/usr/bin/env python3
"""
Unified Magnum/Basen/PT100 Bridge for Home Assistant
Listens to Magnum bus, injects PT100 polls during gaps, and publishes all data to MQTT.
"""

import serial
import time
import json
import sys
from datetime import datetime
from collections import deque

# MQTT support
try:
    import paho.mqtt.client as mqtt
    MQTT_AVAILABLE = True
except ImportError:
    MQTT_AVAILABLE = False
    print(json.dumps({"error": "paho-mqtt required"}), file=sys.stderr)
    sys.exit(1)


class UnifiedBridge:
    """Bridge that monitors Magnum bus and polls PT100 during silence gaps."""
    
    def __init__(self, serial_port='/dev/ttyUSB0', mqtt_broker='192.168.1.235', mqtt_port=1883):
        self.serial_port = serial_port
        self.mqtt_broker = mqtt_broker
        self.mqtt_port = mqtt_port
        self.ser = None
        self.mqtt = None
        
        # Device state tracking
        self.last_inverter_data = {}
        self.last_bmk_data = {}
        self.last_pt100_data = {}
        
        # Packet history for analysis
        self.packet_history = deque(maxlen=100)
        
    def connect_serial(self):
        """Open serial connection to Magnum bus."""
        self.ser = serial.Serial(
            port=self.serial_port,
            baudrate=19200,
            bytesize=serial.EIGHTBITS,
            parity=serial.PARITY_NONE,
            stopbits=serial.STOPBITS_ONE,
            timeout=0.005  # 5ms timeout for packet boundaries
        )
        print(json.dumps({"serial": "connected", "port": self.serial_port}), file=sys.stderr)
    
    def connect_mqtt(self):
        """Connect to MQTT broker and setup Home Assistant discovery."""
        self.mqtt = mqtt.Client()
        self.mqtt.connect(self.mqtt_broker, self.mqtt_port, 60)
        self.mqtt.loop_start()
        
        # Publish Home Assistant discovery configs
        self.publish_ha_discovery()
        
        print(json.dumps({"mqtt": "connected", "broker": self.mqtt_broker}), file=sys.stderr)
    
    def publish_ha_discovery(self):
        """Publish MQTT discovery configs for Home Assistant."""
        
        # Inverter device
        inv_sensors = {
            "vdc": ("Battery Voltage", "V", "voltage"),
            "adc": ("Battery Current", "A", "current"),
            "dc_power": ("DC Power", "W", "power"),
            "vac_out": ("AC Output Voltage", "V", "voltage"),
            "aac_out": ("AC Output Current", "A", "current"),
            "ac_out_power": ("AC Output Power", "W", "power"),
            "vac_in": ("AC Input Voltage", "V", "voltage"),
            "aac_in": ("AC Input Current", "A", "current"),
            "ac_in_power": ("AC Input Power", "W", "power"),
            "hz": ("Frequency", "Hz", "frequency"),
            "fet_temp": ("FET Temperature", "°C", "temperature"),
            "tfmr_temp": ("Transformer Temperature", "°C", "temperature"),
            "mode": ("Operating Mode", None, None),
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
                    "model": "MS4024PAE"
                }
            }
            if unit:
                config["unit_of_measurement"] = unit
            if device_class:
                config["device_class"] = device_class
            
            self.mqtt.publish(
                f"homeassistant/sensor/magnum_inv_{key}/config",
                json.dumps(config),
                retain=True
            )
        
        # PT100 device
        pt100_sensors = {
            "target_voltage": ("Target Battery Voltage", "V", "voltage"),
            "battery_voltage": ("Battery Voltage", "V", "voltage"),
            "battery_amps": ("Battery Current", "A", "current"),
            "pv_voltage": ("PV Voltage", "V", "voltage"),
            "charge_time": ("Charge Time", "h", None),
            "mode": ("Charge Mode", None, None),
        }
        
        for key, (name, unit, device_class) in pt100_sensors.items():
            config = {
                "name": f"PT100 {name}",
                "state_topic": f"magnum/pt100/{key}",
                "unique_id": f"magnum_pt100_{key}",
                "device": {
                    "identifiers": ["magnum_pt100"],
                    "name": "Magnum PT100 Solar Charger",
                    "manufacturer": "Magnum Energy",
                    "model": "PT-100"
                }
            }
            if unit:
                config["unit_of_measurement"] = unit
            if device_class:
                config["device_class"] = device_class
            
            self.mqtt.publish(
                f"homeassistant/sensor/magnum_pt100_{key}/config",
                json.dumps(config),
                retain=True
            )
        
        # BMK/Basen device (if used)
        bmk_sensors = {
            "voltage": ("Battery Voltage", "V", "voltage"),
            "current": ("Battery Current", "A", "current"),
            "soc": ("State of Charge", "%", "battery"),
            "temperature": ("Temperature", "°C", "temperature"),
        }
        
        for key, (name, unit, device_class) in bmk_sensors.items():
            config = {
                "name": f"Basen BMS {name}",
                "state_topic": f"magnum/basen/{key}",
                "unique_id": f"basen_bms_{key}",
                "device": {
                    "identifiers": ["basen_bms"],
                    "name": "Basen Battery BMS",
                    "manufacturer": "Basen",
                    "model": "LiFePO4 BMS"
                }
            }
            if unit:
                config["unit_of_measurement"] = unit
            if device_class:
                config["device_class"] = device_class
            
            self.mqtt.publish(
                f"homeassistant/sensor/basen_{key}/config",
                json.dumps(config),
                retain=True
            )
    
    def parse_inverter_packet(self, packet):
        """Parse 21-byte inverter status packet.
        
        Inverter packets are 21 bytes with:
        - Last byte = 0x00
        - Byte 14 (model) must be valid inverter model
        - Big-endian format: BBhhBBBBBBBBBBBBhb
        """
        if len(packet) != 21 or packet[-1] != 0x00:
            return None
        
        # Check if byte 14 is a valid inverter model
        model = packet[14]
        inverter_models = {
            0x06, 0x07, 0x08, 0x09, 0x0A, 0x0B, 0x0C, 0x0F, 0x14, 0x15, 0x19, 0x1E,
            0x23, 0x24, 0x28, 0x2C, 0x2D, 0x2F, 0x35, 0x36, 0x37, 0x3B, 0x3F, 0x45,
            0x4A, 0x5A, 0x5B, 0x67, 0x68, 0x69, 0x6A, 0x6B, 0x6F, 0x70, 0x72, 0x73, 0x74, 0x75
        }
        if model not in inverter_models:
            return None
        
        # Unpack using struct format (BIG ENDIAN): 'BBhhBBBBBBBBBBBBhb'
        # mode, fault, vdc, adc, VACout, VACin, invled, chgled, revision, 
        # bat_temp, tfmr_temp, fet_temp, model, stackmode, AACin, AACout, Hz, checksum
        
        import struct
        try:
            unpacked = struct.unpack('>BBhhBBBBBBBBBBBBhb', packet)
        except:
            return None
        
        mode = unpacked[0]
        fault = unpacked[1]
        vdc_raw = unpacked[2]  # signed short
        adc_raw = unpacked[3]  # signed short
        vac_out = unpacked[4]
        vac_in = unpacked[5]
        inv_led = unpacked[6]
        chg_led = unpacked[7]
        revision = unpacked[8] / 10.0
        bat_temp = unpacked[9]
        tfmr_temp = unpacked[10]
        fet_temp = unpacked[11]
        model = unpacked[12]
        stack_mode = unpacked[13]
        aac_in = unpacked[14]
        aac_out = unpacked[15]
        hz_raw = unpacked[16]  # signed short
        
        # Model determines voltage multiplier
        # Model <= 50: 12V (mult=1), <= 107: 24V (mult=2), <= 150: 48V (mult=4)
        if model <= 50:
            multiplier = 1
        elif model <= 107:
            multiplier = 2
        else:  # 48V system
            multiplier = 4
        
        data = {
            "device": "inverter",
            "vdc": (vdc_raw / 10.0) * multiplier,
            "adc": float(adc_raw),
            "vac_out": float(vac_out),
            "vac_in": float(vac_in),
            "aac_out": float(aac_out),
            "aac_in": float(aac_in),
            "hz": hz_raw / 10.0,
            "bat_temp": float(bat_temp),
            "tfmr_temp": float(tfmr_temp),
            "fet_temp": float(fet_temp),
            "mode": mode,
            "fault": fault,
            "model": model,
            "revision": revision,
            "inv_led": "On" if inv_led != 0 else "Off",
            "chg_led": "On" if chg_led != 0 else "Off",
        }
        
        # Calculate power
        data["dc_power"] = data["vdc"] * data["adc"]
        data["ac_out_power"] = data["vac_out"] * data["aac_out"]
        data["ac_in_power"] = data["vac_in"] * data["aac_in"]
        
        # Mode text
        mode_map = {
            0x00: "Standby", 0x01: "EQ", 0x02: "FLOAT", 0x04: "ABSORB",
            0x08: "BULK", 0x09: "BATSAVER", 0x10: "CHARGE", 0x20: "Off",
            0x40: "INVERT", 0x50: "Inverter_Standby", 0x80: "SEARCH"
        }
        data["mode_text"] = mode_map.get(mode, f"UNKNOWN_{mode:02X}")
        
        return data
    
    def parse_pt100_c1(self, packet):
        """Parse PT100 C1 (status) packet."""
        if len(packet) != 16 or packet[0] != 0xC1:
            return None
        
        multiplier = 2  # 48V system
        
        data = {
            "device": "pt100",
            "type": "C1_STATUS",
            "battery_voltage": (packet[4] / 10.0) * multiplier,
            "battery_amps": (packet[5] / 10.0) * multiplier,
            "pv_voltage": (packet[6] / 10.0) * multiplier,
            "charge_time": packet[7] / 10.0,
            "target_voltage": (packet[8] / 10.0) * multiplier,
            "mode": packet[2] & 0x0F,
            "regulation": (packet[2] >> 4) & 0x0F,
        }
        
        # Mode text
        mode_map = {1: "Float", 2: "Bulk", 3: "Absorb", 4: "EQ"}
        data["mode_text"] = mode_map.get(data["mode"], "Unknown")
        
        return data
    
    def parse_pt100_c2(self, packet):
        """Parse PT100 C2 (config) packet."""
        if len(packet) != 13 or packet[0] != 0xC2:
            return None
        
        target_raw = packet[2] | (packet[3] << 8)
        
        return {
            "device": "pt100",
            "type": "C2_CONFIG",
            "target_voltage": (target_raw / 10.0) * 2,  # 48V multiplier
        }
    
    def publish_data(self, data):
        """Publish parsed data to MQTT."""
        if not self.mqtt or not data:
            return
        
        device = data.get("device")
        timestamp = datetime.now().isoformat()
        
        if device == "inverter":
            # Publish each metric
            for key, value in data.items():
                if key not in ["device", "mode"]:
                    self.mqtt.publish(f"magnum/inverter/{key}", value)
            
            # Check for changes
            if self.last_inverter_data and self.last_inverter_data != data:
                print(json.dumps({"update": "inverter", "data": data, "timestamp": timestamp}))
            
            self.last_inverter_data = data.copy()
        
        elif device == "pt100":
            # Publish metrics
            for key, value in data.items():
                if key not in ["device", "type", "mode", "regulation"]:
                    self.mqtt.publish(f"magnum/pt100/{key}", value)
            
            # Alert on target voltage changes
            if "target_voltage" in data:
                old_target = self.last_pt100_data.get("target_voltage")
                new_target = data["target_voltage"]
                
                if old_target and abs(new_target - old_target) > 0.1:
                    alert = {
                        "ALERT": "PT100_TARGET_VOLTAGE_CHANGED",
                        "old": old_target,
                        "new": new_target,
                        "change": new_target - old_target,
                        "timestamp": timestamp,
                        "raw_packet": data.get("raw_packet")
                    }
                    print(json.dumps(alert))
                    
                    # Log to file
                    with open('/tmp/pt100_voltage_changes.log', 'a') as f:
                        f.write(json.dumps(alert) + '\n')
            
            self.last_pt100_data = data.copy()
    
    def send_pt100_poll(self):
        """Send PT100 poll during gap."""
        # Our working REMOTE_C0 query
        query = bytes.fromhex('00002892641e281600739b840050000000100000c0')
        self.ser.write(query)
        self.ser.flush()
        
        # Wait for response
        time.sleep(0.030)
        
        response = bytearray()
        while self.ser.in_waiting > 0:
            response.extend(self.ser.read(self.ser.in_waiting))
            time.sleep(0.003)
        
        if len(response) > 0:
            # Try to parse
            if len(response) == 16 and response[0] == 0xC1:
                data = self.parse_pt100_c1(bytes(response))
                if data:
                    data["raw_packet"] = response.hex()
                    self.publish_data(data)
            elif len(response) == 13 and response[0] == 0xC2:
                data = self.parse_pt100_c2(bytes(response))
                if data:
                    data["raw_packet"] = response.hex()
                    self.publish_data(data)
    
    def run(self):
        """Main loop: listen to bus, parse packets, inject PT100 polls."""
        self.connect_serial()
        self.connect_mqtt()
        
        print(json.dumps({"status": "running", "mission": "Monitor all Magnum devices + PT100"}), file=sys.stderr)
        
        buffer = bytearray()
        last_activity = time.time()
        pt100_poll_interval = 2.0  # Poll every 2 seconds during gaps
        last_pt100_poll = 0
        last_status = time.time()
        packet_count = 0
        
        try:
            while True:
                # Read from bus
                chunk = self.ser.read(100)
                
                if chunk:
                    buffer.extend(chunk)
                    last_activity = time.time()
                else:
                    # Timeout - packet boundary or gap
                    if len(buffer) > 0:
                        packet = bytes(buffer)
                        buffer.clear()
                        packet_count += 1
                        
                        # Parse and publish
                        if len(packet) == 21:
                            # Try inverter first (must end with 0x00 and have valid model)
                            data = self.parse_inverter_packet(packet)
                            if data:
                                self.publish_data(data)
                                print(json.dumps({"inverter": data}), file=sys.stderr)
                        elif len(packet) == 16 and packet[0] == 0xC1:
                            data = self.parse_pt100_c1(packet)
                            if data:
                                data["raw_packet"] = packet.hex()
                                self.publish_data(data)
                                print(json.dumps({"pt100_c1": data}), file=sys.stderr)
                        elif len(packet) == 13 and packet[0] == 0xC2:
                            data = self.parse_pt100_c2(packet)
                            if data:
                                data["raw_packet"] = packet.hex()
                                self.publish_data(data)
                                print(json.dumps({"pt100_c2": data}), file=sys.stderr)
                        else:
                            # Unknown packet
                            if len(packet) > 0:
                                print(json.dumps({"unknown_packet": packet.hex(), "len": len(packet), "start": f"0x{packet[0]:02X}"}), file=sys.stderr)
                    
                    # Check if we're in a gap (500ms+ since last activity)
                    gap_ms = (time.time() - last_activity) * 1000
                    time_since_pt100_poll = time.time() - last_pt100_poll
                    
                    if gap_ms >= 500 and time_since_pt100_poll >= pt100_poll_interval:
                        # We're in a gap, poll PT100
                        print(json.dumps({"action": "poll_pt100", "gap_ms": int(gap_ms)}), file=sys.stderr)
                        self.send_pt100_poll()
                        last_pt100_poll = time.time()
                        last_activity = time.time()  # Reset so we don't spam
                    
                    # Periodic status
                    if time.time() - last_status > 10:
                        print(json.dumps({"status": "alive", "packets": packet_count, "uptime_s": int(time.time() - last_status)}), file=sys.stderr)
                        last_status = time.time()
        
        except KeyboardInterrupt:
            print(json.dumps({"status": "stopped", "total_packets": packet_count}), file=sys.stderr)
        finally:
            if self.mqtt:
                self.mqtt.loop_stop()
            if self.ser:
                self.ser.close()


if __name__ == "__main__":
    import argparse
    
    parser = argparse.ArgumentParser(description='Unified Magnum/PT100 Bridge')
    parser.add_argument('--serial', default='/dev/ttyUSB0', help='Serial port')
    parser.add_argument('--mqtt-broker', default='192.168.1.235', help='MQTT broker')
    parser.add_argument('--mqtt-port', type=int, default=1883, help='MQTT port')
    
    args = parser.parse_args()
    
    bridge = UnifiedBridge(
        serial_port=args.serial,
        mqtt_broker=args.mqtt_broker,
        mqtt_port=args.mqtt_port
    )
    
    bridge.run()
