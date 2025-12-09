#!/usr/bin/env python3
"""
Magnum RS-485 Diagnostic Capture Tool

This script performs a detailed capture and analysis of the Magnum serial data stream
to diagnose timing, framing, and parsing issues.

- Captures for a specified duration.
- Uses a streaming buffer to correctly identify packet boundaries.
- Records high-resolution timestamps for all reads and calculates inter-message gaps.
- Logs every raw data chunk and the result of each parsing attempt.
- Calculates and reports on the decoding success rate.
- Includes a placeholder to inject a "magic bit" to solicit data from devices.
"""

import serial
import json
import sys
import time
import struct
from typing import Optional, Dict, Any, List

# --- Packet Definitions ---
PT_C1_MARKER = 0xC1
PT_C1_LEN = 16
INV_MARKER = 0x40
INV_LEN = 21

# --- Script Configuration ---
DEFAULT_DEVICE = '/dev/ttyUSB0'
BAUD_RATE = 19200
READ_TIMEOUT = 0.1  # How long to block for a read
BUFFER_SIZE = 1024  # Max bytes for our stream buffer

def parse_inverter_packet(packet: bytes) -> Optional[Dict[str, Any]]:
    """(Copied from magnum_serial_reader.py) Parse a Magnum INVERTER packet."""
    if len(packet) != INV_LEN or packet[0] != INV_MARKER:
        return None
    try:
        unpacked = struct.unpack('>BBhhBBBBBBBBBBBBhb', packet)
        vdc = unpacked[2] / 10.0
        adc = float(unpacked[3])
        return {
            'INV_vdc': round(vdc, 1),
            'INV_adc': float(adc),
            'INV_dc_power': round(vdc * adc, 1),
            'INV_VACout': float(unpacked[4]),
            'INV_fet': float(unpacked[11]),
            'INV_tfmr': float(unpacked[10]),
            'INV_mode_text': 'INVERT'
        }
    except Exception:
        return None

def parse_pt100_c1_packet(packet: bytes) -> Optional[Dict[str, Any]]:
    """(Copied from magnum_serial_reader.py) Parse PT100 C1 status packet."""
    if len(packet) != PT_C1_LEN or packet[0] != PT_C1_MARKER:
        return None
    try:
        unpacked = struct.unpack('>BBBBHhHBBBBBB', packet)
        return {
            'PT_address': unpacked[1] & 0x07,
            'PT_mode': unpacked[2] & 0x0F,
            'PT_battery': unpacked[4] / 10.0,
            'PT_battery_amps': unpacked[5] / 10.0,
            'PT_pv_voltage': unpacked[6] / 10.0,
        }
    except Exception:
        return None

class Stats:
    def __init__(self):
        self.reads = 0
        self.bytes_read = 0
        self.parse_attempts = 0
        self.inv_success = 0
        self.pt100_success = 0
        self.failures = 0

    def report(self):
        print("\n--- Decoding Report ---", file=sys.stderr)
        print(f"Total Reads: {self.reads}", file=sys.stderr)
        print(f"Total Bytes: {self.bytes_read}", file=sys.stderr)
        print(f"Parse Attempts: {self.parse_attempts}", file=sys.stderr)
        print(f"  - Inverter Success: {self.inv_success}", file=sys.stderr)
        print(f"  - PT100 Success:    {self.pt100_success}", file=sys.stderr)
        print(f"  - Failures:         {self.failures}", file=sys.stderr)
        success_rate = ((self.inv_success + self.pt100_success) / self.parse_attempts * 100) if self.parse_attempts > 0 else 0
        print(f"Success Rate: {success_rate:.1f}%", file=sys.stderr)

