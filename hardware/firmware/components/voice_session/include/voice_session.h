#pragma once
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

/* PRE only: no audio, network, credentials, private text or production registration.
 * One coordinator serializes calls. Snapshot serials are local, strictly increasing
 * for every NEW validated H11 Assignment, including across re-pair. Cold init only.
 * Driver completion means its owner is quiescent and any no-longer-needed input
 * has been erased, except audio_ready/stop request. Generation is monotonic.
 * The caller rechecks ticket_current immediately before any external side effect. */
enum { V_ASR=1, V_ASK=2, V_TTS=4, V_CAPS=7 };
enum { V_CLEAR=1, V_CANCEL_IO=2, V_DROP_BUFFERS=4, V_STOP_CAPTURE=8, V_REFRESH=16 };
typedef enum { V_DISABLED, V_READY, V_STARTING, V_RECORDING, V_STOPPING,
    V_RECORDED, V_RECOGNIZING, V_CONFIRM, V_ASKING, V_WAIT_ANSWER, V_ANSWER,
    V_SYNTHESIZING, V_FETCH, V_DOWNLOADING, V_PLAY_READY, V_PLAYING, V_UNKNOWN,
    V_QUERYING } voice_state_t;
typedef enum { V_NO_QUESTION, V_WHAT_HAPPENED, V_WHO } voice_question_t;
typedef struct {
    uint64_t generation, session, book, version, page, visit, revision, capability_revision;
    uint64_t serial, until_ms;
    unsigned caps;
} voice_scope_t;
typedef struct {
    voice_state_t state;
    voice_scope_t scope, pending_scope;
    uint64_t last_ms, last_serial, sequence, ticket, cleanup_ticket, deadline, fresh_after;
    uint64_t answer_event, answer_revision, media_until, query_until, retry_at;
    uint64_t capture_start, capture_end;
    uint64_t last_generation, blocked_generation, last_revision;
    unsigned actions, paid_kind, queries;
    size_t samples;
    voice_question_t question;
    bool authorized, clock_fault, reliable, confirmed, pending;
    char key[65];
} voice_session_t;
void voice_init(voice_session_t *s);
void voice_tick(voice_session_t *s, uint64_t now);
/* Only a newly accepted authoritative snapshot, not a cached or media result. */
bool voice_snapshot(voice_session_t *s, uint64_t now, voice_scope_t scope);
/* terminal clears pending key (revocation/expiry/re-pair); temporary retains it. */
void voice_invalidate(voice_session_t *s, uint64_t now, bool terminal);
void voice_cancel(voice_session_t *s, uint64_t now);
unsigned voice_actions(voice_session_t *s);
/* Acknowledge only after both owners release any cancelled leases and clear buffers. */
bool voice_cleanup_done(voice_session_t *s, uint64_t ticket);
bool voice_ticket_current(voice_session_t *s, uint64_t now, uint64_t ticket);
bool voice_press(voice_session_t *s, uint64_t now, uint64_t stop_at, uint64_t *ticket);
bool voice_audio_ready(voice_session_t *s, uint64_t now, uint64_t ticket);
void voice_release(voice_session_t *s, uint64_t now);
bool voice_recorded(voice_session_t *s, uint64_t now, uint64_t ticket, size_t samples);
/* Explicit user confirmation, original unique key, owner available, deadline bounded by
 * H11 scheduler. Issuance conservatively means possibly sent. No POST replay API. */
bool voice_paid(voice_session_t *s, uint64_t now, unsigned kind, voice_question_t q,
                const char *key, uint64_t deadline, uint64_t *ticket);
bool voice_asr_result(voice_session_t *s, uint64_t now, uint64_t ticket, bool reliable, voice_question_t q);
bool voice_select_fixed(voice_session_t *s, uint64_t now, voice_question_t question);
bool voice_ask_result(voice_session_t *s, uint64_t now, uint64_t ticket, uint64_t event, uint64_t revision, bool generated);
/* Adapter proves exact current-visit event/source after a new Assignment. */
bool voice_answer_verified(voice_session_t *s, uint64_t now, uint64_t event);
bool voice_tts_result(voice_session_t *s, uint64_t now, uint64_t ticket, uint64_t media_until);
bool voice_fetch(voice_session_t *s, uint64_t now, uint64_t deadline, uint64_t *ticket);
bool voice_downloaded(voice_session_t *s, uint64_t now, uint64_t ticket, bool valid_wav, size_t samples);
bool voice_play(voice_session_t *s, uint64_t now, uint64_t deadline, uint64_t *ticket);
bool voice_played(voice_session_t *s, uint64_t now, uint64_t ticket);
/* Only adapter-verified definite no-unknown result may pass definite=true. */
void voice_paid_failure(voice_session_t *s, uint64_t now, uint64_t ticket, bool definite, uint32_t retry_seconds);
/* Read-only reconciliation; key is borrowed until next coordinator call. */
bool voice_query(voice_session_t *s, uint64_t now, uint64_t deadline, uint64_t *ticket);
const char *voice_query_key(const voice_session_t *s, uint64_t ticket);
void voice_query_result(voice_session_t *s, uint64_t now, uint64_t ticket, bool terminal_proven, uint32_t retry_seconds);
