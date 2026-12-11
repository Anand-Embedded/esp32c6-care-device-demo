#include <stdio.h>
#include "../firmware/main/halo.h"

static int fails;
#define CHECK(c) do { if (!(c)) { printf("%s:%d: %s\n", __FILE__, __LINE__, #c); fails++; } } while (0)

int main(void)
{
    halo_t h;
    uint8_t rgb[3];

    /* boot: link not up yet, grey only after the debounce */
    halo_init(&h, 5000, 0);
    CHECK(halo_colour(&h, 4999) == HALO_BLUE);
    CHECK(halo_colour(&h, 5000) == HALO_GREY);

    halo_link(&h, true, 6000);
    CHECK(halo_colour(&h, 6000) == HALO_BLUE);

    /* short Wi-Fi blip stays blue */
    halo_link(&h, false, 10000);
    CHECK(halo_colour(&h, 14999) == HALO_BLUE);
    CHECK(halo_colour(&h, 15000) == HALO_GREY);
    /* repeated "down" reports must not restart the debounce */
    halo_link(&h, false, 14000);
    CHECK(halo_colour(&h, 15000) == HALO_GREY);
    halo_link(&h, true, 16000);
    CHECK(halo_colour(&h, 16000) == HALO_BLUE);

    /* alert flow */
    halo_alert_open(&h, 7);
    CHECK(halo_colour(&h, 17000) == HALO_AMBER);
    halo_alert_picked_up(&h, 6);                 /* stale ack */
    CHECK(halo_colour(&h, 17000) == HALO_AMBER);
    halo_alert_picked_up(&h, 7);
    CHECK(halo_colour(&h, 17000) == HALO_GREEN);
    halo_alert_closed(&h, 6);                    /* stale close */
    CHECK(halo_colour(&h, 17000) == HALO_GREEN);
    halo_alert_closed(&h, 7);
    CHECK(halo_colour(&h, 17000) == HALO_BLUE);

    /* open alert while offline stays amber, new alert resets pick-up */
    halo_link(&h, false, 20000);
    halo_alert_open(&h, 8);
    CHECK(halo_colour(&h, 60000) == HALO_AMBER);
    halo_alert_picked_up(&h, 8);
    halo_alert_open(&h, 9);
    CHECK(halo_colour(&h, 60000) == HALO_AMBER);
    halo_alert_open(&h, 0);                      /* id 0 is not an alert */
    CHECK(h.alert_id == 9);
    halo_alert_picked_up(&h, 0);
    CHECK(!h.picked_up);
    halo_alert_closed(&h, 9);
    CHECK(halo_colour(&h, 60000) == HALO_GREY);

    /* ms counter wrap */
    halo_init(&h, 5000, 0);
    halo_link(&h, true, 0xFFFFF000u);
    halo_link(&h, false, 0xFFFFF000u);
    CHECK(halo_colour(&h, 0xFFFFFFFFu) == HALO_BLUE);
    CHECK(halo_colour(&h, 0x00000387u) == HALO_BLUE);   /* 4999 ms after */
    CHECK(halo_colour(&h, 0x00000388u) == HALO_GREY);   /* 5000 ms after */

    /* colours and brightness */
    halo_rgb(HALO_AMBER, 255, rgb);
    CHECK(rgb[0] == 255 && rgb[1] == 120 && rgb[2] == 0);
    halo_rgb(HALO_BLUE, 128, rgb);
    CHECK(rgb[0] == 0 && rgb[1] == 20 && rgb[2] == 128);
    halo_rgb(HALO_GREEN, 255, rgb);
    CHECK(rgb[0] == 0 && rgb[1] == 255 && rgb[2] == 40);
    halo_rgb(HALO_GREEN, 0, rgb);
    CHECK(rgb[0] == 0 && rgb[1] == 0 && rgb[2] == 0);
    halo_rgb(HALO_GREY, 255, rgb);
    CHECK(rgb[0] == 90 && rgb[1] == 90 && rgb[2] == 90);

    printf(fails ? "halo: %d failed\n" : "halo: all passed\n", fails);
    return fails != 0;
}
