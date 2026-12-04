#pragma once

#include "device_api.h"

enum {
    H11_POLL_MS = 3000, H11_REQUEST_MS = 3000, H11_REVOKE_TARGET_MS = 7000,
    H11_VISIBILITY_MS = 8000, H11_TOKEN_MS = 900000, H11_REPLAY_MAX = 2,
    H11_KEY_MAX = 64, H11_SECRET_BYTES = 32, H11_PROOF_CHARS = 43,
    H11_PUBLIC_CAPACITY = 128, H11_EVENT_CAPACITY = 224,
};

typedef bool (*h11_random_fn)(void *ctx, uint8_t out[H11_SECRET_BYTES]);
typedef bool (*h11_sha_fn)(void *ctx, const void *data, size_t size, uint8_t out[H11_SECRET_BYTES]);
typedef struct {
    h11_random_fn random;
    h11_sha_fn sha256;
    void *ctx;
} h11_crypto_t;

typedef struct {
    char device_id[H11_KEY_MAX + 1];
    char commitment[H11_PROOF_CHARS + 1];
    char fingerprint[10];
} h11_public_pair_t;

void h11_wipe(void *data, size_t size);
bool h11_parse_pairing(const char *wire, size_t size, h11_crypto_t crypto, h11_public_pair_t *out);

typedef struct {
    char key[H11_KEY_MAX + 1];
    uint64_t interaction_id, revision;
} h11_last_event_t;

typedef struct {
    char device_id[H11_KEY_MAX + 1];
    uint64_t session_id, book_id, version_id, version_number, expires_utc_ms;
    uint64_t page, revision, next_page; /* Zero next_page represents JSON null. */
    char text[DEVICE_TEXT_MAX + 1];
    char image_ref[DEVICE_REF_MAX + 1]; /* Empty represents JSON null. */
    h11_last_event_t last_event; /* Empty key represents JSON null. */
    /* A has fixed PARENT_CHILD/IN_PROGRESS, all capabilities UNAVAILABLE and capabilityRevision 0. */
} h11_assignment_t;

typedef enum {
    H11_OK, H11_CREATED, H11_BAD_REPLY, H11_UNREACHABLE, H11_INVALID_AUTH,
    H11_FORBIDDEN, H11_NOT_FOUND, H11_STATE_CONFLICT, H11_KEY_CONFLICT,
    H11_IN_PROGRESS, H11_TOO_LARGE, H11_MEDIA_TYPE, H11_INVALID_INPUT,
    H11_UNSUPPORTED_CONTENT, H11_RATE_LIMITED, H11_DEPENDENCY, H11_UNKNOWN,
} h11_result_t;

typedef struct {
    unsigned status; /* Zero means transport failure. */
    const char *body;
    size_t length;
    const char *retry_after; /* Raw header value or NULL. */
} h11_response_t;

h11_result_t h11_classify(h11_response_t response, bool write, uint32_t *retry_seconds);
bool h11_decode_assignment(const char *body, size_t size, h11_assignment_t *out);

/* Test-only B6b projection. A decoder remains strictly A-only. Bits match
 * H13 V_ASR/V_ASK/V_TTS; capability revision zero is legal in B. */
enum { H11_B_ASR = 1, H11_B_ASK = 2, H11_B_TTS = 4 };
typedef struct { uint64_t revision; unsigned bits; } h11_b_capability_t;
bool h11_decode_assignment_simulated_b(const char *body, size_t size,
                                        h11_assignment_t *out, h11_b_capability_t *cap);

typedef enum {
    H11_UNPAIRED, H11_WAIT_PARENT, H11_CLAIMING, H11_AUTHORIZED, H11_READING,
    H11_RECOVERING, H11_EXPIRED, H11_REVOKED,
} h11_state_t;

typedef enum { H11_NO_REQUEST, H11_CLAIM, H11_ASSIGNMENT, H11_PAGE_WRITE } h11_kind_t;
typedef enum { H11_NO_EVENT, H11_EVENT_SENDING, H11_EVENT_UNKNOWN, H11_EVENT_ACKED } h11_event_state_t;

typedef struct {
    uint64_t mono_ms, utc_ms;
    bool utc_trusted;
} h11_time_t;

typedef struct {
    h11_kind_t kind;
    uint64_t id, generation, started_ms, deadline_ms;
} h11_ticket_t;

typedef struct {
    char device_id[H11_KEY_MAX + 1], code[9], proof[H11_PROOF_CHARS + 1];
} h11_claim_payload_t;

