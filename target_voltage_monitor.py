#!/usr/bin/env python3
"""
Complete Magnum Bridge - Monitors PT100, Inverter, and publishes to MQTT.
Polls PT100s during 6-second gaps, passively listens for inverter packets.
"""

import serial
import time
import json
import sys
import struct
from datetime import datetime

# MQTT support (optional - works without it)
try:
    import paho.mqtt.client as mqtt
    MQTT_AVAILABLE = True
except ImportError:
    MQTT_AVAILABLE = False
    print(json.dumps({"warning": "paho-mqtt not installed, running without MQTT"}), file=sys.stderr)

class PT100Monitor:
    def __init__(self, port='/dev/ttyUSB0', baudrate=19200, mqtt_broker=None, mqtt_port=1883):
        self.port = port
        self.baudrate = baudrate
        self.ser = None
        self.last_target_voltages = {}  # Track voltage by controller
        self.last_inverter_data = None  # Track latest inverter readings
        self.mqtt_client = None
        self.mqtt_broker = mqtt_broker
        self.mqtt_port = mqtt_port
        
        # Setup MQTT if available and configured
        if MQTT_AVAILABLE and mqtt_broker:
            self.setup_mqtt()
    
    def setup_mqtt(self):
        """Setup MQTT connection for Home Assistant."""
        self.mqtt_client = mqtt.Client()
        self.mqtt_client.connect(self.mqtt_broker, self.mqtt_port, 60)
        self.mqtt_client.loop_start()
        
        # Publish discovery configs for Home Assistant
        
        # PT100 target voltage
        pt100_config = {
            "name": "PT100 Target Battery Voltage",
            "state_topic": "magnum/pt100/target_voltage",
            "unit_of_measurement": "V",
            "device_class": "voltage",
            "unique_id": "pt100_target_voltage",
            "device": {
                "identifiers": ["magnum_pt100"],
                "name": "Magnum PT100 Solar Charger",
                "manufacturer": "Magnum Energy"
            }
        }
        self.mqtt_client.publish(
            "homeassistant/sensor/magnum_pt100/target_voltage/config",
            json.dumps(pt100_config),
            retain=True
        )
        
        # Inverter sensors
        inv_sensors = {
            "vdc": ("Battery Voltage", "V", "voltage"),
            "adc": ("Battery Current", "A", "current"),
            "vac_out": ("AC Output Voltage", "V", "voltage"),
            "vac_in": ("AC Input Voltage", "V", "voltage"),
        }
        
        for key, (name, unit, device_class) in inv_sensors.items():
            config = {
                "name": f"Inverter {name}",
                "state_topic": f"magnum/inverter/{key}",
                "unit_of_measurement": unit,
                "device_class": device_class,
                "unique_id": f"magnum_inv_{key}",
                "device": {
                    "identifiers": ["magnum_inverter"],
                    "name": "Magnum Inverter",
                    "manufacturer": "Magnum Energy",
                    "model": "MS4024PAE"
                }
            }
            self.mqtt_client.publish(
                f"homeassistant/sensor/magnum_inv_{key}/config",
                json.dumps(config),
                retain=True
            )
        
        print(json.dumps({"mqtt": "connected", "broker": self.mqtt_broker}), file=sys.stderr)
    
    def publish_mqtt(self, voltage, raw_packet=None, changed=False):
        """Publish voltage reading to MQTT."""
        if not self.mqtt_client:
            return
        
        # Publish state
        self.mqtt_client.publish("magnum/pt100/target_voltage", f"{voltage:.1f}")
        
        # Publish detailed attributes
        attributes = {
            "voltage": voltage,
            "timestamp": datetime.now().isoformat(),
            "changed": changed
        }
        if raw_packet:
            attributes["raw_packet"] = raw_packet
        
        self.mqtt_client.publish(
            "magnum/pt100/target_voltage/attributes",
            json.dumps(attributes)
        )
        
    def open(self):
        self.ser = serial.Serial(
            port=self.port,
            baudrate=self.baudrate,
            bytesize=serial.EIGHTBITS,
            parity=serial.PARITY_NONE,
            stopbits=serial.STOPBITS_ONE,
            timeout=0.005
        )
        
    def close(self):
        if self.ser:
            self.ser.close()
    
    def parse_inverter_packet(self, packet):
        """Parse 21-byte inverter packet using pymagnum format."""
        if len(packet) != 21 or packet[-1] != 0x00:
            return None
        
        # Check for valid inverter model at byte 14
        model = packet[14]
        if model not in {0x6B}:  # MS4024PAE = 0x6B
            return None
        
        try:
            # Big-endian: BBhhBBBBBBBBBBBBhb
            unpacked = struct.unpack('>BBhhBBBBBBBBBBBBhb', packet)
            
            # Multiplier for 48V (model > 107)
            mult = 4
            
            return {
                "vdc": (unpacked[2] / 10.0) * mult,
                "adc": float(unpacked[3]),
                "vac_out": float(unpacked[4]),
                "vac_in": float(unpacked[5]),
            }
        except:
            return None
    
    def publish_inverter_data(self, data):
        """Publish inverter data to MQTT."""
        if not self.mqtt_client or not data:
            return
        
        for key, value in data.items():
            self.mqtt_client.publish(f"magnum/inverter/{key}", f"{value:.1f}")
    
    def wait_for_gap_start(self, threshold_ms=500):
        """
        Wait for a gap to START (detect when traffic stops).
        Also captures inverter packets while waiting.
        Returns immediately when we detect silence beginning.
        """
        buffer = bytearray()
        
        # First, wait for traffic (so we know when it stops)
        while True:
            chunk = self.ser.read(100)
            if chunk:
                buffer.extend(chunk)
                break
        
        # Now watch for the gap to start, parsing packets as they arrive
        last_rx = time.time()
        
        while True:
            chunk = self.ser.read(100)
            
            if chunk:
                # Still getting traffic
                buffer.extend(chunk)
                last_rx = time.time()
                
                # Try to extract and parse complete 21-byte packets from buffer
                while len(buffer) >= 21:
                    # Look for potential inverter packet (21 bytes ending in 0x00)
                    if buffer[20] == 0x00:
                        packet = bytes(buffer[:21])
                        buffer = buffer[21:]  # Remove from buffer
                        
                        # Try parsing as inverter
                        inv_data = self.parse_inverter_packet(packet)
                        if inv_data:
                            self.last_inverter_data = inv_data
                            self.publish_inverter_data(inv_data)
                    elif len(buffer) >= 22 and buffer[21] == 0x00:
                        # Might be 22-byte BMK query, skip it
                        buffer = buffer[22:]
                    else:
                        # Unknown packet, remove one byte and try again
                        buffer = buffer[1:]
            else:
                # Check if gap has started
                gap_ms = (time.time() - last_rx) * 1000
                
                if gap_ms >= threshold_ms:
                    # Gap detected! Return immediately
                    return True, gap_ms
    
    def send_pt100_c1_query(self):
        """
        Send REMOTE_C0 packet to request PT100 C1 status.
        Returns parsed target_battery_voltage or None.
        """
        # REMOTE_C0 packet (our working packet, not ARTR's)
        query = bytes.fromhex('00002892641e281600739b840050000000100000c0')
        
        # Send query
        self.ser.write(query)
        self.ser.flush()
        
        # Wait for response (give it 30ms)
        time.sleep(0.030)
        
        # Collect response
        response = bytearray()
        while self.ser.in_waiting > 0:
            response.extend(self.ser.read(self.ser.in_waiting))
            time.sleep(0.003)
        
        # Parse if it's a C1 packet (16 bytes, starts with 0xC1)
        if len(response) == 16 and response[0] == 0xC1:
            # Byte 8 contains target_battery_voltage  
            # Byte 4 is battery voltage
            # Formula: byte / 10 * multiplier (2 for 48V system)
            raw_target = response[8]
            raw_battery = response[4]
            multiplier = 2  # 48V system
            
            target_voltage = (raw_target / 10.0) * multiplier
            battery_voltage = (raw_battery / 10.0) * multiplier
            
            return {
                'success': True,
                'type': 'PT100_C1',
                'raw_target_byte': raw_target,
                'raw_battery_byte': raw_battery,
                'target_battery_voltage': target_voltage,
                'actual_battery_voltage': battery_voltage,
                'battery_amps': (response[5] / 10.0) * multiplier,
                'pv_voltage': (response[6] / 10.0) * multiplier,
                'charge_time': response[7] / 10.0,
                'full_packet': response.hex()
            }
        elif len(response) == 13 and response[0] == 0xC2:
            # C2 config packet - target voltage in bytes 2-3 (little-endian, 0.1V units)
            target_raw = response[2] | (response[3] << 8)
            target_voltage = (target_raw / 10.0) * 2  # 48V multiplier
            return {
                'success': True,
                'type': 'PT100_C2',
                'target_battery_voltage': target_voltage,
                'full_packet': response.hex()
            }
        elif len(response) > 0:
            return {
                'success': False,
                'error': 'unexpected_packet',
                'length': len(response),
                'data': response.hex()
            }
        else:
            return {
                'success': False,
                'error': 'no_response'
            }
    
    def poll_cycle(self):
        """
        Execute one polling cycle:
        1. Wait for 6-second gap
        2. Poll PT100s for target voltage
        3. Log any changes
        """
        # Wait for gap to START (not end) - catches us early in the 6-second window
        in_gap, gap_ms = self.wait_for_gap_start(threshold_ms=500)
        
        # We're now ~500ms into the 6-second silence - perfect timing!
        # No need for safety delay - we're already past any transients
        
        timestamp = datetime.now().isoformat()
        
        # We're in the gap! Poll quickly
        results = []
        
        # Try up to 3 polls (we have ~5 seconds available)
        for attempt in range(3):
            result = self.send_pt100_c1_query()
            result['timestamp'] = timestamp
            result['attempt'] = attempt + 1
            results.append(result)
            
            # Small delay between attempts
            time.sleep(0.020)
        
        # Check for valid target voltages
        for i, result in enumerate(results):
            if result['success'] and 'target_battery_voltage' in result:
                voltage = result['target_battery_voltage']
                controller = f"PT100_{i+1}"
                
                # Check if voltage changed
                voltage_changed = False
                if controller in self.last_target_voltages:
                    old_voltage = self.last_target_voltages[controller]
                    if abs(voltage - old_voltage) > 0.1:
                        voltage_changed = True
                        # Log the change with full details
                        change_log = {
                            'ALERT': 'TARGET_VOLTAGE_CHANGED',
                            'controller': controller,
                            'old_voltage': old_voltage,
                            'new_voltage': voltage,
                            'change': voltage - old_voltage,
                            'timestamp': timestamp,
                            'raw_packet': result.get('full_packet'),
                            'packet_type': result.get('type')
                        }
                        print(json.dumps(change_log))
                        
                        # Also log to file
                        with open('/tmp/pt100_voltage_changes.log', 'a') as f:
                            f.write(json.dumps(change_log) + '\n')
                
                self.last_target_voltages[controller] = voltage
                
                # Publish to MQTT
                self.publish_mqtt(voltage, result.get('full_packet'), voltage_changed)
        
        return {
            'timestamp': timestamp,
            'gap_ms': gap_ms,
            'results': results
        }


