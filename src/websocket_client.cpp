#include "websocket_client.h"
#include "ui/vars.h"
#include <string.h>
#include <WiFiClient.h>
#include <WiFi.h>
#include <ArduinoJson.h>

#define WS_DEBUG 1

static WiFiClient ws_client;
static ws_callback_t ws_callback = NULL;
static bool ws_connected = false;
static bool ws_handshake_done = false;
static const char *ws_server_ip = nullptr;
static uint16_t ws_server_port = 0;
static unsigned long last_reconnect = 0;
static const unsigned long RECONNECT_INTERVAL = 5000;

static char ws_payload_buffer[8192]; // Increased buffer size

// Forward declaration
bool parse_ws_frame(WiFiClient &client, char *out_payload, int &out_len);
bool ws_perform_handshake(WiFiClient &client);

void websocket_init(const char *server_ip, uint16_t port, ws_callback_t on_message_cb) {
    ws_server_ip = server_ip;
    ws_server_port = port;
    ws_callback = on_message_cb;
    ws_connected = false;
    ws_handshake_done = false;
    last_reconnect = 0;
    Serial.printf("[WS] Initialized for %s:%d\n", server_ip, port);
}

void websocket_disconnect() {
    if (ws_client.connected()) {
        ws_client.stop();
    }
    ws_connected = false;
    ws_handshake_done = false;
    set_var_wifi_state(0);
}

void websocket_tick() {
    if (WiFi.status() != WL_CONNECTED) {
        if (ws_connected) {
#if WS_DEBUG
            Serial.println("[WS-DBG] WiFi disconnected, stopping client.");
#endif
            websocket_disconnect();
        }
        // Add a small delay if WiFi is not connected to prevent spamming
        delay(1000);
        return;
    }

    if (!ws_connected) {
        if (millis() - last_reconnect >= RECONNECT_INTERVAL) {
            last_reconnect = millis();
#if WS_DEBUG
            Serial.println("[WS-DBG] Attempting to reconnect...");
#endif
            if (ws_server_ip && ws_client.connect(ws_server_ip, ws_server_port)) {
#if WS_DEBUG
                Serial.printf("[WS-DBG] TCP connected to %s:%d\n", ws_server_ip, ws_server_port);
#endif
                if (ws_perform_handshake(ws_client)) {
                    ws_connected = true;
                    ws_handshake_done = true;
                    set_var_wifi_state(1);
#if WS_DEBUG
                    Serial.println("[WS-DBG] WebSocket connection successful.");
#endif
                } else {
#if WS_DEBUG
                    Serial.println("[WS-DBG] Handshake failed.");
#endif
                    ws_client.stop();
                }
            } else {
#if WS_DEBUG
                Serial.println("[WS-DBG] TCP connection failed.");
#endif
                set_var_wifi_state(0); // Explicitly set disconnected state
            }
        }
    }

    if (ws_connected && ws_client.connected()) {
        int payload_len = 0;
        while (ws_client.available() > 0) {
#if WS_DEBUG
            Serial.printf("[WS-DBG] %d bytes available\n", ws_client.available());
#endif
            if (parse_ws_frame(ws_client, ws_payload_buffer, payload_len)) {
                if (payload_len > 0) {
#if WS_DEBUG
                    Serial.printf("[WS-DBG] Parsed frame, payload len: %d\n", payload_len);
                    ws_payload_buffer[payload_len] = 0; // Null-terminate for printing
                    Serial.printf("[WS-DBG] Payload: %s\n", ws_payload_buffer);
#endif
                    if (ws_callback) {
                        ws_callback(ws_payload_buffer);
                    }
                }
            } else {
#if WS_DEBUG
                Serial.println("[WS-DBG] Frame parse failed or incomplete.");
#endif
                break; // Incomplete frame, wait for more data
            }
        }
        if (!ws_client.connected()) {
#if WS_DEBUG
            Serial.println("[WS-DBG] Client disconnected from server.");
#endif
            websocket_disconnect();
        }
    }
}

bool websocket_is_connected() {
    return ws_connected && ws_client.connected();
}

void websocket_set_callback(ws_callback_t callback) {
    ws_callback = callback;
}

