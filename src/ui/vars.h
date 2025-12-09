#ifndef EEZ_LVGL_UI_VARS_H
#define EEZ_LVGL_UI_VARS_H

#include <stdint.h>
#include <stdbool.h>

#ifdef __cplusplus
extern "C" {
#endif

// enum declarations



// Flow global variables

enum FlowGlobalVariables {
    FLOW_GLOBAL_VARIABLE_INV_ADC = 0,
    FLOW_GLOBAL_VARIABLE_INV_ADC_STR = 1,
    FLOW_GLOBAL_VARIABLE_INV_POWER = 2,
    FLOW_GLOBAL_VARIABLE_INV_POWER_STR = 3,
    FLOW_GLOBAL_VARIABLE_INV_TEMP_TFMR_STR = 4,
    FLOW_GLOBAL_VARIABLE_INV_TEMP_TFMR = 5,
    FLOW_GLOBAL_VARIABLE_INV_TEMP_FET = 6,
    FLOW_GLOBAL_VARIABLE_INV_TEMP_FET_STR = 7,
    FLOW_GLOBAL_VARIABLE_INV_VDC = 8,
    FLOW_GLOBAL_VARIABLE_INV_VDC_STR = 9
};

// Native global variables

extern int32_t get_var_wifi_state();
extern void set_var_wifi_state(int32_t value);
extern const char *get_var_time_str();
extern void set_var_time_str(const char *value);
extern float get_var_basen_soc_pct();
extern void set_var_basen_soc_pct(float value);
extern float get_var_basen_voltage_v();
extern void set_var_basen_voltage_v(float value);
extern float get_var_basen_current_a();
extern void set_var_basen_current_a(float value);
extern float get_var_basen_temp_avg_c();
extern void set_var_basen_temp_avg_c(float value);
extern float get_var_basen_temp_mosfet_c();
extern void set_var_basen_temp_mosfet_c(float value);
extern float get_var_basen_temp_ambient_c();
extern void set_var_basen_temp_ambient_c(float value);
extern float get_var_basen_temp_1_c();
extern void set_var_basen_temp_1_c(float value);
extern float get_var_basen_temp_2_c();
extern void set_var_basen_temp_2_c(float value);
extern float get_var_basen_temp_3_c();
extern void set_var_basen_temp_3_c(float value);
extern float get_var_basen_temp_4_c();
extern void set_var_basen_temp_4_c(float value);
extern int32_t get_var_basen_power_w();
extern void set_var_basen_power_w(int32_t value);
extern const char *get_var_basen_voltage_v_str();
extern void set_var_basen_voltage_v_str(const char *value);
extern const char *get_var_basen_current_a_str();
extern void set_var_basen_current_a_str(const char *value);
extern const char *get_var_basen_power_w_str();
extern void set_var_basen_power_w_str(const char *value);
extern const char *get_var_basen_soc_pct_str();
extern void set_var_basen_soc_pct_str(const char *value);
extern const char *get_var_basen_temp_1_c_str();
extern void set_var_basen_temp_1_c_str(const char *value);
extern const char *get_var_basen_temp_2_c_str();
extern void set_var_basen_temp_2_c_str(const char *value);
extern const char *get_var_basen_temp_3_c_str();
extern void set_var_basen_temp_3_c_str(const char *value);
extern const char *get_var_basen_temp_4_c_str();
extern void set_var_basen_temp_4_c_str(const char *value);
extern const char *get_var_basen_temp_ambient_c_str();
extern void set_var_basen_temp_ambient_c_str(const char *value);
extern const char *get_var_basen_temp_avg_c_str();
extern void set_var_basen_temp_avg_c_str(const char *value);
extern const char *get_var_basen_temp_mosfet_c_str();
extern void set_var_basen_temp_mosfet_c_str(const char *value);
extern float get_var_inv_adc();
extern void set_var_inv_adc(float value);
extern const char *get_var_inv_adc_str();
extern void set_var_inv_adc_str(const char *value);
extern float get_var_inv_power();
extern void set_var_inv_power(float value);
extern const char *get_var_inv_power_str();
extern void set_var_inv_power_str(const char *value);
extern const char *get_var_inv_temp_tfmr_str();
extern void set_var_inv_temp_tfmr_str(const char *value);
extern float get_var_inv_temp_tfmr();
extern void set_var_inv_temp_tfmr(float value);
extern float get_var_inv_temp_fet();
extern void set_var_inv_temp_fet(float value);
extern const char *get_var_inv_temp_fet_str();
extern void set_var_inv_temp_fet_str(const char *value);
extern float get_var_inv_vdc();
extern void set_var_inv_vdc(float value);
extern const char *get_var_inv_vdc_str();
extern void set_var_inv_vdc_str(const char *value);


#ifdef __cplusplus
}
#endif

#endif /*EEZ_LVGL_UI_VARS_H*/