#include "portal.h"

#ifdef FLYBOT_PRODUCTION
namespace portal {
static bool inhibited;
void start() { inhibited = true; }
bool active() { return inhibited; }
void loop() {}
}
#else
#include <cstring>
#include <DNSServer.h>
#include <WebServer.h>
#include <WiFi.h>
#include <esp_task_wdt.h>

#include "app.h"
#include "config.h"
#include "settings.h"

namespace portal {

namespace {

bool g_active = false;
int64_t g_started = 0;
DNSServer g_dns;
WebServer g_web(80);
String g_networks;   // <option> list from the scan at start
bool serving = false;
String nonce;

bool authorized() {
    return nonce.length() == 32 && g_web.arg("nonce") == nonce;
}

String esc(const char* s) {
    String o;
    for (; *s; ++s) {
        switch (*s) {
            case '&': o += "&amp;"; break;
            case '<': o += "&lt;"; break;
            case '>': o += "&gt;"; break;
            case '"': o += "&quot;"; break;
            case '\'': o += "&#39;"; break;
            default: o += *s;
        }
    }
    return o;
}

const char kHead[] PROGMEM =
    "<!doctype html><html><head><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'>"
    "<title>FlyBot setup</title><style>body{font-family:system-ui,sans-serif;max-width:28rem;margin:1rem auto;"
    "padding:0 1rem;background:#111;color:#eee}label{display:block;margin:.8rem 0 .2rem}input,select{width:100%;"
    "padding:.5rem;font-size:1rem;box-sizing:border-box}button{margin-top:1.2rem;padding:.7rem;width:100%;"
    "font-size:1rem}small{color:#aaa}</style></head><body>";

void page_root() {
    Settings s;
    settings_load(s);
    String h = FPSTR(kHead);
    h += "<h1>FlyBot setup</h1><p><small>Robot ";
    h += flybot::cfg::ROBOT_ID;
    h += ", firmware ";
    h += flybot::cfg::FIRMWARE_VERSION;
    h += "</small></p><form method=post action=/save>";
    String token = "<input type=hidden name=nonce value='" + nonce + "'>";
    h += token;
    h += "<label>Wi-Fi network</label><select name=ssid_pick><option value=''>(type below)</option>";
    h += g_networks;
    h += "</select><input name=ssid placeholder='or type the name' value='";
    h += esc(s.ssid);
    h += "'><label>Wi-Fi password</label><input name=wpass type=password placeholder='unchanged if empty'>";
    h += "<label>Broker address</label><input name=host value='";
    h += esc(s.host);
    h += "'><label>Broker port</label><input name=port type=number min=1 max=65535 value='";
    h += String(s.port);
    h += "'><label><input name=tls type=checkbox style='width:auto'";
    h += s.tls ? " checked" : "";
    h += "> TLS (mqtts, needs the CA certificate in secrets.h)</label>";
    h += "<label>MQTT password for user ";
    h += esc(s.user);
    h += "</label><input name=mpass type=password placeholder='unchanged if empty'>";
    h += "<button>Save</button></form>";
    h += "<form method=post action=/forget>" + token + "<button>Forget saved settings (use the built-in ones)</button></form>";
    h += "</body></html>";
    g_web.sendHeader("Cache-Control", "no-store");
    g_web.send(200, "text/html", h);
}

void page_save() {
    Settings s;
    settings_load(s);
    String ssid = g_web.arg("ssid_pick").length() ? g_web.arg("ssid_pick") : g_web.arg("ssid");
    String host = g_web.arg("host");
    String digits = g_web.arg("port");
    long port = digits.toInt();
    if (!authorized() || strlen(host.c_str()) != host.length() || strlen(ssid.c_str()) != ssid.length() ||
        strlen(g_web.arg("wpass").c_str()) != g_web.arg("wpass").length() ||
        strlen(g_web.arg("mpass").c_str()) != g_web.arg("mpass").length() ||
        (port != s.port && !g_web.arg("mpass").length()) || digits.length() > 5 || strspn(digits.c_str(), "0123456789") != digits.length() ||
        (host != s.host && !g_web.arg("mpass").length()) ||
        (s.tls && !g_web.hasArg("tls") && !g_web.arg("mpass").length()) ||
        (ssid != s.ssid && !g_web.arg("wpass").length())) {
        g_web.send(400, "text/plain", "Check credentials and reload the form.");
        return;
    }
    if (ssid.length() < 1 || ssid.length() > 32 || host.length() < 1 || host.length() > 63 || port < 1 || port > 65535 ||
        g_web.arg("wpass").length() > 64 || g_web.arg("mpass").length() > 64) {
        g_web.send(400, "text/html", String(FPSTR(kHead)) + "<p>Please check the values.</p><a href=/>Back</a>");
        return;
    }
    strncpy(s.ssid, ssid.c_str(), sizeof s.ssid - 1);
    s.ssid[sizeof s.ssid - 1] = '\0';
    if (g_web.arg("wpass").length()) {
        strncpy(s.wifi_pass, g_web.arg("wpass").c_str(), sizeof s.wifi_pass - 1);
        s.wifi_pass[sizeof s.wifi_pass - 1] = '\0';
    }
    strncpy(s.host, host.c_str(), sizeof s.host - 1);
    s.host[sizeof s.host - 1] = '\0';
    s.port = static_cast<uint16_t>(port);
    s.tls = g_web.hasArg("tls");
    if (g_web.arg("mpass").length()) {
        strncpy(s.mqtt_pass, g_web.arg("mpass").c_str(), sizeof s.mqtt_pass - 1);
        s.mqtt_pass[sizeof s.mqtt_pass - 1] = '\0';
    }
    bool ok = settings_save(s);
    g_web.send(ok ? 200 : 500, "text/plain", ok ? "Saved. Reset manually." : "Saving failed.");
}

void page_forget() {
    bool ok = authorized() && settings_forget();
    g_web.send(ok ? 200 : 500, "text/plain", ok ? "Cleared. Reset manually." : "Clear failed.");
}

}  // namespace

void start() {
    if (g_active || !app::portal_requested()) return;
    g_active = true;
    g_started = app::now_ms();
    WiFi.disconnect(true);
    const char* key = settings_portal_password();
    if (strlen(key) != 32 || strspn(key, "0123456789abcdefABCDEF") != 32 ||
        std::strspn(key, String(key[0]).c_str()) == 32) return;
    WiFi.mode(WIFI_STA);
    esp_task_wdt_reset();
    int n = WiFi.scanNetworks();  // about 2 s (the watchdog allows 5)
    esp_task_wdt_reset();
    g_networks = "";
    for (int i = 0; i < n && i < 20; ++i) {
        String name = WiFi.SSID(i);
        if (!name.length()) continue;
        g_networks += "<option>" + esc(name.c_str()) + "</option>";
    }
    WiFi.scanDelete();
    char ap[32];
    snprintf(ap, sizeof ap, "FlyBot-Setup-%04X", static_cast<unsigned>(app::g_bid & 0xFFFF));
    if (!WiFi.mode(WIFI_AP) || !WiFi.softAP(ap, key)) {
        WiFi.mode(WIFI_OFF);
        return;
    }
    char token[33];
    snprintf(token, sizeof token, "%08lx%08lx%08lx%08lx", (unsigned long)esp_random(),
             (unsigned long)esp_random(), (unsigned long)esp_random(), (unsigned long)esp_random());
    nonce = token;
    serving = true;
    g_dns.start(53, "*", WiFi.softAPIP());
    g_web.on("/", HTTP_GET, page_root);
    g_web.on("/save", HTTP_POST, page_save);
    g_web.on("/forget", HTTP_POST, page_forget);
    g_web.onNotFound([] {  // captive portal: every page leads to the form
        g_web.sendHeader("Location", String("http://") + WiFi.softAPIP().toString() + "/", true);
        g_web.send(302, "text/plain", "");
    });
    g_web.begin();
    Serial.printf("[portal] open: join Wi-Fi \"%s\" (password in secrets.h), then open http://%s/\n", ap,
                  WiFi.softAPIP().toString().c_str());
}

bool active() { return g_active; }

void loop() {
    if (!serving) return;
    if (app::now_ms() - g_started > flybot::cfg::PORTAL_TIMEOUT_MS) {
        g_web.stop();
        g_dns.stop();
        WiFi.softAPdisconnect(true);
        serving = false;
        return;  // terminal inhibit until deliberate reset
    }
    g_dns.processNextRequest();
    g_web.handleClient();
}

}  // namespace portal
#endif
