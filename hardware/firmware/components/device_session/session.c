#include "session_internal.h"

#include <inttypes.h>
#include <stdio.h>
#include <string.h>

static const unsigned hide_actions = H11_CLEAR_PRIVATE | H11_CANCEL_MEDIA | H11_STOP_AUDIO | H11_BLOCK_WRITES;

static uint64_t after(uint64_t start, uint64_t duration)
{
    return duration > UINT64_MAX - start ? UINT64_MAX : start + duration;
}

static uint64_t earlier(uint64_t a, uint64_t b)
{
    return a < b ? a : b;
}

static bool matching(const h11_session_t *s, h11_ticket_t ticket, h11_kind_t kind)
{
    const h11_ticket_t *active = &s->active;
    return kind != H11_NO_REQUEST && active->kind == kind && ticket.kind == kind &&
           active->id == ticket.id && s->generation == ticket.generation &&
           active->started_ms == ticket.started_ms && active->deadline_ms == ticket.deadline_ms;
}

static bool start(h11_session_t *s, h11_time_t now, h11_kind_t kind, h11_ticket_t *ticket)
{
    if (!ticket || s->active.kind != H11_NO_REQUEST || s->sequence == UINT64_MAX ||
        now.mono_ms > UINT64_MAX - H11_REQUEST_MS) {
        return false;
    }
    const uint64_t budget_end = now.mono_ms + H11_REQUEST_MS;
    const uint64_t deadline = kind == H11_PAGE_WRITE ? earlier(budget_end, s->visible_until) : budget_end;
    s->active = (h11_ticket_t){kind, ++s->sequence, s->generation, now.mono_ms, deadline};
    *ticket = s->active;
    return true;
}

static void hide(h11_session_t *s)
{
    h11_wipe(&s->view, sizeof(s->view));
    s->visible_until = 0;
    s->actions = (s->actions & ~H11_SHOW_SNAPSHOT) | hide_actions;
}

static void cancel(h11_session_t *s)
{
    if (s->active.kind != H11_NO_REQUEST) {
        s->actions |= H11_CANCEL_REQUEST;
        s->active = (h11_ticket_t){0};
    }
}

static void terminate(h11_session_t *s, h11_state_t state)
{
    cancel(s);
    hide(s);
    h11_wipe(s->secret, sizeof(s->secret));
    h11_wipe(s->bearer, sizeof(s->bearer));
    h11_wipe(s->snapshot_hash, sizeof(s->snapshot_hash));
    h11_wipe(&s->pending, sizeof(s->pending));
    s->fixed_session = s->fixed_book = s->fixed_version = s->fixed_version_number = s->revision = 0;
    s->token_mono_end = s->token_utc_end = 0;
    s->next_poll = 0;
    s->assignment_retry_at = s->page_retry_at = 0;
    s->failures = 0;
    s->b_capability = (h11_b_capability_t){0};
    s->state = state;
}

static void uncertain(h11_session_t *s, h11_time_t now, uint32_t retry_seconds)
{
    const uint64_t backoff = H11_POLL_MS << s->pending.replays;
    const uint64_t requested = (uint64_t)retry_seconds * 1000;
    s->pending.state = H11_EVENT_UNKNOWN;
    s->pending.reconciled = false;
    s->pending.retry_at = after(now.mono_ms, requested > backoff ? requested : backoff);
}

static void recover(h11_session_t *s, h11_time_t now, bool backoff)
{
    if (s->active.kind == H11_PAGE_WRITE) {
        uncertain(s, now, 0);
    }
    cancel(s);
    hide(s);
    s->pending.reconciled = false;
    s->state = H11_RECOVERING;
    const uint64_t delay = backoff ? (uint64_t)H11_POLL_MS << s->failures : 0;
    if (backoff && s->failures < 2) {
        ++s->failures;
    }
    s->next_poll = after(now.mono_ms, delay);
}

void h11_init(h11_session_t *s, h11_crypto_t crypto)
{
    h11_wipe(s, sizeof(*s));
    s->crypto = crypto;
}

void h11_init_simulated_b(h11_session_t *s, h11_crypto_t crypto)
{
    h11_init(s, crypto);
    s->simulated_b = true;
}

