#include "vars.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

// Provide storage for native variables and their string representations.
// Buffers sized conservatively for formatted values.

static int32_t var_wifi_state = 0;
static char buf_time[64] = "";

static float var_basen_soc_pct = 0.0f;
static float var_basen_voltage_v = 0.0f;
static float var_basen_current_a = 0.0f;
static float var_basen_temp_avg_c = 0.0f;
static float var_basen_temp_mosfet_c = 0.0f;
static float var_basen_temp_ambient_c = 0.0f;
static float var_basen_temp_1_c = 0.0f;
static float var_basen_temp_2_c = 0.0f;
static float var_basen_temp_3_c = 0.0f;
static float var_basen_temp_4_c = 0.0f;
static int32_t var_basen_power_w = 0;

static char buf_basen_voltage_v[32] = "0.0";
static char buf_basen_current_a[32] = "0.0";
static char buf_basen_power_w[32] = "0";
static char buf_basen_soc_pct[32] = "0.0";
static char buf_basen_temp_1_c[32] = "0.0";
static char buf_basen_temp_2_c[32] = "0.0";
static char buf_basen_temp_3_c[32] = "0.0";
static char buf_basen_temp_4_c[32] = "0.0";
static char buf_basen_temp_ambient_c[32] = "0.0";
static char buf_basen_temp_avg_c[32] = "0.0";
static char buf_basen_temp_mosfet_c[32] = "0.0";

// Inverter variables
static float var_inv_adc = 0.0f;
static float var_inv_power = 0.0f;
static float var_inv_temp_tfmr = 0.0f;
static float var_inv_temp_fet = 0.0f;
static float var_inv_vdc = 0.0f;

static char buf_inv_adc[32] = "0.0";
static char buf_inv_power[32] = "0.0";
static char buf_inv_temp_tfmr[32] = "0.0";
static char buf_inv_temp_fet[32] = "0.0";
static char buf_inv_vdc[32] = "0.0";

// wifi_state
int32_t get_var_wifi_state() { return var_wifi_state; }
void set_var_wifi_state(int32_t value) { var_wifi_state = value; }

// time string
const char *get_var_time_str() { return buf_time; }
void set_var_time_str(const char *value) {
    if (value) {
        strncpy(buf_time, value, sizeof(buf_time) - 1);
        buf_time[sizeof(buf_time) - 1] = '\0';
    } else {
        buf_time[0] = '\0';
    }
}

// basen soc
float get_var_basen_soc_pct() { return var_basen_soc_pct; }
void set_var_basen_soc_pct(float value) {
    var_basen_soc_pct = value;
    snprintf(buf_basen_soc_pct, sizeof(buf_basen_soc_pct), "%.0f", value);
}
const char *get_var_basen_soc_pct_str() { return buf_basen_soc_pct; }
void set_var_basen_soc_pct_str(const char *value) {
    if (value) {
        strncpy(buf_basen_soc_pct, value, sizeof(buf_basen_soc_pct) - 1);
        buf_basen_soc_pct[sizeof(buf_basen_soc_pct) - 1] = '\0';
        var_basen_soc_pct = (float)atof(buf_basen_soc_pct);
    }
}

// voltage
float get_var_basen_voltage_v() { return var_basen_voltage_v; }
void set_var_basen_voltage_v(float value) {
    var_basen_voltage_v = value;
    snprintf(buf_basen_voltage_v, sizeof(buf_basen_voltage_v), "%.2f", value);
}
const char *get_var_basen_voltage_v_str() { return buf_basen_voltage_v; }
void set_var_basen_voltage_v_str(const char *value) {
    if (value) {
        strncpy(buf_basen_voltage_v, value, sizeof(buf_basen_voltage_v) - 1);
        buf_basen_voltage_v[sizeof(buf_basen_voltage_v) - 1] = '\0';
        var_basen_voltage_v = (float)atof(buf_basen_voltage_v);
    }
}

// current
float get_var_basen_current_a() { return var_basen_current_a; }
void set_var_basen_current_a(float value) {
    var_basen_current_a = value;
    snprintf(buf_basen_current_a, sizeof(buf_basen_current_a), "%.1f", value);
}
const char *get_var_basen_current_a_str() { return buf_basen_current_a; }
void set_var_basen_current_a_str(const char *value) {
    if (value) {
        strncpy(buf_basen_current_a, value, sizeof(buf_basen_current_a) - 1);
        buf_basen_current_a[sizeof(buf_basen_current_a) - 1] = '\0';
        var_basen_current_a = (float)atof(buf_basen_current_a);
    }
}

