#!/usr/bin/env python3
"""
Listen to Basen BLE device for 60 seconds and capture all telemetry.
"""

import asyncio
import struct
from bleak import BleakScanner, BleakClient

DEVICE_NAME = "TP_BS-HWC-G100-2"
DEVICE_ADDRESS = None  # Will scan for it

# Tian protocol frame structure
FRAME_START = 0x55
FRAME_END = 0xAA

def parse_tian_frame(data):
    """Parse a 20-byte Tian protocol frame."""
    if len(data) != 20:
        return None
    
    if data[0] != FRAME_START or data[19] != FRAME_END:
        return None
    
    frame_type = data[1]
    payload = data[2:18]
    
    return {
        "frame_type": f"0x{frame_type:02x}",
        "payload": payload.hex(),
        "raw": data.hex()
    }

def parse_status_frame(payload):
    """Parse status frame (0x01)."""
    if len(payload) < 16:
        return None
    
    voltage = struct.unpack('<H', payload[0:2])[0] / 100.0
    current = struct.unpack('<h', payload[2:4])[0] / 100.0
    soc = payload[4]
    
    return {
        "voltage": voltage,
        "current": current,
        "soc": soc,
        "payload_hex": payload.hex()
    }

def parse_cell_voltages(payload):
    """Parse cell voltage frame."""
    cells = []
    for i in range(0, min(len(payload), 16), 2):
        if i+1 < len(payload):
            cell_v = struct.unpack('<H', payload[i:i+2])[0] / 1000.0
            cells.append(cell_v)
    return cells

async def listen_basen():
    """Scan for and connect to Basen BMS."""
    print("Scanning for Basen BLE device...")
    devices = await BleakScanner.discover(timeout=10.0)
    
    target = None
    for d in devices:
        if DEVICE_NAME in (d.name or ""):
            target = d
            print(f"Found: {d.name} at {d.address}")
            break
    
    if not target:
        print(f"ERROR: Device '{DEVICE_NAME}' not found!")
        print(f"Found {len(devices)} devices:")
        for d in devices:
            print(f"  - {d.name} ({d.address})")
        return
    
    print(f"\nConnecting to {target.address}...")
    
    frame_count = 0
    frames_by_type = {}
    
    def notification_handler(sender, data):
        nonlocal frame_count
        frame_count += 1
        
        frame = parse_tian_frame(data)
        if frame:
            frame_type = frame["frame_type"]
            
            if frame_type not in frames_by_type:
                frames_by_type[frame_type] = []
            frames_by_type[frame_type].append(frame)
            
            print(f"\n[Frame #{frame_count}] Type: {frame_type}")
            print(f"  Raw: {frame['raw']}")
            
            # Try to parse specific frame types
            if frame_type == "0x01":
                status = parse_status_frame(bytes.fromhex(frame['payload']))
                if status:
                    print(f"  Status: V={status['voltage']}V, I={status['current']}A, SOC={status['soc']}%")
            elif frame_type == "0x02":
                cells = parse_cell_voltages(bytes.fromhex(frame['payload']))
                if cells:
                    print(f"  Cells: {cells}")
        else:
            print(f"\n[Frame #{frame_count}] INVALID or partial")
            print(f"  Raw: {data.hex()}")
    
    async with BleakClient(target.address) as client:
        print(f"Connected! Discovering services...")
        
        # Discover all services and characteristics
        services = client.services
        notify_char = None
        
        for service in services:
            print(f"\nService: {service.uuid}")
            for char in service.characteristics:
                print(f"  Char: {char.uuid}")
                print(f"    Properties: {char.properties}")
                
                if "notify" in char.properties:
                    notify_char = char
                    print(f"    ^ NOTIFY characteristic found!")
        
        if not notify_char:
            print("\nERROR: No NOTIFY characteristic found!")
            return
        
        print(f"\nSubscribing to notifications on {notify_char.uuid}...")
        await client.start_notify(notify_char.uuid, notification_handler)
        
        print("\nListening for 60 seconds...\n")
        await asyncio.sleep(60)
        
        await client.stop_notify(notify_char.uuid)
        
        print(f"\n\n=== SUMMARY ===")
        print(f"Total frames received: {frame_count}")
        print(f"Frame types seen:")
        for ftype, frames in sorted(frames_by_type.items()):
            print(f"  {ftype}: {len(frames)} frames")
            if len(frames) > 0:
                print(f"    Example: {frames[0]['raw']}")

if __name__ == "__main__":
    asyncio.run(listen_basen())
