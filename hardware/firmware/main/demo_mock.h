#pragma once

#include <stdbool.h>

/* Combined diagnostics only use the pinned test CA and a private IPv4 origin. */
bool demo_mock_origin_allowed(const char *origin);
