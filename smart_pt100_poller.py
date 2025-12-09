#!/usr/bin/env python3
"""
Smart PT100 Poller - Polls PT100s during the 6-second BMK silence windows.
Monitors bus traffic and inserts PT100 queries when safe.
"""

import serial
import time
import json
import sys
from collections import deque

class BusMonitor:
    def __init__(self, port='/dev/ttyUSB0', baudrate=19200):
        self.port = port
        self.baudrate = baudrate
        self.ser = None
        self.last_packet_time = None
        self.packet_history = deque(maxlen=5)  # Track last 5 packets
        
    def open(self):
        self.ser = serial.Serial(
            port=self.port,
            baudrate=self.baudrate,
            bytesize=serial.EIGHTBITS,
            parity=serial.PARITY_NONE,
            stopbits=serial.STOPBITS_ONE,
            timeout=0.005
        )
        
    def close(self):
        if self.ser:
            self.ser.close()
            
    def read_packet(self, timeout_ms=100):
        """Read one packet from the bus, return None if timeout."""
        start = time.time()
        buffer = bytearray()
        
        while (time.time() - start) < (timeout_ms / 1000):
            chunk = self.ser.read(100)
            if chunk:
                buffer.extend(chunk)
                
                # Try to identify complete packet
                if len(buffer) >= 21:
                    if buffer[0] == 0x40 and len(buffer) >= 22:
                        packet = bytes(buffer[:22])
                        return packet, 22
                    elif buffer[0] == 0x00 and len(buffer) >= 21:
                        packet = bytes(buffer[:21])
                        return packet, 21
                    else:
                        # Unknown start byte, skip it
                        buffer.pop(0)
        
        return None, 0
    
    def detect_silence_window(self, threshold_ms=1000):
        """
        Listen for packets and detect when a silence window starts.
        Returns True when we've entered the 6-second silence period.
        """
        gap_start = time.time()
        
        while True:
            packet, length = self.read_packet(timeout_ms=50)
            
            if packet:
                # Reset silence timer - we got traffic
                gap_start = time.time()
                self.last_packet_time = gap_start
                self.packet_history.append((gap_start, length, packet))
            else:
                # No packet received
                silence_duration = (time.time() - gap_start) * 1000
                
                if silence_duration > threshold_ms:
                    # We're in the silence window!
                    return True, silence_duration
    
    def send_pt100_query(self, controller_id=1):
        """
        Send a query to PT100 charge controller.
        Uses REMOTE_C0 packet format from ME-ARTR.
        Controller IDs: 1, 2, or 3
        """
        # REMOTE_C0 packet captured from ME-ARTR: 21 bytes, ends with 0xC0
        # 00 00 28 92 64 1E 28 16 00 73 9B 84 00 50 00 00 00 10 00 00 C0
        query = bytes.fromhex('00002892641e281600739b840050000000100000c0')
        
        self.ser.write(query)
        self.ser.flush()
        
        # Wait for PT100 reply (can be C1=16 bytes, C2=13 bytes, or C3=14 bytes)
        reply_start = time.time()
        time.sleep(0.050)  # Give PT100 50ms to respond
        
        # Read any available data
        reply = bytearray()
        while self.ser.in_waiting > 0:
            reply.extend(self.ser.read(self.ser.in_waiting))
            time.sleep(0.005)  # Small delay to catch any trailing bytes
        
        reply_time = (time.time() - reply_start) * 1000
        
        # Identify reply type
        reply_type = "NONE"
        if len(reply) == 16 and reply[0] == 0xC1:
            reply_type = "PT100_C1_STATUS"
        elif len(reply) == 13 and reply[0] == 0xC2:
            reply_type = "PT100_C2_CONFIG"
        elif len(reply) == 14 and reply[0] == 0xC3:
            reply_type = "PT100_C3_DAILY"
        
        return reply, reply_time, reply_type
    
    def poll_all_pt100s(self):
        """Poll all three PT100 controllers during silence window."""
        results = []
        
        for controller_id in [1, 2, 3]:
            try:
                reply, response_time, reply_type = self.send_pt100_query(controller_id)
                results.append({
                    'controller': controller_id,
                    'success': len(reply) > 0,
                    'response_time_ms': response_time,
                    'type': reply_type,
                    'data': reply.hex() if reply else None
                })
                
                # Small delay between PT100 queries
                time.sleep(0.02)  # 20ms
                
            except Exception as e:
                results.append({
                    'controller': controller_id,
                    'success': False,
                    'error': str(e)
                })
        
        return results


def main():
    port = sys.argv[1] if len(sys.argv) > 1 else '/dev/ttyUSB0'
    
    print(json.dumps({"status": "starting", "device": port}))
    
    monitor = BusMonitor(port)
    monitor.open()
    
    try:
        cycle = 0
        while True:
            # Wait for silence window
            print(json.dumps({"status": "listening", "cycle": cycle}))
            
            in_silence, silence_ms = monitor.detect_silence_window(threshold_ms=1000)
            
            if in_silence:
                print(json.dumps({
                    "status": "silence_detected",
                    "silence_ms": silence_ms,
                    "action": "polling_pt100s"
                }))
                
                poll_start = time.time()
                results = monitor.poll_all_pt100s()
                poll_duration = (time.time() - poll_start) * 1000
                
                print(json.dumps({
                    "status": "pt100_poll_complete",
                    "cycle": cycle,
                    "duration_ms": poll_duration,
                    "results": results
                }))
                
                cycle += 1
                
                # Optional: limit number of cycles for testing
                # if cycle >= 10:
                #     break
    
    except KeyboardInterrupt:
        print(json.dumps({"status": "stopped"}))
    finally:
        monitor.close()


if __name__ == "__main__":
    main()
