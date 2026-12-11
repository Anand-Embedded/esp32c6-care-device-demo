#include <string.h>
#include "esp_https_ota.h"
#include "esp_app_desc.h"
#include "esp_crt_bundle.h"
#include "esp_ota_ops.h"
#include "esp_system.h"
#include "esp_log.h"
#include "ota.h"

static const char *TAG = "ota";

void ota_confirm(bool self_test_ok)
{
    esp_ota_img_states_t st;
    if (esp_ota_get_state_partition(esp_ota_get_running_partition(), &st) != ESP_OK ||
        st != ESP_OTA_IMG_PENDING_VERIFY)
        return;
    if (self_test_ok) {
        ESP_LOGI(TAG, "new image passed self-test");
        esp_ota_mark_app_valid_cancel_rollback();
    } else {
        /* If we crash before getting here the bootloader rolls back on the next reset anyway. */
        ESP_LOGE(TAG, "self-test failed, rolling back");
        esp_ota_mark_app_invalid_rollback_and_reboot();
    }
}

esp_err_t ota_update(const char *url)
{
    esp_http_client_config_t http = {
        .url = url,
        .crt_bundle_attach = esp_crt_bundle_attach,
        .timeout_ms = 15000,
        .keep_alive_enable = true,
    };
    esp_https_ota_config_t cfg = { .http_config = &http };
    esp_https_ota_handle_t h = NULL;
    esp_err_t err = esp_https_ota_begin(&cfg, &h);
    if (err != ESP_OK)
        return err;

    /* Read the new image header first; skip the download if it is the same build. */
    esp_app_desc_t next;
    const esp_app_desc_t *cur = esp_app_get_description();
    err = esp_https_ota_get_img_desc(h, &next);
    if (err == ESP_OK && memcmp(next.app_elf_sha256, cur->app_elf_sha256, sizeof(next.app_elf_sha256)) == 0) {
        esp_https_ota_abort(h);
        return ESP_ERR_INVALID_VERSION;
    }
    while (err == ESP_OK && (err = esp_https_ota_perform(h)) == ESP_ERR_HTTPS_OTA_IN_PROGRESS)
        ;
    if (err != ESP_OK || !esp_https_ota_is_complete_data_received(h)) {
        esp_https_ota_abort(h);
        ESP_LOGE(TAG, "download failed: %s", esp_err_to_name(err));
        return err == ESP_OK ? ESP_FAIL : err;
    }
    /* With Secure Boot v2 on, finish -> esp_ota_end() checks the RSA signature before the
       slot is made bootable; anti-rollback refuses a lower secure_version. */
    err = esp_https_ota_finish(h);
    if (err == ESP_OK)
        esp_restart();
    ESP_LOGE(TAG, "image rejected: %s", esp_err_to_name(err));
    return err;
}
