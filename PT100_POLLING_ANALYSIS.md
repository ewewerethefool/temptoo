# Complete PT100 Polling Analysis - All Attempts

## Query Packet Breakdown

### Base Structure (Common to all)
```
00 00 28 92 64 1E 28 16 00 73 9B 84 00 50 [VARIABLE BYTES] [LAST]
|  |  |  |  |  |  |  |  |  |  |  |  |  |   |                 |
0  1  2  3  4  5  6  7  8  9  10 11 12 13  14-19            20
```

---

## ATTEMPT 1: Standard REMOTE_C0 (Most Common)
**Files:** target_voltage_monitor.py, smart_pt100_poller.py, unified_bridge.py, test_pt100_polling.py, complete_bridge.py (initial)

**Query Sent:**
```
00 00 28 92 64 1E 28 16 00 73 9B 84 00 50 00 00 00 10 00 00 C0
                                          ^  ^  ^  ^  ^  ^  ^
                                          14 15 16 17 18 19 20
```

**Breakdown:**
- Bytes 0-13: Standard REMOTE header
- Byte 14: `0x00`
- Byte 15: `0x00`
- Byte 16: `0x00`
- Byte 17: `0x10` ← Note this!
- Byte 18: `0x00`
- Byte 19: `0x00`
- Byte 20: `0xC0` (packet type identifier)

**Expected Response:** PT100_C1 (16 bytes, status packet)
**Actual Response:** PT100_C2 (13 bytes, config packet)
**Status:** ❌ Got wrong packet type

---

## ATTEMPT 2: REMOTE_C1 Variant
**Files:** complete_bridge.py (attempted), test_pt100_packet_types.py

**Query Sent:**
```
00 00 28 92 64 1E 28 16 00 73 9B 84 00 50 00 00 00 10 00 00 C1
                                          ^  ^  ^  ^  ^  ^  ^
                                          Same as above but C1
```

**Expected Response:** PT100_C2 (maybe?)
**Actual Response:** PT100_C2 (13 bytes, config packet)
**Status:** ❌ Still got C2

---

## ATTEMPT 3: REMOTE_C2 Variant
**Files:** complete_bridge.py (defined but not tested), test_pt100_packet_types.py

**Query Sent:**
```
00 00 28 92 64 1E 28 16 00 73 9B 84 00 50 00 00 00 10 00 00 C2
```

**Expected Response:** PT100_C3 (daily stats?)
**Actual Response:** Unknown (not tested in logs)
**Status:** ⚠️ Not tested yet

---

## ATTEMPT 4: MAGIC 0x08 Variant ⭐ **DIFFERENT!**
**Files:** websocket/bridge/sources/magnum_direct.py

**Query Sent:**
```
00 00 28 92 64 1E 28 16 00 73 9B 84 00 50 00 00 00 08 00 00 C1
                                          ^  ^  ^  ^^ ^  ^  ^
                                          14 15 16 17 18 19 20
```

**Key Difference:** 
- Byte 17: `0x08` instead of `0x10` ← **MAGIC BYTE!**
- Last byte: `0xC1` (not C0)

**Expected Response:** PT100_C1 (16 bytes, status packet)
**Actual Response:** Unknown (not tested in current logs)
**Status:** ⚠️ **NEEDS TESTING - This might be the answer!**

**Comment from code:**
```python
# Send C1 poll with magic byte 0x08 to get PT-100 status!
```

---

## Response Packet Analysis

### What We're Currently Getting: PT100_C2 Config
```
C2 00 00 02 00 88 00 02 05 0B 64 14 25
^  ^  ^  ^  ^  ^  ^  ^  ^  ^  ^  ^  ^
0  1  2  3  4  5  6  7  8  9  10 11 12
```

**Struct Format:** `'>BBHHBBBBBBB'` (13 bytes, big-endian)
- Byte 0: `0xC2` = Packet type (CONFIG)
- Byte 1: `0x00` = Address
- Bytes 2-3: `0x0002` = 2 → lifetime_kwhrs = 2 * 10 = 20 kWh
- Bytes 4-5: `0x0088` = 136 → resettable_kwhrs = 136 / 10 = 13.6 kWh
- Byte 6: `0x00` = ground_fault_current = 0 A
- Byte 7: `0x02` = nominal_battery_voltage bits (48V system)
- Byte 8: `0x05` = dip_switches
- Byte 9: `0x0B` = 11 → revision = 1.1
- Byte 10: `0x64` = 100 → output_current_rating = 100A
- Byte 11: `0x14` = 20 → input_voltage_rating = 20 * 10 = 200V
- Byte 12: `0x25` = 37 → (checksum or padding?)

**Problem:** This is CONFIG data, not STATUS (battery voltage, PV voltage, amps, etc.)

---

### What We WANT: PT100_C1 Status
```
C1 [addr] [mode] [regs] [bat_v] [bat_a] [pv_v] [charge_time] [target_v] ... (16 bytes)
```

**Should contain:**
- Battery voltage (actual)
- Battery amps
- PV voltage
- Charge time
- Target voltage
- Charge mode
- Regulation state

---

## Test Results Summary

| Query Last Byte | Byte 17 Value | Response Type | Response Data | Result |
|-----------------|---------------|---------------|---------------|--------|
| `0xC0` | `0x10` | PT100_C2 | Config (kWh, ratings) | ❌ Wrong type |
| `0xC1` | `0x10` | PT100_C2 | Config (kWh, ratings) | ❌ Wrong type |
| `0xC2` | `0x10` | ? | Not tested | ⚠️ Unknown |
| `0xC1` | `0x08` | ? | **NOT TESTED YET** | ⭐ **NEEDS TESTING!** |

---

## Hypothesis

The **magic byte `0x08`** at position 17 (instead of `0x10`) might be the key to getting C1 status packets instead of C2 config packets!

From [`magnum_direct.py`](websocket/bridge/sources/magnum_direct.py ) line 246:
```python
# Send C1 poll with magic byte 0x08 to get PT-100 status!
poll_packet = base_packet + bytes([0x00, 0x00, 0x08, 0x00, 0x00, 0xC1])
```

This suggests that **`0x08` at byte 17 combined with `0xC1` at byte 20** is the correct query for C1 status!

---

## Next Steps

1. **Test the `0x08` magic byte packet:**
   ```
   00 00 28 92 64 1E 28 16 00 73 9B 84 00 50 00 00 00 08 00 00 C1
   ```

2. **Compare response to current C2 responses**

3. **If successful, verify C1 parsing:**
   - Battery voltage @ byte 4
   - Battery amps @ byte 5  
   - PV voltage @ byte 6
   - Target voltage @ byte 8

---

## Timing Requirements (All Attempts)

All successful polls required:
1. **Wait for gap detection:** 500ms+ of silence on bus
2. **Send query packet**
3. **Wait 30-200ms** for PT100 response
4. **Listen for response packet**

Gap detection confirmed working in current `complete_bridge.py`.
