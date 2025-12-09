# One-shot Fixer for WebSocket Bridge (stallion-2)

Use this from the shared directory on stallion-2 (RPi4) to fix common issues and restart the new bridge.

## Steps

1. Copy this `tools/` folder to stallion-2 (or mount the shared directory).
2. Run the fixer as root:

```bash
cd /home/jimmy/Arduino/ivegotthepower/websocket/tools
sudo bash fix_bridge.sh
```

## What it does
- Ensures `/var/log/bridge` exists and is writable
- Patches systemd unit to use `MemoryMax=` instead of deprecated `MemoryLimit=`
- Stops old bridge processes and anything listening on port `8765`
- Fixes `bridge.py` WebSocket handler signature (no `path`) and uses `serve` from `websockets.server`
- Restarts `websocket-bridge` service and verifies port `8765` is listening

## Verify
- On stallion-2:
```bash
sudo journalctl -u websocket-bridge -f
```
- From workstation:
```bash
wscat -c ws://192.168.1.235:8765
```

If you still cannot connect, check which process is on 8765:
```bash
sudo netstat -tulpn | grep 8765
```