def run_capture(duration: int, device: str):
    """Main capture and analysis loop."""
    try:
        ser = serial.Serial(device, BAUD_RATE, timeout=READ_TIMEOUT)
    except serial.SerialException as e:
        print(f"FATAL: Could not open serial device '{device}'. Error: {e}", file=sys.stderr)
        sys.exit(1)

    buffer = bytearray()
    stats = Stats()
    last_read_time = time.monotonic()
    start_time = time.monotonic()

    print(f"--- Starting {duration}s capture on {device} at {time.time()} ---", file=sys.stderr)

    while time.monotonic() - start_time < duration:
        # ----------------------------------------------------------------------
        # TODO: MAGIC BIT INJECTION LOGIC
        # This is where we would write to the serial port.
        # Example: ser.write(bytes.fromhex('01 03 00 00 00 01 84 0A'))
        # We need to know WHAT to write and WHEN (e.g., on a timer, after a
        # specific packet is received, etc.)
        # ----------------------------------------------------------------------

        read_data = ser.read(256)
        
        if not read_data:
            continue

        current_time = time.monotonic()
        gap_ms = (current_time - last_read_time) * 1000
        last_read_time = current_time
        
        stats.reads += 1
        stats.bytes_read += len(read_data)
        buffer.extend(read_data)

        print(json.dumps({
            "event": "read",
            "timestamp": current_time,
            "gap_ms": round(gap_ms),
            "bytes": len(read_data),
            "raw_hex": read_data.hex()
        }))

        # Process the buffer to find packets
        consumed_bytes = 0
        while len(buffer) >= consumed_bytes + INV_LEN: # Min packet length
            # Find the next potential packet marker
            inv_pos = buffer.find(INV_MARKER, consumed_bytes)
            pt_pos = buffer.find(PT_C1_MARKER, consumed_bytes)

            # Determine which marker comes first, if any
            if inv_pos != -1 and (pt_pos == -1 or inv_pos < pt_pos):
                start_pos = inv_pos
                packet_type = 'inverter'
                packet_len = INV_LEN
            elif pt_pos != -1:
                start_pos = pt_pos
                packet_type = 'pt100'
                packet_len = PT_C1_LEN
            else:
                # No markers found in the rest of the buffer
                break

            # If there's data before the marker, it's unknown/junk
            if start_pos > consumed_bytes:
                junk = buffer[consumed_bytes:start_pos]
                print(json.dumps({
                    "event": "parse_result", "status": "UNKNOWN_DATA", "raw_hex": junk.hex()
                }))

            # Check if we have a full packet in the buffer
            if len(buffer) < start_pos + packet_len:
                # Not enough data for a full packet, wait for more
                consumed_bytes = start_pos # Discard junk, keep potential start
                break

            # We have a potential full packet, let's try to parse it
            packet_bytes = buffer[start_pos : start_pos + packet_len]
            stats.parse_attempts += 1
            
            if packet_type == 'inverter':
                decoded = parse_inverter_packet(packet_bytes)
                if decoded:
                    stats.inv_success += 1
                    status = "SUCCESS"
                else:
                    stats.failures += 1
                    status = "FAILURE"
                print(json.dumps({
                    "event": "parse_result", "status": status, "type": "inverter", "decoded": decoded
                }))

            elif packet_type == 'pt100':
                decoded = parse_pt100_c1_packet(packet_bytes)
                if decoded:
                    stats.pt100_success += 1
                    status = "SUCCESS"
                else:
                    stats.failures += 1
                    status = "FAILURE"
                print(json.dumps({
                    "event": "parse_result", "status": status, "type": "pt100", "decoded": decoded
                }))
            
            consumed_bytes = start_pos + packet_len

        # Trim consumed data from the buffer
        if consumed_bytes > 0:
            buffer = buffer[consumed_bytes:]

    ser.close()
    stats.report()
    print(f"--- Capture finished ---", file=sys.stderr)

if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="Magnum RS-485 Diagnostic Capture Tool")
    parser.add_argument('--duration', type=int, default=30, help='Capture duration in seconds.')
    parser.add_argument('--device', type=str, default=DEFAULT_DEVICE, help='Serial device path.')
    args = parser.parse_args()
    run_capture(args.duration, args.device)
