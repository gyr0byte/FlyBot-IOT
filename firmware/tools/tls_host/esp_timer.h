#pragma once
#include <cstdint>
static int64_t elapsed;
inline int64_t esp_timer_get_time() { return elapsed; }
#ifdef _WIN32
#include <ctime>
inline tm* gmtime_r(const time_t* utc, tm* result) { return gmtime_s(result, utc) ? nullptr : result; }
#endif
