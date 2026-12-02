#pragma once

#include "media_pre.h"

media_pre_error_t media_jpeg_check(const uint8_t *data, size_t size, uint16_t width, uint16_t height);
media_pre_error_t media_jpeg_dimensions(const uint8_t *data, size_t size, uint16_t *width, uint16_t *height);
bool media_jpeg_decode(const uint8_t *data, size_t size, void *workspace,
                       uint16_t source_width, uint16_t source_height, media_pre_image_t *image,
                       const media_pre_sink_t *guard);
