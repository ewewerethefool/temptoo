#!/usr/bin/env python3
"""
Capture raw packets by detecting gaps (timeouts) between bytes.
Shows hex dump with packet boundaries clearly marked.
"""

import serial
import time
import sys

SERIAL_PORT = "/dev/serial/by-id/usb-1a86_USB_Serial-if00-port0"
SERIAL_BAUD = 19200

def main():
    ser = serial.Serial(SERIAL_PORT, SERIAL_BAUD, timeout=0.005)
    print(f"Listening on {SERIAL_PORT} at {SERIAL_BAUD} baud...")
    print("=" * 80)
    
    packet = bytearray()
    packet_num = 0
    
    try:
        while packet_num < 50:  # Capture 50 packets
            chunk = ser.read(100)
            
            if chunk:
                packet.extend(chunk)
            else:
                # Timeout = end of packet
                if len(packet) > 0:
                    packet_num += 1
                    print(f"\nPacket #{packet_num} ({len(packet)} bytes):")
                    
                    # Hex dump with breakdown
                    hex_str = ' '.join(f'{b:02x}' for b in packet)
                    print(f"  HEX: {hex_str}")
                    
                    # Show first/last bytes
                    print(f"  First: 0x{packet[0]:02x}, Last: 0x{packet[-1]:02x}")
                    
                    # Try to identify packet type
                    plen = len(packet)
                    if plen == 21:
                        if packet[-1] == 0x00:
                            # Try inverter struct unpack
                            import struct
                            try:
                                vals = struct.unpack('>BBhhBBBBBBBBBBBBhb', packet)
                                print(f"  Likely INVERTER:")
                                print(f"    [0] mode=0x{vals[0]:02x} ({vals[0]})")
                                print(f"    [1] fault=0x{vals[1]:02x} ({vals[1]})")
                                print(f"    [2] vdc_raw={vals[2]} (÷10 = {vals[2]/10:.1f}V)")
                                print(f"    [3] adc_raw={vals[3]} (DC amps)")
                                print(f"    [4] VACout={vals[4]}")
                                print(f"    [5] VACin={vals[5]}")
                                print(f"    [6] invled={vals[6]}")
                                print(f"    [7] chgled={vals[7]}")
                                print(f"    [8] revision={vals[8]} (÷10 = {vals[8]/10:.1f})")
                                print(f"    [9] bat_temp={vals[9]}")
                                print(f"    [10] tfmr_temp={vals[10]}")
                                print(f"    [11] fet_temp={vals[11]}")
                                print(f"    [12] model=0x{vals[12]:02x} ({vals[12]})")
                                print(f"    [13] stackmode={vals[13]}")
                                print(f"    [14] AACin={vals[14]}")
                                print(f"    [15] AACout={vals[15]}")
                                print(f"    [16] Hz_raw={vals[16]} (÷10 = {vals[16]/10:.1f}Hz)")
                                print(f"    [17] end={vals[17]}")
                            except Exception as e:
                                print(f"    Parse error: {e}")
                        else:
                            print(f"  Likely REMOTE (end byte: 0x{packet[-1]:02x})")
                    elif plen == 16 and packet[0] == 0xC1:
                        print(f"  Likely PT100 C1 (status)")
                    elif plen == 13 and packet[0] == 0xC2:
                        print(f"  Likely PT100 C2 (config)")
                    
                    packet = bytearray()
                    sys.stdout.flush()
    
    except KeyboardInterrupt:
        print("\nStopped")
    
    ser.close()

if __name__ == "__main__":
    main()
