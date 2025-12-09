#ifndef WEBSOCKET_CLIENT_H
#define WEBSOCKET_CLIENT_H

#ifdef __cplusplus
extern "C" {
#endif
#include <stdint.h>


typedef void (*ws_callback_t)(const char *data);

// Initialize WebSocket client
void websocket_init(const char *server_ip, uint16_t port, ws_callback_t on_message_cb);

// Disconnect WebSocket
void websocket_disconnect();

// Process WebSocket events (call in your main loop)
void websocket_tick();

// Check if connected
bool websocket_is_connected();

// Register callback for received data
void websocket_set_callback(ws_callback_t callback);

#ifdef __cplusplus
}
#endif

#endif // WEBSOCKET_CLIENT_H
