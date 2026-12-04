#include "demo_resource_gate.h"
#include "voice_multipart.h"
#include "voice_session.h"

#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#ifdef _WIN32
#include <fcntl.h>
#include <io.h>
#endif

enum { MIN_PCM = 16000, MAX_PCM = 320000, MAX_WAV = 320044 };
static uint8_t pcm[MAX_PCM];
static uint8_t wav[MAX_WAV];
static const char boundary[] = "Zhiya_PRE-03";
static const voice_multipart_fields_t fields = {"9007199254740991", "2", "0"};

typedef struct {
    void *allocated;
    size_t bytes;
    unsigned allocations, releases;
    bool fail;
} fake_owner_t;

static void *allocate(void *context, size_t bytes)
{
    fake_owner_t *owner = context;
    assert(!owner->allocated);
    owner->allocations++;
    if (owner->fail) {
        return NULL;
    }
    owner->allocated = malloc(bytes);
    assert(owner->allocated);
    owner->bytes = bytes;
    memset(owner->allocated, 0xA5, bytes);
    return owner->allocated;
}

static void release(void *context, void *data)
{
    fake_owner_t *owner = context;
    assert(data && data == owner->allocated);
    for (size_t i = 0; i < owner->bytes; ++i) {
        assert(((const uint8_t *)data)[i] == 0);
    }
    owner->releases++;
    owner->allocated = NULL;
    free(data);
}

static void fill_pcm(void)
{
    for (size_t i = 0; i < sizeof(pcm); ++i) {
        pcm[i] = (uint8_t)i;
    }
}

static void prepare(voice_buffer_t *slot, fake_owner_t *owner, size_t bytes)
{
    voice_buffer_init(slot, owner, allocate, release);
    assert(voice_buffer_begin(slot, 1, VOICE_BUFFER_RECORDING));
    assert(voice_buffer_freeze_recording(slot, 1, pcm, bytes, bytes / 2));
    assert(voice_buffer_publish(slot, 1));
    assert(voice_buffer_borrow(slot, 1, VOICE_BUFFER_RECORDING));
}

static void recording_bounds(void)
{
    assert(!voice_record_wav_header(wav, 7840, 15680)); /* 0.49 s */
    assert(!voice_record_wav_header(wav, 7999, 15998));
    assert(voice_record_wav_header(wav, 8000, MIN_PCM));
    static const uint8_t expected[] = "RIFF\xa4\x3e\0\0WAVEfmt \x10\0\0\0\1\0\1\0"
                                      "\x80\x3e\0\0\0\x7d\0\0\2\0\x10\0data\x80\x3e\0\0";
    assert(sizeof(expected) == 45 && !memcmp(wav, expected, 44));
    assert(voice_record_wav_header(wav, 160000, MAX_PCM));
    memcpy(wav + 44, pcm, MAX_PCM);
    const uint8_t *payload;
    size_t samples;
    assert(voice_wav_validate(wav, sizeof(wav), 160000, &payload, &samples));
    assert(payload == wav + 44 && samples == 160000);
    assert(!voice_record_wav_header(wav, 160001, MAX_PCM + 2));
    assert(!voice_record_wav_header(wav, 160000, MAX_PCM - 1));
    assert(!voice_record_wav_header(wav, SIZE_MAX, SIZE_MAX));
    assert(!voice_wav_validate(wav, sizeof(wav), 159999, &payload, &samples));
    assert(payload == wav + 44 && samples == 160000);
    puts("PASS recording bounds and exact 44-byte WAV layout");
}

static void malformed_wav(void)
{
    assert(voice_record_wav_header(wav, 8000, MIN_PCM));
    const size_t bytes = 44 + MIN_PCM;
    const uint8_t *payload = NULL;
    size_t samples = 0;
    /* Signature, RIFF size, fmt size, format, channels, rate, byte rate, alignment, depth, data size. */
    static const size_t header_offsets[] = {0, 4, 8, 12, 16, 20, 22, 24, 28, 32, 34, 36, 40};
    for (size_t i = 0; i < sizeof(header_offsets) / sizeof(header_offsets[0]); ++i) {
        const size_t offset = header_offsets[i];
        wav[offset] ^= 0x80;
        assert(!voice_wav_validate(wav, bytes, 8000, &payload, &samples));
        wav[offset] ^= 0x80;
    }
    assert(!voice_wav_validate(wav, bytes - 1, 8000, &payload, &samples));
    assert(!voice_wav_validate(wav, bytes + 1, 8001, &payload, &samples));
    assert(!voice_wav_validate(wav, 43, 8000, &payload, &samples));
    assert(!voice_wav_validate(wav, SIZE_MAX, 8000, &payload, &samples));
    assert(!voice_wav_validate(wav, bytes, SIZE_MAX, &payload, &samples));
    assert(!voice_wav_validate(wav, bytes, 0, &payload, &samples));
    memset(wav + 40, 255, 4);
    assert(!voice_wav_validate(wav, bytes, 8000, &payload, &samples));
    assert(!payload && !samples);
    puts("PASS format, chunk lengths, truncation, trailing bytes and size overflow rejection");
}

