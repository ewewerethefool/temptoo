#!/usr/bin/env python3
"""Sniff Magnum bus to identify all packet types."""

import serial
import time

SERIAL_PORT = "/dev/serial/by-id/usb-1a86_USB_Serial-if00-port0"
SERIAL_BAUD = 19200

def identify_packet(packet):
    """Identify packet type."""
    if len(packet) < 2:
        return "TOO_SHORT"
    
    first = packet[0]
    last = packet[-1]
    length = len(packet)
    
    if length == 21:
        if last == 0x00:
            model = packet[14]
            if model in (0x69, 0x6A, 0x6B, 0x72, 0x73):
                return f"INVERTER_model_0x{model:02x}"
            else:
                return f"REMOTE_00_or_unknown"
        elif last == 0xA0:
            return "REMOTE_A0"
        elif last == 0xA1:
            return "REMOTE_A1"
        elif last == 0xA2:
            return "REMOTE_A2"
        elif last == 0xA3:
            return "REMOTE_A3"
        elif last == 0xA4:
            return "REMOTE_A4"
        elif last == 0x80:
            return "REMOTE_80"
        else:
            return f"UNKNOWN_21byte_end_0x{last:02x}"
    
    elif length == 16:
        if first == 0xC1:
            return "PT100_C1_status"
        else:
            return f"UNKNOWN_16byte_start_0x{first:02x}"
    
    elif length == 13:
        if first == 0xC2:
            return "PT100_C2_config"
        else:
            return f"UNKNOWN_13byte_start_0x{first:02x}"
    
    else:
        return f"UNKNOWN_{length}byte_0x{first:02x}_to_0x{last:02x}"

print("Opening serial port...")
ser = serial.Serial(SERIAL_PORT, SERIAL_BAUD, timeout=0.1)
print(f"Listening for 30 seconds...\n")

buffer = bytearray()
packet_types = {}
start_time = time.time()

while time.time() - start_time < 30:
    chunk = ser.read(100)
    if chunk:
        buffer.extend(chunk)
        
        # Try to extract packets
        while len(buffer) >= 13:
            extracted = False
            
            # Try 21-byte packets
            if len(buffer) >= 21:
                for i in range(min(len(buffer) - 20, 5)):
                    if buffer[i+20] in (0x00, 0xA0, 0xA1, 0xA2, 0xA3, 0xA4, 0x80):
                        packet = bytes(buffer[i:i+21])
                        buffer = buffer[i+21:]
                        
                        ptype = identify_packet(packet)
                        if ptype not in packet_types:
                            packet_types[ptype] = []
                        packet_types[ptype].append(packet.hex())
                        
                        extracted = True
                        break
            
            # Try 16-byte PT100 C1
            if not extracted and len(buffer) >= 16 and buffer[0] == 0xC1:
                packet = bytes(buffer[:16])
                buffer = buffer[16:]
                
                ptype = identify_packet(packet)
                if ptype not in packet_types:
                    packet_types[ptype] = []
                packet_types[ptype].append(packet.hex())
                extracted = True
            
            # Try 13-byte PT100 C2
            if not extracted and len(buffer) >= 13 and buffer[0] == 0xC2:
                packet = bytes(buffer[:13])
                buffer = buffer[13:]
                
                ptype = identify_packet(packet)
                if ptype not in packet_types:
                    packet_types[ptype] = []
                packet_types[ptype].append(packet.hex())
                extracted = True
            
            if not extracted:
                buffer = buffer[1:]

ser.close()

print("\n=== PACKET TYPES FOUND ===\n")
for ptype in sorted(packet_types.keys()):
    examples = packet_types[ptype]
    print(f"{ptype}: {len(examples)} packets")
    print(f"  Example: {examples[0]}")
    if len(examples) > 1:
        print(f"  Example: {examples[-1]}")
    print()
