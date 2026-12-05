#pragma once
#include <stdbool.h>
#include <stdint.h>
#include <stddef.h>

/* Standalone adult-only serial demo. The H08 task is its sole audio/network
 * coordinator; no H11, product audio owner, or production device credential. */
bool h13_adult_setup(const char *token);
bool h13_adult_command(const char *command);
bool h13_adult_idle(void);
void h13_adult_cancel(void);
void h13_adult_status(void);
bool h13_adult_owner_step(void);

#ifdef ZHIYA_H13_PRODUCT
typedef enum {
    H13_UI_SETUP, H13_UI_READY, H13_UI_STARTING, H13_UI_RECORDING, H13_UI_RECOGNIZING,
    H13_UI_CONFIRM, H13_UI_THINKING, H13_UI_PLAYING, H13_UI_FAILED
} h13_ui_state_t;

/* Generation zero selects the packaged adult fixture; otherwise the H11
 * coordinator must still authorize this exact page and reading revision. */
bool h13_adult_begin_page(uint64_t book, uint64_t version, uint64_t page,
                          uint64_t generation, uint64_t revision, const char *text, bool read);
h13_ui_state_t h13_adult_ui_state(void);
/* Snapshot of the recognized adult question; valid only while awaiting confirmation. */
enum { H13_TRANSCRIPT_BYTES = 480 };
bool h13_adult_confirm_text(char *out, size_t capacity);
/* Current turn only, erased on a new turn, page leave, or session cancellation. */
bool h13_adult_result_text(char *question_out, size_t question_cap, char *answer_out, size_t answer_cap);
bool h13_adult_page_completed(void);
void h13_adult_leave_page(void);
#endif
