#pragma once
#include <stdint.h>
#include "esp_err.h"

esp_err_t ws2812_init(int gpio, int count);
/* Same colour on every LED, input is R, G, B. */
esp_err_t ws2812_fill(const uint8_t rgb[3]);