void h11_reset(h11_session_t *s)
{
    terminate(s, H11_UNPAIRED);
    h11_wipe(s->device_id, sizeof(s->device_id));
}

void h11_revoke(h11_session_t *s)
{
    terminate(s, H11_REVOKED);
}

void h11_tick(h11_session_t *s, h11_time_t now)
{
    if (now.mono_ms < s->last_tick) {
        terminate(s, H11_EXPIRED);
        return;
    }
    s->last_tick = now.mono_ms;
    if (s->bearer[0] && (now.mono_ms >= s->token_mono_end ||
                         (now.utc_trusted && now.utc_ms >= s->token_utc_end))) {
        terminate(s, H11_EXPIRED);
        return;
    }
    const bool deadline = s->active.kind != H11_NO_REQUEST && now.mono_ms >= s->active.deadline_ms;
    if (s->state == H11_CLAIMING && (deadline || !now.utc_trusted)) {
        terminate(s, H11_UNPAIRED);
    } else if (s->bearer[0] &&
               (deadline || (!now.utc_trusted && (s->state != H11_RECOVERING ||
                                                    s->active.kind != H11_NO_REQUEST)) ||
                (s->visible_until && now.mono_ms >= s->visible_until))) {
        recover(s, now, deadline && s->active.kind == H11_ASSIGNMENT);
    }
}

void h11_link(h11_session_t *s, h11_time_t now, bool online, bool foreground)
{
    h11_tick(s, now);
    const bool was_ready = s->online && s->foreground;
    s->online = online;
    s->foreground = foreground;
    const bool ready = online && foreground;
    if (!ready && s->state == H11_CLAIMING) {
        terminate(s, H11_UNPAIRED);
    } else if (s->bearer[0] && !ready && (was_ready || s->active.kind != H11_NO_REQUEST)) {
        recover(s, now, false);
    } else if (s->bearer[0] && ready && !was_ready) {
        s->next_poll = now.mono_ms;
        s->failures = 0;
    }
}

unsigned h11_take_actions(h11_session_t *s)
{
    const unsigned actions = s->actions;
    s->actions = 0;
    return actions;
}

const h11_assignment_t *h11_view(const h11_session_t *s)
{
    return s->state == H11_READING ? &s->view : NULL;
}

bool h11_can_write(const h11_session_t *s)
{
    return s->state == H11_READING && s->active.kind == H11_NO_REQUEST &&
           s->pending.state == H11_NO_EVENT && s->view.next_page &&
           s->view.revision < DEVICE_MAX_ID && s->last_tick >= s->page_retry_at;
}

bool h11_begin_pair(h11_session_t *s, const char *device_id, char out[H11_PUBLIC_CAPACITY])
{
    if (!out) {
        return false;
    }
    *out = 0;
    if (!h11_segment(device_id, 16, H11_KEY_MAX) || s->generation == UINT64_MAX) {
        return false;
    }
    char id[H11_KEY_MAX + 1];
    strcpy(id, device_id);
    h11_reset(s);
    ++s->generation;
    if (!s->crypto.random || !s->crypto.random(s->crypto.ctx, s->secret) ||
        !h11_make_pairing(id, s->secret, s->crypto, out)) {
        h11_wipe(s->secret, sizeof(s->secret));
        *out = 0;
        return false;
    }
    strcpy(s->device_id, id);
    s->state = H11_WAIT_PARENT;
    return true;
}

static bool valid_code(const char *code)
{
    if (!code) {
        return false;
    }
    for (unsigned i = 0; i < 8; ++i) {
        if (code[i] < '0' || code[i] > '9') {
            return false;
        }
    }
    return code[8] == 0;
}

bool h11_prepare_claim(h11_session_t *s, h11_time_t now, const char *code,
                       h11_ticket_t *ticket, h11_claim_payload_t *payload)
{
    h11_tick(s, now);
    if (!payload) {
        return false;
    }
    h11_wipe(payload, sizeof(*payload));
    if (s->state != H11_WAIT_PARENT || !s->online || !s->foreground || !now.utc_trusted ||
        !valid_code(code) ||
        !start(s, now, H11_CLAIM, ticket)) {
        return false;
    }
    strcpy(payload->device_id, s->device_id);
    strcpy(payload->code, code);
    h11_encode32(s->secret, payload->proof);
    h11_wipe(s->secret, sizeof(s->secret));
    s->state = H11_CLAIMING;
    return true;
}

