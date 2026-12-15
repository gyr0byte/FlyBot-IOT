#ifdef FLYBOT_PRODUCTION
#include "settings.h"
#include "policy.h"
#include <esp_timer.h>
#include <mbedtls/oid.h>
#include <mbedtls/x509_crt.h>
#include <atomic>
#include <ctime>

namespace {
// One trusted serial sample per boot. Neither wall-clock steps nor SNTP can extend it.
std::atomic<uint32_t> sample{0};
int64_t sampled_at;
std::atomic<bool> invalid{false};

bool trusted_time(int64_t& utc) {
    uint32_t base = sample.load();
    if (!base || invalid.load()) return false;
    int64_t age = esp_timer_get_time() - sampled_at;
    utc = base + age / 1000000;
    if (!policy::valid_clock(utc, age)) { invalid = true; return false; }
    return true;
}

bool current(mbedtls_x509_time& out) {
    int64_t utc;
    if (!trusted_time(utc)) return false;
    time_t t = utc;
    tm date{};
    if (!gmtime_r(&t, &date)) { invalid = true; return false; }
    out = {date.tm_year + 1900, date.tm_mon + 1, date.tm_mday, date.tm_hour, date.tm_min, date.tm_sec};
    return true;
}

bool server(const mbedtls_x509_crt* crt, const char* host) {
    if (crt->ca_istrue) return false;
    bool usage = false;
    for (auto* p = &crt->ext_key_usage; p; p = p->next)
        if (MBEDTLS_OID_CMP(MBEDTLS_OID_SERVER_AUTH, &p->buf) == 0) usage = true;
    for (auto* p = &crt->subject_alt_names; p; p = p->next)
        if (p->buf.tag == (MBEDTLS_ASN1_CONTEXT_SPECIFIC | MBEDTLS_X509_SAN_DNS_NAME) &&
            p->buf.len == strlen(host) && !memcmp(p->buf.p, host, p->buf.len)) return usage;
    return false;
}

// Mbed TLS calls this for every member of the selected path, including the trust anchor.
// Only add errors. Never clear a chain, signature, usage or hostname failure.
int verify(void* context, mbedtls_x509_crt* crt, int depth, uint32_t* flags) {
    mbedtls_x509_time now{};
    if (!current(now)) return MBEDTLS_ERR_X509_FATAL_ERROR;
    if (policy::compare(now, crt->valid_from) < 0) *flags |= MBEDTLS_X509_BADCERT_FUTURE;
    if (policy::compare(now, crt->valid_to) > 0) *flags |= MBEDTLS_X509_BADCERT_EXPIRED;
    if (!depth && !server(crt, static_cast<const char*>(context))) *flags |= MBEDTLS_X509_BADCERT_OTHER;
    return 0;
}
}  // namespace

bool accept_utc(uint32_t utc) {
    if (sample.load() || !policy::valid_clock(utc, 0)) return false;
    sampled_at = esp_timer_get_time();
    sample.store(utc);
    return true;
}

bool clock_ready() {
    int64_t utc;
    return trusted_time(utc);
}

extern "C" decltype(mbedtls_x509_crt_verify_restartable) __real_mbedtls_x509_crt_verify_restartable;
extern "C" int __wrap_mbedtls_x509_crt_verify_restartable(
    mbedtls_x509_crt* crt, mbedtls_x509_crt* ca, mbedtls_x509_crl* crl,
    const mbedtls_x509_crt_profile* profile, const char* cn, uint32_t* flags,
    int (*callback)(void*, mbedtls_x509_crt*, int, uint32_t*), void*, mbedtls_x509_crt_restart_ctx* rs) {
    if (callback || !ca || !cn || strcmp(cn, approved_host()) || !clock_ready())
        return MBEDTLS_ERR_X509_FATAL_ERROR;
    return __real_mbedtls_x509_crt_verify_restartable(crt, ca, crl, profile, cn, flags, verify,
                                                       const_cast<char*>(cn), rs);
}
#endif
