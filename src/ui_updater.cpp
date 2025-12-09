#include "ui/vars.h"
#include <ArduinoJson.h>

// Helper function to update UI variables based on metric key
void update_ui_variable(const char* key, JsonVariant value) {
    float float_val = value.as<float>();
    char str_val[20];
    // Format float value to one decimal place for display
    snprintf(str_val, sizeof(str_val), "%.1f", float_val);

    if (strcmp(key, "magnum/inverter/vdc") == 0) {
        set_var_inv_vdc(float_val);
        set_var_inv_vdc_str(str_val);
    } else if (strcmp(key, "magnum/inverter/adc") == 0) {
        set_var_inv_adc(float_val);
        set_var_inv_adc_str(str_val);
    } else if (strcmp(key, "magnum/inverter/power") == 0) {
        set_var_inv_power(float_val);
        set_var_inv_power_str(str_val);
    } else if (strcmp(key, "magnum/inverter/fet_temp") == 0) {
        set_var_inv_temp_fet(float_val);
        set_var_inv_temp_fet_str(str_val);
    } else if (strcmp(key, "magnum/inverter/xfmr_temp") == 0) {
        set_var_inv_temp_tfmr(float_val);
        set_var_inv_temp_tfmr_str(str_val);
    } else if (strcmp(key, "basen/soc") == 0) {
        set_var_basen_soc_pct(float_val);
        set_var_basen_soc_pct_str(str_val);
    } else if (strcmp(key, "basen/voltage") == 0) {
        set_var_basen_voltage_v(float_val);
        set_var_basen_voltage_v_str(str_val);
    } else if (strcmp(key, "basen/current") == 0) {
        set_var_basen_current_a(float_val);
        set_var_basen_current_a_str(str_val);
    } else if (strcmp(key, "basen/power") == 0) {
        set_var_basen_power_w((int32_t)float_val);
        set_var_basen_power_w_str(str_val);
    }
    // Note: Mappings for PT100 are missing from the UI project's vars.h
    // and cannot be implemented until they are added to the UI design.
}

