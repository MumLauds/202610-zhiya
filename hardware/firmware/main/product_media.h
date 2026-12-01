#pragma once

#include "media_pre.h"

/* Serial owner only, with LVGL lock held for enable/disable: immutable origin/CA until reboot. */
bool product_media_enable(const char *origin, const unsigned char *ca, size_t ca_size);
void product_media_disable(void);
bool product_media_enabled(void);

/* LVGL owner only; no blocking network calls. */
void product_media_show(uint64_t version, uint32_t page, uint16_t width, uint16_t height);
void product_media_clear(void);
media_pre_status_t product_media_status(void);
bool product_media_acquire(media_pre_image_t *image);
void product_media_release(media_pre_image_t *image);

/* Existing H08 network owner only. Also reclaims retired buffers. */
void product_media_owner_step(void);

/* Serialize H06 and H12 ROM JPEG paths. Only worker tasks take this gate. */
bool product_media_decode_try(void);
void product_media_decode_release(void);
