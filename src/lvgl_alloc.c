#include <stdlib.h>
#include <stddef.h>

#ifdef __cplusplus
extern "C" {
#endif

void *lv_malloc(size_t size) {
    return malloc(size);
}

void lv_free(void *ptr) {
    free(ptr);
}

void *lv_realloc(void *ptr, size_t size) {
    return realloc(ptr, size);
}

#ifdef __cplusplus
}
#endif
