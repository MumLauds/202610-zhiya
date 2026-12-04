#pragma once

#include "device_session.h"
#include "voice_wire.h"

typedef enum {
    H13_NOTICE_NONE, H13_NOTICE_ERROR, H13_NOTICE_UNKNOWN, H13_NOTICE_FAILED,
    H13_NOTICE_RESULT_LOST, H13_NOTICE_TEST_ANSWER, H13_NOTICE_BLOCKED,
    H13_NOTICE_AUTH, H13_NOTICE_LINK
} h13_notice_t;

typedef struct {
    voice_state_t state;
    unsigned capabilities;
    h13_notice_t notice;
    voice_question_t question;
    uint64_t until_ms;
    char transcript[VW_TEXT_MAX + 1];
    char answer[VW_TEXT_MAX + 1];
} h13_voice_view_t;

/* LVGL input and snapshots. */
void h13_voice_open(void);
void h13_voice_close(void);
void h13_voice_press(void);
void h13_voice_release(bool canceled);
void h13_voice_choose(voice_question_t question);
void h13_voice_test_sound(void);
void h13_voice_view(h13_voice_view_t *out);

/* H11 coordinator only. */
void h13_voice_init(void);
void h13_voice_interrupt(void);
void h13_voice_tick(h11_session_t *reading, h11_time_t now, bool foreground, bool turning,
                    bool network_idle);
bool h13_voice_network_due(const h11_session_t *reading, h11_time_t now);
bool h13_voice_prepare(const h11_session_t *reading, h11_time_t now);
bool h13_voice_finish(h11_time_t now, bool current);
void h13_voice_network(const char *origin, const unsigned char *ca, size_t ca_size,
                       device_cancel_cb cancel);

/* H07 demo audio owner only. */
bool h13_voice_audio_queued(void);
void h13_voice_audio(void);
