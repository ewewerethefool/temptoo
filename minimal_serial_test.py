#!/usr/bin/env python3
import serial
import time

port = "/dev/serial/by-id/usb-1a86_USB_Serial-if00-port0"
print(f"Opening {port}...")

ser = serial.Serial(port, 19200, timeout=1)
print(f"Port open: {ser.is_open}")
print(f"Baud: {ser.baudrate}")
print(f"Waiting for data (30 seconds)...")

start = time.time()
total_bytes = 0
while time.time() - start < 30:
    data = ser.read(100)
    if data:
        total_bytes += len(data)
        print(f"Got {len(data)} bytes: {data.hex()}")
    time.sleep(0.01)

print(f"\nTotal bytes received: {total_bytes}")
ser.close()
