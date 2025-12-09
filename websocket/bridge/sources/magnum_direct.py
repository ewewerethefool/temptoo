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
        # Look for mode byte 0x40 (INVERT) anywhere in the data
        start_idx = -1
        try:
            start_idx = data.index(INV_MODE_INVERT)
        except ValueError:
            return None # 0x40 not found
        
        if len(data) < start_idx + 21:
            return None # Not enough data for a full packet
        
        # Extract exactly 21 bytes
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


def parse_pt100_c1_packet(data: bytes) -> Optional[Dict[str, Any]]:
    """Parse PT100 C1 status packet (16 bytes)."""
    try:
        # Find the start of the C1 packet
        start_idx = -1
        try:
            start_idx = data.index(PT_C1)
        except ValueError:
            return None # 0xC1 not found

        if len(data) < start_idx + 16:
            return None # Not enough data
            
        packet = data[start_idx : start_idx + 16]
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


def parse_pt100_c2_packet(data: bytes) -> Optional[Dict[str, Any]]:
    """Parse PT100 C2 config packet (13 bytes)."""
    try:
        # Find the start of the C2 packet
        start_idx = -1
        try:
            start_idx = data.index(PT_C2)
        except ValueError:
            return None # 0xC2 not found
        
        if len(data) < start_idx + 13:
            return None # Not enough data

        packet = data[start_idx : start_idx + 13]
        unpacked = struct.unpack('>BBHHBBBBBBB', packet)
        
        # Parse byte 5 - stacker info in upper 6 bits, nominal voltage in lower 2
        stacker_info = unpacked[5] >> 2
        voltage_code = unpacked[5] & 0x03
        nominal_battery_voltage = 12.0 if voltage_code == 0 else float(voltage_code * 24.0)
        
        return {
            'PT_lifetime_kwhrs': unpacked[2] * 10,
            'PT_resettable_kwhrs': unpacked[3] / 10.0,
            'PT_ground_fault_current': unpacked[4],
            'PT_nominal_battery_voltage': nominal_battery_voltage,
            'PT_stacker_info': stacker_info,
            'PT_dip_switches': format(unpacked[6], '08b'),
            'PT_revision': str(unpacked[7] / 10),
            'PT_model': 100,  # PT-100
            'PT_output_current_rating': unpacked[8],
            'PT_input_voltage_rating': unpacked[9] * 10
        }
    except Exception as e:
        return None


def collect_packets(ser: serial.Serial, timeout_sec: float = 300.0, poll_pt100: bool = False) -> List[bytes]:
    """Collect packets from the serial port.
    
    Uses serial timeout to detect inter-packet gaps.
    If poll_pt100 is True, it sends a poll command when the bus is idle for >1s.
    
    Args:
        ser: Open serial port with a short timeout (e.g., 0.005s).
        timeout_sec: Max time to spend collecting.
        poll_pt100: If True, send PT-100 poll during idle periods.
    
    Returns:
        List of packet byte arrays collected during the listen duration.
    """
    ser.reset_input_buffer()
    
    packets = []
    packet = bytearray()
    start_time = time.time()
    last_data_time = time.time()
    
    # Define the PT-100 poll packet
    poll_cmd = bytes.fromhex('00002892641e281600739b840050000000080000c1')

    while (time.time() - start_time) < timeout_sec:
        # Check for idle time and poll if necessary
        if poll_pt100 and (time.time() - last_data_time) > 1.0:
            print(f"🔵 Bus idle for >1s. Sending PT-100 POLL: {poll_cmd.hex()}", flush=True)
            ser.write(poll_cmd)
            ser.flush()
            # Reset timer to prevent rapid-fire polling
            last_data_time = time.time()
            # Give PT-100 time to respond
            time.sleep(0.200)

        # Read available data
        readbytes = ser.read(ser.in_waiting or 1)
        
        if readbytes:
            packet += readbytes
            last_data_time = time.time() # Update time of last data
        elif len(packet) > 0:
            # No data read and buffer has content, so packet is complete
            packets.append(bytes(packet))
            packet = bytearray()
    
    # Add any remaining data as a final packet
    if len(packet) > 0:
        packets.append(bytes(packet))
    
    return packets


def send_pt100_poll(ser: serial.Serial) -> None:
    """DEPRECATED - Polling is now handled inside collect_packets."""
    print("WARNING: send_pt100_poll is deprecated.")
    pass