static void recording_owner(void)
{
    fake_owner_t owner = {0};
    voice_buffer_t slot;
    uint8_t chunk[8];
    voice_buffer_init(&slot, &owner, allocate, release);
    assert(!voice_buffer_begin(&slot, 0, VOICE_BUFFER_RECORDING));
    assert(voice_buffer_begin(&slot, 10, VOICE_BUFFER_RECORDING));
    assert(!voice_buffer_read(&slot, 10, 0, chunk, sizeof(chunk)));
    assert(!voice_buffer_publish(&slot, 10));
    assert(voice_buffer_freeze_recording(&slot, 10, pcm, MIN_PCM, 8000));
    assert(!voice_buffer_read(&slot, 10, 0, chunk, sizeof(chunk)));
    assert(!voice_buffer_borrow(&slot, 10, VOICE_BUFFER_RECORDING));
    assert(!voice_buffer_begin(&slot, 11, VOICE_BUFFER_RECORDING));
    assert(!voice_buffer_freeze_recording(&slot, 10, pcm, MIN_PCM, 8000));
    pcm[0] ^= 0xff;
    assert(voice_buffer_publish(&slot, 10));
    assert(!voice_buffer_publish(&slot, 10));
    assert(!voice_buffer_borrow(&slot, 10, VOICE_BUFFER_PLAYBACK));
    assert(voice_buffer_borrow(&slot, 10, VOICE_BUFFER_RECORDING));
    assert(!voice_buffer_borrow(&slot, 10, VOICE_BUFFER_RECORDING));
    assert(voice_buffer_read(&slot, 10, 0, chunk, sizeof(chunk)) && chunk[0] == 0 && chunk[7] == 7);
    pcm[0] ^= 0xff;
    assert(!voice_buffer_read(&slot, 10, SIZE_MAX, chunk, 1));
    assert(!voice_buffer_read(&slot, 10, MIN_PCM - 1, chunk, sizeof(chunk)));
    assert(!voice_buffer_read(&slot, 10, 1, chunk, SIZE_MAX));
    assert(voice_buffer_cancel(&slot, 10));
    assert(!voice_buffer_read(&slot, 10, 0, chunk, sizeof(chunk)));
    assert(!voice_buffer_borrow(&slot, 10, VOICE_BUFFER_RECORDING));
    assert(!voice_buffer_end(&slot, 9) && owner.releases == 0 && owner.allocated);
    assert(!voice_buffer_begin(&slot, 11, VOICE_BUFFER_RECORDING));
    assert(!voice_buffer_cancel(&slot, 10));
    voice_buffer_erase(chunk, sizeof(chunk));
    assert(voice_buffer_end(&slot, 10) && owner.releases == 1 && !owner.allocated);
    assert(!voice_buffer_end(&slot, 10) && !voice_buffer_begin(&slot, 10, VOICE_BUFFER_RECORDING));
    assert(voice_buffer_begin(&slot, 11, VOICE_BUFFER_RECORDING));
    assert(!voice_buffer_freeze_recording(&slot, 10, pcm, MIN_PCM, 8000));
    assert(!voice_buffer_cancel(&slot, 10) && !voice_buffer_end(&slot, 10));
    assert(voice_buffer_freeze_recording(&slot, 11, pcm, MIN_PCM, 8000));
    assert(voice_buffer_cancel(&slot, 11) && owner.releases == 2);
    assert(!voice_buffer_publish(&slot, 11));
    puts("PASS freeze, publish, single lease, cancel, zeroization and old ticket isolation");
}

