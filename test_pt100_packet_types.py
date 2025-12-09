#!/usr/bin/env python3
"""
Test PT100 packet types - Try to get C1, C2, and C3 responses.
"""

import serial
import time
import json

def create_remote_packet(packet_type):
    """
    Create REMOTE packets ending in C0, C1, C2, or C3.
    Base packet: 00 00 28 92 64 1E 28 16 00 73 9B 84 00 50 00 00 00 10 00 00 XX
    Last byte (XX) = C0, C1, C2, or C3
    """
    # Base REMOTE packet (last byte will be changed)
    base = bytearray.fromhex('00002892641e281600739b840050000000100000')
    
    packet_types = {
        'C0': 0xC0,  # Should trigger C1 status response (most common)
        'C1': 0xC1,  # Might trigger C2 config response
        'C2': 0xC2,  # Might trigger C3 daily stats response
        'C3': 0xC3,  # Unknown what this triggers
    }
    
    if packet_type in packet_types:
        packet = base + bytes([packet_types[packet_type]])
        return packet
    else:
        return None

def test_pt100_queries(port='/dev/ttyUSB0'):
    """Test sending different REMOTE query types."""
    
    ser = serial.Serial(
        port=port,
        baudrate=19200,
        bytesize=serial.EIGHTBITS,
        parity=serial.PARITY_NONE,
        stopbits=serial.STOPBITS_ONE,
        timeout=0.005
    )
    
    print(json.dumps({'status': 'starting', 'device': port}))
    
    # Wait for a silence gap
    print(json.dumps({'status': 'waiting_for_gap'}))
    last_rx = time.time()
    while True:
        data = ser.read(100)
        if data:
            last_rx = time.time()
        else:
            gap_ms = (time.time() - last_rx) * 1000
            if gap_ms >= 1000:
                print(json.dumps({'status': 'gap_detected', 'gap_ms': gap_ms}))
                break
    
    # Now test each query type
    for query_type in ['C0', 'C1', 'C2', 'C3']:
        packet = create_remote_packet(query_type)
        
        print(json.dumps({
            'test': f'REMOTE_{query_type}',
            'query_hex': packet.hex()
        }))
        
        # Send query
        ser.write(packet)
        ser.flush()
        
        # Wait for response
        time.sleep(0.050)
        
        # Collect response
        response = bytearray()
        while ser.in_waiting > 0:
            response.extend(ser.read(ser.in_waiting))
            time.sleep(0.005)
        
        # Identify response
        if len(response) == 16 and response[0] == 0xC1:
            print(json.dumps({
                'result': f'REMOTE_{query_type} → PT100_C1 (STATUS)',
                'length': 16,
                'data': response.hex(),
                'target_voltage_byte': response[8],
                'target_voltage_48v': (response[8] / 10.0) * 4.0
            }))
        elif len(response) == 13 and response[0] == 0xC2:
            print(json.dumps({
                'result': f'REMOTE_{query_type} → PT100_C2 (CONFIG)',
                'length': 13,
                'data': response.hex()
            }))
        elif len(response) == 14 and response[0] == 0xC3:
            print(json.dumps({
                'result': f'REMOTE_{query_type} → PT100_C3 (DAILY)',
                'length': 14,
                'data': response.hex()
            }))
        elif len(response) > 0:
            print(json.dumps({
                'result': f'REMOTE_{query_type} → UNKNOWN',
                'length': len(response),
                'first_byte': f'0x{response[0]:02X}',
                'data': response.hex()
            }))
        else:
            print(json.dumps({
                'result': f'REMOTE_{query_type} → NO_RESPONSE'
            }))
        
        # Small delay between queries
        time.sleep(0.100)
    
    ser.close()
    print(json.dumps({'status': 'complete'}))

if __name__ == "__main__":
    import sys
    port = sys.argv[1] if len(sys.argv) > 1 else '/dev/ttyUSB0'
    test_pt100_queries(port)
