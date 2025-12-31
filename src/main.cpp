#include <Arduino.h>
#include <WiFi.h>
#include <esp_display_panel.hpp>
#include <lvgl.h>
#include <time.h>
#include "ui/ui.h"
#include "ui/vars.h"
#include "lvgl_v8_port.h"
#include "wifi_config.h"
#include "ui_updater.h"

#include <PubSubClient.h> // Using MQTT instead of WebSockets

// BME280 Sensor Libraries
#include <Wire.h>
#include <Adafruit_Sensor.h>
#include <Adafruit_BME280.h>

using esp_panel::board::Board;
static Board *g_board = nullptr;
static bool   g_ui_inited = false;

// --- BME280 Sensor Configuration ---
Adafruit_BME280 bme; // I2C
unsigned long lastBmeRead = 0;
const long bmeReadInterval = 60000; // Read every 60 seconds

// --- MQTT Configuration ---
const char* mqtt_server = "192.168.1.235";
const int mqtt_port = 1883;

// --- Unique Device Identification ---
// DEVICE_LOCATION is set in platformio.ini
#define STRINGIFY(x) #x
#define TOSTRING(x) STRINGIFY(x)
const char* device_location = TOSTRING(DEVICE_LOCATION);
String device_id = "esp32-ui-" + String(device_location);
String device_name = String(device_location) + " Environment Sensor";

// --- MQTT Topics ---
String state_topic = String(device_location) + "/sensor/bme280";
String availability_topic = String(device_location) + "/sensor/bme280/status";

const char* mqtt_topic_subscribe[] = {"basen/#", "magnum/#"};
const int num_topics = 2;
WiFiClient espClient;
PubSubClient client(espClient);
unsigned long lastMsg = 0;
#define MSG_BUFFER_SIZE	(50)
char msg[MSG_BUFFER_SIZE];

// --- NTP server configuration
const char* ntpServer = "pool.ntp.org";
const long  gmtOffset_sec = -18000;  // EST = UTC-5
const int   daylightOffset_sec = 0;

// --- Home Assistant MQTT Discovery ---
void publish_ha_discovery() {
    JsonDocument doc;
    char buffer[1024];

    // --- Temperature Sensor ---
    doc.clear();
    JsonObject device = doc.createNestedObject("device");
    device["identifiers"][0] = device_id;
    device["name"] = device_name;
    device["manufacturer"] = "Waveshare";
    device["model"] = "ESP32-S3-Touch-LCD-5 with BME280";
    doc["name"] = "Temperature";
    doc["unique_id"] = device_id + "_temperature";
    doc["state_topic"] = state_topic;
    doc["value_template"] = "{{ value_json.temperature }}";
    doc["device_class"] = "temperature";
    doc["unit_of_measurement"] = "°C";
    doc["availability_topic"] = availability_topic;
    serializeJson(doc, buffer);
    String temp_topic = "homeassistant/sensor/" + device_id + "_temperature/config";
    client.publish(temp_topic.c_str(), buffer, true);

    // --- Humidity Sensor ---
    doc.clear();
    device = doc.createNestedObject("device");
    device["identifiers"][0] = device_id;
    device["name"] = device_name;
    device["manufacturer"] = "Waveshare";
    device["model"] = "ESP32-S3-Touch-LCD-5 with BME280";
    doc["name"] = "Humidity";
    doc["unique_id"] = device_id + "_humidity";
    doc["state_topic"] = state_topic;
    doc["value_template"] = "{{ value_json.humidity }}";
    doc["device_class"] = "humidity";
    doc["unit_of_measurement"] = "%";
    doc["availability_topic"] = availability_topic;
    serializeJson(doc, buffer);
    String hum_topic = "homeassistant/sensor/" + device_id + "_humidity/config";
    client.publish(hum_topic.c_str(), buffer, true);

    // --- Pressure Sensor ---
    doc.clear();
    device = doc.createNestedObject("device");
    device["identifiers"][0] = device_id;
    device["name"] = device_name;
    device["manufacturer"] = "Waveshare";
    device["model"] = "ESP32-S3-Touch-LCD-5 with BME280";
    doc["name"] = "Pressure";
    doc["unique_id"] = device_id + "_pressure";
    doc["state_topic"] = state_topic;
    doc["value_template"] = "{{ value_json.pressure }}";
    doc["device_class"] = "pressure";
    doc["unit_of_measurement"] = "hPa";
    doc["availability_topic"] = availability_topic;
    serializeJson(doc, buffer);
    String pres_topic = "homeassistant/sensor/" + device_id + "_pressure/config";
    client.publish(pres_topic.c_str(), buffer, true);
}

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