typedef struct {
    char device_id[H11_KEY_MAX + 1], access_token[H11_PROOF_CHARS + 1];
    uint64_t expires_utc_ms;
} h11_claim_reply_t;

/* Consumes and erases mutable claim JSON. */
bool h11_decode_claim(char *body, size_t size, h11_claim_reply_t *out);

enum {
    H11_CLEAR_PRIVATE = 1 << 0, H11_CANCEL_MEDIA = 1 << 1, H11_STOP_AUDIO = 1 << 2,
    H11_CANCEL_REQUEST = 1 << 3, H11_SHOW_SNAPSHOT = 1 << 4,
    H11_BLOCK_WRITES = 1 << 5,
};

typedef struct {
    uint64_t generation, revision, target, retry_at, interaction_id;
    unsigned replays;
    bool reconciled;
    h11_event_state_t state;
    char key[H11_KEY_MAX + 1], body[H11_EVENT_CAPACITY];
} h11_pending_t;

/* Caller-owned RAM. Treat fields as private. Serialize calls on a coordinator independent
 * of the network owner. Never put this object, or a copy, in logs, queues or persistent storage. */
typedef struct {
    h11_crypto_t crypto;
    h11_state_t state;
    uint64_t generation, sequence, last_tick, next_poll, visible_until;
    uint64_t assignment_retry_at, page_retry_at;
    uint64_t token_mono_end, token_utc_end;
    uint64_t fixed_session, fixed_book, fixed_version, fixed_version_number, revision;
    uint8_t secret[H11_SECRET_BYTES], snapshot_hash[H11_SECRET_BYTES];
    char device_id[H11_KEY_MAX + 1], bearer[H11_PROOF_CHARS + 1];
    bool online, foreground;
    /* B simulation only: independent of the reading hash/revision. Retained
     * through temporary hide; never exposed as authority in A mode. */
    bool simulated_b;
    h11_b_capability_t b_capability;
    uint64_t b_snapshot_serial;
    unsigned actions, failures;
    h11_ticket_t active;
    h11_assignment_t view;
    h11_pending_t pending;
} h11_session_t;

void h11_init(h11_session_t *session, h11_crypto_t crypto);
/* Cold init for isolated host tests ONLY. No firmware call site or transport
 * registration. Never use this initializer on a production endpoint. */
void h11_init_simulated_b(h11_session_t *session, h11_crypto_t crypto);
void h11_reset(h11_session_t *session);
void h11_tick(h11_session_t *session, h11_time_t now);
void h11_link(h11_session_t *session, h11_time_t now, bool online, bool foreground);
void h11_revoke(h11_session_t *session);
unsigned h11_take_actions(h11_session_t *session);
/* Query after tick. These views are valid only on the coordinator until its next call. */
const h11_assignment_t *h11_view(const h11_session_t *session);
bool h11_can_write(const h11_session_t *session);

/* Claim payload and bearer copies are transient transport scratch. Wipe them immediately
 * after use. Claim completion consumes and wipes reply even on an invalid/stale ticket. */
bool h11_begin_pair(h11_session_t *session, const char *device_id, char public_pair[H11_PUBLIC_CAPACITY]);
bool h11_prepare_claim(h11_session_t *session, h11_time_t now, const char *code,
                       h11_ticket_t *ticket, h11_claim_payload_t *payload);
bool h11_finish_claim(h11_session_t *session, h11_time_t now, h11_ticket_t ticket,
                      unsigned status, h11_claim_reply_t *reply);
bool h11_copy_bearer(h11_session_t *session, h11_time_t now, h11_ticket_t ticket,
                     char out[H11_PROOF_CHARS + 1]);

/* Ask for a ticket only when the existing network owner can dispatch. Time begins at
 * issuance. Forward completions with the exact ticket, and run tick even if owner is busy. */
bool h11_poll(h11_session_t *session, h11_time_t now, h11_ticket_t *ticket);
h11_result_t h11_finish_assignment(h11_session_t *session, h11_time_t now,
                                    h11_ticket_t ticket, h11_response_t response);
bool h11_prepare_page(h11_session_t *session, h11_time_t now, const char *client_event_id,
                      h11_ticket_t *ticket);
bool h11_prepare_replay(h11_session_t *session, h11_time_t now, h11_ticket_t *ticket);
const char *h11_page_body(const h11_session_t *session, h11_ticket_t ticket);
h11_result_t h11_finish_page(h11_session_t *session, h11_time_t now, h11_ticket_t ticket,
                             h11_response_t response);
