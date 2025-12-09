#!/usr/bin/env python3
"""
PT-100 Polling Test - Inject REMOTE_C0 packets to wake up PT-100

This script attempts to poll the PT-100 by sending REMOTE_C0 packets
between inverter transmissions. EXPERIMENTAL - may disrupt network.
"""

import serial
import time
import struct
from typing import Optional, List, Tuple

# Packet type constants
PT_C1 = 0xC1  # PT100 status packet (16 bytes)
PT_C2 = 0xC2  # PT100 config packet (13 bytes)
PT_C3 = 0xC3  # PT100 daily stats (14 bytes)
INV_MODE_INVERT = 0x40

# REMOTE_C0 packet format (from pymagnum)
# default_remote = 'BBBBBbBBBBBBBB' (14 bytes) + '7B' (7 bytes) = 21 bytes total
# Last byte is 0xC0 to identify as PT-100 poll packet
# Format: 14 header bytes + 6 data bytes + 0xC0 end marker

def create_remote_c0_packet() -> bytes:
    """Create a REMOTE_C0 packet to poll PT-100.
    
    Using REAL packet captured from ME-ARTR on the bus:
    00 00 28 92 64 1E 28 16 00 73 9B 84 00 50 00 00 00 10 00 00 C0
    
    This is an actual working REMOTE_C0 packet that the ME-ARTR sends.
    If PT-100 responds to anything, it should respond to this.
    """
    # Use the exact packet we captured from the bus
    packet = bytes.fromhex('00002892641e281600739b840050000000100000c0')
    
    return packet


def collect_packets(ser: serial.Serial, duration_sec: float = 5.0) -> List[bytes]:
    """Collect raw packets using pymagnum's 5ms timeout method."""
    packets = []
    buffer = bytearray()
    end_time = time.time() + duration_sec
    
    while time.time() < end_time:
        chunk = ser.read(ser.in_waiting or 1)
        if chunk:
            buffer.extend(chunk)
            continue
        
        # No data received - 5ms timeout means gap between packets
        if len(buffer) > 0:
            packets.append(bytes(buffer))
            buffer.clear()
    
    # Catch any remaining data
    if len(buffer) > 0:
        packets.append(bytes(buffer))
    
    return packets


def identify_packet(packet: bytes) -> str:
    """Identify packet type by length and first byte."""
    packet_len = len(packet)
    
    # Truncate overlong packets (like pymagnum does)
    if packet_len == 22:
        packet = packet[:21]
        packet_len = 21
    elif packet_len == 17:
        packet = packet[:16]
        packet_len = 16
    
    if packet_len == 0:
        return "EMPTY"
    
    first_byte = packet[0]
    
    if packet_len == 21:
        if first_byte == INV_MODE_INVERT:
            return "INVERTER"
        elif packet[-1] == 0xC0:
            return "REMOTE_C0 (PT-100 poll)"
        else:
            return f"REMOTE (ends 0x{packet[-1]:02X})"
    
    elif packet_len == 16 and first_byte == PT_C1:
        return "PT100_C1 (STATUS)"
    elif packet_len == 13 and first_byte == PT_C2:
        return "PT100_C2 (CONFIG)"
    elif packet_len == 14 and first_byte == PT_C3:
        return "PT100_C3 (DAILY)"
    
    return f"UNKNOWN ({packet_len}b, starts 0x{first_byte:02X})"