bool h11_finish_claim(h11_session_t *s, h11_time_t now, h11_ticket_t ticket,
                      unsigned status, h11_claim_reply_t *reply)
{
    h11_tick(s, now);
    const bool current = matching(s, ticket, H11_CLAIM);
    const bool accepted = current && status == 201 && reply &&
                          h11_segment(reply->device_id, 16, H11_KEY_MAX) &&
                          strcmp(s->device_id, reply->device_id) == 0 &&
                          h11_canonical32(reply->access_token) && now.utc_trusted &&
                          reply->expires_utc_ms > now.utc_ms &&
                          reply->expires_utc_ms - now.utc_ms <= H11_TOKEN_MS;
    if (accepted) {
        s->active = (h11_ticket_t){0};
        strcpy(s->bearer, reply->access_token);
        s->token_utc_end = reply->expires_utc_ms;
        s->token_mono_end = after(now.mono_ms, reply->expires_utc_ms - now.utc_ms);
        s->next_poll = now.mono_ms;
        s->state = H11_AUTHORIZED;
    } else if (current) {
        s->active = (h11_ticket_t){0};
        terminate(s, H11_UNPAIRED);
    }
    if (reply) {
        h11_wipe(reply, sizeof(*reply));
    }
    return accepted;
}

static bool ready(const h11_session_t *s, h11_time_t now)
{
    return s->bearer[0] && s->online && s->foreground && now.utc_trusted;
}

bool h11_copy_bearer(h11_session_t *s, h11_time_t now, h11_ticket_t ticket, char out[H11_PROOF_CHARS + 1])
{
    h11_tick(s, now);
    if (!out) {
        return false;
    }
    h11_wipe(out, H11_PROOF_CHARS + 1);
    if (!ready(s, now) || (ticket.kind != H11_ASSIGNMENT && ticket.kind != H11_PAGE_WRITE) ||
        !matching(s, ticket, ticket.kind)) {
        return false;
    }
    memcpy(out, s->bearer, sizeof(s->bearer));
    return true;
}

bool h11_poll(h11_session_t *s, h11_time_t now, h11_ticket_t *ticket)
{
    h11_tick(s, now);
    if (!ready(s, now) || now.mono_ms < s->next_poll || now.mono_ms < s->assignment_retry_at ||
        !start(s, now, H11_ASSIGNMENT, ticket)) {
        return false;
    }
    s->next_poll = after(now.mono_ms, H11_POLL_MS);
    return true;
}

static bool scope(const h11_session_t *s, const h11_assignment_t *a)
{
    return strcmp(a->device_id, s->device_id) == 0 &&
           (!s->fixed_session || (a->session_id == s->fixed_session && a->book_id == s->fixed_book &&
                                  a->version_id == s->fixed_version && a->version_number == s->fixed_version_number));
}

static bool reconcile(h11_session_t *s, const h11_assignment_t *a)
{
    h11_pending_t *p = &s->pending;
    const h11_last_event_t *receipt = &a->last_event;
    if (p->state == H11_NO_EVENT) {
        return true;
    }
    const bool same_key = strcmp(p->key, receipt->key) == 0;
    if (same_key && (receipt->revision != p->revision + 1 ||
                     (a->revision == receipt->revision && a->page != p->target))) {
        return false;
    }
    if (p->state == H11_EVENT_ACKED) {
        if (a->revision <= p->revision ||
            (same_key && receipt->interaction_id != p->interaction_id) ||
            (a->revision == p->revision + 1 && !same_key)) {
            return false;
        }
        h11_wipe(p, sizeof(*p));
    } else if (same_key) {
        h11_wipe(p, sizeof(*p));
    } else {
        p->reconciled = true;
    }
    return true;
}

