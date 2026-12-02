#pragma once

#include "device_session.h"

typedef struct {
    h11_state_t state;
    uint64_t page, revision, generation, visible_until, expires_utc_ms;
    bool visible, writable;
    char public_pair[H11_PUBLIC_CAPACITY];
    char text[DEVICE_TEXT_MAX + 1];
} h11_online_view_t;

bool h11_online_start(void);
bool h11_online_available(void);
void h11_online_enter(void);
void h11_online_leave(void);
bool h11_online_selected(void);
bool h11_online_claim(const char *code);
void h11_online_next(uint64_t generation, uint64_t revision);
/* Snapshot carries no credentials. The LVGL caller clears its previous copy. */
void h11_online_view(h11_online_view_t *out);
/* Call only on the original H08 owner. True means it has reserved/handled work. */
bool h11_online_owner_step(void);