def main():
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument('--device', default='/dev/ttyUSB0', help='Serial device path')
    parser.add_argument('--interval', type=int, default=5, help='Output interval in seconds')
    parser.add_argument('--listen-duration', type=int, default=300, help='How long to listen per cycle (seconds, default 300 = 5 min)')
    parser.add_argument('--allinone', action='store_true', help='Compatibility flag (ignored)')
    parser.add_argument('device_pos', nargs='?', help='Device (positional, deprecated)')
    parser.add_argument('interval_pos', type=int, nargs='?', help='Interval (positional, deprecated)')
    
    args = parser.parse_args()
    
    # Support both positional and named args
    device = args.device_pos if args.device_pos else args.device
    interval = args.interval_pos if args.interval_pos else args.interval
    listen_duration = args.listen_duration
    
    # Output ready status IMMEDIATELY before anything else (so bridge's first readline() succeeds)
    print(json.dumps({"status": "starting"}), flush=True)
    
    # Open serial port (no stderr output - bridge doesn't read it and pipe blocks)
    ser = serial.Serial(device, 19200, timeout=0.005)
    
    # Output ready status now that serial is open
    print(json.dumps({
        "status": "ready",
        "device": device,
        "listen_duration_sec": listen_duration,
        "output_interval_sec": interval
    }), flush=True)
    
    cycle_count = 0
    
    while True:
        cycle_start = time.time()
        
        # Collect packets continuously - PASSIVE LISTENING ONLY (no PT-100 polling)
        print(json.dumps({
            "status": "listening",
            "cycle": cycle_count,
            "duration_sec": listen_duration,
            "message": f"Collecting packets for {listen_duration} seconds..."
        }), flush=True)
        
        try:
            packets = collect_packets(ser, timeout_sec=listen_duration, poll_pt100=True)
        except ConnectionError as e:
            print(json.dumps({
                "status": "error",
                "message": str(e),
                "cycle": cycle_count
            }), flush=True)
            time.sleep(5)
            continue
        
        # Parse all packets and accumulate data
        inverter_data = None
        pt100_c1_data = None
        pt100_c2_data = None
        pt100_c1_count = 0
        pt100_c2_count = 0
        pt100_c3_count = 0
        inv_count = 0
        other_count = 0
        packet_length_counts = {}
        
        for packet in packets:
            packet_len = len(packet)
            
            # Track packet lengths for debugging
            packet_length_counts[packet_len] = packet_length_counts.get(packet_len, 0) + 1
            
            # LOG ALL PACKETS to monitor PT-100 traffic
            print(f"📦 RX {packet_len}B: {packet.hex()}", flush=True)
            
            # More robust parsing: try all parsers on each packet
            parsed = parse_inverter_packet(packet)
            if parsed:
                inverter_data = parsed
                inv_count += 1
                continue

            parsed = parse_pt100_c1_packet(packet)
            if parsed:
                pt100_c1_data = parsed
                pt100_c1_count += 1
                continue

            parsed = parse_pt100_c2_packet(packet)
            if parsed:
                pt100_c2_data = parsed
                pt100_c2_count += 1
                continue

            # If no parser matched, count it as "other"
            other_count += 1

        
        # Merge all collected data (use most recent of each type)
        output_data = {}
        if inverter_data:
            output_data.update(inverter_data)
        if pt100_c1_data:
            output_data.update(pt100_c1_data)
        if pt100_c2_data:
            output_data.update(pt100_c2_data)
        
        # Add metadata about collection
        collection_time = time.time() - cycle_start
        output_data['_cycle'] = cycle_count
        output_data['_packets_collected'] = len(packets)
        output_data['_collection_time_sec'] = round(collection_time, 1)
        output_data['_inv_packets_found'] = inv_count
        output_data['_pt100_c1_packets_found'] = pt100_c1_count
        output_data['_pt100_c2_packets_found'] = pt100_c2_count
        output_data['_pt100_c3_packets_found'] = pt100_c3_count
        output_data['_other_packets'] = other_count
        output_data['_packet_lengths'] = packet_length_counts
        
        # ALERT: Log PT-100 detection to stderr (visible in journalctl)
        total_pt100 = pt100_c1_count + pt100_c2_count + pt100_c3_count
        if total_pt100 > 0:
            print(f"🔋 PT-100 DETECTED! Cycle {cycle_count}: "
                  f"C1={pt100_c1_count}, C2={pt100_c2_count}, C3={pt100_c3_count} "
                  f"packets found in {len(packets)} total packets", flush=True)
            if pt100_c1_data:
                print(f"   PT-100 Status: {pt100_c1_data.get('PT_battery_volts', 'N/A')}V, "
                      f"{pt100_c1_data.get('PT_battery_amps', 'N/A')}A, "
                      f"FET {pt100_c1_data.get('PT_fet_temp', 'N/A')}°C", flush=True)
        
        # Always output results (even if no PT100 data)
        print(json.dumps(output_data), flush=True)
        
        cycle_count += 1
        
        # Brief pause before next collection cycle
        time.sleep(1.0)


if __name__ == '__main__':
    try:
        main()
    except KeyboardInterrupt:
        print("\nStopped")
        sys.exit(0)
    except Exception as e:
        print(f"Error: {e}")
        sys.exit(1)