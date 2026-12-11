idf_component_register(SRCS "app_main.c" "halo.c" "ws2812.c" "identity.c" "api.c" "ota.c" "prov.c"
                       INCLUDE_DIRS "."
                       REQUIRES nvs_flash esp_driver_rmt esp_http_client esp_https_ota app_update
                                esp_wifi wifi_provisioning mbedtls esp_timer)
