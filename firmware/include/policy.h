#pragma once
#include <cstdint>
#include <cstring>

namespace policy {
// ESP32 IDF 4.4 uses signed 32-bit time_t. Require a fresh trusted sample every hour.
inline bool valid_clock(int64_t utc, int64_t age_us) {
    return utc >= 1767225600 && utc < 2147483647 && age_us >= 0 && age_us < 3600000000LL;
}

template<class Date>
int compare(const Date& a, const Date& b) {
    const int x[] = {a.year, a.mon, a.day, a.hour, a.min, a.sec};
    const int y[] = {b.year, b.mon, b.day, b.hour, b.min, b.sec};
    for (unsigned i = 0; i < 6; ++i)
        if (x[i] != y[i]) return x[i] < y[i] ? -1 : 1;
    return 0;
}

inline bool endpoint(const char* host, const char* approved, unsigned port, bool tls,
                     const char* user, bool clean) {
    if (!clean || !tls || port != 8883 || strcmp(user, "esp32") || strcmp(host, approved)) return false;
    const char* suffix = ".cloudapp.azure.com";
    size_t n = strlen(host), tail = strlen(suffix);
    if (n <= tail || n > 63 || strcmp(host + n - tail, suffix)) return false;
    for (size_t i = 0; i < n; ++i) {
        char c = host[i];
        if ((c >= 'a' && c <= 'z') || (c >= '0' && c <= '9')) continue;
        if ((c != '-' && c != '.') || !i || (c == '.' && host[i-1] == '.') ||
            (c == '-' && host[i-1] == '.') || (c == '.' && host[i-1] == '-')) return false;
    }
    return true;
}
}  // namespace policy
