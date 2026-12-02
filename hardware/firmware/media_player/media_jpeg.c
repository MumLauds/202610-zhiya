#include "media_jpeg.h"

#include <string.h>

#ifdef ESP_PLATFORM
#include "esp32s3/rom/tjpgd.h"
typedef UINT jpeg_read_size_t;
typedef UINT jpeg_output_result_t;
#else
/* Host tests run the actual LVGL 9.2 TJpgDec implementation. */
#include "tjpgd.h"
typedef size_t jpeg_read_size_t;
typedef int jpeg_output_result_t;
#endif

_Static_assert(JD_FORMAT == 0, "TJpgDec must emit RGB888");

static unsigned be16(const uint8_t *p)
{
    return (unsigned)p[0] * 256 + p[1];
}

media_pre_error_t media_jpeg_dimensions(const uint8_t *data, size_t size, uint16_t *width, uint16_t *height)
{
    if (size < 4 || data[0] != 0xff || data[1] != 0xd8) {
        return MEDIA_PRE_JPEG;
    }
    uint16_t frame_width = 0, frame_height = 0;
    size_t pos = 2;
    while (pos < size) {
        if (data[pos++] != 0xff) {
            return MEDIA_PRE_JPEG;
        }
        while (pos < size && data[pos] == 0xff) {
            ++pos;
        }
        if (size - pos < 3) {
            return MEDIA_PRE_JPEG;
        }
        const uint8_t marker = data[pos++];
        const size_t length = be16(data + pos);
        if (length < 2 || length > size - pos) {
            return MEDIA_PRE_JPEG;
        }
        const uint8_t *payload = data + pos + 2;
        pos += length;
        if (marker == 0xc0) {
            if (frame_width || length != 17 || payload[0] != 8 || payload[5] != 3) {
                return MEDIA_PRE_JPEG;
            }
            const unsigned h = be16(payload + 1);
            const unsigned w = be16(payload + 3);
            if (w > MEDIA_PRE_SOURCE_WIDTH || h > MEDIA_PRE_SOURCE_HEIGHT) {
                return MEDIA_PRE_LIMIT;
            }
            if (!w || !h) {
                return MEDIA_PRE_JPEG;
            }
            const uint8_t sampling = payload[7];
            if ((sampling != 0x11 && sampling != 0x21 && sampling != 0x22) ||
                payload[6] != 1 || payload[9] != 2 || payload[12] != 3 ||
                payload[10] != 0x11 || payload[13] != 0x11 ||
                payload[8] > 3 || payload[11] > 3 || payload[14] > 3) {
                return MEDIA_PRE_JPEG;
            }
            frame_width = (uint16_t)w;
            frame_height = (uint16_t)h;
        } else if (marker == 0xda) {
            if (!frame_width || length != 12 || payload[0] != 3 ||
                payload[1] != 1 || payload[3] != 2 || payload[5] != 3 ||
                (payload[2] & 0xee) || (payload[4] & 0xee) || (payload[6] & 0xee) ||
                payload[7] != 0 || payload[8] != 63 || payload[9] != 0) {
                return MEDIA_PRE_JPEG;
            }
            break;
        } else if (marker != 0xdb && marker != 0xc4 && marker != 0xdd && marker != 0xfe &&
                   (marker < 0xe0 || marker > 0xef)) {
            return MEDIA_PRE_JPEG;
        }
    }
    /* The supported format has one interleaved baseline scan. Stuffed bytes
     * and restart markers may occur inside it. EOI must end the response. */
    while (pos < size) {
        if (data[pos++] != 0xff) {
            continue;
        }
        while (pos < size && data[pos] == 0xff) {
            ++pos;
        }
        if (pos == size) {
            break;
        }
        const uint8_t marker = data[pos++];
        if (marker == 0xd9 && pos == size) {
            *width = frame_width;
            *height = frame_height;
            return MEDIA_PRE_OK;
        }
        if (marker != 0 && (marker < 0xd0 || marker > 0xd7)) {
            break;
        }
    }
    return MEDIA_PRE_JPEG;
}

