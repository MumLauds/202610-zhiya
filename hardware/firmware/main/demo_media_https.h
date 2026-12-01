#pragma once

#include "media_pre.h"

/* Only the opt-in Mock network reader uses this total budget. */
enum { DEMO_MEDIA_HTTPS_TIMEOUT_MS = MEDIA_PRE_MAX_TIMEOUT_MS };

typedef struct {
    const char *origin; /* Immutable, private IPv4 HTTPS origin, no path. */
    const unsigned char *ca;
    size_t ca_size;
    const media_pre_asset_t *allowlist;
    size_t asset_count;
} demo_media_https_t;

/* Synchronous, called exclusively by the existing H08 network owner.
 * All config storage must remain valid during the call. This is Mock-only:
 * no credentials, arbitrary URLs, production refs, or HTTP fallback.
 * A UI/worker bridge must serialize this with the JSON diagnostic requests. */
media_pre_error_t demo_media_https_fetch(const demo_media_https_t *config,
                                       const media_pre_asset_t *asset,
                                       const media_pre_sink_t *sink);
