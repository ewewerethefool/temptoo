"""
WebSocket server for UI clients.
"""
import asyncio
import json
import logging
from collections import deque
import websockets.exceptions
from .config import CONFIG

logger = logging.getLogger(__name__)

CLIENTS = set()
WS_HISTORY_BUFFER = deque(maxlen=CONFIG['websocket']['history_size'])

async def broadcast(message):
    """Send to all WebSocket clients."""
    WS_HISTORY_BUFFER.append(message)
    if not CLIENTS:
        return
    
    try:
        data = json.dumps(message, separators=(",", ":"))
    except Exception as e:
        logger.info(f"[broadcast] JSON error: {e}")
        return
    
    # Use a copy of the set for safe iteration
    for ws in list(CLIENTS):
        try:
            await ws.send(data)
        except Exception:
            # The connection is likely closed, remove it
            CLIENTS.discard(ws)

async def ws_handler(ws, app_state):
    """Handle WebSocket client connection."""
    addr = ws.remote_address
    logger.info(f"WebSocket client connected: {addr} on path {ws.path if hasattr(ws, 'path') else 'N/A'}")
    CLIENTS.add(ws)
    try:
        await ws.send(json.dumps({"source": "BRIDGE", "event": "hello", "msg": "Complete bridge ready"}))
        
        # Send current state
        logger.info(f"Sending initial state ({len(app_state.metric_last)} metrics) to {addr}")
        for metric_id, value in app_state.metric_last.items():
            await ws.send(json.dumps([metric_id, value]))
            await asyncio.sleep(0.01)  # Small delay
        
        # Send history
        logger.info(f"Sending history ({len(WS_HISTORY_BUFFER)} items) to {addr}")
        for msg in list(WS_HISTORY_BUFFER):
            await ws.send(json.dumps(msg))
            await asyncio.sleep(0.01)  # Small delay
            
        await broadcast({"source": "BRIDGE", "event": "ws_client_connected", "addr": str(addr)})
        
        # Keep connection open and listen for messages (if any)
        async for _ in ws:
            pass
    except websockets.exceptions.ConnectionClosed:
        logger.info(f"WebSocket client disconnected: {addr}")
    finally:
        CLIENTS.discard(ws)
        await broadcast({"source": "BRIDGE", "event": "ws_client_disconnected", "addr": str(addr)})