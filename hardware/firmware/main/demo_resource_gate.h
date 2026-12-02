#pragma once

#include <stdbool.h>

typedef enum {
    DEMO_RESOURCE_NETWORK = 1,
    DEMO_RESOURCE_AUDIO = 2,
} demo_resource_t;

/* Single nonblocking reservation. Only the corresponding owner may release.
 * AUDIO covers the whole board_audio init-to-release lifetime, NETWORK covers
 * one synchronous operation. No blocking or callbacks under the gate. */
bool demo_resource_try(demo_resource_t owner);
void demo_resource_release(demo_resource_t owner);
