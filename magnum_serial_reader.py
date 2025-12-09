#!/usr/bin/python3
"""
Direct Magnum RS-485 reader - replacement for magdump.
Reads raw packets and outputs JSON in magdump --allinone format.
NOW WITH PT100 SUPPORT!
"""

import serial
import json
import sys
import time
import struct
from typing import Optional, Dict, Any, List

# Force unbuffered output for subprocess compatibility
import io
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, line_buffering=True)

# Magnum packet types (from pymagnum)
PT_C1 = 0xC1  # PT100 status packet (16 bytes)
PT_C2 = 0xC2  # PT100 config packet (13 bytes)
PT_C3 = 0xC3  # PT100 daily stats (14 bytes)
INV_MODE_INVERT = 0x40

def parse_inverter_packet(data: bytes) -> Optional[Dict[str, Any]]:
    """Parse a Magnum INVERTER packet (21 bytes).
    
    Packet structure from pymagnum: 21 bytes, no separate marker.
    The first byte (0x40 typically) is the MODE, not a packet type marker.
    
    Struct format: '>BBhhBBBBBBBBBBBBhb'
    Indices: [0]=mode (0x40=INVERT), [1]=fault, [2]=vdc, [3]=adc,
             [4]=VACout, [5]=VACin, [6]=invled, [7]=chgled, [8]=revision,
             [9]=bat, [10]=tfmr, [11]=fet, [12]=model, [13]=stackmode,
             [14]=AACin, [15]=AACout, [16]=Hz
    
    Verified with pymagnum test data:
    - Sample: 400000F60016... → 24.6V, 22A, 51°C tfmr, 36°C fet ✓
    - Real: 4000020b0010... → 52.3V, 16A, 38°C tfmr, 30°C fet ✓
    """
    try:
        # Look for mode byte 0x40 (INVERT) anywhere in first 4 bytes
        # This identifies the start of an INVERTER packet
        start_idx = -1
        for i in range(min(4, len(data))):
            if data[i] == INV_MODE_INVERT:
                start_idx = i
                break
        
        if start_idx == -1 or len(data) < start_idx + 21:
            return None
        
        # Extract exactly 21 bytes (0x40 is byte 0 of the packet, not a prefix)
        packet = data[start_idx:start_idx + 21]
        
        # Unpack using pymagnum's format (big-endian)
        # B=unsigned byte, h=signed short (2 bytes), b=signed byte
        unpacked = struct.unpack('>BBhhBBBBBBBBBBBBhb', packet)
        
        # Extract values using correct indices from pymagnum
        vdc = unpacked[2] / 10.0          # Index 2: DC voltage
        adc = float(unpacked[3])          # Index 3: DC amps
        vac_out = float(unpacked[4])      # Index 4: AC output voltage
        vac_in = float(unpacked[5])       # Index 5: AC input voltage
        tfmr_temp = float(unpacked[10])   # Index 10: transformer temp
        fet_temp = float(unpacked[11])    # Index 11: FET temp
        aac_in = float(unpacked[14])      # Index 14: AC input amps
        aac_out = float(unpacked[15])     # Index 15: AC output amps
        hz = float(unpacked[16])          # Index 16: frequency
        
        # Calculate power (watts)
        dc_power = round(vdc * adc, 1)
        ac_out_power = round(vac_out * aac_out, 1)
        ac_in_power = round(vac_in * aac_in, 1)
        
        return {
            'INV_vdc': round(vdc, 1),
            'INV_adc': float(adc),
            'INV_dc_power': dc_power,
            'INV_VACout': float(vac_out),
            'INV_VACin': float(vac_in),
            'INV_AACout': float(aac_out),
            'INV_AACin': float(aac_in),
            'INV_ac_out_power': ac_out_power,
            'INV_ac_in_power': ac_in_power,
            'INV_Hz': float(hz),
            'INV_fet': float(fet_temp),
            'INV_tfmr': float(tfmr_temp),
            'INV_mode_text': 'INVERT'
        }
    except Exception as e:
        return None


