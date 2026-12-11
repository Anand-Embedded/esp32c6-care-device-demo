#include <stdio.h>
#include "selftest.h"

static int fails;
#define CHECK(c) do { if (!(c)) { printf("%s:%d: %s\n", __FILE__, __LINE__, #c); fails++; } } while (0)

int main(void)
{
    CHECK(selftest_verdict(200) == SELFTEST_KEEP);
    CHECK(selftest_verdict(204) == SELFTEST_KEEP);
    CHECK(selftest_verdict(299) == SELFTEST_KEEP);
    CHECK(selftest_verdict(400) == SELFTEST_ROLLBACK);
    CHECK(selftest_verdict(401) == SELFTEST_ROLLBACK);
    CHECK(selftest_verdict(403) == SELFTEST_ROLLBACK);
    CHECK(selftest_verdict(-1) == SELFTEST_RETRY);      /* no network */
    CHECK(selftest_verdict(199) == SELFTEST_RETRY);
    CHECK(selftest_verdict(300) == SELFTEST_RETRY);
    CHECK(selftest_verdict(404) == SELFTEST_RETRY);
    CHECK(selftest_verdict(408) == SELFTEST_RETRY);
    CHECK(selftest_verdict(429) == SELFTEST_RETRY);
    CHECK(selftest_verdict(500) == SELFTEST_RETRY);
    CHECK(selftest_verdict(503) == SELFTEST_RETRY);
    printf(fails ? "selftest: %d failed\n" : "selftest: all passed\n", fails);
    return fails != 0;
}