static void owner_failures(void)
{
    fake_owner_t owner = {.fail = true};
    voice_buffer_t slot;
    voice_buffer_init(&slot, &owner, allocate, release);
    assert(voice_buffer_begin(&slot, 1, VOICE_BUFFER_RECORDING));
    assert(!voice_buffer_freeze_recording(&slot, 1, pcm, MIN_PCM, 8000));
    assert(owner.allocations == 1 && owner.releases == 0);
    assert(!voice_buffer_publish(&slot, 1) && !voice_buffer_begin(&slot, 1, VOICE_BUFFER_RECORDING));
    owner.fail = false;
    assert(voice_buffer_begin(&slot, 2, VOICE_BUFFER_RECORDING));
    assert(!voice_buffer_freeze_recording(&slot, 2, pcm, MAX_PCM + 2, 160001));
    assert(owner.allocations == 1);
    assert(voice_buffer_begin(&slot, 3, VOICE_BUFFER_RECORDING));
    assert(voice_buffer_cancel(&slot, 3));
    assert(!voice_buffer_freeze_recording(&slot, 3, pcm, MIN_PCM, 8000));
    assert(voice_buffer_begin(&slot, 4, VOICE_BUFFER_RECORDING));
    assert(voice_buffer_freeze_recording(&slot, 4, pcm, MIN_PCM, 8000));
    assert(voice_buffer_publish(&slot, 4) && voice_buffer_cancel(&slot, 4));
    assert(owner.allocations == 2 && owner.releases == 1);
    puts("PASS allocation failure, invalid recording and cancel before borrowing");
}

static void playback_owner(void)
{
    fake_owner_t owner = {0};
    voice_buffer_t slot;
    voice_buffer_init(&slot, &owner, allocate, release);
    assert(voice_record_wav_header(wav, 8000, MIN_PCM));
    memcpy(wav + 44, pcm, MIN_PCM);
    assert(voice_buffer_begin(&slot, 1, VOICE_BUFFER_PLAYBACK));
    assert(!voice_buffer_freeze_playback(&slot, 1, wav, 44 + MIN_PCM - 1, 8000));
    assert(!owner.allocations && !voice_buffer_borrow(&slot, 1, VOICE_BUFFER_PLAYBACK));
    assert(voice_buffer_begin(&slot, 2, VOICE_BUFFER_PLAYBACK));
    assert(!voice_buffer_begin(&slot, 3, VOICE_BUFFER_RECORDING));
    assert(voice_buffer_freeze_playback(&slot, 2, wav, 44 + MIN_PCM, 8000));
    wav[44] ^= 0x80;
    assert(!voice_buffer_borrow(&slot, 2, VOICE_BUFFER_PLAYBACK));
    assert(voice_buffer_publish(&slot, 2) && voice_buffer_borrow(&slot, 2, VOICE_BUFFER_PLAYBACK));
    voice_multipart_t body;
    assert(!voice_multipart_init(&body, &slot, 2, boundary, fields));
    size_t bytes = 0;
    assert(voice_buffer_size(&slot, 2, VOICE_BUFFER_PLAYBACK, &bytes) && bytes == MIN_PCM);
    uint8_t chunk[2];
    assert(voice_buffer_read(&slot, 2, 0, chunk, sizeof(chunk)) && chunk[0] == 0 && chunk[1] == 1);
    voice_buffer_erase(chunk, sizeof(chunk));
    assert(voice_buffer_end(&slot, 2) && owner.releases == 1);
    assert(!voice_buffer_read(&slot, 2, 0, chunk, sizeof(chunk)));
    puts("PASS verified playback PCM, shared slot and normal release");
}

