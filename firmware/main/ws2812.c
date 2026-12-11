#include <stdlib.h>
#include "driver/rmt_tx.h"
#include "ws2812.h"

#define RES_HZ 10000000     /* 0.1 us per tick */

static const rmt_symbol_word_t bit0 = { .level0 = 1, .duration0 = 3, .level1 = 0, .duration1 = 9 };
static const rmt_symbol_word_t bit1 = { .level0 = 1, .duration0 = 9, .level1 = 0, .duration1 = 3 };
static const rmt_symbol_word_t latch = { .level0 = 0, .duration0 = 250, .level1 = 0, .duration1 = 250 };

static rmt_channel_handle_t chan;
static rmt_encoder_handle_t enc;
static uint8_t *buf;
static int leds;

static size_t encode(const void *data, size_t size, size_t written, size_t free_syms,
                     rmt_symbol_word_t *out, bool *done, void *arg)
{
    if (free_syms < 8)
        return 0;
    size_t pos = written / 8;
    if (pos >= size) {
        out[0] = latch;
        *done = true;
        return 1;
    }
    uint8_t b = ((const uint8_t *)data)[pos];
    for (int i = 0; i < 8; i++)
        out[i] = (b & (0x80 >> i)) ? bit1 : bit0;
    return 8;
}

esp_err_t ws2812_init(int gpio, int count)
{
    leds = count;
    buf = calloc((size_t)count, 3);
    if (!buf)
        return ESP_ERR_NO_MEM;
    rmt_tx_channel_config_t cfg = {
        .clk_src = RMT_CLK_SRC_DEFAULT,
        .gpio_num = gpio,
        .mem_block_symbols = 48,
        .resolution_hz = RES_HZ,
        .trans_queue_depth = 2,
    };
    ESP_ERROR_CHECK(rmt_new_tx_channel(&cfg, &chan));
    rmt_simple_encoder_config_t ecfg = { .callback = encode };
    ESP_ERROR_CHECK(rmt_new_simple_encoder(&ecfg, &enc));
    return rmt_enable(chan);
}

esp_err_t ws2812_fill(const uint8_t rgb[3])
{
    for (int i = 0; i < leds; i++) {     /* WS2812 wants G, R, B */
        buf[i * 3 + 0] = rgb[1];
        buf[i * 3 + 1] = rgb[0];
        buf[i * 3 + 2] = rgb[2];
    }
    rmt_transmit_config_t tx = { .loop_count = 0 };
    esp_err_t err = rmt_transmit(chan, enc, buf, (size_t)leds * 3, &tx);
    if (err == ESP_OK)
        err = rmt_tx_wait_all_done(chan, 100);
    return err;
}
