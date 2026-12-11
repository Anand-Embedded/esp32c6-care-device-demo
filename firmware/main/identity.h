#pragma once
#include <stddef.h>
#include <stdint.h>
#include "esp_err.h"

/* Written once at the factory into the encrypted "identity" NVS partition. */
typedef struct {
    char serial[24];
    uint8_t key[32];            /* per-unit API key, never leaves the chip */
    uint8_t salt[16];           /* BLE provisioning (SRP6a) */
    uint8_t verifier[384];
    size_t verifier_len;
} identity_t;

esp_err_t identity_load(identity_t *id);
