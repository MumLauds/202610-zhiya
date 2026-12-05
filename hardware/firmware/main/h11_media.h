#pragma once

#include "device_api.h"
#include "media_pre.h"

typedef struct {
    const char *origin, *ref, *bearer;
    const unsigned char *ca;
    size_t ca_size;
    int64_t deadline_ms;
    device_cancel_cb canceled;
    void *cancel_context;
} h11_media_request_t;

/* Called exclusively by the existing H08 owner with the current Assignment's ref. */
media_pre_error_t h11_media_fetch(const h11_media_request_t *request,
                                 const media_pre_sink_t *sink, bool *unauthorized);