// --- NEW: MQTT Callback and Reconnect Logic ---
void mqtt_callback(char* topic, byte* payload, unsigned int length) {
  // Create a null-terminated payload string for easy conversion
  char payload_str[length + 1];
  memcpy(payload_str, payload, length);
  payload_str[length] = '\0';
  String value_str(payload_str);
  float value = value_str.toFloat();

  // --- Map MQTT topics directly to UI variables ---
  String topic_str(topic);

  // Basen BMS Topics
  if (topic_str.endsWith("basen/status/soc_pct")) {
    set_var_basen_soc_pct(value);
  } else if (topic_str.endsWith("basen/status/pack_voltage_v")) {
    set_var_basen_voltage_v(value);
  } else if (topic_str.endsWith("basen/status/current_a")) {
    set_var_basen_current_a(value);
  } else if (topic_str.endsWith("basen/status/power_w")) {
    set_var_basen_power_w(value);
  } else if (topic_str.endsWith("basen/status/temp_avg_c")) {
    set_var_basen_temp_avg_c(value);
  } else if (topic_str.endsWith("basen/status/temp_mosfet_c")) {
    set_var_basen_temp_mosfet_c(value);
  } else if (topic_str.endsWith("basen/status/temp_ambient_c")) {
    set_var_basen_temp_ambient_c(value);
  } else if (topic_str.endsWith("basen/temp/sensor_1_c")) {
      set_var_basen_temp_1_c(value);
  } else if (topic_str.endsWith("basen/temp/sensor_2_c")) {
      set_var_basen_temp_2_c(value);
  } else if (topic_str.endsWith("basen/temp/sensor_3_c")) {
      set_var_basen_temp_3_c(value);
  } else if (topic_str.endsWith("basen/temp/sensor_4_c")) {
      set_var_basen_temp_4_c(value);
  }
  // Magnum Inverter Topics
  else if (topic_str.endsWith("magnum/inverter/vdc")) {
    set_var_inv_vdc(value);
  } else if (topic_str.endsWith("magnum/inverter/adc")) {
    set_var_inv_adc(value);
  } else if (topic_str.endsWith("magnum/inverter/ac_out_power")) {
    set_var_inv_power(value);
  } else if (topic_str.endsWith("magnum/inverter/tfmr")) {
    set_var_inv_temp_tfmr(value);
  } else if (topic_str.endsWith("magnum/inverter/fet")) {
    set_var_inv_temp_fet(value);
  }
  // PT100 Solar Charger can be added here if needed
  // else if (topic_str.endsWith("magnum/pt100/power_w")) { ... }
}

void mqtt_reconnect() {
  // Loop until we're reconnected
  while (!client.connected()) {
    Serial.print("Attempting MQTT connection...");
    // Attempt to connect with a unique client ID and Last Will & Testament
    if (client.connect(device_id.c_str(), availability_topic.c_str(), 1, true, "offline")) {
      Serial.println("connected");
      // Publish HA discovery messages
      publish_ha_discovery();
      // Announce online status
      client.publish(availability_topic.c_str(), "online", true);
      // Subscribe to all relevant topics
      for (int i = 0; i < num_topics; i++) {
        client.subscribe(mqtt_topic_subscribe[i]);
      }
    } else {
      Serial.print("failed, rc=");
      Serial.print(client.state());
      Serial.println(" try again in 5 seconds");
      // Wait 5 seconds before retrying
      delay(5000);
    }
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

    // 3) Initialize the BME280 Sensor
    Serial.println("Step 3: Initializing BME280 Sensor");
    Wire.begin(8, 9); // Explicitly begin I2C on SDA=8, SCL=9
    if (!bme.begin(0x76)) {
        Serial.println("Could not find a valid BME280 sensor, check wiring!");
    } else {
        Serial.println("BME280 Sensor Found!");
    }

    // 4) Initialize the UI
    Serial.println("Step 4: Initializing UI");
    lvgl_port_lock(-1);
    ui_init();
    lvgl_port_unlock();
    g_ui_inited = true;

    // 5) Create LVGL timers
    lv_timer_create(ui_timer_cb, 50, NULL);     // UI updates every 50ms
    lv_timer_create(clock_timer_cb, 1000, NULL); // Clock updates every 1 second

    // 6) Initialize WiFi (required before MQTT)
    Serial.println("Step 5: Initializing WiFi");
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

    // 7) Initialize MQTT
    Serial.println("Step 6: Initializing MQTT");
    client.setServer(mqtt_server, mqtt_port);
    client.setCallback(mqtt_callback);

    Serial.println("[ivegotthepower] Setup complete");
}

void loop() {
    // MQTT loop
    if (!client.connected()) {
      mqtt_reconnect();
    }
    client.loop();

    // BME280 sensor read loop
    unsigned long now = millis();
    if (now - lastBmeRead > bmeReadInterval) {
        lastBmeRead = now;

        float temp = bme.readTemperature();
        float hum = bme.readHumidity();
        float pres = bme.readPressure() / 100.0F; // Convert to hPa

        if (!isnan(temp) && !isnan(hum) && !isnan(pres)) {
            JsonDocument doc;
            doc["temperature"] = temp;
            doc["humidity"] = hum;
            doc["pressure"] = pres;

            char buffer[256];
            serializeJson(doc, buffer);
            
            if (client.publish(state_topic.c_str(), buffer)) {
                Serial.printf("Published BME280 data: %s\n", buffer);
            } else {
                Serial.println("Failed to publish BME280 data.");
            }
        } else {
            Serial.println("Failed to read from BME280 sensor.");
        }
    }

    delay(10);
}

