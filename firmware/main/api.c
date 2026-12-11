#include <stdio.h>
#include <string.h>
#include <time.h>
#include "esp_http_client.h"
#include "esp_crt_bundle.h"
#include "mbedtls/md.h"
#include "api.h"

static const identity_t *me;

void api_init(const identity_t *id)
{
    me = id;
}

/* X-Signature = hex(HMAC-SHA256(key, timestamp "\n" path "\n" body)).
   The key itself never goes over the air; the server keeps a copy per serial. */
static void sign(const char *ts, const char *path, const char *body, char out[65])
{
    uint8_t mac[32];
    mbedtls_md_context_t ctx;
    mbedtls_md_init(&ctx);
    mbedtls_md_setup(&ctx, mbedtls_md_info_from_type(MBEDTLS_MD_SHA256), 1);
    mbedtls_md_hmac_starts(&ctx, me->key, sizeof(me->key));
    mbedtls_md_hmac_update(&ctx, (const uint8_t *)ts, strlen(ts));
    mbedtls_md_hmac_update(&ctx, (const uint8_t *)"\n", 1);
    mbedtls_md_hmac_update(&ctx, (const uint8_t *)path, strlen(path));
    mbedtls_md_hmac_update(&ctx, (const uint8_t *)"\n", 1);
    mbedtls_md_hmac_update(&ctx, (const uint8_t *)body, strlen(body));
    mbedtls_md_hmac_finish(&ctx, mac);
    mbedtls_md_free(&ctx);
    for (int i = 0; i < 32; i++)
        sprintf(out + 2 * i, "%02x", mac[i]);
}

int api_post(const char *path, const char *json)
{
    char url[160], ts[16], sig[65];
    snprintf(url, sizeof(url), "%s%s", CONFIG_CARE_API_URL, path);
    snprintf(ts, sizeof(ts), "%lld", (long long)time(NULL));
    sign(ts, path, json, sig);

    esp_http_client_config_t cfg = {
        .url = url,
        .method = HTTP_METHOD_POST,
        .crt_bundle_attach = esp_crt_bundle_attach,
        .timeout_ms = 10000,
    };
    esp_http_client_handle_t c = esp_http_client_init(&cfg);
    if (!c)
        return -1;
    esp_http_client_set_header(c, "Content-Type", "application/json");
    esp_http_client_set_header(c, "X-Device-Serial", me->serial);
    esp_http_client_set_header(c, "X-Timestamp", ts);
    esp_http_client_set_header(c, "X-Signature", sig);
    esp_http_client_set_post_field(c, json, (int)strlen(json));
    int status = esp_http_client_perform(c) == ESP_OK ? esp_http_client_get_status_code(c) : -1;
    esp_http_client_cleanup(c);
    return status;
}
