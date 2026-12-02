#include "device_session.h"
#include <string.h>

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
