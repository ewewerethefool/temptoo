#ifndef BME280_MQTT_H
#define BME280_MQTT_H

#include <Wire.h>

#include <PubSubClient.h>
#include <ArduinoJson.h>

void setup_bme280_mqtt(TwoWire *i2c_bus);
void loop_bme280_mqtt(PubSubClient &client, const char* state_topic, const char* availability_topic);

#endif // BME280_MQTT_H
