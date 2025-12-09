# Home Assistant Integration via MQTT - Complete Setup

## Why MQTT is the easiest choice:
1. **Zero HA configuration** - Auto-discovery does everything
2. **Works instantly** - No custom integrations to write
3. **Rock solid** - MQTT is the standard for IoT/HA
4. **Your ESP32 already supports it** - Can use same broker

---

## Step 1: Install MQTT Broker (on your Pi)

```bash
ssh jimmy@192.168.1.235

sudo apt-get update
sudo apt-get install -y mosquitto mosquitto-clients python3-paho-mqtt

# Enable and start
sudo systemctl enable mosquitto
sudo systemctl start mosquitto

# Test it
mosquitto_pub -h localhost -t test -m "hello"
mosquitto_sub -h localhost -t test -C 1
```

---

## Step 2: Add MQTT to your WebSocket Bridge

Add this to `/opt/websocket-bridge/bridge/bridge.py` (around line 20):

```python
import paho.mqtt.client as mqtt

# Connect to MQTT broker
mqtt_client = mqtt.Client()
mqtt_client.connect("localhost", 1883, 60)
mqtt_client.loop_start()
```

Then in your data publishing function (around line 150), add MQTT publishing:

```python
# After websocket broadcast, also publish to MQTT
for key, value in data.items():
    topic = f"homeassistant/sensor/{source.lower()}_{key}/state"
    mqtt_client.publish(topic, value)
    
    # Auto-discovery config (only needs to run once per sensor)
    config_topic = f"homeassistant/sensor/{source.lower()}_{key}/config"
    config = {
        "name": f"{source} {key}",
        "state_topic": topic,
        "unique_id": f"{source}_{key}",
        "device": {
            "identifiers": [source.lower()],
            "name": source,
            "manufacturer": "IveGotThePower"
        }
    }
    mqtt_client.publish(config_topic, json.dumps(config), retain=True)
```

---

## Step 3: Configure Home Assistant

In Home Assistant, go to:
**Settings → Devices & Services → Add Integration → MQTT**

Configuration:
- Broker: `192.168.1.235` (or whatever your Pi's IP is)
- Port: `1883`
- Username: (leave blank for now)
- Password: (leave blank for now)

Click **Submit**.

**Done!** All your sensors will auto-appear under:
- **Settings → Devices & Services → MQTT → Devices**

---

## What you'll see in Home Assistant:

### BASEN BMS Device:
- `sensor.basen_soc` - Battery %
- `sensor.basen_voltage` - Voltage
- `sensor.basen_current` - Current
- `sensor.basen_power` - Power
- `sensor.basen_temp_mosfet` - MOSFET temp
- `sensor.basen_temp_bms` - BMS temp
- (all 16 cells as individual sensors)

### Magnum Inverter Device:
- `sensor.magnum_inv_vdc` - DC voltage
- `sensor.magnum_inv_aacout` - AC output amps
- `sensor.magnum_inv_vacout` - AC output volts
- `sensor.magnum_inv_fet` - FET temp
- `sensor.magnum_inv_tfmr` - Transformer temp
- `sensor.magnum_inv_fault_text` - Status

### PT-100 Charge Controller Device:
- `sensor.magnum_pt_battery` - Battery volts
- `sensor.magnum_pt_battery_amps` - Charge current
- `sensor.magnum_pt_pv_voltage` - Solar input volts
- `sensor.magnum_pt_mode_text` - Charging mode
- `sensor.magnum_pt_temp_inductor` - Inductor temp
- `sensor.magnum_pt_temp_fet` - FET temp
- `sensor.magnum_pt_lifetime_kwhrs` - Total energy
- (all 25 fields as sensors)

---

## Step 4: Create a Dashboard in HA

Go to **Settings → Dashboards → Add Dashboard → New Dashboard**

Add cards:
- **Gauge Card** for SOC
- **Sensor Card** for voltages/currents
- **History Graph** for power over time
- **Entity Card** for temps
- **Energy Dashboard** for kWh tracking

Example YAML for a power overview card:

```yaml
type: entities
title: Power System
entities:
  - entity: sensor.basen_soc
    name: Battery %
  - entity: sensor.basen_voltage
    name: Battery Voltage
  - entity: sensor.basen_current
    name: Battery Current
  - entity: sensor.basen_power
    name: Battery Power
  - entity: sensor.magnum_pt_pv_voltage
    name: Solar Input
  - entity: sensor.magnum_pt_battery_amps
    name: Charge Current
  - entity: sensor.magnum_inv_vacout
    name: Inverter Output
```

---

## Alternative: WebSocket Integration (more complex)

If you want to skip MQTT and use WebSocket directly:

1. Create custom HA integration (`custom_components/ivegotthepower/`)
2. Connect to `ws://192.168.1.235:8765`
3. Parse JSON and create sensors
4. Requires ~200 lines of Python

**Not worth it when MQTT is this easy.**

---

## ESP32 Display Integration

Your ESP32 can subscribe to the same MQTT broker:

```cpp
#include <PubSubClient.h>

WiFiClient espClient;
PubSubClient mqtt(espClient);

mqtt.setServer("192.168.1.235", 1883);
mqtt.subscribe("homeassistant/sensor/basen_soc/state");

// In callback:
if (topic == "homeassistant/sensor/basen_soc/state") {
    float soc = atof(message);
    updateSOCDisplay(soc);
}
```

Now your ESP32 gets data from HA instead of directly from the bridge.

---

## Summary

**Easiest path:**
1. Install Mosquitto on Pi (1 command with sudo)
2. Add 10 lines of MQTT publishing to your bridge
3. Point HA to your Pi's MQTT broker
4. Auto-discovery creates all sensors
5. Build dashboards in HA web UI

**Total time: 15 minutes**

Your entire power system becomes visible, logged, and automatable in Home Assistant with almost zero effort.
