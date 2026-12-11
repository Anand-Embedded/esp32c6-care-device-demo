#pragma once
#include <stdbool.h>
#include "identity.h"

typedef void (*link_cb_t)(bool up);

/* Start Wi-Fi. If the unit has no credentials yet, advertise BLE provisioning (security 2)
   until the app sends Wi-Fi details and the home link from the QR plate. */
void prov_start(const identity_t *id, link_cb_t on_link);
bool prov_wait_online(int timeout_ms);
