#include <Arduino.h>
#include <WiFi.h>
#include <SPI.h>
#include <lvgl.h>
#include <Adafruit_ILI9341.h>
#include <XPT2046_Touchscreen.h>
#include "src/ui/ui.h"
#include "src/websocket_client.h"
#include <ArduinoJson.h>

// Display and touch driver objects
Adafruit_ILI9341 tft = Adafruit_ILI9341(TFT_CS, TFT_DC);
XPT2046_Touchscreen ts(TOUCH_CS, TOUCH_IRQ);

// WiFi credentials
const char *WIFI_SSID = "Thirsty-2.4-re";
const char *WIFI_PASSWORD = "HailBoognish";

// WebSocket server
const char *WS_SERVER_IP = "192.168.1.235";
const uint16_t WS_SERVER_PORT = 8765;

// LVGL display setup (WAVESORUCE ESP32S3 LCD Touch 5B - 480x320)
#define SCREEN_WIDTH 480
#define SCREEN_HEIGHT 320

// SPI display pins (WAVESORUCE ESP32S3)
#define TFT_DC 8
#define TFT_CS 9
#define TFT_MOSI 11
#define TFT_MISO 13
#define TFT_SCK 12

// Touch screen pins
#define TOUCH_CS 10
#define TOUCH_IRQ 7

static lv_disp_draw_buf_t draw_buf;
static lv_color_t buf[SCREEN_WIDTH * SCREEN_HEIGHT / 10];

// Forward declarations for LVGL callbacks
void my_disp_flush(lv_disp_drv_t *disp, const lv_area_t *area, lv_color_t *color_p);
void my_touchpad_read(lv_indev_drv_t *indev_driver, lv_indev_data_t *data);
void on_ws_message(const char *data);
void update_ui_with_metric(const char* metric, float value);


void setup() {
    Serial.begin(115200);
    delay(1000);
    
    Serial.println("Initializing WAVESORUCE ESP32S3 LCD Touch...");
    
    // Initialize SPI for display
    SPI.begin(TFT_SCK, TFT_MISO, TFT_MOSI);
    
    // Initialize display
    tft.begin();
    tft.setRotation(1);  // 0=portrait, 1=landscape
    tft.fillScreen(ILI9341_BLACK);
    
    // Initialize touch screen
    ts.begin();
    ts.setRotation(1);
    
    Serial.println("Display initialized");
    
    // Initialize LVGL
    lv_init();
    
    // Setup display buffer
    lv_disp_draw_buf_init(&draw_buf, buf, NULL, SCREEN_WIDTH * SCREEN_HEIGHT / 10);
    
    // Setup display driver
    static lv_disp_drv_t disp_drv;
    lv_disp_drv_init(&disp_drv);
    disp_drv.hor_res = SCREEN_WIDTH;
    disp_drv.ver_res = SCREEN_HEIGHT;
    disp_drv.flush_cb = my_disp_flush;
    disp_drv.draw_buf = &draw_buf;
    lv_disp_drv_register(&disp_drv);
    
    // Setup input driver for touchpad
    static lv_indev_drv_t indev_drv;
    lv_indev_drv_init(&indev_drv);
    indev_drv.type = LV_INDEV_TYPE_POINTER;
    indev_drv.read_cb = my_touchpad_read;
    lv_indev_drv_register(&indev_drv);
    
    // Initialize UI
    ui_init();
    
    // Connect to WiFi
    Serial.println("\nStarting WiFi connection...");
    WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
    
    int attempts = 0;
    while (WiFi.status() != WL_CONNECTED && attempts < 20) {
        delay(500);
        Serial.print(".");
        attempts++;
    }
    
    if (WiFi.status() == WL_CONNECTED) {
        Serial.println("\nWiFi connected!");
        Serial.println(WiFi.localIP());
        
        // Initialize WebSocket client
        websocket_init(WS_SERVER_IP, WS_SERVER_PORT, on_ws_message);
    } else {
        Serial.println("\nFailed to connect to WiFi");
    }
}

void loop() {
    // Process WebSocket events
    websocket_tick();
    
    // Update UI
    ui_tick();
    
    // LVGL task handler
    lv_timer_handler();
    
    delay(5);
}

// Display flush callback for ILI9341
void my_disp_flush(lv_disp_drv_t *disp, const lv_area_t *area, lv_color_t *color_p) {
    uint32_t w = (area->x2 - area->x1 + 1);
    uint32_t h = (area->y2 - area->y1 + 1);
    
    tft.startWrite();
    tft.setAddrWindow(area->x1, area->y1, w, h);
    
    // Send pixel data in 16-bit RGB565 format
    uint8_t *buf = (uint8_t *)color_p;
    for (uint32_t i = 0; i < w * h; i++) {
        tft.writePixel(lv_color_to16(color_p[i]));
    }
    
    tft.endWrite();
    lv_disp_flush_ready(disp);
}

// Touchpad read callback for XPT2046
void my_touchpad_read(lv_indev_drv_t *indev_driver, lv_indev_data_t *data) {
    if (ts.touched()) {
        TS_Point p = ts.getPoint();
        
        // Map touch coordinates to screen coordinates
        // Adjust these values based on your calibration
        data->point.x = map(p.x, 0, 4095, 0, SCREEN_WIDTH);
        data->point.y = map(p.y, 0, 4095, 0, SCREEN_HEIGHT);
        data->state = LV_INDEV_STATE_PRESSED;
    } else {
        data->state = LV_INDEV_STATE_RELEASED;
    }
}

void on_ws_message(const char *data) {
    Serial.printf("[WS] RX: %s\n", data);
    StaticJsonDocument<200> doc;
    DeserializationError error = deserializeJson(doc, data);

    if (error) {
        Serial.print(F("deserializeJson() failed: "));
        Serial.println(error.f_str());
        return;
    }

    if (doc.is<JsonArray>() && doc.size() == 2) {
        const char* metric = doc[0];
        float value = doc[1];
        update_ui_with_metric(metric, value);
    }
}

void update_ui_with_metric(const char* metric, float value) {
    if (strcmp(metric, "magnum.INV_vdc") == 0) {
        lv_label_set_text_fmt(ui_lbl_magnum_inv_vdc, "%.1f V", value);
    } else if (strcmp(metric, "basen.status.pack_voltage_v") == 0) {
        lv_label_set_text_fmt(ui_lbl_basen_pack_voltage, "%.2f V", value);
    } else if (strcmp(metric, "basen.status.current_a") == 0) {
        lv_label_set_text_fmt(ui_lbl_basen_current, "%.1f A", value);
    } else if (strcmp(metric, "basen.status.soc_pct") == 0) {
        lv_bar_set_value(ui_bar_basen_soc, (int)value, LV_ANIM_ON);
        lv_label_set_text_fmt(ui_lbl_basen_soc, "%d%%", (int)value);
    }
    // Add more metrics here as needed
}
