// Exercise the production wrapper with upstream structs and a simulated verifier/clock.
#define FLYBOT_PRODUCTION
#include "../../src/verification.cpp"
#include <cassert>

const char* approved_host() { return "broker.test"; }

extern "C" int __real_mbedtls_x509_crt_verify_restartable(
    mbedtls_x509_crt* crt, mbedtls_x509_crt* ca, mbedtls_x509_crl*,
    const mbedtls_x509_crt_profile*, const char*, uint32_t* flags,
    int (*callback)(void*, mbedtls_x509_crt*, int, uint32_t*), void* ctx, mbedtls_x509_crt_restart_ctx*) {
    int rc = callback(ctx, ca, 1, flags);
    return rc ? rc : callback(ctx, crt, 0, flags);
}

int main() {
    mbedtls_x509_crt leaf{}, ca{};
    leaf.valid_from = ca.valid_from = {2026, 1, 1, 0, 0, 0};
    leaf.valid_to = ca.valid_to = {2026, 1, 1, 0, 0, 1};
    unsigned char name[] = "broker.test";
    unsigned char oid[] = MBEDTLS_OID_SERVER_AUTH;
    leaf.subject_alt_names.buf = {0x82, sizeof name - 1, name};
    leaf.ext_key_usage.buf = {6, sizeof oid - 1, oid};
    uint32_t flags;
    auto check = [&](const char* host = "broker.test") {
        flags = MBEDTLS_X509_BADCERT_NOT_TRUSTED;
        return __wrap_mbedtls_x509_crt_verify_restartable(&leaf, &ca, nullptr, nullptr, host, &flags,
                                                         nullptr, nullptr, nullptr);
    };
    assert(check() != 0);
    assert(accept_utc(1767225600));
    assert(!accept_utc(1767225601));
    assert(check("wrong.test") != 0);
    assert(check() == 0 && flags == MBEDTLS_X509_BADCERT_NOT_TRUSTED);
    leaf.valid_from.sec = 1;
    assert(check() == 0 && (flags & MBEDTLS_X509_BADCERT_FUTURE));
    elapsed = 1000000;
    assert(check() == 0 && flags == MBEDTLS_X509_BADCERT_NOT_TRUSTED);
    ca.valid_to.sec = 0;
    assert(check() == 0 && (flags & MBEDTLS_X509_BADCERT_EXPIRED));
    ca.valid_to.sec = 3;
    name[0] = '*';
    assert(check() == 0 && (flags & MBEDTLS_X509_BADCERT_OTHER));
    name[0] = 'b';
    leaf.ext_key_usage.buf.len = 0;
    assert(check() == 0 && (flags & MBEDTLS_X509_BADCERT_OTHER));
    elapsed = 2000000;
    assert(check() == 0 && (flags & MBEDTLS_X509_BADCERT_EXPIRED));
    elapsed = 3600000000LL;
    assert(check() != 0);
    elapsed = 0;
    assert(!clock_ready() && !accept_utc(1767225600) && check() != 0);
}
