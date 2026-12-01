#include "session_internal.h"

#include <stdio.h>
#include <string.h>

static const char alphabet[] = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_";

void h11_wipe(void *data, size_t size)
{
    volatile unsigned char *bytes = data;
    while (size--) {
        *bytes++ = 0;
    }
}

bool h11_segment(const char *text, size_t min, size_t max)
{
    if (!text) {
        return false;
    }
    size_t n = 0;
    while (n <= max && text[n]) {
        if (!strchr(alphabet, text[n])) {
            return false;
        }
        ++n;
    }
    return n >= min && n <= max;
}

bool h11_canonical32(const char *text)
{
    return h11_segment(text, 43, 43) && (strchr(alphabet, text[42]) - alphabet) % 4 == 0;
}

void h11_encode32(const uint8_t data[32], char out[44])
{
    unsigned i = 0, j = 0;
    for (; i < 30; i += 3) {
        out[j++] = alphabet[data[i] >> 2];
        out[j++] = alphabet[((data[i] & 3) << 4) | (data[i + 1] >> 4)];
        out[j++] = alphabet[((data[i + 1] & 15) << 2) | (data[i + 2] >> 6)];
        out[j++] = alphabet[data[i + 2] & 63];
    }
    out[j++] = alphabet[data[i] >> 2];
    out[j++] = alphabet[((data[i] & 3) << 4) | (data[i + 1] >> 4)];
    out[j++] = alphabet[(data[i + 1] & 15) << 2];
    out[j] = 0;
}

static bool fingerprint(const char *commitment, h11_crypto_t crypto, char out[10])
{
    uint8_t bytes[32];
    const bool ok = crypto.sha256 && crypto.sha256(crypto.ctx, commitment, 43, bytes);
    if (ok) {
        snprintf(out, 10, "%02x%02x-%02x%02x",
                 (unsigned)bytes[0], (unsigned)bytes[1], (unsigned)bytes[2], (unsigned)bytes[3]);
    }
    h11_wipe(bytes, sizeof(bytes));
    return ok;
}

bool h11_make_pairing(const char *device_id, const uint8_t secret[32], h11_crypto_t crypto,
                      char out[H11_PUBLIC_CAPACITY])
{
    uint8_t digest[32];
    char commitment[44], short_code[10];
    if (!crypto.sha256 || !crypto.sha256(crypto.ctx, secret, 32, digest)) {
        h11_wipe(digest, sizeof(digest));
        return false;
    }
    h11_encode32(digest, commitment);
    h11_wipe(digest, sizeof(digest));
    if (!fingerprint(commitment, crypto, short_code)) {
        return false;
    }
    const int size = snprintf(out, H11_PUBLIC_CAPACITY, "ZYPAIR/1:%s:%s:%s", device_id, commitment, short_code);
    return size > 0 && size < H11_PUBLIC_CAPACITY;
}

bool h11_parse_pairing(const char *wire, size_t size, h11_crypto_t crypto, h11_public_pair_t *out)
{
    static const char prefix[] = "ZYPAIR/1:";
    if (!out) {
        return false;
    }
    memset(out, 0, sizeof(*out));
    if (!wire || size < sizeof(prefix) - 1 + 16 + 1 + 43 ||
        size >= H11_PUBLIC_CAPACITY || memchr(wire, 0, size) || memcmp(wire, prefix, sizeof(prefix) - 1)) {
        return false;
    }
    const char *id = wire + sizeof(prefix) - 1;
    const char *split = memchr(id, ':', (size_t)(wire + size - id));
    if (!split || split - id < 16 || split - id > H11_KEY_MAX) {
        return false;
    }
    const char *commitment = split + 1;
    const size_t remaining = (size_t)(wire + size - commitment);
    if (remaining != 43 && (remaining != 53 || commitment[43] != ':')) {
        return false;
    }
    h11_public_pair_t parsed;
    memset(&parsed, 0, sizeof(parsed));
    memcpy(parsed.device_id, id, (size_t)(split - id));
    memcpy(parsed.commitment, commitment, 43);
    if (!h11_segment(parsed.device_id, 16, H11_KEY_MAX) || !h11_canonical32(parsed.commitment) ||
        !fingerprint(parsed.commitment, crypto, parsed.fingerprint) ||
        (remaining == 53 && memcmp(commitment + 44, parsed.fingerprint, 9))) {
        return false;
    }
    *out = parsed;
    return true;
}