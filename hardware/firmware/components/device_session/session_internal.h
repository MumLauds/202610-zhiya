#pragma once

#include "device_session.h"

bool h11_segment(const char *text, size_t min, size_t max);
bool h11_canonical32(const char *text);
void h11_encode32(const uint8_t data[32], char out[44]);
bool h11_make_pairing(const char *device_id, const uint8_t secret[32], h11_crypto_t crypto,
                      char out[H11_PUBLIC_CAPACITY]);
bool h11_read_receipt(h11_response_t response, uint64_t *interaction, uint64_t *revision);