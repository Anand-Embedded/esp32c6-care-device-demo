#pragma once
#include <stdbool.h>
#include "esp_err.h"

/* Call early in app_main. If this image is new (PENDING_VERIFY), keep it only if the self-test passed. */
void ota_confirm(bool self_test_ok);
/* Download, verify signature, switch slot and reboot. Returns only if there is
   nothing new (ESP_ERR_INVALID_VERSION) or the update failed. */
esp_err_t ota_update(const char *url);
