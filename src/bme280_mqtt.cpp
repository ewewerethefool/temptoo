#include <Wire.h>
#include <SPI.h>
#include <Adafruit_BME280.h>
#include <WiFi.h>
#include <PubSubClient.h>
#include "bme280_mqtt.h"
#include <ArduinoJson.h>

Adafruit_BME280 bme; // I2C

void setup_bme280_mqtt(TwoWire *i2c_bus) {
    Serial.println("BME280 setup using provided I2C bus");
    if (!bme.begin(0x76, i2c_bus)) {
        Serial.println("Could not find a valid BME280 sensor, check wiring and address!");
        while (1) delay(10);
    }
}

void loop_bme280_mqtt(PubSubClient &client, const char* state_topic, const char* availability_topic) { 
  float temperature = bme.readTemperature();
  float humidity = bme.readHumidity();
  float pressure = bme.readPressure() / 100.0F;

  // Check if any reading failed
  if (isnan(temperature) || isnan(humidity) || isnan(pressure)) {
      Serial.println("Failed to read from BME sensor!");
      client.publish(availability_topic, "offline", true);
      return;
  }

  Serial.println("-- BME280 Reading --");
  Serial.print("Temperature = ");
  Serial.print(temperature);
  Serial.println(" *C");

  Serial.print("Humidity = ");
  Serial.print(humidity);
  Serial.println(" %");

  Serial.print("Pressure = ");
  Serial.print(pressure);
  Serial.println(" hPa");
  Serial.println();

  // Create JSON payload
  JsonDocument doc;
  doc["temperature"] = temperature;
  doc["humidity"] = humidity;
  doc["pressure"] = pressure;

  char buffer[256];
  size_t n = serializeJson(doc, buffer);

  // Publish sensor data and availability
  client.publish(state_topic, buffer, n);
  client.publish(availability_topic, "online", true);
}
