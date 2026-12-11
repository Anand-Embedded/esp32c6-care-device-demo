#include <stdio.h>
#include <time.h>
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "esp_log.h"
#include "esp_timer.h"
#include "esp_sntp.h"
#include "nvs_flash.h"
#include "halo.h"
#include "ws2812.h"
#include "identity.h"
#include "api.h"
#include "ota.h"
#include "prov.h"
#include "selftest.h"

static const char *TAG = "main";
static identity_t id;
static halo_t halo;

static uint32_t now_ms(void)
{
    return (uint32_t)(esp_timer_get_time() / 1000);
}

static void on_link(bool up)
{
    halo_link(&halo, up, now_ms());
}

static void halo_task(void *arg)
{
    halo_colour_t last = (halo_colour_t)-1;
    for (;;) {
        halo_colour_t c = halo_colour(&halo, now_ms());
        if (c != last) {
            uint8_t rgb[3];
            halo_rgb(c, 96, rgb);
            ws2812_fill(rgb);
            last = c;
        }
        vTaskDelay(pdMS_TO_TICKS(100));
    }
}

/* note: halo fields are written from the Wi-Fi event task and read here without a lock;
   each field is a single word, worst case is one stale 100 ms frame. */

void app_main(void)
{
    esp_err_t err = nvs_flash_init();      /* encrypted, keys from nvs_keys */
    if (err == ESP_ERR_NVS_NO_FREE_PAGES || err == ESP_ERR_NVS_NEW_VERSION_FOUND) {
        ESP_ERROR_CHECK(nvs_flash_erase());
        err = nvs_flash_init();
    }
    ESP_ERROR_CHECK(err);

    halo_init(&halo, 30000, now_ms());
    ESP_ERROR_CHECK(ws2812_init(CONFIG_CARE_HALO_GPIO, CONFIG_CARE_HALO_LEDS));
    xTaskCreate(halo_task, "halo", 3072, NULL, 3, NULL);

    bool id_ok = identity_load(&id) == ESP_OK;
    if (!id_ok) {
        /* unprovisioned or tampered unit: never fall back to a shared key */
        ESP_LOGE(TAG, "no factory identity");
        ota_confirm(false);
        return;
    }
    ESP_LOGI(TAG, "unit %s", id.serial);
    api_init(&id);
    prov_start(&id, on_link);

    esp_sntp_setoperatingmode(SNTP_OPMODE_POLL);
    esp_sntp_setservername(0, "pool.ntp.org");
    esp_sntp_init();

    /* Self-test for a fresh OTA image: online and the API accepts our signature. */
    for (int attempt = 0;; attempt++) {
        prov_wait_online(600000);
        for (int i = 0; i < 20 && time(NULL) < 1700000000; i++)   /* wait for SNTP */
            vTaskDelay(pdMS_TO_TICKS(500));
        int status = api_post("/devices/hello", "{\"fw\":\"" __DATE__ "\"}");
        ESP_LOGI(TAG, "hello -> %d", status);
        selftest_t v = selftest_verdict(status);
        if (v != SELFTEST_RETRY) {
            ota_confirm(v == SELFTEST_KEEP);
            break;
        }
        vTaskDelay(pdMS_TO_TICKS(attempt < 6 ? 10000 << attempt : 600000));
    }

    /* note: polls one fixed URL every 6 h; a "firmware available" flag from the device API is the upgrade. */
    for (;;) {
        if (prov_wait_online(0))
            ota_update(CONFIG_CARE_OTA_URL);
        vTaskDelay(pdMS_TO_TICKS(6 * 3600 * 1000));
    }
}
