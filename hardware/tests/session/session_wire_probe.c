#include "device_session.h"
#include <string.h>
#ifdef ZHIYA_WIRE_JPEG
#include "media_jpeg.h"
#include <stdlib.h>
#endif

#ifdef _WIN32
#define EXPORT __declspec(dllexport)
#else
#define EXPORT
#endif

EXPORT bool h11_probe_claim(char *wire, size_t size, const char *device_id)
{
    h11_claim_reply_t claim;
    const bool ok = h11_decode_claim(wire, size, &claim) && strcmp(claim.device_id, device_id) == 0;
    h11_wipe(&claim, sizeof(claim));
    return ok;
}

EXPORT bool h11_probe_assignment(const char *wire, size_t size, uint64_t page, uint64_t revision)
{
    h11_assignment_t assignment;
    const bool ok = h11_decode_assignment(wire, size, &assignment) &&
                    assignment.page == page && assignment.revision == revision;
    h11_wipe(&assignment, sizeof(assignment));
    return ok;
}

#ifdef ZHIYA_WIRE_JPEG
static media_pre_error_t check_jpeg(void *context, uint32_t *remaining)
{
    (void)context;
    (void)remaining;
    return MEDIA_PRE_OK;
}

EXPORT bool h11_probe_jpeg(const uint8_t *jpeg, size_t size)
{
    uint16_t w, h;
    if (size > MEDIA_PRE_JPEG_LIMIT || media_jpeg_dimensions(jpeg, size, &w, &h) != MEDIA_PRE_OK) {
        return false;
    }
    const size_t bytes = (size_t)w * h * sizeof(uint16_t);
    void *pixels = malloc(bytes), *work = malloc(MEDIA_PRE_JPEG_WORK_BYTES);
    media_pre_image_t image = {pixels, w, h, 0};
    const media_pre_sink_t sink = {.check = check_jpeg};
    const bool valid = pixels && work && media_jpeg_decode(jpeg, size, work, w, h, &image, &sink);
    if (pixels) { h11_wipe(pixels, bytes); }
    if (work) { h11_wipe(work, MEDIA_PRE_JPEG_WORK_BYTES); }
    free(pixels);
    free(work);
    return valid;
}
#endif
