import pylontech
import serial
import pprint

# --- Configuration ---
# Using the new library from GitHub user Frankkkkk
# Port: /dev/ttyUSB1 (since ttyUSB0 is the Magnum)
# Baud Rate: 115200 (the most common rate for Pylontech)
SERIAL_PORT = '/dev/ttyUSB1'
BAUD_RATE = 115200

def test_new_pylon_library(port, baud):
    """
    Attempts to connect to a Pylontech-compatible BMS using the new library.
    """
    print(f"--- METHOD: Connecting on port {port} at {baud} baud using Frankkkkk's library. ---")
    try:
        # The new library uses a simpler Pylontech() class.
        # The constructor takes the device and baud rate.
        p = pylontech.Pylontech(port, baud)
        
        # The get_values() method should return all the useful data.
        print("Attempting to get values from BMS...")
        values = p.get_values()

        if values:
            print("\nSUCCESS! Received data from the BMS!")
            print("--- BMS Data ---")
            pprint.pprint(values)
            return True
        else:
            print("\nFAIL: Connection established, but received no data.")
            return False

    except serial.SerialException as e:
        print(f"\nFAIL: Could not open serial port {port}.")
        print(f"  Details: {e}")
        return False
    except Exception as e:
        print(f"\nFAIL: An unexpected error occurred: {e}")
        print("  This could be a timeout, a checksum error, or a protocol mismatch.")
        return False

if __name__ == "__main__":
    print("Starting test with new python-pylontech library...")
    # Test 1: Fast baud rate
    if not test_new_pylon_library(SERIAL_PORT, BAUD_RATE):
        print(f"\n--- First attempt failed. Trying slower baud rate. ---")
        # Test 2: Slow baud rate
        test_new_pylon_library(SERIAL_PORT, 9600)

    print("\n--- Test finished. ---")