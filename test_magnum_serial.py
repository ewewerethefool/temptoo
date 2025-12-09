#!/usr/bin/env python3
"""
Direct serial port test for Magnum network
Listens for any data being broadcast on RS-485
"""
import serial
import time
import sys

DEVICE = "/dev/ttyUSB1"
BAUD = 19200
TIMEOUT = 0.005  # 5ms like pymagnum

print(f"Opening {DEVICE} at {BAUD} baud...")
try:
    ser = serial.Serial(DEVICE, BAUD, timeout=TIMEOUT)
    print("Serial port opened successfully")
    print("Waiting 250ms for network to settle...")
    time.sleep(0.25)
    
    # Check if any data is waiting
    waiting = ser.in_waiting
    print(f"Bytes waiting: {waiting}")
    
    if waiting == 0:
        print("\n❌ NO DATA DETECTED")
        print("\nPossible issues:")
        print("1. Inverter network port not enabled (check inverter menu)")
        print("2. Inverter in standby/off mode (needs to be actively running)")
        print("3. No remote (ME-RC/ME-ARC) connected to activate network")
        print("4. RS-485 wiring issue or wrong polarity")
        print("\nListening for 15 minutes in case data starts...")
        
        start = time.time()
        packets_seen = 0
        last_update = start
        while time.time() - start < 900:  # 15 minutes
            if ser.in_waiting > 0:
                data = ser.read(ser.in_waiting)
                packets_seen += 1
                print(f"\n[{packets_seen}] Received {len(data)} bytes at {time.time() - start:.1f}s:")
                print(f"  HEX: {data.hex()}")
                print(f"  First byte: 0x{data[0]:02x}")
            
            # Progress update every 60 seconds
            if time.time() - last_update > 60:
                elapsed = int(time.time() - start)
                remaining = 900 - elapsed
                print(f"\n[{elapsed//60}m{elapsed%60}s elapsed, {remaining//60}m{remaining%60}s remaining, {packets_seen} packets so far]")
                last_update = time.time()
            
            time.sleep(0.1)
        
        if packets_seen == 0:
            print("\n❌ Still no data after 15 minutes")
            print("Hardware issue - inverter is not broadcasting")
        else:
            print(f"\n✅ Received {packets_seen} packets in 15 minutes!")
    
    else:
        print(f"\n✅ DATA DETECTED! Reading packets for 10 seconds...")
        packet = bytearray()
        packets = []
        count = 0
        
        start = time.time()
        while time.time() - start < 10 and len(packets) < 20:
            readbytes = ser.read(ser.in_waiting or 1)
            if len(readbytes) == 0:
                if len(packet) > 0:
                    packets.append(bytes(packet))
                    count += 1
                    print(f"[{count}] Packet {len(packet)} bytes: {packet.hex()}")
                    packet = bytearray()
            else:
                packet += readbytes
        
        print(f"\n✅ Received {len(packets)} packets in 10 seconds")
        print("Magnum network is ACTIVE!")
        
        if packets:
            print("\nFirst packet analysis:")
            p = packets[0]
            print(f"  Length: {len(p)} bytes")
            print(f"  First byte: 0x{p[0]:02x}")
            print(f"  Last byte: 0x{p[-1]:02x}")
            if len(p) == 21:
                print("  Type: Likely INVERTER or REMOTE (21 bytes)")
            elif len(p) == 18:
                print("  Type: Likely BMK (18 bytes)")
            elif len(p) == 16:
                print("  Type: Likely INVERTER_C or REMOTE_C (16 bytes)")
    
    ser.close()
    
except serial.SerialException as e:
    print(f"❌ Serial port error: {e}")
    sys.exit(1)
except Exception as e:
    print(f"❌ Error: {e}")
    import traceback
    traceback.print_exc()
    sys.exit(1)
