#include "device_session_esp.h"

#include "esp_random.h"
#include "mbedtls/sha256.h"

static bool random_bytes(void *ctx, uint8_t out[32])
{
    const h11_esp_entropy_t *entropy = ctx;
    if (!entropy || !entropy->entropy_ready || !entropy->entropy_ready(entropy->ctx)) {
        return false;
    }
    esp_fill_random(out, 32);
    return true;
}

static bool sha256(void *ctx, const void *data, size_t size, uint8_t out[32])
{
    (void)ctx;
    return mbedtls_sha256(data, size, out, 0) == 0;
}

h11_crypto_t h11_esp_crypto(h11_esp_entropy_t *entropy)
{
    return (h11_crypto_t){.random = random_bytes, .sha256 = sha256, .ctx = entropy};
}