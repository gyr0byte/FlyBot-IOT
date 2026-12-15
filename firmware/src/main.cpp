// FlyBot firmware (plan Phase 6). The behaviour is in lib/flybot_edge (the simulator's edge logic,
// ported and cross-checked); this file starts the hardware, the watchdog and the tasks (app.h).
#include <Arduino.h>
#include <WiFi.h>
#include <esp_random.h>
#include <esp_task_wdt.h>

#include "app.h"
#include "config.h"
#include "hw.h"

using namespace flybot::cfg;

void setup() {
    hw::begin();  // motors in standby first
    Serial.begin(115200);
    Serial.printf("\nFlyBot firmware %s, robot %s, reset: %s\n", FIRMWARE_VERSION, ROBOT_ID, app::reset_reason());

    // Hardware watchdog: any subscribed task that stops for 5 s restarts the robot.
    if (esp_task_wdt_init(TASK_WDT_TIMEOUT_S, true) != ESP_OK) {
        app::request_portal();
        return;
    }

    // Boot ID (contract section 2): drawn after the radio is on, when esp_random() is truly random.
    WiFi.persistent(false);
    WiFi.setHostname("flybot-01");
    if (!WiFi.mode(WIFI_STA)) { app::request_portal(); return; }
    do {
        app::g_bid = esp_random();
    } while (app::g_bid == 0);
    Serial.printf("boot id %lu\n", static_cast<unsigned long>(app::g_bid));

    app::start_tasks();
    Serial.println("type help for console commands");
}

void loop() {
    app::console_poll();
    delay(10);
}
