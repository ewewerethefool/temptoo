#!/usr/bin/env python3
"""
Standalone Basen CAN Bus Test - Pylon Protocol
Listens passively to CAN traffic from Basen battery
Completely separate from main bridge project
"""

import serial
import time
import sys

# Pylon CAN protocol typically broadcasts on 500kbps
# The CH340 adapter will give us serial frames that represent CAN messages

def test_serial_can(port="/dev/ttyUSB1", baudrate=115200):
    """
    Test if we can receive CAN frames via serial adapter
    """
    print(f"Opening {port} at {baudrate} baud...")
    
    try:
        ser = serial.Serial(port, baudrate, timeout=1)
        print(f"Connected to {port}")
        print("Listening for CAN traffic from Basen battery...")
        print("(Press Ctrl+C to stop)")
        print("-" * 70)
        
        packet_count = 0
        
        while True:
            # Try to read data
            data = ser.read(100)
            
            if data:
                packet_count += 1
                timestamp = time.strftime("%H:%M:%S")
                
                # Display as hex
                hex_str = data.hex()
                
                print(f"[{timestamp}] Packet #{packet_count} ({len(data)} bytes)")
                print(f"  HEX: {hex_str}")
                
                # Try to decode as ASCII (Pylon often uses ASCII)
                try:
                    ascii_str = data.decode('ascii', errors='replace')
                    if ascii_str.isprintable():
                        print(f"  ASCII: {ascii_str}")
                except:
                    pass
                
                print()
            else:
                # No data, brief pause
                time.sleep(0.1)
                
    except KeyboardInterrupt:
        print("\n\nStopped by user")
        print(f"Total packets received: {packet_count}")
    except Exception as e:
        print(f"Error: {e}")
        return False
    finally:
        if 'ser' in locals():
            ser.close()
    
    return True


if __name__ == "__main__":
    port = sys.argv[1] if len(sys.argv) > 1 else "/dev/ttyUSB1"
    
    print("=" * 70)
    print("BASEN CAN BUS TEST - Standalone")
    print("=" * 70)
    print()
    
    # Try different baud rates
    for baud in [115200, 500000, 9600, 19200, 38400]:
        print(f"\n### Testing {baud} baud ###\n")
        test_serial_can(port, baud)
        
        response = input("\nTry another baud rate? (y/n): ")
        if response.lower() != 'y':
            break
    
    print("\nTest complete!")
