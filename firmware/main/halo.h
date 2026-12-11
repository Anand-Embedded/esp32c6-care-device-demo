#pragma once
#include <stdbool.h>
#include <stdint.h>

/* Status ring. Priority: open alert > picked up > offline > all well. */
typedef enum {
    HALO_BLUE,      /* all well */
    HALO_AMBER,     /* alert open, nobody has it yet */
    HALO_GREEN,     /* a care worker picked it up */
    HALO_GREY,      /* offline, hub is holding our events */
} halo_colour_t;

typedef struct {
    uint32_t alert_id;          /* 0 = no alert */
    bool picked_up;
    bool link_up;
    uint32_t down_since_ms;
    uint32_t offline_after_ms;  /* ignore Wi-Fi blips shorter than this */
} halo_t;

void halo_init(halo_t *h, uint32_t offline_after_ms, uint32_t now_ms);
void halo_alert_open(halo_t *h, uint32_t id);
void halo_alert_picked_up(halo_t *h, uint32_t id);
void halo_alert_closed(halo_t *h, uint32_t id);
void halo_link(halo_t *h, bool up, uint32_t now_ms);
halo_colour_t halo_colour(const halo_t *h, uint32_t now_ms);

/* R, G, B at the given brightness (0-255). */
void halo_rgb(halo_colour_t c, uint8_t brightness, uint8_t rgb[3]);