media_pre_error_t media_jpeg_check(const uint8_t *data, size_t size, uint16_t width, uint16_t height)
{
    uint16_t actual_width, actual_height;
    const media_pre_error_t error = media_jpeg_dimensions(data, size, &actual_width, &actual_height);
    if (error != MEDIA_PRE_OK) {
        return error;
    }
    return actual_width == width && actual_height == height ? MEDIA_PRE_OK : MEDIA_PRE_JPEG;
}

typedef struct {
    const uint8_t *input;
    size_t remaining, written;
    unsigned source_width, source_height, width, height;
    uint16_t *pixels;
    const media_pre_sink_t *guard;
} jpeg_io_t;

static jpeg_read_size_t jpeg_read(JDEC *decoder, uint8_t *buffer, jpeg_read_size_t size)
{
    jpeg_io_t *io = decoder->device;
    if (io->guard->check(io->guard->context, NULL) != MEDIA_PRE_OK) {
        return 0;
    }
    if (size > io->remaining) {
        size = io->remaining;
    }
    if (buffer) {
        memcpy(buffer, io->input, size);
    }
    io->input += size;
    io->remaining -= size;
    return size;
}

static unsigned ceil_ratio(unsigned value, unsigned target, unsigned source)
{
    return (value * target + source - 1) / source;
}

static jpeg_output_result_t jpeg_output(JDEC *decoder, void *bitmap, JRECT *rect)
{
    jpeg_io_t *io = decoder->device;
    if (rect->left > rect->right || rect->top > rect->bottom ||
        rect->right >= io->source_width || rect->bottom >= io->source_height ||
        io->guard->check(io->guard->context, NULL) != MEDIA_PRE_OK) {
        return 0;
    }
    const unsigned x1 = ceil_ratio(rect->left, io->width, io->source_width);
    const unsigned x2 = ceil_ratio(rect->right + 1, io->width, io->source_width);
    const unsigned y1 = ceil_ratio(rect->top, io->height, io->source_height);
    const unsigned y2 = ceil_ratio(rect->bottom + 1, io->height, io->source_height);
    const unsigned block_width = rect->right - rect->left + 1;
    const uint8_t *rgb = bitmap;
    /* Write nearest-neighbor samples directly from MCU blocks. No full-size
     * intermediate frame is needed when the destination is smaller. */
    for (unsigned y = y1; y < y2; ++y) {
        const unsigned sy = y * io->source_height / io->height - rect->top;
        uint16_t *pixel = io->pixels + y * io->width + x1;
        for (unsigned x = x1; x < x2; ++x) {
            const unsigned sx = x * io->source_width / io->width - rect->left;
            const uint8_t *sample = rgb + 3 * (sy * block_width + sx);
            *pixel++ = (uint16_t)(((sample[0] & 0xf8) << 8) | ((sample[1] & 0xfc) << 3) | (sample[2] >> 3));
        }
    }
    io->written += (x2 - x1) * (y2 - y1);
    return 1;
}

bool media_jpeg_decode(const uint8_t *data, size_t size, void *workspace,
                       uint16_t source_width, uint16_t source_height, media_pre_image_t *image,
                       const media_pre_sink_t *guard)
{
    jpeg_io_t io = {
        .input = data, .remaining = size, .source_width = source_width, .source_height = source_height,
        .width = image->width, .height = image->height, .pixels = (uint16_t *)image->pixels, .guard = guard,
    };
    JDEC decoder = {0};
    return jd_prepare(&decoder, jpeg_read, workspace, MEDIA_PRE_JPEG_WORK_BYTES, &io) == JDR_OK &&
           decoder.width == source_width && decoder.height == source_height &&
           jd_decomp(&decoder, jpeg_output, 0) == JDR_OK && io.written == (size_t)io.width * io.height;
}
