#pragma once

/* What to do with a fresh OTA image after it calls the API once.
   Only a clear "our signature/key is broken" answer rolls back; a server or
   network problem is not the image's fault, so keep trying (a reset before the
   verdict still rolls back in the bootloader). */
typedef enum { SELFTEST_KEEP, SELFTEST_ROLLBACK, SELFTEST_RETRY } selftest_t;

static inline selftest_t selftest_verdict(int http_status)
{
    if (http_status >= 200 && http_status < 300)
        return SELFTEST_KEEP;
    if (http_status == 400 || http_status == 401 || http_status == 403)
        return SELFTEST_ROLLBACK;
    return SELFTEST_RETRY;      /* -1 (no answer), 408, 429, 5xx ... */
}
