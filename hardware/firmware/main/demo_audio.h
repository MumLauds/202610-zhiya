#pragma once

#include <stdint.h>

/* LVGL owner publishes context without touching the audio worker or driver. */
void demo_audio_page_changed(uint32_t generation);
/* Serial diagnostics are the only callers. Commands are served by one audio owner. */
void demo_audio_command(const char *name);
