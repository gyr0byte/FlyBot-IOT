"""Check the configured brain credentials against the loopback broker without publishing."""
import logging
import time

import paho.mqtt.client as mqtt

from flybot_brain.config import MqttSettings

log = logging.getLogger("flybot-ready")


def main() -> int:
    try:
        settings = MqttSettings.from_env()
    except (OSError, ValueError, KeyError):
        log.error("Cannot read the configured brain broker credentials")
        return 1
    if settings.host != "127.0.0.1" or settings.port != 1883:
        log.error("Production brain MQTT must use 127.0.0.1:1883")
        return 1

    accepted = None

    def connected(client, userdata, flags, reason, properties):
        nonlocal accepted
        accepted = not reason.is_failure

    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, reconnect_on_failure=False)
    client.connect_timeout = 3
    client.username_pw_set(settings.user, settings.password)
    client.on_connect = connected
    try:
        client.connect(settings.host, settings.port, keepalive=5)
        deadline = time.monotonic() + 3
        while accepted is None and time.monotonic() < deadline:
            if client.loop(timeout=0.2) != mqtt.MQTT_ERR_SUCCESS:
                break
    except OSError:
        pass
    finally:
        client.disconnect()
    if not accepted:
        log.error("Loopback broker did not accept the brain connection")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
