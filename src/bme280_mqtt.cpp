#include <Wire.h>
#include <SPI.h>
#include <Adafruit_BME280.h>
#include <WiFi.h>
#include <PubSubClient.h>
#include "bme280_mqtt.h"

#define BME_SCK 18
#define BME_MISO 19
#define BME_MOSI 23
#define BME_CS 5

Adafruit_BME280 bme; // I2C

extern const char* ssid;
extern const char* password;
extern const char* mqtt_server;

extern WiFiClient espClient;
extern PubSubClient client;

void setup_bme280_mqtt() {
  Serial.println(F("BME280 test"));

  unsigned status;
  
  // The board initializes the I2C bus. We just need to begin the sensor.
  // Wire.begin(8, 9); // Explicitly begin I2C on SDA=8, SCL=9 - THIS IS THE CONFLICT
  // delay(100); // Add a small delay
  // default settings
  status = bme.begin(0x76);  
  if (!status) {
    Serial.println("Could not find a valid BME280 sensor, check wiring and address!");
    while (1);
  }
  
  Serial.println("-- BME280 Initialized --");
}

void loop_bme280_mqtt() { 
  float temperature = bme.readTemperature();
  float humidity = bme.readHumidity();
  float pressure = bme.readPressure() / 100.0F;

  Serial.print("Temperature = ");
  Serial.print(temperature);
  Serial.println(" *C");

  Serial.print("Humidity = ");
  Serial.print(humidity);
  Serial.println(" %");

  Serial.print("Pressure = ");
  Serial.print(pressure);
  Serial.println(" hPa");

  char tempString[8];
  dtostrf(temperature, 1, 2, tempString);
  client.publish("bme280/temperature", tempString);

  char humString[8];
  dtostrf(humidity, 1, 2, humString);
  client.publish("bme280/humidity", humString);

  char presString[8];
  dtostrf(pressure, 1, 2, presString);
  client.publish("bme280/pressure", presString);
}
