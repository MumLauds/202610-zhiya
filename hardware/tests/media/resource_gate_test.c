#include "demo_resource_gate.h"
#include <assert.h>
#include <stdio.h>

int main(void)
{
    assert(!demo_resource_try((demo_resource_t)0));
    assert(demo_resource_try(DEMO_RESOURCE_NETWORK));
    assert(!demo_resource_try(DEMO_RESOURCE_NETWORK));
    assert(!demo_resource_try(DEMO_RESOURCE_AUDIO));
    demo_resource_release(DEMO_RESOURCE_AUDIO);
    assert(!demo_resource_try(DEMO_RESOURCE_AUDIO));
    demo_resource_release(DEMO_RESOURCE_NETWORK);
    assert(demo_resource_try(DEMO_RESOURCE_AUDIO));
    assert(!demo_resource_try(DEMO_RESOURCE_NETWORK));
    assert(!demo_resource_try(DEMO_RESOURCE_AUDIO));
    demo_resource_release((demo_resource_t)0);
    assert(!demo_resource_try(DEMO_RESOURCE_NETWORK));
    demo_resource_release(DEMO_RESOURCE_AUDIO);
    assert(demo_resource_try(DEMO_RESOURCE_NETWORK));
    demo_resource_release(DEMO_RESOURCE_NETWORK);
    puts("PASS resource gate single owner, fail-fast contention, wrong-owner release and recovery");
    return 0;
}
