#pragma once

#include "device_session.h"

/* Set true only while the platform owner has established a physical entropy
 * source (e.g. started Wi-Fi). Do not toggle the ADC entropy source here. */
typedef bool (*h11_entropy_ready_fn)(void *ctx);
typedef struct {
    h11_entropy_ready_fn entropy_ready;
    void *ctx;
} h11_esp_entropy_t;

h11_crypto_t h11_esp_crypto(h11_esp_entropy_t *entropy);