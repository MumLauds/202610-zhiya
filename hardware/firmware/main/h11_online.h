#pragma once

#include "device_session.h"
#include "media_pre.h"

enum { H11_IMAGE_WIDTH = 324, H11_IMAGE_HEIGHT = 236 };

typedef struct {
    h11_state_t state;
    uint64_t page, revision, generation, visible_until, expires_utc_ms, assignment_ticket;
    uint64_t book_id, version_id;
    unsigned image_visit; /* Local opaque render token, never an imageRef or credential. */
    bool visible, writable;
    char public_pair[H11_PUBLIC_CAPACITY];
    char text[DEVICE_TEXT_MAX + 1];
} h11_online_view_t;

bool h11_online_start(void);
bool h11_online_available(void);
/* Navigation retires the private view without ending an active RAM authorization. */
void h11_online_enter(void);
void h11_online_leave(void);
/* Ask for a new binding only after the coordinator observes an invalid authorization. */
void h11_online_retry(void);
bool h11_online_selected(void);
bool h11_online_claim(const char *code);
/* Explicit local diagnostic request; never returns proof or bearer. */
bool h11_online_public_pair(char out[H11_PUBLIC_CAPACITY]);
void h11_online_next(uint64_t generation, uint64_t revision);
/* Snapshot carries no credentials. The LVGL caller clears its previous copy. */
void h11_online_view(h11_online_view_t *out);
/* Monotonic diagnostic samples, with no credentials or private content. */
typedef struct { uint64_t started_ms, until_ms, detached_ms, assignment_ticket; } h11_online_timing_t;
h11_online_timing_t h11_online_timing(void);
void h11_online_note_detached(uint64_t assignment_ticket);
/* UI calls request after detaching its previous image and dropping the cache entry. */
void h11_online_image_request(unsigned visit);
media_pre_status_t h11_online_image_status(unsigned visit);
bool h11_online_image_acquire(unsigned visit, media_pre_image_t *image);
void h11_online_image_release(media_pre_image_t *image);
/* Call only on the original H08 owner. True means it has reserved/handled work. */
bool h11_online_owner_step(void);
#ifdef ZHIYA_H13_PRODUCT
bool h11_online_page_current(uint64_t generation, uint64_t revision, uint64_t book,
                             uint64_t version, uint64_t page);
#endif
