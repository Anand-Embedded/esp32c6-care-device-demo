#include <string.h>
#include "esp_partition.h"
#include "nvs_flash.h"
#include "nvs.h"
#include "identity.h"

#define PART "identity"

esp_err_t identity_load(identity_t *id)
{
    const esp_partition_t *keys = esp_partition_find_first(ESP_PARTITION_TYPE_DATA,
                                    ESP_PARTITION_SUBTYPE_DATA_NVS_KEYS, "id_keys");
    if (!keys)
        return ESP_ERR_NOT_FOUND;

    /* id_keys is flash-encrypted, so this only works on the chip that holds the eFuse key */
    nvs_sec_cfg_t cfg;
    esp_err_t err = nvs_flash_read_security_cfg(keys, &cfg);
    if (err == ESP_OK)
        err = nvs_flash_secure_init_partition(PART, &cfg);
    memset(&cfg, 0, sizeof(cfg));
    if (err != ESP_OK)
        return err;

    nvs_handle_t h;
    err = nvs_open_from_partition(PART, "id", NVS_READONLY, &h);
    if (err != ESP_OK)
        return err;

    size_t n = sizeof(id->serial);
    err = nvs_get_str(h, "serial", id->serial, &n);
    n = sizeof(id->key);
    if (err == ESP_OK)
        err = nvs_get_blob(h, "key", id->key, &n);
    if (err == ESP_OK && n != sizeof(id->key))
        err = ESP_ERR_INVALID_SIZE;
    n = sizeof(id->salt);
    if (err == ESP_OK)
        err = nvs_get_blob(h, "salt", id->salt, &n);
    id->verifier_len = sizeof(id->verifier);
    if (err == ESP_OK)
        err = nvs_get_blob(h, "verifier", id->verifier, &id->verifier_len);
    nvs_close(h);
    return err;
}