static void bad_multipart(void)
{
    fake_owner_t owner = {0};
    voice_buffer_t slot;
    voice_multipart_t body;
    prepare(&slot, &owner, MIN_PCM);
    char overlong[VOICE_PRE_BOUNDARY_MAX + 2];
    memset(overlong, 'a', sizeof(overlong) - 1);
    overlong[sizeof(overlong) - 1] = 0;
    const char *const bad_boundary[] = {NULL, "", "a b", "a\r\nb", "a\"b", "a;b", "a/b", "\xc3\xa9", overlong};
    for (size_t i = 0; i < sizeof(bad_boundary) / sizeof(bad_boundary[0]); ++i) {
        assert(!voice_multipart_init(&body, &slot, 1, bad_boundary[i], fields));
        assert(!voice_multipart_content_length(&body));
    }
    overlong[VOICE_PRE_BOUNDARY_MAX] = 0;
    const voice_multipart_fields_t upper = {"9007199254740991", "9007199254740991", "9007199254740991"};
    assert(voice_multipart_init(&body, &slot, 1, overlong, upper));
    const voice_multipart_fields_t invalid[] = {
        {NULL, "1", "0"}, {"", "1", "0"}, {"0", "1", "0"}, {"01", "1", "0"},
        {"9007199254740992", "1", "0"}, {"1844674407370955161600", "1", "0"},
        {"1", "-1", "0"}, {"1", "0", "0"}, {"1", " 1", "0"},
        {"1", "1", "-1"}, {"1", "1", "00"}, {"1", "1", "1.0"},
        {"1", "1", "1\r\n--Zhiya_PRE-03\r\nContent-Disposition: form-data; name=\"revision\"\r\n\r\n2"},
    };
    for (size_t i = 0; i < sizeof(invalid) / sizeof(invalid[0]); ++i) {
        assert(!voice_multipart_init(&body, &slot, 1, boundary, invalid[i]));
        assert(!voice_multipart_content_length(&body));
    }
    assert(voice_buffer_end(&slot, 1));
    puts("PASS multipart boundary and decimal/duplicate field injection rejection");
}

static void multipart_collision(void)
{
    const char marker[] = "--Zhiya_PRE-03";
    static const size_t offsets[] = {208, 450, MIN_PCM - sizeof(marker) + 1};
    for (size_t i = 0; i < sizeof(offsets) / sizeof(offsets[0]); ++i) {
        fake_owner_t owner = {0};
        voice_buffer_t slot;
        voice_multipart_t body;
        memcpy(pcm + offsets[i], marker, sizeof(marker) - 1);
        prepare(&slot, &owner, MIN_PCM);
        assert(!voice_multipart_init(&body, &slot, 1, boundary, fields));
        assert(!voice_multipart_content_length(&body));
        fill_pcm();
        assert(voice_multipart_init(&body, &slot, 1, "Safe-After_Collision", fields));
        assert(voice_buffer_end(&slot, 1));
    }
    puts("PASS boundary collision across PCM scan chunks and at EOF");
}

static size_t read_all(voice_multipart_t *body, uint8_t *dest, size_t capacity, size_t step)
{
    size_t length = 0;
    for (;;) {
        size_t bytes = 0;
        const size_t available = capacity - length;
        const voice_multipart_status_t status = voice_multipart_read(body, dest + length,
            step < available ? step : available, &bytes);
        if (status == VOICE_MULTIPART_END) {
            assert(bytes == 0);
            return length;
        }
        assert(status == VOICE_MULTIPART_DATA && bytes && bytes <= step && bytes <= available);
        length += bytes;
    }
}

static void multipart_chunks(void)
{
    static uint8_t whole[MAX_WAV + 1024], tiny[MAX_WAV + 1024];
    fake_owner_t owner = {0};
    voice_buffer_t slot;
    voice_multipart_t body;
    prepare(&slot, &owner, MAX_PCM);
    assert(voice_multipart_init(&body, &slot, 1, boundary, fields));
    const size_t expected = voice_multipart_content_length(&body);
    assert(expected > MAX_WAV && expected < sizeof(whole));
    assert(read_all(&body, whole, sizeof(whole), 1024) == expected);
    assert(voice_multipart_init(&body, &slot, 1, boundary, fields));
    assert(read_all(&body, tiny, sizeof(tiny), 1) == expected);
    assert(!memcmp(whole, tiny, expected));
    voice_buffer_erase(whole, expected);
    voice_buffer_erase(tiny, expected);
    assert(voice_buffer_end(&slot, 1));
    puts("PASS exact Content-Length and identical one-byte/1 KiB streams");
}

