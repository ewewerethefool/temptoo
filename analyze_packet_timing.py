#!/usr/bin/env python3
"""
Analyze packet timing on the Magnum bus.
Captures packets with microsecond-precision timestamps.
"""

import serial
import time
import json
import sys
from datetime import datetime

def capture_with_timing(port='/dev/ttyUSB0', baudrate=19200, duration_sec=30):
    """Capture packets with precise timing information."""
    
    packets = []
    
    try:
        with serial.Serial(
            port=port,
            baudrate=baudrate,
            bytesize=serial.EIGHTBITS,
            parity=serial.PARITY_NONE,
            stopbits=serial.STOPBITS_ONE,
            timeout=0.005  # 5ms timeout
        ) as ser:
            
            print(json.dumps({
                "status": "capturing",
                "device": port,
                "baudrate": baudrate,
                "duration_sec": duration_sec
            }))
            
            start_time = time.time()
            end_time = start_time + duration_sec
            packet_buffer = bytearray()
            last_rx_time = None
            
            while time.time() < end_time:
                chunk = ser.read(1024)  # Read up to 1KB
                
                if chunk:
                    rx_time = time.time()
                    
                    # Calculate gap from last receive
                    gap_ms = None
                    if last_rx_time is not None:
                        gap_ms = (rx_time - last_rx_time) * 1000
                    
                    # Add to buffer
                    packet_buffer.extend(chunk)
                    
                    # Try to identify complete packets
                    # 22-byte packets start with 0x40
                    # 21-byte packets start with 0x00
                    while len(packet_buffer) >= 21:
                        packet_len = None
                        
                        if packet_buffer[0] == 0x40 and len(packet_buffer) >= 22:
                            packet_len = 22
                        elif packet_buffer[0] == 0x00 and len(packet_buffer) >= 21:
                            packet_len = 21
                        else:
                            # Unknown packet start, skip byte
                            packet_buffer.pop(0)
                            continue
                        
                        if len(packet_buffer) >= packet_len:
                            # Extract packet
                            packet_data = packet_buffer[:packet_len]
                            packet_buffer = packet_buffer[packet_len:]
                            
                            packets.append({
                                "time": rx_time,
                                "elapsed_ms": (rx_time - start_time) * 1000,
                                "gap_ms": gap_ms,
                                "length": packet_len,
                                "data": packet_data.hex()
                            })
                            
                            last_rx_time = rx_time
                            gap_ms = None  # Only first packet in group gets the gap
                        else:
                            break  # Wait for more data
    
    except Exception as e:
        print(json.dumps({"error": str(e)}), file=sys.stderr)
        return None
    
    return packets


def analyze_timing(packets):
    """Analyze timing patterns in captured packets."""
    
    if not packets:
        print(json.dumps({"error": "No packets captured"}))
        return
    
    # Calculate inter-packet gaps (excluding first packet)
    gaps = [p["gap_ms"] for p in packets if p["gap_ms"] is not None]
    
    # Identify packet patterns by length
    len_22 = [p for p in packets if p["length"] == 22]
    len_21 = [p for p in packets if p["length"] == 21]
    
    # Calculate gaps between same packet types
    gaps_22 = []
    for i in range(1, len(len_22)):
        gap = len_22[i]["elapsed_ms"] - len_22[i-1]["elapsed_ms"]
        gaps_22.append(gap)
    
    gaps_21 = []
    for i in range(1, len(len_21)):
        gap = len_21[i]["elapsed_ms"] - len_21[i-1]["elapsed_ms"]
        gaps_21.append(gap)
    
    # Statistics
    analysis = {
        "total_packets": len(packets),
        "packets_22byte": len(len_22),
        "packets_21byte": len(len_21),
        "duration_ms": packets[-1]["elapsed_ms"] if packets else 0,
        "overall_timing": {
            "gaps_analyzed": len(gaps),
            "min_gap_ms": min(gaps) if gaps else None,
            "max_gap_ms": max(gaps) if gaps else None,
            "avg_gap_ms": sum(gaps) / len(gaps) if gaps else None,
            "median_gap_ms": sorted(gaps)[len(gaps)//2] if gaps else None
        },
        "packet_22byte_timing": {
            "count": len(gaps_22),
            "min_interval_ms": min(gaps_22) if gaps_22 else None,
            "max_interval_ms": max(gaps_22) if gaps_22 else None,
            "avg_interval_ms": sum(gaps_22) / len(gaps_22) if gaps_22 else None
        },
        "packet_21byte_timing": {
            "count": len(gaps_21),
            "min_interval_ms": min(gaps_21) if gaps_21 else None,
            "max_interval_ms": max(gaps_21) if gaps_21 else None,
            "avg_interval_ms": sum(gaps_21) / len(gaps_21) if gaps_21 else None
        }
    }
    
    return analysis


def main():
    port = sys.argv[1] if len(sys.argv) > 1 else '/dev/ttyUSB0'
    duration = int(sys.argv[2]) if len(sys.argv) > 2 else 30
    
    print(json.dumps({"status": "starting"}))
    
    packets = capture_with_timing(port, duration_sec=duration)
    
    if packets:
        # Print first few packets with timing
        print(json.dumps({"status": "sample_packets", "count": min(10, len(packets))}))
        for i, pkt in enumerate(packets[:10]):
            gap_str = f"{pkt['gap_ms']:.2f}ms" if pkt['gap_ms'] is not None else "N/A"
            print(f"  [{i}] @{pkt['elapsed_ms']:7.1f}ms (gap: {gap_str:>10s}) | {pkt['length']}B: {pkt['data']}")
        
        if len(packets) > 10:
            print(f"  ... ({len(packets) - 10} more packets)")
        
        # Analyze timing
        analysis = analyze_timing(packets)
        print(json.dumps({"status": "analysis", "data": analysis}, indent=2))
        
        # Save detailed packet log
        with open('BMK_timing.json', 'w') as f:
            json.dump({
                "captured_at": datetime.now().isoformat(),
                "packets": packets,
                "analysis": analysis
            }, f, indent=2)
        
        print(json.dumps({"status": "complete", "saved": "BMK_timing.json"}))


if __name__ == "__main__":
    main()