// power
int32_t get_var_basen_power_w() { return var_basen_power_w; }
void set_var_basen_power_w(int32_t value) {
    var_basen_power_w = value;
    snprintf(buf_basen_power_w, sizeof(buf_basen_power_w), "%d", value);
}
const char *get_var_basen_power_w_str() { return buf_basen_power_w; }
void set_var_basen_power_w_str(const char *value) {
    if (value) {
        strncpy(buf_basen_power_w, value, sizeof(buf_basen_power_w) - 1);
        buf_basen_power_w[sizeof(buf_basen_power_w) - 1] = '\0';
        var_basen_power_w = atoi(buf_basen_power_w);
    }
}

// temps and avg
float get_var_basen_temp_avg_c() { return var_basen_temp_avg_c; }
void set_var_basen_temp_avg_c(float value) {
    var_basen_temp_avg_c = value;
    snprintf(buf_basen_temp_avg_c, sizeof(buf_basen_temp_avg_c), "%.1f", value);
}
const char *get_var_basen_temp_avg_c_str() { return buf_basen_temp_avg_c; }
void set_var_basen_temp_avg_c_str(const char *value) {
    if (value) {
        strncpy(buf_basen_temp_avg_c, value, sizeof(buf_basen_temp_avg_c) - 1);
        buf_basen_temp_avg_c[sizeof(buf_basen_temp_avg_c) - 1] = '\0';
        var_basen_temp_avg_c = (float)atof(buf_basen_temp_avg_c);
    }
}

float get_var_basen_temp_mosfet_c() { return var_basen_temp_mosfet_c; }
void set_var_basen_temp_mosfet_c(float value) {
    var_basen_temp_mosfet_c = value;
    snprintf(buf_basen_temp_mosfet_c, sizeof(buf_basen_temp_mosfet_c), "%.1f", value);
}
const char *get_var_basen_temp_mosfet_c_str() { return buf_basen_temp_mosfet_c; }
void set_var_basen_temp_mosfet_c_str(const char *value) {
    if (value) {
        strncpy(buf_basen_temp_mosfet_c, value, sizeof(buf_basen_temp_mosfet_c) - 1);
        buf_basen_temp_mosfet_c[sizeof(buf_basen_temp_mosfet_c) - 1] = '\0';
        var_basen_temp_mosfet_c = (float)atof(buf_basen_temp_mosfet_c);
    }
}

float get_var_basen_temp_ambient_c() { return var_basen_temp_ambient_c; }
void set_var_basen_temp_ambient_c(float value) {
    var_basen_temp_ambient_c = value;
    snprintf(buf_basen_temp_ambient_c, sizeof(buf_basen_temp_ambient_c), "%.1f", value);
}
const char *get_var_basen_temp_ambient_c_str() { return buf_basen_temp_ambient_c; }
void set_var_basen_temp_ambient_c_str(const char *value) {
    if (value) {
        strncpy(buf_basen_temp_ambient_c, value, sizeof(buf_basen_temp_ambient_c) - 1);
        buf_basen_temp_ambient_c[sizeof(buf_basen_temp_ambient_c) - 1] = '\0';
        var_basen_temp_ambient_c = (float)atof(buf_basen_temp_ambient_c);
    }
}

float get_var_basen_temp_1_c() { return var_basen_temp_1_c; }
void set_var_basen_temp_1_c(float value) {
    var_basen_temp_1_c = value;
    snprintf(buf_basen_temp_1_c, sizeof(buf_basen_temp_1_c), "%.1f", value);
}
const char *get_var_basen_temp_1_c_str() { return buf_basen_temp_1_c; }
void set_var_basen_temp_1_c_str(const char *value) {
    if (value) {
        strncpy(buf_basen_temp_1_c, value, sizeof(buf_basen_temp_1_c) - 1);
        buf_basen_temp_1_c[sizeof(buf_basen_temp_1_c) - 1] = '\0';
        var_basen_temp_1_c = (float)atof(buf_basen_temp_1_c);
    }
}

float get_var_basen_temp_2_c() { return var_basen_temp_2_c; }
void set_var_basen_temp_2_c(float value) {
    var_basen_temp_2_c = value;
    snprintf(buf_basen_temp_2_c, sizeof(buf_basen_temp_2_c), "%.1f", value);
}
const char *get_var_basen_temp_2_c_str() { return buf_basen_temp_2_c; }
void set_var_basen_temp_2_c_str(const char *value) {
    if (value) {
        strncpy(buf_basen_temp_2_c, value, sizeof(buf_basen_temp_2_c) - 1);
        buf_basen_temp_2_c[sizeof(buf_basen_temp_2_c) - 1] = '\0';
        var_basen_temp_2_c = (float)atof(buf_basen_temp_2_c);
    }
}

