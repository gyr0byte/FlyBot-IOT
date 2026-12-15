// Only bench builds accept portal overrides. Production rejects any saved bench record.
#pragma once
#include <cstdint>

struct Settings {
    char ssid[33];
    char wifi_pass[65];
    char host[64];
    uint16_t port;
    bool tls;
    char user[32];
    char mqtt_pass[65];
    bool saved;          // true if any value came from the portal (NVS)
    bool placeholders;   // true if secrets.h was missing (example values compiled in)
};

bool settings_load(Settings& s);
bool settings_save(const Settings& s);
bool settings_forget();   // back to the compiled-in defaults
const char* settings_ca_pem();
const char* settings_portal_password();

#ifdef FLYBOT_PRODUCTION
const char* approved_host();
bool accept_utc(uint32_t utc);
bool clock_ready();
#endif
