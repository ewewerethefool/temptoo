#include <Arduino.h>
#include <WiFi.h>
#include <esp_display_panel.hpp>
#include <lvgl.h>
#include <time.h>
#include "ui/ui.h"
#include "ui/vars.h"
#include "lvgl_v8_port.h"
#include "websocket_client.h"
#include "wifi_config.h"
#include "ui_updater.h"

#include <ArduinoJson.h>

using esp_panel::board::Board;
static Board *g_board = nullptr;
static bool   g_ui_inited = false;

// NTP server configuration
const char* ntpServer = "pool.ntp.org";
const long  gmtOffset_sec = -18000;  // EST = UTC-5
const int   daylightOffset_sec = 0;

// Update clock display
void update_clock() {
    struct tm timeinfo;
    if(!getLocalTime(&timeinfo)){
        set_var_time_str("--:--");
        return;
    }
    
    char timeStr[20];
    strftime(timeStr, sizeof(timeStr), "%m/%d/%y %H:%M", &timeinfo);
    set_var_time_str(timeStr);
}

// 50 ms LVGL timer callback
static void ui_timer_cb(lv_timer_t *)
{
  if (g_ui_inited) {
    ui_tick();
  }
}

// 1 second clock update callback
static void clock_timer_cb(lv_timer_t *)
{
  if (g_ui_inited) {
    update_clock();
  }
}

void process_websocket_message(const char *payload) {
    Serial.printf("[WS] Received payload, length: %d\n", strlen(payload));
    StaticJsonDocument<8192> doc; // Match buffer size
    DeserializationError error = deserializeJson(doc, payload);

    if (error) {
        Serial.print(F("[JSON] deserializeJson() failed: "));
        Serial.println(error.c_str());
        return;
    }
    Serial.println("[JSON] Deserialization successful.");

    const char* type = doc["type"];

    if (type && strcmp(type, "state_batch") == 0) {
        Serial.println("[WS] Processing state_batch");
        JsonObject payload_obj = doc["payload"].as<JsonObject>();
        for (JsonPair kv : payload_obj) {
            const char* key = kv.key().c_str();
            JsonVariant value = kv.value();
            // Serial.printf("[WS] Processing state: %s = %s\n", key, value.as<String>().c_str());
            update_ui_variable(key, value);
        }
    } else if (type && strcmp(type, "history_batch") == 0) {
        Serial.println("[WS] Processing history_batch...");
        JsonArray payload_arr = doc["payload"].as<JsonArray>();
        for (JsonVariant v : payload_arr) {
            JsonArray item = v.as<JsonArray>();
            const char* key = item[0];
            JsonVariant value = item[1];
            // Serial.printf("[WS] Processing history: %s = %s\n", key, value.as<String>().c_str());
            update_ui_variable(key, value);
        }
    } else if (doc.is<JsonArray>()) {
        // Handle single metric update [key, value]
        JsonArray arr = doc.as<JsonArray>();
        const char* key = arr[0];
        JsonVariant value = arr[1];
        // Serial.printf("[WS] Processing single metric: %s = %s\n", key, value.as<String>().c_str());
        update_ui_variable(key, value);
    }
}

void setup() {
    // ULTRA-EARLY BOOT MARKER (catch crashes immediately)
    Serial.begin(115200);
    delay(50);
    Serial.println("\n\n=== APP BOOT START ===");
    Serial.flush();
    delay(100);
    Serial.println("[ivegotthepower] Starting setup");

    // 1) Board bring-up
    Serial.println("Step 1: Initializing Board");
    g_board = new Board();
    if (!g_board) { 
        Serial.println("[ERR] new Board() failed"); 
        while(true) delay(1000); 
    }

    g_board->init();
    Serial.printf("[mem] post-init heap=%u psram=%u\n",
                  (unsigned)ESP.getFreeHeap(), (unsigned)ESP.getFreePsram());

    bool ok = g_board->begin();
    Serial.printf("board->begin() -> %d\n", (int)ok);
    if (!ok) {
        Serial.println("[ERR] board->begin() failed");
        while(true) delay(1000);
    }

    // 2) LVGL port init
    Serial.println("Step 2: Initializing LVGL port");
    
    // Set black background
    if (lv_disp_get_default()) {
        lv_disp_t *disp = lv_disp_get_default();
        lv_disp_set_bg_color(disp, lv_color_hex(0x000000));
        lv_disp_set_bg_opa(disp, LV_OPA_COVER);
    }
    
    lvgl_port_init(g_board->getLCD(), g_board->getTouch());
    
    // Clear theme
    do { 
        lv_disp_t *d = lv_disp_get_default(); 
        if(d) lv_disp_set_theme(d, NULL); 
        lv_obj_t *root = lv_scr_act(); 
        lv_obj_remove_style_all(root); 
        lv_obj_set_style_bg_color(root, lv_color_hex(0x000000), 0); 
        lv_obj_set_style_bg_opa  (root, LV_OPA_COVER, 0); 
    } while(0);
    
    // Ensure background is set
    if (lv_disp_get_default()) {
        lv_disp_t *disp = lv_disp_get_default();
        lv_disp_set_bg_color(disp, lv_color_hex(0x000000));
        lv_disp_set_bg_opa  (disp, LV_OPA_COVER);
    }
    
    lv_obj_t *root = lv_scr_act();
    lv_obj_set_style_bg_color(root, lv_color_hex(0x000000), 0);
    lv_obj_set_style_bg_opa  (root, LV_OPA_COVER, 0);
    lv_obj_clear_flag(root, LV_OBJ_FLAG_SCROLLABLE);
    lv_obj_set_scrollbar_mode(root, LV_SCROLLBAR_MODE_OFF);
    lv_obj_set_style_border_width(root, 0, 0);
    lv_obj_set_style_outline_width(root, 0, 0);
    lv_obj_set_style_shadow_width(root, 0, 0);

    // 3) Initialize the UI
    Serial.println("Step 3: Initializing UI");
    lvgl_port_lock(-1);
    ui_init();
    lvgl_port_unlock();
    g_ui_inited = true;

    // 4) Create LVGL timers
    lv_timer_create(ui_timer_cb, 50, NULL);     // UI updates every 50ms
    lv_timer_create(clock_timer_cb, 1000, NULL); // Clock updates every 1 second

    // 5) Initialize WiFi (required before WebSocket)
    Serial.println("Step 4: Initializing WiFi");
    WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
    
    int attempts = 0;
    while (WiFi.status() != WL_CONNECTED && attempts < 20) {
        delay(500);
        Serial.print(".");
        attempts++;
    }
    
    if (WiFi.status() == WL_CONNECTED) {
        Serial.println("\nWiFi connected!");
        Serial.print("IP address: ");
        Serial.println(WiFi.localIP());
        
        // Initialize NTP time sync
        Serial.println("Configuring NTP time...");
        configTime(gmtOffset_sec, daylightOffset_sec, ntpServer);
        update_clock(); // Initial clock update
    } else {
        Serial.println("\nFailed to connect to WiFi");
    }

    // 6) Initialize WebSocket
    Serial.println("Step 5: Initializing WebSocket");
    websocket_init(SERVER_IP, SERVER_PORT, &process_websocket_message);

    Serial.println("[ivegotthepower] Setup complete");
}

void loop() {
    // WebSocket loop
    websocket_tick();
    delay(10);
}