bool ws_perform_handshake(WiFiClient &client) {
    client.print("GET / HTTP/1.1\r\n");
    client.printf("Host: %s:%d\r\n", ws_server_ip, ws_server_port);
    client.print("Upgrade: websocket\r\n");
    client.print("Connection: Upgrade\r\n");
    client.print("Sec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==\r\n");
    client.print("Sec-WebSocket-Version: 13\r\n");
    client.print("\r\n");

#if WS_DEBUG
    Serial.println("[WS-DBG] Handshake request sent.");
#endif

    unsigned long timeout = millis();
    while (client.connected() && !client.available()) {
        if (millis() - timeout > 5000) {
#if WS_DEBUG
            Serial.println("[WS-DBG] Handshake response timeout.");
#endif
            return false;
        }
    }

    String line;
    bool server_accept = false;
    while (client.available()) {
        line = client.readStringUntil('\n');
        line.trim();
#if WS_DEBUG
        Serial.printf("[WS-DBG] RX-HDR: %s\n", line.c_str());
#endif
        if (line.startsWith("Sec-WebSocket-Accept: s3pPLMBiTxaQ9kYGzzhZRbK+xOo=")) {
            server_accept = true;
        }
        if (line.length() == 0) {
            // End of headers
            break;
        }
    }

#if WS_DEBUG
    if (server_accept) {
        Serial.println("[WS-DBG] Handshake accepted by server.");
    } else {
        Serial.println("[WS-DBG] Handshake not accepted by server.");
    }
#endif

    return server_accept;
}

bool parse_ws_frame(WiFiClient &client, char *out_payload, int &out_len) {
    if (client.available() < 2) {
        return false; // Not enough data for a minimal frame
    }

    byte header[2];
    if (client.readBytes(header, 2) != 2) {
        return false;
    }

    bool fin = header[0] & 0x80;
    byte opcode = header[0] & 0x0F;
    bool masked = header[1] & 0x80;
    uint64_t payload_len = header[1] & 0x7F;

#if WS_DEBUG
    Serial.printf("[WS-FRAME] FIN: %d, Opcode: %d, Masked: %d, Initial payload len: %llu\n", fin, opcode, masked, payload_len);
#endif

    if (opcode == 0x8) { // Close frame
#if WS_DEBUG
        Serial.println("[WS-FRAME] Received close frame.");
#endif
        // Read the rest of the frame to keep the connection clean
        uint16_t close_code = 0;
        if (payload_len >= 2) {
            byte close_payload[2];
            client.readBytes(close_payload, 2);
            close_code = (close_payload[0] << 8) | close_payload[1];
#if WS_DEBUG
            Serial.printf("[WS-FRAME] Close code: %d\n", close_code);
#endif
        }
        websocket_disconnect();
        return false;
    }
    
    if (opcode != 0x1) { // We only support text frames
#if WS_DEBUG
        Serial.printf("[WS-FRAME] Unsupported opcode: %d\n", opcode);
#endif
        // Skip the frame
        for(uint64_t i = 0; i < payload_len; i++) client.read();
        return true; // Frame is "handled" by skipping it
    }

    if (payload_len == 126) {
        if (client.available() < 2) return false;
        byte extended_len[2];
        client.readBytes(extended_len, 2);
        payload_len = (extended_len[0] << 8) | extended_len[1];
    } else if (payload_len == 127) {
        if (client.available() < 8) return false;
        byte extended_len[8];
        client.readBytes(extended_len, 8);
        payload_len = ((uint64_t)extended_len[0] << 56) | ((uint64_t)extended_len[1] << 48) | ((uint64_t)extended_len[2] << 40) | ((uint64_t)extended_len[3] << 32) | ((uint64_t)extended_len[4] << 24) | ((uint64_t)extended_len[5] << 16) | ((uint64_t)extended_len[6] << 8) | (uint64_t)extended_len[7];
    }

#if WS_DEBUG
    Serial.printf("[WS-FRAME] Final Payload Len: %llu\n", payload_len);
#endif

    if (client.available() < payload_len) {
#if WS_DEBUG
        Serial.printf("[WS-FRAME] Incomplete payload: got %d, need %llu\n", client.available(), payload_len);
#endif
        // This is where things get tricky. We should not have read the header.
        // A robust client would buffer the header and wait.
        // For now, we'll treat this as a failure and let the next tick try again.
        // To prevent being stuck, we should probably disconnect.
        return false;
    }

    if (payload_len > 8191) {
#if WS_DEBUG
        Serial.println("[WS-FRAME] Payload too large for buffer!");
#endif
        // Discard payload to prevent buffer overflow
        for (uint64_t i = 0; i < payload_len; i++) {
            if(client.read() == -1) {
#if WS_DEBUG
                Serial.println("[WS-FRAME] Failed to discard large payload.");
#endif
                return false;
            }
        }
        out_len = 0;
        return true; // Frame is processed (by discarding), no payload to return
    }

    if (client.readBytes(out_payload, payload_len) != payload_len) {
#if WS_DEBUG
        Serial.println("[WS-FRAME] Failed to read full payload.");
#endif
        return false;
    }
    
    out_len = payload_len;
    out_payload[out_len] = 0; // Null-terminate

    return true;
}