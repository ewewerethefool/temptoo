#ifndef EEZ_LVGL_UI_SCREENS_H
#define EEZ_LVGL_UI_SCREENS_H

#include <lvgl.h>

#ifdef __cplusplus
extern "C" {
#endif

typedef struct _objects_t {
    lv_obj_t *main;
    lv_obj_t *basen_main;
    lv_obj_t *statusbar;
    lv_obj_t *time;
    lv_obj_t *navbar;
    lv_obj_t *home;
    lv_obj_t *obj0;
    lv_obj_t *obj0__magnum_ac_out;
    lv_obj_t *obj0__obj7;
    lv_obj_t *obj1;
    lv_obj_t *obj1__tile_magnum_temp_1;
    lv_obj_t *obj1__obj2;
    lv_obj_t *obj1__obj3;
    lv_obj_t *obj1__obj4;
    lv_obj_t *obj1__obj5;
    lv_obj_t *obj1__title_magnum_temp_1;
    lv_obj_t *tile_basen_power;
    lv_obj_t *obj2;
    lv_obj_t *obj3;
    lv_obj_t *var_basen_current_a;
    lv_obj_t *obj4;
    lv_obj_t *var_basen_power_w;
    lv_obj_t *tile_magnum_power;
    lv_obj_t *title_magnum_power;
    lv_obj_t *obj5;
    lv_obj_t *obj6;
    lv_obj_t *obj7;
    lv_obj_t *obj8;
    lv_obj_t *tile_basen_temp;
    lv_obj_t *basen_temp_4_c_var;
    lv_obj_t *basen_temp_ambient_c_var;
    lv_obj_t *basen_temp_3_c_var;
    lv_obj_t *basen_temp_1_c_var;
    lv_obj_t *basen_temp_mosfet_c_var;
    lv_obj_t *basen_temp_2_c_var;
    lv_obj_t *label_basen_temp;
    lv_obj_t *tile_basen_volts;
    lv_obj_t *obj9;
    lv_obj_t *label_volts;
    lv_obj_t *obj10;
    lv_obj_t *obj10__tile_basen_soc;
    lv_obj_t *obj10__label_soc_pct;
    lv_obj_t *obj10__var_basen_soc_pct;
    lv_obj_t *obj10__obj6;
    lv_obj_t *obj10__obj6__batt_body;
    lv_obj_t *obj10__obj6__basen_soc_pct;
    lv_obj_t *obj10__obj6__obj0;
    lv_obj_t *obj10__obj6__tile_basen_volts_1;
    lv_obj_t *obj10__obj6__obj1;
    lv_obj_t *obj10__obj6__label_volts_1;
    lv_obj_t *obj10__title_soc;
    lv_obj_t *obj11;
    lv_obj_t *obj11__magnum_ac_in;
    lv_obj_t *obj11__obj8;
} objects_t;

extern objects_t objects;

enum ScreensEnum {
    SCREEN_ID_MAIN = 1,
    SCREEN_ID_BASEN_MAIN = 2,
};

void create_screen_main();
void tick_screen_main();

void create_screen_basen_main();
void tick_screen_basen_main();

void create_user_widget_comp_basen_soc(lv_obj_t *parent_obj, int startWidgetIndex);
void tick_user_widget_comp_basen_soc(int startWidgetIndex);

void create_user_widget_magnum_temp(lv_obj_t *parent_obj, int startWidgetIndex);
void tick_user_widget_magnum_temp(int startWidgetIndex);

void create_user_widget_tile_basen_soc(lv_obj_t *parent_obj, int startWidgetIndex);
void tick_user_widget_tile_basen_soc(int startWidgetIndex);

void create_user_widget_magnum_ac_out(lv_obj_t *parent_obj, int startWidgetIndex);
void tick_user_widget_magnum_ac_out(int startWidgetIndex);

void create_user_widget_magnum_ac_in(lv_obj_t *parent_obj, int startWidgetIndex);
void tick_user_widget_magnum_ac_in(int startWidgetIndex);

void tick_screen_by_id(enum ScreensEnum screenId);
void tick_screen(int screen_index);

void create_screens();


#ifdef __cplusplus
}
#endif

#endif /*EEZ_LVGL_UI_SCREENS_H*/