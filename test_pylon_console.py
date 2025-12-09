#!/usr/bin/env python3
"""
Test Pylontech Console Protocol on /dev/ttyUSB1
Based on: https://github.com/irekzielinski/Pylontech-Battery-Monitoring

Console protocol uses:
- Baud: 115200
- Format: 8N1
- Commands: ASCII text + newline
- Common commands: pwr, bat, info, log, time
"""

import serial
import time

PORT = "/dev/ttyUSB1"
BAUD = 115200

# Console commands (end with \n for console protocol)
COMMANDS = [
    b'pwr\n',
    b'bat\n',
    b'info\n',
    b'log\n',
    b'time\n',
]

print(f"Testing Pylontech Console Protocol on {PORT} @ {BAUD} baud")
print("="*70)

try:
    ser = serial.Serial(PORT, BAUD, timeout=2, 
                       bytesize=serial.EIGHTBITS,
                       parity=serial.PARITY_NONE,
                       stopbits=serial.STOPBITS_ONE)
    
    print(f"✓ Port opened: {PORT} @ {BAUD} 8N1\n")
    
    for cmd in COMMANDS:
        cmd_str = cmd.decode('ascii').strip()
        print(f"\n{'='*70}")
        print(f"Command: {cmd_str}")
        print(f"{'='*70}")
        
        # Clear buffers
        ser.reset_input_buffer()
        ser.reset_output_buffer()
        
        # Send command
        ser.write(cmd)
        ser.flush()
        print(f"Sent: {cmd}")
        
        # Wait for response
        time.sleep(0.5)
        
        # Read response
        response = b""
        while ser.in_waiting:
            response += ser.read(ser.in_waiting)
            time.sleep(0.1)
        
        if response:
            print(f"\nResponse ({len(response)} bytes):")
            print("-" * 70)
            try:
                print(response.decode('ascii', errors='replace'))
            except:
                print(response)
            print("-" * 70)
            print(f"Hex: {response.hex()}")
        else:
            print("✗ No response")
    
    ser.close()
    print("\n" + "="*70)
    print("Test complete")
    
except Exception as e:
    print(f"✗ Error: {e}")
    import traceback
    traceback.print_exc()
