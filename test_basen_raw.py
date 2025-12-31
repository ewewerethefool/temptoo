import serial
import time
import sys

# --- Configuration ---
SERIAL_PORT = '/dev/ttyUSB1'
BAUD_RATE = 9600
RAW_CMD_ANALOG = b'~20014682E00201FD35\r'

def continuous_test(port, baud):
    """
    Opens a serial port and holds it open, continuously sending a command
    to block ModemManager and test for a response.
    """
    print(f"--- METHOD: Holding port {port} open at {baud} baud. ---")
    print("Press Ctrl+C to stop the test.")
    
    try:
        with serial.Serial(port, baud, timeout=1) as ser:
            print(f"Serial port {port} opened successfully. Starting continuous poll...")
            
            while True:
                # Write the raw command to the BMS
                ser.write(RAW_CMD_ANALOG)
                
                # Wait a moment for the BMS to process and respond
                time.sleep(0.5)
                
                # Read any available data from the input buffer
                response_bytes = ser.read(ser.in_waiting or 100)
                
                if response_bytes:
                    print("\n\nSUCCESS! Received a response from the BMS!")
                    print("--- Raw Response (Hex) ---")
                    print(response_bytes.hex(' ').upper())
                    return True # Exit the function on success
                else:
                    # Use sys.stdout to print without a newline and flush immediately
                    sys.stdout.write("\rNo response, trying again...         ")
                    sys.stdout.flush()

                time.sleep(1.5) # Wait before the next attempt

    except serial.SerialException as e:
        print(f"\nFAIL: Could not open serial port {port}.")
        print(f"  Details: {e}")
        return False
    except KeyboardInterrupt:
        print("\n\nTest stopped by user.")
        return False
    except Exception as e:
        print(f"\nFAIL: An unexpected error occurred: {e}")
        return False

if __name__ == "__main__":
    print("Starting continuous test to block ModemManager...")
    if not continuous_test(SERIAL_PORT, BAUD_RATE):
        print(f"\n--- Attempt at {BAUD_RATE} baud failed. Trying 115200 as a fallback. ---")
        continuous_test(SERIAL_PORT, 115200)

    print("\n--- Test finished. ---")
