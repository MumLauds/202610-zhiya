#pragma once

#include <stdint.h>
#ifdef ZHIYA_PRODUCT_UI
#include <stdbool.h>
bool demo_audio_start(void);
bool demo_audio_page_current(uint32_t page);
#endif

/* LVGL owner publishes context without touching the audio worker or driver. */
void demo_audio_page_changed(uint32_t generation);
/* Serial diagnostics are the only callers. Commands are served by one audio owner. */
void demo_audio_command(const char *name);