static void multipart_abort(void)
{
    fake_owner_t owner = {0};
    voice_buffer_t slot;
    voice_multipart_t body;
    prepare(&slot, &owner, MIN_PCM);
    assert(voice_multipart_init(&body, &slot, 1, boundary, fields));
    uint8_t chunk[512];
    size_t bytes = 0;
    assert(voice_multipart_read(&body, chunk, 0, &bytes) == VOICE_MULTIPART_STOPPED && bytes == 0);
    assert(voice_multipart_read(&body, chunk, sizeof(chunk), &bytes) == VOICE_MULTIPART_DATA);
    assert(voice_multipart_read(&body, chunk, sizeof(chunk), &bytes) == VOICE_MULTIPART_DATA && bytes == 44);
    assert(voice_multipart_read(&body, chunk, sizeof(chunk), &bytes) == VOICE_MULTIPART_DATA && bytes == sizeof(chunk));
    assert(voice_buffer_cancel(&slot, 1));
    assert(voice_multipart_read(&body, chunk, sizeof(chunk), &bytes) == VOICE_MULTIPART_STOPPED && bytes == 0);
    assert(!owner.releases);
    voice_buffer_erase(chunk, sizeof(chunk));
    assert(voice_buffer_end(&slot, 1));
    assert(voice_buffer_begin(&slot, 2, VOICE_BUFFER_RECORDING));
    assert(voice_buffer_freeze_recording(&slot, 2, pcm, MIN_PCM, 8000));
    assert(voice_buffer_publish(&slot, 2) && voice_buffer_borrow(&slot, 2, VOICE_BUFFER_RECORDING));
    assert(voice_multipart_read(&body, chunk, sizeof(chunk), &bytes) == VOICE_MULTIPART_STOPPED && bytes == 0);
    assert(voice_buffer_end(&slot, 2));
    puts("PASS early abort, partial PCM read and stale multipart cursor");
}

static void mock_assignment(voice_session_t *session, uint64_t now, uint64_t serial)
{
    assert(demo_resource_try(DEMO_RESOURCE_NETWORK));
    voice_scope_t scope = {
        .generation = 1, .session = 1, .book = 1, .version = 1, .page = 1, .visit = 1,
        .serial = serial, .until_ms = now + 8000, .caps = V_ASR,
    };
    assert(voice_snapshot(session, now, scope));
    demo_resource_release(DEMO_RESOURCE_NETWORK);
}

static void mock_owner_deadline(void)
{
    voice_session_t session;
    voice_buffer_t slot;
    voice_multipart_t body;
    fake_owner_t owner = {0};
    voice_init(&session);
    voice_buffer_init(&slot, &owner, allocate, release);
    mock_assignment(&session, 0, 1);
    (void)voice_actions(&session);

    uint64_t capture, upload, query;
    assert(demo_resource_try(DEMO_RESOURCE_AUDIO));
    assert(!demo_resource_try(DEMO_RESOURCE_NETWORK));
    assert(voice_press(&session, 100, 2100, &capture));
    assert(voice_buffer_begin(&slot, capture, VOICE_BUFFER_RECORDING));
    assert(voice_audio_ready(&session, 101, capture));
    voice_release(&session, 1101);
    assert(voice_buffer_freeze_recording(&slot, capture, pcm, MIN_PCM, 8000));
    assert(!voice_buffer_borrow(&slot, capture, VOICE_BUFFER_RECORDING));
    demo_resource_release(DEMO_RESOURCE_AUDIO);
    assert(voice_buffer_publish(&slot, capture));
    assert(voice_recorded(&session, 1102, capture, 8000));
    assert(!voice_paid(&session, 1103, V_ASR, V_NO_QUESTION, "original", 4103, &upload));

    mock_assignment(&session, 1200, 2);
    assert(demo_resource_try(DEMO_RESOURCE_NETWORK) && !demo_resource_try(DEMO_RESOURCE_AUDIO));
    assert(voice_paid(&session, 1201, V_ASR, V_NO_QUESTION, "original", 4201, &upload));
    assert(voice_buffer_borrow(&slot, capture, VOICE_BUFFER_RECORDING));
    assert(voice_multipart_init(&body, &slot, capture, boundary, fields));
    uint8_t chunk[64];
    size_t bytes;
    assert(voice_multipart_read(&body, chunk, sizeof(chunk), &bytes) == VOICE_MULTIPART_DATA);
    (void)voice_actions(&session);

    /* Drive the coordinator clock while the mock network owner stays busy. */
    voice_tick(&session, 4201);
    assert(session.authorized && session.pending && session.state == V_UNKNOWN);
    assert(!voice_ticket_current(&session, 4201, upload));
    assert((voice_actions(&session) & V_CANCEL_IO) && voice_buffer_cancel(&slot, capture));
    assert(voice_multipart_read(&body, chunk, sizeof(chunk), &bytes) == VOICE_MULTIPART_STOPPED && !bytes);
    assert(!owner.releases);
    voice_tick(&session, 9199);
    assert(session.authorized && !demo_resource_try(DEMO_RESOURCE_AUDIO));
    voice_tick(&session, 9200);
    assert(!session.authorized && session.state == V_DISABLED && session.cleanup_ticket == upload);
    assert(voice_actions(&session) & V_CLEAR);
    assert(!voice_asr_result(&session, 9201, upload, true, V_WHO));

    voice_buffer_erase(chunk, sizeof(chunk));
    voice_buffer_erase(&body, sizeof(body));
    assert(voice_buffer_end(&slot, capture) && owner.releases == 1);
    demo_resource_release(DEMO_RESOURCE_NETWORK);
    mock_assignment(&session, 9202, 3);
    assert(!voice_query(&session, 9203, 10000, &query));
    assert(voice_cleanup_done(&session, upload));
    assert(!voice_paid(&session, 9204, V_ASR, V_NO_QUESTION, "different", 10000, &upload));
    assert(voice_query(&session, 9205, 10000, &query));
    assert(!strcmp(voice_query_key(&session, query), "original"));
    voice_query_result(&session, 9206, query, false, 0);
    assert(session.pending && session.state == V_UNKNOWN);
    puts("PASS mock owner exclusion, independent cutoff, lease cleanup and read-only recovery");
}

