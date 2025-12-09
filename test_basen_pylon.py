#!/usr/bin/env python3
"""
Basen Battery - Pylon RS485 Protocol Test (Read-Only)
SAFE: Only uses read commands, won't modify BMS settings

Based on: PYLON LFP Battery communication protocol - RS485 V2.8
"""

import serial
import time
import sys

# Pylon protocol uses ASCII commands
COMMANDS = {
    'pwr': b'pwr\r',      # Power info: voltage, current, SOC, temps
    'bat': b'bat\r',      # Battery info: cells, capacity, voltages  
    'alarm': b'alarm\r',  # Alarm status
    'time': b'time\r',    # System time
    'sn': b'sn\r',        # Serial number
}

def parse_pylon_response(data):
    """
    Parse Pylon protocol response (ASCII hex format)
    Example: ~20024642E00201FD37\r
    """
    try:
        # Remove whitespace
        data = data.strip()
        
        # Check if it starts with ~ (Pylon format)
        if data.startswith(b'~'):
            # It's hex-encoded, try to decode
            hex_str = data[1:].decode('ascii', errors='ignore')
            print(f"    Hex response: {hex_str}")
            
            # Try to parse as hex bytes
            try:
                hex_bytes = bytes.fromhex(hex_str.replace('\r', '').replace('\n', ''))
                print(f"    Decoded bytes ({len(hex_bytes)}): {hex_bytes.hex()}")
                return hex_bytes
            except:
                pass
        
        # Try as plain ASCII
        ascii_str = data.decode('ascii', errors='replace')
        if ascii_str.isprintable():
            print(f"    ASCII response: {ascii_str}")
            return data
            
    except Exception as e:
        print(f"    Parse error: {e}")
    
    return data


def test_pylon_command(ser, cmd_name, cmd_bytes, timeout=2):
    """Send a Pylon command and display response"""
    
    print(f"\n{'='*70}")
    print(f"Command: {cmd_name.upper()}")
    print(f"Sending: {cmd_bytes}")
    print(f"{'='*70}")
    
    try:
        # Clear buffer
        ser.reset_input_buffer()
        ser.reset_output_buffer()
        
        # Send command
        ser.write(cmd_bytes)
        ser.flush()
        
        # Wait for response
        time.sleep(0.5)
        
        # Read response
        response = ser.read(1000)
        
        if response:
            print(f"✓ Received {len(response)} bytes")
            print(f"  Raw hex: {response.hex()}")
            parse_pylon_response(response)
            return True
        else:
            print("✗ No response")
            return False
            
    except Exception as e:
        print(f"✗ Error: {e}")
        return False


def main():
    port = "/dev/ttyUSB1"
    
    print("="*70)
    print("BASEN BATTERY - PYLON RS485 PROTOCOL TEST")
    print("READ-ONLY COMMANDS (Safe - Won't Modify BMS)")
    print("="*70)
    print()
    
    # Try both common baud rates
    for baudrate in [115200, 9600]:
        print(f"\n{'#'*70}")
        print(f"# Testing at {baudrate} baud")
        print(f"{'#'*70}")
        
        try:
            ser = serial.Serial(
                port=port,
                baudrate=baudrate,
                bytesize=8,
                parity='N',
                stopbits=1,
                timeout=2
            )
            
            print(f"✓ Connected to {port} at {baudrate} baud")
            time.sleep(1)
            
            success_count = 0
            
            # Test each command
            for cmd_name, cmd_bytes in COMMANDS.items():
                if test_pylon_command(ser, cmd_name, cmd_bytes):
                    success_count += 1
                time.sleep(1)
            
            ser.close()
            
            print(f"\n{'='*70}")
            print(f"Results at {baudrate} baud: {success_count}/{len(COMMANDS)} commands got responses")
            print(f"{'='*70}")
            
            if success_count > 0:
                print(f"\n✓ SUCCESS! Basen is responding at {baudrate} baud!")
                print(f"  Protocol: Pylon RS485")
                print(f"  Port: {port}")
                return True
            
        except Exception as e:
            print(f"✗ Error at {baudrate} baud: {e}")
        
        print("\n")
    
    print("\n" + "="*70)
    print("No responses received at any baud rate.")
    print("Possible issues:")
    print("  1. Basen not set to Pylon RS485 protocol")
    print("  2. Wrong port (check if it's /dev/ttyUSB1)")
    print("  3. Cable not properly connected")
    print("  4. Different baud rate needed")
    print("="*70)
    
    return False


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\n\nStopped by user")
    except Exception as e:
        print(f"\nFatal error: {e}")
        sys.exit(1)
