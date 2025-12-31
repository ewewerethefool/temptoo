#include <Wire.h>
#include <SPI.h>
#include <Adafruit_BME280.h>
#include <WiFi.h>
#include <PubSubClient.h>
#include "bme280_mqtt.h"

Adafruit_BME280 bme; // I2C

void setup_bme280_mqtt(TwoWire *i2c_bus) {
    Serial.println("BME280 setup using provided I2C bus");
    if (!bme.begin(0x76, i2c_bus)) {
        Serial.println("Could not find a valid BME280 sensor, check wiring and address!");
        while (1) delay(10);
    }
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
