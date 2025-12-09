#!/usr/bin/env python3
"""
WebSocket monitor - decode and display metrics in real-time
Usage: ./ws-monitor.py [ws://192.168.1.235:8765]
"""
import asyncio
import websockets
import json
import sys
from datetime import datetime

async def monitor(uri="ws://192.168.1.235:8765"):
    print(f"Connecting to {uri}...")
    try:
        async with websockets.connect(uri) as ws:
            print(f"Connected! Monitoring metrics...\n")
            msg_count = 0
            
            while True:
                try:
                    message = await ws.recv()
                    msg_count += 1
                    timestamp = datetime.now().strftime("%H:%M:%S.%f")[:-3]
                    
                    # Try to parse as JSON
                    try:
                        data = json.loads(message)
                        
                        # Check if it's a health message
                        if isinstance(data, dict) and data.get("source") == "HEALTH":
                            print(f"\n[{timestamp}] #{msg_count} HEALTH:")
                            print(f"  All connected: {data.get('all_sources_connected')}")
                            print(f"  Total metrics: {data.get('total_metrics')}")
                            print(f"  Stale metrics: {data.get('stale_metrics')}")
                            if data.get('stale_metrics', 0) > 0:
                                stale = data.get('stale_metric_ids', [])[:5]
                                print(f"  First stale: {stale}")
                            sources = data.get('sources', {})
                            for name, info in sources.items():
                                age = info.get('age_seconds')
                                age_str = f"{age:.1f}s" if age else "never"
                                print(f"  {name}: connected={info.get('connected')}, age={age_str}")
                        
                        # Check if it's metric array
                        elif isinstance(data, list):
                            print(f"\n[{timestamp}] #{msg_count} METRICS ({len(data)} items):")
                            for item in data:
                                if isinstance(item, list) and len(item) == 2:
                                    metric_id, value = item
                                    # Format value nicely
                                    if isinstance(value, float):
                                        print(f"  {metric_id:40s} = {value:10.3f}")
                                    else:
                                        print(f"  {metric_id:40s} = {value}")
                        else:
                            print(f"\n[{timestamp}] #{msg_count} UNKNOWN JSON:")
                            print(f"  {data}")
                    
                    except json.JSONDecodeError:
                        print(f"\n[{timestamp}] #{msg_count} RAW (not JSON):")
                        print(f"  {message[:200]}")
                
                except websockets.exceptions.ConnectionClosed:
                    print(f"\nConnection closed at {timestamp}")
                    break
                    
    except Exception as e:
        print(f"Error: {e}")
        return 1
    
    return 0

if __name__ == "__main__":
    uri = sys.argv[1] if len(sys.argv) > 1 else "ws://192.168.1.235:8765"
    exit_code = asyncio.run(monitor(uri))
    sys.exit(exit_code)