def test_polling(port: str = "/dev/ttyUSB0", cycles: int = 5, verbose: bool = False):
    """Test PT-100 polling by injecting REMOTE_C0 packets."""
    
    print(f"=== PT-100 Polling Test ===")
    print(f"Port: {port}")
    print(f"Cycles: {cycles}")
    print(f"Strategy: Listen → Inject REMOTE_C0 → Wait for PT-100 response")
    print()
    
    # Create poll packet once
    poll_packet = create_remote_c0_packet()
    print(f"Poll packet created: {len(poll_packet)} bytes, ends with 0x{poll_packet[-1]:02X}")
    print(f"Hex: {poll_packet.hex()}")
    print()
    
    try:
        ser = serial.Serial(
            port=port,
            baudrate=19200,
            bytesize=serial.EIGHTBITS,
            parity=serial.PARITY_NONE,
            stopbits=serial.STOPBITS_ONE,
            timeout=0.005,  # 5ms timeout (pymagnum method)
            exclusive=True
        )
        
        print(f"✓ Serial port opened: {ser.name}")
        print()
        
        for cycle in range(1, cycles + 1):
            print(f"--- Cycle {cycle}/{cycles} ---")
            
            # Step 1: Listen for existing traffic (3 seconds)
            print("  Listening for 3 seconds...")
            packets = collect_packets(ser, duration_sec=3.0)
            
            inv_count = 0
            pt100_count = 0
            remote_c0_count = 0
            packet_types = {}
            
            for pkt in packets:
                pkt_type = identify_packet(pkt)
                packet_types[pkt_type] = packet_types.get(pkt_type, 0) + 1
                
                if "INVERTER" in pkt_type:
                    inv_count += 1
                elif "PT100" in pkt_type:
                    pt100_count += 1
                    print(f"  🔋 {pkt_type} detected! Hex: {pkt.hex()}")
                elif "REMOTE_C0" in pkt_type:
                    remote_c0_count += 1
            
            print(f"  Found: {inv_count} INV, {remote_c0_count} REMOTE_C0, {pt100_count} PT-100, {len(packets)} total packets")
            
            # Show packet type breakdown
            if verbose and packet_types:
                print(f"  Packet breakdown:")
                for ptype, count in sorted(packet_types.items()):
                    print(f"    {ptype}: {count}")
            
            # Show first few packets in detail
            if packets and verbose:
                print(f"  First 3 packets:")
                for i, pkt in enumerate(packets[:3]):
                    ptype = identify_packet(pkt)
                    print(f"    [{i+1}] {len(pkt)}b {ptype}: {pkt.hex()[:40]}...")
            
            # Step 2: Inject poll packet
            print("  Injecting REMOTE_C0 poll packet...")
            ser.write(poll_packet)
            ser.flush()
            time.sleep(0.010)  # Wait 10ms for transmission
            
            # Step 3: Listen for response (2 seconds)
            print("  Listening for PT-100 response...")
            response_packets = collect_packets(ser, duration_sec=2.0)
            
            pt100_response = False
            for pkt in response_packets:
                pkt_type = identify_packet(pkt)
                if "PT100" in pkt_type:
                    pt100_response = True
                    print(f"  ✅ {pkt_type} response! Hex: {pkt.hex()}")
            
            if not pt100_response:
                print(f"  ❌ No PT-100 response (collected {len(response_packets)} packets)")
                
                # Show what we DID receive
                if verbose and response_packets:
                    print(f"  Post-injection packets:")
                    response_types = {}
                    for pkt in response_packets:
                        ptype = identify_packet(pkt)
                        response_types[ptype] = response_types.get(ptype, 0) + 1
                    for ptype, count in sorted(response_types.items()):
                        print(f"    {ptype}: {count}")
            
            print()
            time.sleep(0.5)  # Brief pause between cycles
        
        ser.close()
        print("✓ Test complete - serial port closed")
        
    except serial.SerialException as e:
        print(f"❌ Serial error: {e}")
    except Exception as e:
        print(f"❌ Error: {e}")
        import traceback
        traceback.print_exc()


if __name__ == '__main__':
    import sys
    
    port = "/dev/ttyUSB0"
    cycles = 5
    verbose = False
    
    if len(sys.argv) > 1:
        if sys.argv[1] == '-v' or sys.argv[1] == '--verbose':
            verbose = True
            if len(sys.argv) > 2:
                port = sys.argv[2]
            if len(sys.argv) > 3:
                cycles = int(sys.argv[3])
        else:
            port = sys.argv[1]
            if len(sys.argv) > 2:
                cycles = int(sys.argv[2])
            if len(sys.argv) > 3 and (sys.argv[3] == '-v' or sys.argv[3] == '--verbose'):
                verbose = True
    
    print("⚠️  WARNING: This test injects packets onto the RS-485 bus")
    print("⚠️  It may interfere with normal network operation")
    if verbose:
        print("📊 VERBOSE MODE: Showing detailed packet analysis")
    print()
    
    try:
        test_polling(port, cycles, verbose)
    except KeyboardInterrupt:
        print("\n\n⛔ Test interrupted by user")
        sys.exit(0)
