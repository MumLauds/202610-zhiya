#pragma once
#include <stdbool.h>

/* Standalone adult-only serial demo. The H08 task is its sole audio/network
 * coordinator; no H11, product audio owner, or production device credential. */
bool h13_adult_setup(const char *token);
bool h13_adult_command(const char *command);
bool h13_adult_idle(void);
void h13_adult_cancel(void);
void h13_adult_status(void);
bool h13_adult_owner_step(void);
