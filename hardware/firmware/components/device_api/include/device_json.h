#pragma once

#include "device_api.h"
#include "cJSON.h"

/* H08 bounded JSON decoder. Exact decimal integer provenance is retained in the tree.
 * The caller owns the resulting tree. Use device_json_integer to read IDs/revisions. */
cJSON *device_json_parse(const char *body, size_t size);
bool device_json_integer(const cJSON *parent, const char *key, uint64_t minimum,
                         uint64_t maximum, uint64_t *out);