def main():
    import argparse
    
    parser = argparse.ArgumentParser(description='Monitor PT100 target voltage')
    parser.add_argument('port', nargs='?', default='/dev/ttyUSB0', help='Serial port')
    parser.add_argument('--mqtt-broker', default='192.168.1.235', help='MQTT broker address')
    parser.add_argument('--mqtt-port', type=int, default=1883, help='MQTT broker port')
    parser.add_argument('--no-mqtt', action='store_true', help='Disable MQTT publishing')
    
    args = parser.parse_args()
    
    mqtt_broker = None if args.no_mqtt else args.mqtt_broker
    
    print(json.dumps({
        'status': 'starting',
        'device': args.port,
        'mqtt_broker': mqtt_broker,
        'mqtt_enabled': not args.no_mqtt,
        'mission': 'Monitor PT100 target_battery_voltage for overnight changes'
    }))
    
    monitor = PT100Monitor(args.port, mqtt_broker=mqtt_broker, mqtt_port=args.mqtt_port)
    monitor.open()
    
    try:
        cycle = 0
        while True:
            cycle_data = monitor.poll_cycle()
            cycle_data['cycle'] = cycle
            
            # Print summary
            voltages = []
            for r in cycle_data['results']:
                if r['success'] and 'target_battery_voltage' in r:
                    voltages.append(f"{r['target_battery_voltage']:.1f}V")
            
            print(json.dumps({
                'cycle': cycle,
                'timestamp': cycle_data['timestamp'],
                'gap_ms': cycle_data['gap_ms'],
                'target_voltages': voltages,
                'full_data': cycle_data['results']
            }))
            
            cycle += 1
    
    except KeyboardInterrupt:
        print(json.dumps({'status': 'stopped', 'total_cycles': cycle}))
    finally:
        monitor.close()


if __name__ == "__main__":
    main()
