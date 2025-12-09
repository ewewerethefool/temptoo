# Staging: Bridge Fix + Deploy to stallion-2

This staging folder contains a fixed `bridge.py` and deploy script to replace the installed bridge on stallion-2.

## What's included
- `bridge.py.fixed`: Complete corrected bridge.py with proper websockets imports and handler signature.
- `deploy_fixed_bridge.sh`: Deploy script that backs up, copies the fixed file, and restarts the service.

## Run from stallion-1 (workstation)

1) Copy the fixed bridge.py and deploy script to stallion-2:

```bash
cd /home/jimmy/Arduino/ivegotthepower/websocket/staging
rsync -avz bridge.py.fixed deploy_fixed_bridge.sh jimmy@192.168.1.235:/tmp/bridge-fix/
```

2) Execute the deploy on stallion-2:

```bash
ssh -t jimmy@192.168.1.235 'sudo bash /tmp/bridge-fix/deploy_fixed_bridge.sh'
```

3) Verify service and port:

```bash
ssh jimmy@192.168.1.235 'journalctl -u websocket-bridge -n 50 --no-pager'
ssh jimmy@192.168.1.235 'ss -tulpn | grep ":8765"'
```

4) Test websocket:

```bash
wscat -c ws://192.168.1.235:8765
```

## Notes
- The fixed bridge.py has handler signature `async def _handle_websocket_client(self, websocket: WebSocketServerProtocol)` (no `path`).
- Imports: `from websockets.server import WebSocketServerProtocol, serve` and `from websockets.exceptions import ConnectionClosed`.
- Database schema init changed to `await self.db._init_schema()` to match DatabaseManager.
- Optional guard for metrics store when it's None.
