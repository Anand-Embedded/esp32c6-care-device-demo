#include <stdio.h>
#include <string.h>
#include "freertos/FreeRTOS.h"
#include "freertos/event_groups.h"
#include "esp_event.h"
#include "esp_log.h"
#include "esp_netif.h"
#include "esp_wifi.h"
#include "nvs.h"
#include "wifi_provisioning/manager.h"
#include "wifi_provisioning/scheme_ble.h"
#include "prov.h"

static const char *TAG = "prov";
static EventGroupHandle_t ev;
static link_cb_t link_cb;
#define ONLINE BIT0

static void on_event(void *arg, esp_event_base_t base, int32_t id, void *data)
{
    if (base == WIFI_EVENT && id == WIFI_EVENT_STA_START) {
        esp_wifi_connect();
    } else if (base == WIFI_EVENT && id == WIFI_EVENT_STA_DISCONNECTED) {
        xEventGroupClearBits(ev, ONLINE);
        link_cb(false);
        esp_wifi_connect();
    } else if (base == IP_EVENT && id == IP_EVENT_STA_GOT_IP) {
        xEventGroupSetBits(ev, ONLINE);
        link_cb(true);
    } else if (base == WIFI_PROV_EVENT && id == WIFI_PROV_END) {
        wifi_prov_mgr_deinit();
    }
}

/* "link" endpoint: the app writes the home token it read from the QR plate. */
static esp_err_t link_handler(uint32_t session_id, const uint8_t *in, ssize_t inlen,
                              uint8_t **out, ssize_t *outlen, void *priv)
{
    char token[65];
    bool ok = in && inlen > 0 && inlen < (ssize_t)sizeof(token);
    if (ok) {
        memcpy(token, in, (size_t)inlen);
        token[inlen] = '\0';
        nvs_handle_t h;
        ok = nvs_open("cfg", NVS_READWRITE, &h) == ESP_OK;
        if (ok) {
            ok = nvs_set_str(h, "home", token) == ESP_OK && nvs_commit(h) == ESP_OK;
            nvs_close(h);
        }
    }
    *out = (uint8_t *)strdup(ok ? "ok" : "err");
    *outlen = *out ? (ssize_t)strlen((char *)*out) : 0;
    return ok ? ESP_OK : ESP_FAIL;
}

void prov_start(const identity_t *id, link_cb_t on_link)
{
    link_cb = on_link;
    ev = xEventGroupCreate();
    ESP_ERROR_CHECK(esp_netif_init());
    ESP_ERROR_CHECK(esp_event_loop_create_default());
    ESP_ERROR_CHECK(esp_event_handler_register(WIFI_EVENT, ESP_EVENT_ANY_ID, on_event, NULL));
    ESP_ERROR_CHECK(esp_event_handler_register(IP_EVENT, IP_EVENT_STA_GOT_IP, on_event, NULL));
    ESP_ERROR_CHECK(esp_event_handler_register(WIFI_PROV_EVENT, ESP_EVENT_ANY_ID, on_event, NULL));
    esp_netif_create_default_wifi_sta();
    wifi_init_config_t wcfg = WIFI_INIT_CONFIG_DEFAULT();
    ESP_ERROR_CHECK(esp_wifi_init(&wcfg));

    wifi_prov_mgr_config_t pcfg = {
        .scheme = wifi_prov_scheme_ble,
        .scheme_event_handler = WIFI_PROV_SCHEME_BLE_EVENT_HANDLER_FREE_BTDM,
    };
    ESP_ERROR_CHECK(wifi_prov_mgr_init(pcfg));

    bool provisioned = false;
    ESP_ERROR_CHECK(wifi_prov_mgr_is_provisioned(&provisioned));
    if (provisioned) {
        wifi_prov_mgr_deinit();
        ESP_ERROR_CHECK(esp_wifi_set_mode(WIFI_MODE_STA));
        ESP_ERROR_CHECK(esp_wifi_start());
        return;
    }

    /* SRP6a: salt + verifier come from the factory; the password is only on the QR plate. */
    static wifi_prov_security2_params_t sec2;
    sec2.salt = (const char *)id->salt;
    sec2.salt_len = sizeof(id->salt);
    sec2.verifier = (const char *)id->verifier;
    sec2.verifier_len = (uint16_t)id->verifier_len;

    char name[16];
    size_t n = strlen(id->serial);
    snprintf(name, sizeof(name), "CARE_%.6s", n > 6 ? id->serial + n - 6 : id->serial);

    wifi_prov_mgr_endpoint_create("link");
    ESP_ERROR_CHECK(wifi_prov_mgr_start_provisioning(WIFI_PROV_SECURITY_2, &sec2, name, NULL));
    wifi_prov_mgr_endpoint_register("link", link_handler, NULL);
    ESP_LOGI(TAG, "provisioning as %s", name);
}

bool prov_wait_online(int timeout_ms)
{
    return xEventGroupWaitBits(ev, ONLINE, pdFALSE, pdTRUE, pdMS_TO_TICKS(timeout_ms)) & ONLINE;
}
