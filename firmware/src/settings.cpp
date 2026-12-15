#include "settings.h"
#include "policy.h"
#include <nvs.h>

#ifdef FLYBOT_PRODUCTION
#include "../.provision/secrets.h"
#include <mbedtls/x509_crt.h>

const char* approved_host() { return PRODUCTION_HOST; }
const char* settings_ca_pem() { return PRODUCTION_CA; }
const char* settings_portal_password() { return ""; }
bool settings_save(const Settings&) { return false; }
bool settings_forget() { return false; }

static bool anchor_valid() {
    const char* pem = settings_ca_pem();
    const char* begin = "-----BEGIN CERTIFICATE-----";
    const char* end = "-----END CERTIFICATE-----";
    const char* tail = strstr(pem, end);
    if (strncmp(pem, begin, strlen(begin)) || !tail) return false;
    tail += strlen(end);
    if (tail[strspn(tail, "\r\n")]) return false;
    mbedtls_x509_crt ca;
    mbedtls_x509_crt_init(&ca);
    bool ok = mbedtls_x509_crt_parse(&ca, reinterpret_cast<const unsigned char*>(pem), strlen(pem)+1) == 0 &&
              !ca.next && ca.ca_istrue && !mbedtls_x509_crt_check_key_usage(&ca, MBEDTLS_X509_KU_KEY_CERT_SIGN);
    mbedtls_x509_crt_free(&ca);
    return ok;
}

bool settings_load(Settings& s) {
    s = Settings{PRODUCTION_SSID, PRODUCTION_WIFI_PASSWORD, PRODUCTION_HOST, 8883, true,
                 "esp32", PRODUCTION_MQTT_PASSWORD, false, false};
    nvs_handle_t handle;
    esp_err_t result = nvs_open("flybot", NVS_READONLY, &handle);
    bool clean = result == ESP_ERR_NVS_NOT_FOUND;
    if (result == ESP_OK) {
        size_t count = 0;
        clean = nvs_get_used_entry_count(handle, &count) == ESP_OK && count == 0;
        nvs_close(handle);
    }
    return policy::endpoint(s.host, approved_host(), s.port, s.tls, s.user, clean) &&
           s.ssid[0] && strlen(s.wifi_pass) >= 8 && strlen(s.wifi_pass) <= 63 &&
           strlen(s.mqtt_pass) >= 20 && strcmp(s.mqtt_pass, s.wifi_pass) && anchor_valid();
}
#else
#if !defined(FLYBOT_NATIVE) && __has_include("secrets.h")
#include "secrets.h"
#define FLYBOT_PLACEHOLDERS false
#else
#include "secrets.example.h"
#define FLYBOT_PLACEHOLDERS true
#endif

const char* settings_ca_pem() { return SECRET_MQTT_CA_PEM; }
const char* settings_portal_password() { return SECRET_PORTAL_PASSWORD; }

static bool valid(const Settings& s) {
    return (!s.wifi_pass[0] || strlen(s.wifi_pass) >= 8) && s.ssid[0] && s.host[0] && s.port && s.user[0] && s.mqtt_pass[0] &&
           (!s.tls || settings_ca_pem()[0]) && !strpbrk(s.host, "/:@?# \t\r\n") &&
           strcmp(s.ssid, "your-wifi-name") && strcmp(s.mqtt_pass, "change-me");
}

bool settings_load(Settings& s) {
    s = Settings{SECRET_WIFI_SSID, SECRET_WIFI_PASSWORD, SECRET_MQTT_HOST, SECRET_MQTT_PORT,
                 SECRET_MQTT_TLS != 0, SECRET_MQTT_USER, SECRET_MQTT_PASSWORD, false, FLYBOT_PLACEHOLDERS};
    nvs_handle_t h;
    esp_err_t result = nvs_open("flybot", NVS_READONLY, &h);
    if (result == ESP_ERR_NVS_NOT_FOUND) return valid(s);
    if (result != ESP_OK) return false;
    size_t count = 0;
    bool ok = nvs_get_used_entry_count(h, &count) == ESP_OK;
    if (ok && count) {
        size_t a = sizeof s.ssid, b = sizeof s.wifi_pass, c = sizeof s.host, d = sizeof s.mqtt_pass;
        uint8_t tls = 0;
        ok = nvs_get_str(h, "ssid", s.ssid, &a) == ESP_OK && nvs_get_str(h, "wpass", s.wifi_pass, &b) == ESP_OK &&
             nvs_get_str(h, "host", s.host, &c) == ESP_OK && nvs_get_u16(h, "port", &s.port) == ESP_OK &&
             nvs_get_u8(h, "tls", &tls) == ESP_OK && tls <= 1 && nvs_get_str(h, "mpass", s.mqtt_pass, &d) == ESP_OK;
        s.tls = tls == 1;
        s.saved = ok;
    }
    nvs_close(h);
    return ok && valid(s);
}

bool settings_save(const Settings& s) {
    nvs_handle_t h;
    if (!valid(s) || nvs_open("flybot", NVS_READWRITE, &h) != ESP_OK) return false;
    // The SSID is the completion marker. Leave an incomplete record inhibited on failure.
    bool ok = nvs_set_str(h, "ssid", "") == ESP_OK && nvs_commit(h) == ESP_OK &&
              nvs_set_str(h, "wpass", s.wifi_pass) == ESP_OK && nvs_set_str(h, "host", s.host) == ESP_OK &&
              nvs_set_u16(h, "port", s.port) == ESP_OK && nvs_set_u8(h, "tls", s.tls) == ESP_OK &&
              nvs_set_str(h, "mpass", s.mqtt_pass) == ESP_OK && nvs_commit(h) == ESP_OK &&
              nvs_set_str(h, "ssid", s.ssid) == ESP_OK && nvs_commit(h) == ESP_OK;
    nvs_close(h);
    Settings read{};
    return ok && settings_load(read) && read.saved && !strcmp(read.ssid, s.ssid) &&
           !strcmp(read.wifi_pass, s.wifi_pass) && !strcmp(read.host, s.host) &&
           read.port == s.port && read.tls == s.tls && !strcmp(read.mqtt_pass, s.mqtt_pass);
}

bool settings_forget() {
    nvs_handle_t h;
    if (nvs_open("flybot", NVS_READWRITE, &h) != ESP_OK) return false;
    size_t count = 0;
    bool ok = nvs_erase_all(h) == ESP_OK && nvs_commit(h) == ESP_OK &&
              nvs_get_used_entry_count(h, &count) == ESP_OK && count == 0;
    nvs_close(h);
    return ok;
}
#endif
