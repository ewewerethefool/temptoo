This backup, `bridge_v5_basen_logic_fix.py`, was created on December 7, 2025.

**State before changes:**

The `complete_bridge.py` script has a logic error causing incorrect battery reporting in Home Assistant.

*   **Problem:** The script's logic for calculating charged vs. discharged energy is the inverse of what Home Assistant requires. The Basen BMS reports negative power on discharge, but Home Assistant expects positive power for discharge. This causes the "Energy Charged" value to increase while the battery is discharging.
*   **Symptom in Home Assistant:**
    *   The "Energy distribution" panel shows both charged (`↑`) and discharged (`↓`) values increasing simultaneously.
    *   The "Basen Energy Charged" sensor shows a negative kWh value.
*   **Values at time of backup:**
    *   Energy Distribution Widget: `↓ 229 Wh` (Discharging), `↑ 377 Wh` (Charging)
    *   Sources List: `Basen Energy Discharged`: `0.58 kWh`, `Basen Energy Charged`: `-0.23 kWh`

The purpose of the upcoming change is to correct this logic in `complete_bridge.py`.
