#include <unity.h>
#include "../../src/settings.cpp"

void setUp() {}
void tearDown() {}

void test_production_endpoint() {
    const char* host = "test.region.cloudapp.azure.com";
    TEST_ASSERT_TRUE(policy::endpoint(host, host, 8883, true, "esp32", true));
    TEST_ASSERT_FALSE(policy::endpoint(host, host, 8883, false, "esp32", true));
    TEST_ASSERT_FALSE(policy::endpoint(host, host, 1883, true, "esp32", true));
    TEST_ASSERT_FALSE(policy::endpoint(host, host, 8883, true, "esp32", false));
    TEST_ASSERT_FALSE(policy::endpoint(host, host, 8883, true, "brain", true));
    TEST_ASSERT_FALSE(policy::endpoint("other.region.cloudapp.azure.com", host, 8883, true, "esp32", true));
    TEST_ASSERT_FALSE(policy::endpoint("localhost", "localhost", 8883, true, "esp32", true));
}

void test_utc_and_validity() {
    TEST_ASSERT_FALSE(policy::valid_clock(0, 0));
    TEST_ASSERT_FALSE(policy::valid_clock(1800000000, -1));
    TEST_ASSERT_FALSE(policy::valid_clock(1800000000, 3600000000LL));
    TEST_ASSERT_TRUE(policy::valid_clock(1800000000, 3599999999LL));
    TEST_ASSERT_FALSE(policy::valid_clock(2147483647, 0));
    struct Date { int year, mon, day, hour, min, sec; };
    Date now{2026, 12, 31, 23, 59, 59};
    TEST_ASSERT_EQUAL(0, policy::compare(now, now));
    TEST_ASSERT_EQUAL(-1, policy::compare(now, Date{2027, 1, 1, 0, 0, 0}));
    TEST_ASSERT_EQUAL(1, policy::compare(now, Date{2026, 12, 31, 23, 59, 58}));
}

void test_failed_provisioning() {
    Settings s{"bench", "synthetic", "localhost", 1883, false, "esp32", "synthetic", false, false};
    Settings read{};
    for (int i = 1; i <= 10; ++i) {
        store.clear();
        remaining = i;
        TEST_ASSERT_FALSE(settings_save(s));
        if (i < 10) TEST_ASSERT_FALSE(settings_load(read));
    }
    remaining = 100;
    TEST_ASSERT_TRUE(settings_save(s));
    TEST_ASSERT_TRUE(settings_load(read));
    store.erase("tls");
    TEST_ASSERT_FALSE(settings_load(read));
    remaining = 1;
    TEST_ASSERT_FALSE(settings_forget());
    TEST_ASSERT_TRUE(settings_forget());
}

int main() {
    UNITY_BEGIN();
    RUN_TEST(test_production_endpoint);
    RUN_TEST(test_utc_and_validity);
    RUN_TEST(test_failed_provisioning);
    return UNITY_END();
}