def parse_pt100_c1_packet(packet: bytes) -> Optional[Dict[str, Any]]:
    """Parse PT100 C1 status packet (16 bytes).
    
    From pt100device.py - main status packet sent most frequently.
    Format: '>BBBBHhHBBBBBB' (big-endian)
    
    Indices: [0]=0xC1, [1]=address (lower 3 bits), [2]=mode/regulation,
             [3]=fault byte, [4]=battery*10, [5]=battery_amps*10 (signed),
             [6]=pv_voltage*10, [7]=charge_time*10, [8]=target_voltage*10,
             [9]=relay/alarm/fan/day, [10]=battery_temp, [11]=inductor_temp,
             [12]=fet_temp
    """
    try:
        if len(packet) != 16 or packet[0] != PT_C1:
            return None
        
        unpacked = struct.unpack('>BBBBHhHBBBBBB', packet)
        
        # Parse byte 2 - lower 4 bits = mode, upper 4 bits = regulation
        mode = unpacked[2] & 0x0F
        regulation = (unpacked[2] >> 4) & 0x0F
        
        # Parse byte 3 - upper 5 bits = fault
        fault = unpacked[3] >> 3
        
        # Parse byte 9 - packed flags
        relay_state = unpacked[9] & 0x01
        alarm_state = (unpacked[9] >> 1) & 0x01
        fan_on = (unpacked[9] >> 3) & 0x01
        day = (unpacked[9] >> 4) & 0x01
        
        # Parse temperatures
        battery_temp = float(unpacked[10]) if unpacked[10] not in [0x97, 0x98] else None
        
        # Mode text mapping
        mode_text = {1: "Float", 2: "Bulk", 3: "Absorb", 4: "EQ"}.get(mode, "Unknown")
        
        # Regulation text mapping
        regulation_text = {
            0: "Off", 1: "Voltage", 2: "Current", 3: "Temperature",
            4: "Hardware", 15: "MPPT"
        }.get(regulation, "Unknown")
        
        # Fault text mapping
        fault_text = {
            0: "No Fault", 1: "Input breaker", 2: "OPS", 3: "PV High",
            4: "Battery High", 5: "BTS Shorted", 6: "FET Overtemp",
            7: "Battery Overtemp", 8: "Over Current", 9: "Internal Phase",
            10: "Open BTS", 11: "Internal 1", 12: "GFP", 13: "ARC",
            14: "NTC", 15: "HW overtemp", 16: "Overtemp", 17: "USB",
            20: "Stack", 21: "Stack warning", 22: "Stack DIP", 23: "Stack DT"
        }.get(fault, "Unknown")
        
        return {
            'PT_address': unpacked[1] & 0x07,
            'PT_mode': mode,
            'PT_mode_text': mode_text,
            'PT_regulation': regulation,
            'PT_regulation_text': regulation_text,
            'PT_fault': fault,
            'PT_fault_text': fault_text,
            'PT_battery': unpacked[4] / 10.0,
            'PT_battery_amps': unpacked[5] / 10.0,
            'PT_pv_voltage': unpacked[6] / 10.0,
            'PT_charge_time': unpacked[7] / 10.0,
            'PT_target_battery_voltage': unpacked[8] / 10.0,
            'PT_relay_state': relay_state,
            'PT_alarm_state': alarm_state,
            'PT_fan_on': fan_on,
            'PT_day': day,
            'PT_battery_temperature': battery_temp,
            'PT_temp_inductor': float(unpacked[11]),
            'PT_temp_fet': float(unpacked[12])
        }
    except Exception as e:
        return None


def poll_pt100(ser: serial.Serial):
    """Send the polling command to the PT100."""
    # This is the "magic bit" to request the C1 packet from the PT100
    poll_command = bytes([0x80, 0x81, 0xC1, 0x05])
    try:
        ser.write(poll_command)
        print(f"--- Sent PT100 poll command: {poll_command.hex()} ---", file=sys.stderr)
    except serial.SerialException as e:
        print(json.dumps({"source": "MAGNUM_SERIAL", "event": "error", "message": f"Failed to send poll command: {e}"}))


def main():
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument('--device', default='/dev/ttyUSB0', help='Serial device path')
    parser.add_argument('--interval', type=int, default=5, help='Output interval in seconds')
    parser.add_argument('--capture-duration', type=int, default=0, help='Capture data for this many seconds and then exit. Default is 0 (run forever).')
    args = parser.parse_args()

    try:
        ser = serial.Serial(args.device, 19200, timeout=1)
    except serial.SerialException as e:
        print(json.dumps({"source": "MAGNUM_SERIAL", "event": "error", "message": str(e)}))
        sys.exit(1)

    start_time = time.time()
    last_read_time = start_time
    last_poll_time = 0
    all_data = {}
    
    print(f"--- Starting Magnum Data Capture on {args.device} for {args.capture_duration or 'infinite'} seconds ---", file=sys.stderr)

    while True:
        current_time = time.time()
        if args.capture_duration > 0 and current_time - start_time > args.capture_duration:
            print(f"--- Capture complete after {args.capture_duration} seconds ---", file=sys.stderr)
            break
            
        try:
            # Read a chunk of data
            read_ts = time.time()
            data = ser.read(128)

            if data:
                last_read_time = current_time
                # We have data, let's try to parse it
                parsed_data = None
                
                # Try parsing as PT100 first
                if data.startswith(b'\xc1'):
                    parsed_data = parse_pt100_c1_packet(data)
                    if parsed_data:
                        parsed_data['packet_type'] = 'PT100_C1'
                        parsed_data['timestamp'] = read_ts

                # If not PT100, try parsing as Inverter
                if not parsed_data:
                    parsed_data = parse_inverter_packet(data)
                    if parsed_data:
                        parsed_data['packet_type'] = 'INVERTER'
                        parsed_data['timestamp'] = read_ts

                # If still nothing, check for unknown remote data
                if not parsed_data and len(data) > 4:
                    # Heuristic: if it's not a C1 and not a 40, it might be remote
                    if data[0] != 0x40:
                         parsed_data = {
                                'packet_type': 'REMOTE_UNKNOWN',
                                'raw_hex': data.hex(),
                                'timestamp': read_ts,
                         }

                if parsed_data:
                    all_data.update(parsed_data)
                    print(json.dumps({"source": "MAGNUM_SERIAL", "type": "data", "data": parsed_data}))

            # Polling logic
            time_since_last_read = current_time - last_read_time
            time_since_last_poll = current_time - last_poll_time

            # Condition: If the bus has been quiet for >2s and we haven't polled in the last 5 seconds
            if time_since_last_read > 2 and time_since_last_poll > 5:
                poll_pt100(ser)
                last_poll_time = current_time

        except Exception as e:
            print(json.dumps({"source": "MAGNUM_SERIAL", "event": "error", "message": str(e)}))
            time.sleep(1)


if __name__ == '__main__':
    main()