float get_var_basen_temp_3_c() { return var_basen_temp_3_c; }
void set_var_basen_temp_3_c(float value) {
    var_basen_temp_3_c = value;
    snprintf(buf_basen_temp_3_c, sizeof(buf_basen_temp_3_c), "%.1f", value);
}
const char *get_var_basen_temp_3_c_str() { return buf_basen_temp_3_c; }
void set_var_basen_temp_3_c_str(const char *value) {
    if (value) {
        strncpy(buf_basen_temp_3_c, value, sizeof(buf_basen_temp_3_c) - 1);
        buf_basen_temp_3_c[sizeof(buf_basen_temp_3_c) - 1] = '\0';
        var_basen_temp_3_c = (float)atof(buf_basen_temp_3_c);
    }
}

float get_var_basen_temp_4_c() { return var_basen_temp_4_c; }
void set_var_basen_temp_4_c(float value) {
    var_basen_temp_4_c = value;
    snprintf(buf_basen_temp_4_c, sizeof(buf_basen_temp_4_c), "%.1f", value);
}
const char *get_var_basen_temp_4_c_str() { return buf_basen_temp_4_c; }
void set_var_basen_temp_4_c_str(const char *value) {
    if (value) {
        strncpy(buf_basen_temp_4_c, value, sizeof(buf_basen_temp_4_c) - 1);
        buf_basen_temp_4_c[sizeof(buf_basen_temp_4_c) - 1] = '\0';
        var_basen_temp_4_c = (float)atof(buf_basen_temp_4_c);
    }
}


// Inverter variables implementations
float get_var_inv_adc() { return var_inv_adc; }
void set_var_inv_adc(float value) {
    var_inv_adc = value;
    snprintf(buf_inv_adc, sizeof(buf_inv_adc), "%.1f", value);
}
const char *get_var_inv_adc_str() { return buf_inv_adc; }
void set_var_inv_adc_str(const char *value) {
    if (value) {
        strncpy(buf_inv_adc, value, sizeof(buf_inv_adc) - 1);
        buf_inv_adc[sizeof(buf_inv_adc) - 1] = '\0';
        var_inv_adc = (float)atof(buf_inv_adc);
    }
}

float get_var_inv_power() { return var_inv_power; }
void set_var_inv_power(float value) {
    var_inv_power = value;
    snprintf(buf_inv_power, sizeof(buf_inv_power), "%.0f", value);
}
const char *get_var_inv_power_str() { return buf_inv_power; }
void set_var_inv_power_str(const char *value) {
    if (value) {
        strncpy(buf_inv_power, value, sizeof(buf_inv_power) - 1);
        buf_inv_power[sizeof(buf_inv_power) - 1] = '\0';
        var_inv_power = (float)atof(buf_inv_power);
    }
}

float get_var_inv_temp_tfmr() { return var_inv_temp_tfmr; }
void set_var_inv_temp_tfmr(float value) {
    var_inv_temp_tfmr = value;
    snprintf(buf_inv_temp_tfmr, sizeof(buf_inv_temp_tfmr), "%.0f", value);
}
const char *get_var_inv_temp_tfmr_str() { return buf_inv_temp_tfmr; }
void set_var_inv_temp_tfmr_str(const char *value) {
    if (value) {
        strncpy(buf_inv_temp_tfmr, value, sizeof(buf_inv_temp_tfmr) - 1);
        buf_inv_temp_tfmr[sizeof(buf_inv_temp_tfmr) - 1] = '\0';
        var_inv_temp_tfmr = (float)atof(buf_inv_temp_tfmr);
    }
}

float get_var_inv_temp_fet() { return var_inv_temp_fet; }
void set_var_inv_temp_fet(float value) {
    var_inv_temp_fet = value;
    snprintf(buf_inv_temp_fet, sizeof(buf_inv_temp_fet), "%.0f", value);
}
const char *get_var_inv_temp_fet_str() { return buf_inv_temp_fet; }
void set_var_inv_temp_fet_str(const char *value) {
    if (value) {
        strncpy(buf_inv_temp_fet, value, sizeof(buf_inv_temp_fet) - 1);
        buf_inv_temp_fet[sizeof(buf_inv_temp_fet) - 1] = '\0';
        var_inv_temp_fet = (float)atof(buf_inv_temp_fet);
    }
}

float get_var_inv_vdc() { return var_inv_vdc; }
void set_var_inv_vdc(float value) {
    var_inv_vdc = value;
    snprintf(buf_inv_vdc, sizeof(buf_inv_vdc), "%.1f", value);
}
const char *get_var_inv_vdc_str() { return buf_inv_vdc; }
void set_var_inv_vdc_str(const char *value) {
    if (value) {
        strncpy(buf_inv_vdc, value, sizeof(buf_inv_vdc) - 1);
        buf_inv_vdc[sizeof(buf_inv_vdc) - 1] = '\0';
        var_inv_vdc = (float)atof(buf_inv_vdc);
    }
}

// End of vars.c
