#!/usr/bin/env python3
"""
Magnum Bus Inspector - Just listen and report everything we see

No injection, just pure observation to understand what's happening.
"""

import serial
import time
from typing import List

# Packet type constants
PT_C1 = 0xC1
PT_C2 = 0xC2
PT_C3 = 0xC3
INV_MODE_INVERT = 0x40


def collect_packets(ser: serial.Serial, duration_sec: float = 10.0) -> List[bytes]:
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
    
    if packet_len == 0:
        return "EMPTY"
    
    first_byte = packet[0]
    last_byte = packet[-1] if packet_len > 0 else 0
    
    # Check for common packet types
    if packet_len == 21 or packet_len == 22:
        if first_byte == INV_MODE_INVERT:
            return f"INVERTER ({packet_len}b)"
        elif last_byte == 0xC0:
            return f"REMOTE_C0-PT100poll ({packet_len}b)"
        elif last_byte >= 0xA0 and last_byte <= 0xA4:
            return f"REMOTE_A{last_byte-0xA0} ({packet_len}b)"
        elif last_byte == 0x80:
            return f"REMOTE_80 ({packet_len}b)"
        elif last_byte == 0x00:
            return f"REMOTE_00 ({packet_len}b)"
        else:
            return f"REMOTE? (ends 0x{last_byte:02X}, {packet_len}b)"
    
    elif packet_len == 16 or packet_len == 17:
        if first_byte == PT_C1:
            return f"PT100_C1-STATUS ({packet_len}b)"
        else:
            return f"UNKNOWN-16b (starts 0x{first_byte:02X})"
    
    elif packet_len == 13:
        if first_byte == PT_C2:
            return f"PT100_C2-CONFIG ({packet_len}b)"
        else:
            return f"UNKNOWN-13b (starts 0x{first_byte:02X})"
    
    elif packet_len == 14:
        if first_byte == PT_C3:
            return f"PT100_C3-DAILY ({packet_len}b)"
        else:
            return f"UNKNOWN-14b (starts 0x{first_byte:02X})"
    
    return f"UNKNOWN ({packet_len}b, starts 0x{first_byte:02X}, ends 0x{last_byte:02X})"


def inspect_bus(port: str = "/dev/ttyUSB0", duration: int = 10):
    """Listen to the Magnum bus and report what we see."""
    
    print(f"=== Magnum Bus Inspector ===")
    print(f"Port: {port}")
    print(f"Duration: {duration} seconds")
    print(f"Listening passively - no injection")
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
        print(f"📡 Listening for {duration} seconds...\n")
        
        start_time = time.time()
        packets = collect_packets(ser, duration_sec=duration)
        elapsed = time.time() - start_time
        
        ser.close()
        
        print(f"\n=== Collection Complete ===")
        print(f"Time: {elapsed:.1f} seconds")
        print(f"Packets: {len(packets)}")
        print(f"Rate: {len(packets)/elapsed:.1f} packets/sec")
        print()
        
        # Analyze packet types
        packet_types = {}
        packet_lengths = {}
        
        for pkt in packets:
            ptype = identify_packet(pkt)
            packet_types[ptype] = packet_types.get(ptype, 0) + 1
            packet_lengths[len(pkt)] = packet_lengths.get(len(pkt), 0) + 1
        
        print("=== Packet Type Summary ===")
        for ptype in sorted(packet_types.keys()):
            count = packet_types[ptype]
            percentage = (count / len(packets)) * 100
            print(f"  {ptype:40s} : {count:4d} ({percentage:5.1f}%)")
        
        print()
        print("=== Packet Length Distribution ===")
        for length in sorted(packet_lengths.keys()):
            count = packet_lengths[length]
            percentage = (count / len(packets)) * 100
            print(f"  {length:2d} bytes : {count:4d} ({percentage:5.1f}%)")
        
        # Show PT-100 detection (only C1/C2/C3 are actual PT-100 responses)
        print()
        pt100_response_found = any("PT100_C" in ptype and "poll" not in ptype for ptype in packet_types.keys())
        remote_c0_found = any("C0" in ptype for ptype in packet_types.keys())
        
        if pt100_response_found:
            print("✅ PT-100 IS RESPONDING on the bus!")
        else:
            print("❌ PT-100 NOT responding (no C1/C2/C3 packets)")
        
        if remote_c0_found:
            print("✅ REMOTE_C0 poll packets detected (something IS polling PT-100)")
        else:
            print("❌ No REMOTE_C0 poll packets (nothing polling PT-100)")
        
        # Show sample packets
        print()
        print("=== Sample Packets (first 5) ===")
        for i, pkt in enumerate(packets[:5]):
            ptype = identify_packet(pkt)
            hex_preview = pkt.hex()[:40]
            if len(pkt.hex()) > 40:
                hex_preview += "..."
            print(f"  [{i+1}] {ptype}")
            print(f"      Hex: {hex_preview}")
            print(f"      Raw: {' '.join(f'{b:02X}' for b in pkt[:10])}...")
        
        # Check if network is active
        print()
        if len(packets) == 0:
            print("⚠️  NO TRAFFIC DETECTED - Check:")
            print("   - Is inverter powered on?")
            print("   - Is RS-485 adapter connected?")
            print("   - Are A/B wires correct?")
        elif len(packets) < duration * 5:
            print("⚠️  LOW TRAFFIC - Expected ~10 packets/sec")
            print(f"   Got {len(packets)/elapsed:.1f} packets/sec")
        else:
            print("✅ Network traffic looks normal")
        
    except serial.SerialException as e:
        print(f"❌ Serial error: {e}")
    except Exception as e:
        print(f"❌ Error: {e}")
        import traceback
        traceback.print_exc()


if __name__ == '__main__':
    import sys
    
    port = "/dev/ttyUSB0"
    duration = 10
    
    if len(sys.argv) > 1:
        port = sys.argv[1]
    if len(sys.argv) > 2:
        duration = int(sys.argv[2])
    
    try:
        inspect_bus(port, duration)
    except KeyboardInterrupt:
        print("\n\n⛔ Inspection interrupted by user")
        sys.exit(0)
