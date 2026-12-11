#include "halo.h"

void halo_init(halo_t *h, uint32_t offline_after_ms, uint32_t now_ms)
{
    h->alert_id = 0;
    h->picked_up = false;
    h->link_up = false;
    h->down_since_ms = now_ms;
    h->offline_after_ms = offline_after_ms;
}

void halo_alert_open(halo_t *h, uint32_t id)
{
    if (id == 0)
        return;
    h->alert_id = id;
    h->picked_up = false;
}

void halo_alert_picked_up(halo_t *h, uint32_t id)
{
    if (id != 0 && id == h->alert_id)     /* stale acks for an old alert are ignored */
        h->picked_up = true;
}

void halo_alert_closed(halo_t *h, uint32_t id)
{
    if (id != 0 && id == h->alert_id) {
        h->alert_id = 0;
        h->picked_up = false;
    }
}

void halo_link(halo_t *h, bool up, uint32_t now_ms)
{
    if (h->link_up && !up)
        h->down_since_ms = now_ms;
    h->link_up = up;
}

halo_colour_t halo_colour(const halo_t *h, uint32_t now_ms)
{
    /* An open alert stays amber even offline: it is queued on the hub. */
    if (h->alert_id)
        return h->picked_up ? HALO_GREEN : HALO_AMBER;
    if (!h->link_up && (uint32_t)(now_ms - h->down_since_ms) >= h->offline_after_ms)
        return HALO_GREY;
    return HALO_BLUE;
}

void halo_rgb(halo_colour_t c, uint8_t brightness, uint8_t rgb[3])
{
    static const uint8_t full[4][3] = {
        [HALO_BLUE]  = {0, 40, 255},
        [HALO_AMBER] = {255, 120, 0},
        [HALO_GREEN] = {0, 255, 40},
        [HALO_GREY]  = {90, 90, 90},
    };
    for (int i = 0; i < 3; i++)
        rgb[i] = (uint8_t)((full[c][i] * brightness) / 255);
}