static void emit(void)
{
#ifdef _WIN32
    assert(_setmode(_fileno(stdout), _O_BINARY) != -1);
#endif
    fake_owner_t owner = {0};
    voice_buffer_t slot;
    voice_multipart_t body;
    prepare(&slot, &owner, MAX_PCM);
    assert(voice_multipart_init(&body, &slot, 1, boundary, fields));
    size_t total = 0;
    for (;;) {
        uint8_t chunk[17];
        size_t bytes = 0;
        const voice_multipart_status_t status = voice_multipart_read(&body, chunk, sizeof(chunk), &bytes);
        if (status == VOICE_MULTIPART_END) {
            break;
        }
        assert(status == VOICE_MULTIPART_DATA && fwrite(chunk, 1, bytes, stdout) == bytes);
        voice_buffer_erase(chunk, sizeof(chunk));
        total += bytes;
    }
    assert(total == voice_multipart_content_length(&body) && voice_buffer_end(&slot, 1));
}

static void streamed_playback(void)
{
    fake_owner_t owner = {0};
    voice_buffer_t slot;
    const size_t bytes = MIN_PCM + 44;
    size_t samples = 0;
    voice_buffer_init(&slot, &owner, allocate, release);
    assert(voice_buffer_begin(&slot, 1, VOICE_BUFFER_PLAYBACK));
    assert(!voice_buffer_download(&slot, 1, 256 * 1024 + 1, 256 * 1024));
    uint8_t *storage = voice_buffer_download(&slot, 1, bytes, 256 * 1024);
    assert(storage && owner.allocations == 1);
    assert(voice_record_wav_header(storage, 8000, MIN_PCM));
    memcpy(storage + 44, pcm, MIN_PCM);
    assert(!voice_buffer_finish_download(&slot, 1, bytes - 1, 8000, &samples));
    assert(!voice_buffer_playback(&slot, 1));
    assert(voice_buffer_finish_download(&slot, 1, bytes, 8000, &samples));
    assert(samples == 8000 && owner.allocations == 1);
    assert(voice_buffer_publish(&slot, 1));
    assert(voice_buffer_borrow(&slot, 1, VOICE_BUFFER_PLAYBACK));
    assert(!memcmp(voice_buffer_playback(&slot, 1), pcm, MIN_PCM));
    assert(voice_buffer_cancel(&slot, 1));
    assert(!voice_buffer_playback(&slot, 1) && !owner.releases);
    assert(voice_buffer_end(&slot, 1) && owner.releases == 1);
    assert(voice_buffer_begin(&slot, 2, VOICE_BUFFER_PLAYBACK));
    owner.fail = true;
    assert(!voice_buffer_download(&slot, 2, bytes, 256 * 1024));
    assert(voice_buffer_cancel(&slot, 2) && owner.releases == 1);
    puts("PASS bounded single allocation for streamed WAV, validation, lease and wipe");
}

int main(int argc, char **argv)
{
    fill_pcm();
    if (argc == 2 && !strcmp(argv[1], "--emit")) {
        emit();
        return 0;
    }
    recording_bounds();
    malformed_wav();
    recording_owner();
    owner_failures();
    playback_owner();
    streamed_playback();
    bad_multipart();
    multipart_collision();
    multipart_chunks();
    multipart_abort();
    mock_owner_deadline();
    return 0;
}
