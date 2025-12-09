# PT-100 Charge Controller Data Mapping

## Variable Naming Convention
- Magnum Inverter: `INV_*`
- PT-100 Charge Controller: `PT100_*`

## Available Data Points for UI Integration

### Battery & Power (7 fields)
| Variable Name                  | Description                    | Unit  | Source | Example Value |
|--------------------------------|--------------------------------|-------|--------|---------------|
| `PT100_battery_volts`          | Battery voltage                | V     | C1     | 58.3          |
| `PT100_battery_amps`           | Battery current (charging)     | A     | C1     | 4.9           |
| `PT100_pv_voltage`             | Solar panel input voltage      | V     | C1     | 139.1         |
| `PT100_charge_time`            | Charge time today              | hours | C1     | 2.9           |
| `PT100_target_battery_voltage` | Target charging voltage        | V     | C1     | 14.6          |
| `PT100_lifetime_kwhrs`         | Total energy produced (life)   | kWh   | C2     | 470           |
| `PT100_resettable_kwhrs`       | Resettable energy counter      | kWh   | C2     | 458.7         |

### Status & Mode (5 fields)
| Variable Name                  | Description                    | Unit     | Source | Example Value |
|--------------------------------|--------------------------------|----------|--------|---------------|
| `PT100_mode`                   | Charging mode                  | enum     | C1     | 3 (Absorb)    |
|                                | (0=Off, 1=Float, 2=Bulk, 3=Absorb, 4=EQ) |   |        |               |
| `PT100_fault`                  | Fault status code              | code     | C1     | 0             |
| `PT100_relay_state`            | Relay on/off                   | bool     | C1     | 0             |
| `PT100_alarm_state`            | Alarm active                   | bool     | C1     | 0             |
| `PT100_fan_on`                 | Cooling fan running            | bool     | C1     | 0             |

### Temperatures (2 fields)
| Variable Name                  | Description                    | Unit  | Source | Example Value |
|--------------------------------|--------------------------------|-------|--------|---------------|
| `PT100_temp_inductor`          | Inductor temperature           | °C    | C1     | 41            |
| `PT100_temp_fet`               | FET (MOSFET) temperature       | °C    | C1     | 51            |

### Misc (2 fields)
| Variable Name                  | Description                    | Unit  | Source | Example Value |
|--------------------------------|--------------------------------|-------|--------|---------------|
| `PT100_day`                    | Day/night indicator            | bool  | C1     | 1             |
| `PT100_ground_fault_current`   | Ground fault detection         | mA    | C2     | 0             |

---

## Summary
**Total Variables: 16**
- Battery & Power: 7
- Status & Mode: 5  
- Temperatures: 2
- Misc: 2

## Packet Sources
- **C1 (Status)**: 14 real-time fields
- **C2 (Config)**: 2 energy totals + 1 ground fault

## Implementation Notes
- Poll C1 every 10 seconds for live data
- Poll C2 every 60 seconds for energy totals (changes slowly)
- Ignore `PT_battery_temperature` (sensor faulty, reads 150°C+)
- Temperature naming follows pattern: `PT100_temp_<component>`
- All other fields: `PT100_<descriptive_name>`
