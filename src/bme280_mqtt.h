#ifndef BME280_MQTT_H
#define BME280_MQTT_H

#include <Wire.h>

void setup_bme280_mqtt(TwoWire *i2c_bus);
void loop_bme280_mqtt();

#endif // BME280_MQTT_H
