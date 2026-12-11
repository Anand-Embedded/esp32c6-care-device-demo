#pragma once
#include "esp_err.h"
#include "identity.h"

void api_init(const identity_t *id);
/* POST a JSON body to CARE_API_URL + path, signed with the unit key. Returns HTTP status or -1. */
int api_post(const char *path, const char *json);
