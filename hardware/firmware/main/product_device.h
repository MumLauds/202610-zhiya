#pragma once

#include <stdbool.h>
#include <stdint.h>

typedef enum {
    PRODUCT_NET_OFFLINE,
    PRODUCT_NET_CONNECTING,
    PRODUCT_NET_ONLINE,
} product_net_t;

typedef enum {
    PRODUCT_VOICE_IDLE,
    PRODUCT_VOICE_STARTING,
    PRODUCT_VOICE_RECORDING,
    PRODUCT_VOICE_STOPPING,
    PRODUCT_VOICE_READY,
    PRODUCT_VOICE_PLAYING,
    PRODUCT_VOICE_ERROR,
} product_voice_t;

typedef enum {
    PRODUCT_RECORD,
    PRODUCT_STOP,
    PRODUCT_REPLAY,
    PRODUCT_VOLUME,
} product_command_t;

typedef struct {
    product_net_t network;
    product_voice_t voice;
    uint32_t voice_context;
    unsigned volume;
} product_device_status_t;

enum { PRODUCT_VOLUME_MAX = 40 };

#ifndef ZHIYA_PRODUCT_HOST
/* Serial network owner and combined audio owner publish display-only snapshots. */
void product_device_set_network(product_net_t network);
void product_audio_owner_reset(uint32_t page);
void product_audio_owner_command(product_command_t command, unsigned value, bool *started);
void product_audio_owner_poll(bool started, uint32_t page);
#endif

/* These calls snapshot published state or enqueue work. They run on the LVGL owner. */
product_device_status_t product_device_status(void);
void product_device_context(uint32_t context);
bool product_device_send(product_command_t command, uint32_t context, unsigned value);

/* RGB565 artwork, composited over the welcome card color. */
enum { PRODUCT_MASCOT_W = 212, PRODUCT_MASCOT_H = 248 };
extern const uint8_t *const product_mascot_pixels;
