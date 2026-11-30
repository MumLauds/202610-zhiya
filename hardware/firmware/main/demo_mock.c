#include "demo_mock.h"

#include <string.h>

static bool decimal(const char **input, unsigned limit, unsigned *value)
{
    const char *s = *input;
    if (*s < '0' || *s > '9' || (*s == '0' && s[1] >= '0' && s[1] <= '9')) {
        return false;
    }
    unsigned n = 0;
    do {
        n = 10 * n + (unsigned)(*s++ - '0');
        if (n > limit) {
            return false;
        }
    } while (*s >= '0' && *s <= '9');
    *input = s;
    *value = n;
    return true;
}

bool demo_mock_origin_allowed(const char *origin)
{
    const char prefix[] = "https://";
    if (!origin || strncmp(origin, prefix, sizeof(prefix) - 1) != 0) {
        return false;
    }
    const char *s = origin + sizeof(prefix) - 1;
    unsigned address[4];
    for (unsigned i = 0; i < 4; ++i) {
        if (!decimal(&s, 255, &address[i]) || (i < 3 && *s++ != '.')) {
            return false;
        }
    }
    if (*s == ':') {
        ++s;
        unsigned port;
        if (!decimal(&s, 65535, &port) || port == 0) {
            return false;
        }
    }
    return !*s && (address[0] == 10 || (address[0] == 172 && address[1] >= 16 && address[1] <= 31) ||
                  (address[0] == 192 && address[1] == 168));
}