static bool hash_snapshot(const h11_session_t *s, h11_assignment_t *a, uint8_t hash[32])
{
    /* Decoder zeroes every byte, including padding. Expiry may shrink without a page revision. */
    const uint64_t expiry = a->expires_utc_ms;
    a->expires_utc_ms = 0;
    const bool ok = s->crypto.sha256 && s->crypto.sha256(s->crypto.ctx, a, sizeof(*a), hash);
    a->expires_utc_ms = expiry;
    return ok;
}

h11_result_t h11_finish_assignment(h11_session_t *s, h11_time_t now,
                                    h11_ticket_t ticket, h11_response_t response)
{
    h11_tick(s, now);
    if (!ready(s, now) || !matching(s, ticket, H11_ASSIGNMENT)) {
        return H11_BAD_REPLY;
    }
    s->active = (h11_ticket_t){0};
    uint32_t retry_seconds;
    const h11_result_t result = h11_classify(response, false, &retry_seconds);
    if (response.status == 401) {
        h11_revoke(s);
        return result;
    }
    if (result != H11_OK) {
        /* Reconnect may advance next_poll, but only the server sets this read floor. */
        if (retry_seconds && (result == H11_RATE_LIMITED || result == H11_DEPENDENCY)) {
            s->assignment_retry_at = after(now.mono_ms, (uint64_t)retry_seconds * 1000);
        }
        recover(s, now, true);
        return result;
    }

    h11_assignment_t a;
    h11_b_capability_t capability = {0};
    uint8_t hash[32];
    h11_result_t accepted = H11_BAD_REPLY;
    const bool decoded = s->simulated_b ?
        h11_decode_assignment_simulated_b(response.body, response.length, &a, &capability) :
        h11_decode_assignment(response.body, response.length, &a);
    if (!decoded || !scope(s, &a)) {
        recover(s, now, true);
    } else if (s->fixed_session && a.revision < s->revision) {
        /* A stale snapshot neither overwrites nor extends existing grace. */
        accepted = H11_STATE_CONFLICT;
    } else if (s->simulated_b &&
               (s->b_snapshot_serial == UINT64_MAX ||
                (s->fixed_session && (capability.revision < s->b_capability.revision ||
                 (capability.revision == s->b_capability.revision &&
                  capability.bits != s->b_capability.bits))))) {
        /* A capability rollback/conflict is not a valid renewal. Keep the
         * last accepted version through recover so reconnect cannot bypass it. */
        recover(s, now, true);
    } else if (!hash_snapshot(s, &a, hash) ||
               (s->fixed_session && a.revision == s->revision &&
                memcmp(hash, s->snapshot_hash, sizeof(hash))) || !reconcile(s, &a)) {
        recover(s, now, true);
    } else if (a.expires_utc_ms <= now.utc_ms) {
        terminate(s, H11_EXPIRED);
        accepted = H11_INVALID_AUTH;
    } else {
        if (s->state == H11_READING && a.revision > s->revision) {
            hide(s);
        }
        s->token_utc_end = earlier(s->token_utc_end, a.expires_utc_ms);
        s->token_mono_end = earlier(s->token_mono_end, after(now.mono_ms, s->token_utc_end - now.utc_ms));
        s->visible_until = earlier(s->token_mono_end, after(ticket.started_ms, H11_VISIBILITY_MS));
        s->fixed_session = a.session_id;
        s->fixed_book = a.book_id;
        s->fixed_version = a.version_id;
        s->fixed_version_number = a.version_number;
        s->revision = a.revision;
        if (s->simulated_b) {
            if (capability.revision != s->b_capability.revision ||
                capability.bits != s->b_capability.bits) {
                s->actions |= H11_STOP_AUDIO;
            }
            s->b_capability = capability;
            ++s->b_snapshot_serial;
        }
        memcpy(s->snapshot_hash, hash, sizeof(hash));
        memcpy(&s->view, &a, sizeof(a));
        s->view.expires_utc_ms = s->token_utc_end;
        s->state = H11_READING;
        s->failures = 0;
        s->actions |= H11_SHOW_SNAPSHOT;
        accepted = H11_OK;
    }
    h11_wipe(&a, sizeof(a));
    h11_wipe(hash, sizeof(hash));
    return accepted;
}

