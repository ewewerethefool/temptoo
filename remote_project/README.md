# Magnum + Basen Bridge

This project provides a bridge between Magnum and Basen devices and a WebSocket and MQTT interface for monitoring.

## Versions

*   **v1_magnum_working.py**: This version has a working implementation for the Magnum inverter. It provides WebSocket and MQTT data, including Home Assistant discovery.
*   **v2_basen_dev.py**: This version is under development to add support for the Basen BMS.

## How to Run

1.  Copy the desired script version to the remote machine (e.g., `scp complete_bridge_v1_magnum_working.py jimmy@192.168.1.235:/home/jimmy/complete_bridge.py`).
2.  SSH into the remote machine and run the `start_bridge.sh` script (e.g., `ssh jimmy@192.168.1.235 "/home/jimmy/start_bridge.sh"`).

## Current Status

### v1_magnum_working.py

*   **What works:**
    *   Reading data from the Magnum inverter.
    *   Calculating Magnum DC Power.
    *   Broadcasting Magnum data via WebSockets.
    *   Publishing Magnum data to MQTT.
    *   Home Assistant discovery for Magnum sensors.
*   **What doesn't work:**
    *   Basen BMS integration.

### v2_basen_dev.py

*   **What works:**
    *   Same as v1.
*   **What doesn't work:**
    *   Basen BMS integration is under development and not yet functional.

## Troubleshooting

*   Check the logs on the remote machine: `tail -f /tmp/complete_bridge.log`
*   Verify the MQTT broker settings in the script.
*   Ensure the `magdump` command is working correctly.
