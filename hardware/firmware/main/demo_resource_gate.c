#include "demo_resource_gate.h"
#include <stdatomic.h>

static atomic_uint held;

static bool valid(demo_resource_t owner)
{
    return owner == DEMO_RESOURCE_NETWORK || owner == DEMO_RESOURCE_AUDIO;
}

bool demo_resource_try(demo_resource_t owner)
{
    unsigned empty = 0;
    return valid(owner) && atomic_compare_exchange_strong(&held, &empty, (unsigned)owner);
}

void demo_resource_release(demo_resource_t owner)
{
    unsigned expected = (unsigned)owner;
    if (valid(owner)) {
        (void)atomic_compare_exchange_strong(&held, &expected, 0);
    }
}