bool h11_prepare_page(h11_session_t *s, h11_time_t now, const char *client_event_id, h11_ticket_t *ticket)
{
    h11_tick(s, now);
    if (!ready(s, now) || !h11_can_write(s) ||
        !h11_segment(client_event_id, 1, H11_KEY_MAX) ||
        !strcmp(client_event_id, s->view.last_event.key) || !start(s, now, H11_PAGE_WRITE, ticket)) {
        return false;
    }
    h11_pending_t *p = &s->pending;
    strcpy(p->key, client_event_id);
    p->generation = s->generation;
    p->revision = s->view.revision;
    p->target = s->view.next_page;
    const int count = snprintf(p->body, sizeof(p->body),
        "{\"eventType\":\"PAGE_CHANGED\",\"pageNumber\":%" PRIu64 ",\"expectedRevision\":%" PRIu64
        ",\"clientEventId\":\"%s\"}", p->target, p->revision, p->key);
    if (count < 0 || (size_t)count >= sizeof(p->body)) {
        h11_wipe(p, sizeof(*p));
        s->active = (h11_ticket_t){0};
        *ticket = (h11_ticket_t){0};
        return false;
    }
    p->state = H11_EVENT_SENDING;
    s->actions |= H11_BLOCK_WRITES;
    return true;
}

bool h11_prepare_replay(h11_session_t *s, h11_time_t now, h11_ticket_t *ticket)
{
    h11_tick(s, now);
    h11_pending_t *p = &s->pending;
    if (!ready(s, now) || s->state != H11_READING || p->state != H11_EVENT_UNKNOWN || !p->reconciled ||
        p->generation != s->generation || p->revision != s->view.revision || p->target != s->view.next_page ||
        p->replays >= H11_REPLAY_MAX || now.mono_ms < p->retry_at || now.mono_ms < s->page_retry_at ||
        !start(s, now, H11_PAGE_WRITE, ticket)) {
        return false;
    }
    ++p->replays;
    p->reconciled = false;
    p->state = H11_EVENT_SENDING;
    s->actions |= H11_BLOCK_WRITES;
    return true;
}

const char *h11_page_body(const h11_session_t *s, h11_ticket_t ticket)
{
    return matching(s, ticket, H11_PAGE_WRITE) ? s->pending.body : NULL;
}

h11_result_t h11_finish_page(h11_session_t *s, h11_time_t now, h11_ticket_t ticket, h11_response_t response)
{
    h11_tick(s, now);
    if (!matching(s, ticket, H11_PAGE_WRITE)) {
        return H11_BAD_REPLY;
    }
    s->active = (h11_ticket_t){0};
    uint32_t retry_seconds;
    h11_result_t result = h11_classify(response, true, &retry_seconds);
    if (response.status == 401) {
        h11_revoke(s);
        return result;
    }
    if (result == H11_CREATED || result == H11_OK) {
        uint64_t event, revision;
        if (h11_read_receipt(response, &event, &revision) && revision == s->pending.revision + 1) {
            s->pending.interaction_id = event;
            s->pending.state = H11_EVENT_ACKED;
            s->next_poll = now.mono_ms;
            return result;
        }
        result = H11_BAD_REPLY;
    }

    /* A lost reply to a replay does not resolve the original write. A conflict against
     * a later revision may be the original write. Retain its original evidence. */
    const bool unknown = result == H11_UNKNOWN || result == H11_IN_PROGRESS || result == H11_UNREACHABLE ||
                         result == H11_DEPENDENCY || result == H11_BAD_REPLY || s->pending.replays > 0;
    if (result == H11_RATE_LIMITED) {
        /* The event endpoint's wait applies to new keys and replays. Reads can reconcile receipts. */
        s->page_retry_at = after(now.mono_ms, (uint64_t)retry_seconds * 1000);
    }
    if (unknown) {
        const bool use_retry_after = result != H11_BAD_REPLY && result != H11_RATE_LIMITED;
        uncertain(s, now, use_retry_after ? retry_seconds : 0);
    } else {
        h11_wipe(&s->pending, sizeof(s->pending));
    }
    recover(s, now, false);
    return result;
}
