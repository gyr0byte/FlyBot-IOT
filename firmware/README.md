# firmware/: the FlyBot robot (ESP32)

PlatformIO project for the ESP32 DevKit (`esp32dev`), Arduino framework (Arduino-ESP32 2.0.17), ESP-IDF
`esp-mqtt` for MQTT. It follows [`docs/message-contract.md`](../docs/message-contract.md) and ports the
simulator's edge logic (`sim/flybot_sim/edge.py`, `edge_sensing.py`) to C++, cross-checked bit for bit.
Written and compiled; **not yet flashed** (no hardware yet). Bring-up: [`docs/hardware-bringup.md`](../docs/hardware-bringup.md).
Decisions: [`docs/firmware-decisions.md`](../docs/firmware-decisions.md). Summary: [`docs/firmware-summary.md`](../docs/firmware-summary.md).

| Path | What |
|---|---|
| `platformio.ini` | `esp32dev` (bench), `production` and `native` (PC tests) |
| `include/config.h` | every pin and threshold; section B mirrors `sim/flybot_sim/edge_config.py` |
| `include/secrets.example.h` | template for `include/secrets.h` (git-ignored): Wi-Fi, broker, MQTT password |
| `lib/flybot_edge/` | edge logic, hardware-independent: state machine, watchdog, fallback, looming escape, habituation, sleep, e-stop, motor mixer (`edge.cpp`); odour channel, distance filter, battery monitor (`sensing.cpp`); contract section 6 sequence rules (`streams.cpp`) |
| `lib/flybot_io/` | hardware-independent I/O: contract message builders and strict parsers (`messages.cpp`), round-trip windows, debouncer, buzzer tunes, mood colours (`io_util.cpp`) |
| `src/main.cpp` | start-up: hardware, watchdog, boot ID, tasks |
| `src/tasks.cpp` | reflex task (200 Hz: edge, ultrasonic, motors), sensor task (20 Hz), UI task |
| `src/net.cpp` | comms task: Wi-Fi, MQTT, status, events, ping |
| `src/portal.cpp`, `src/settings.cpp` | setup portal; Wi-Fi and broker settings in NVS |
| `src/hw.cpp` | the only code that touches pins |
| `src/console.cpp` | serial console for bring-up (`help`) |
| `test/` | PC tests: `test_edge_unit`, `test_crosscheck` (Python vectors), `test_messages` |
| `tools/` | `check_config.py`, `gen_vectors.py`, `check_messages.py` |

## Standalone build on D:

Use [AGENTS.md](../AGENTS.md) for Codex. The examples below assume PowerShell,
PlatformIO Core 6.1.18, Python 3.12 and MinGW 14.3 on D:. Check each native
exit code immediately. Run each build separately. For Task 013C follow the
[isolation checklist](../docs/hardware-bringup.md) before any flash or power test.
Revision 11 needs matching cloud services. The serial console cannot drive motors.

```powershell
$env:PLATFORMIO_CORE_DIR = "D:\Tools\platformio"; $env:TMP = "D:\Tools\tmp"; $env:TEMP = "D:\Tools\tmp"
Set-Location firmware
D:\Tools\pio-venv\Scripts\pio run -e esp32dev            # build
$code = $LASTEXITCODE
if ($code) { throw "Build failed ($code)" }
```

PlatformIO was installed with `python -m venv D:\Tools\pio-venv` and `pip install platformio==6.1.18`
(pip cache `D:\Tools\cache\pip`); its platforms, toolchain and libraries are in `D:\Tools\platformio`.
Without a bench header, placeholders permit compilation but cannot start the setup AP.
Hardware commissioning remains blocked. The upload example above requires separate authorization.

## Provisioning and TLS

**Bench only** — `esp32dev` supports local plaintext MQTT and optional CA-backed TLS with the
stock SDK's missing date checks. Use disposable credentials. Generate a distinct random 16-byte
setup key for each board and encode as 32 hex characters in `SECRET_PORTAL_PASSWORD`. The
format check rejects empty, short and single-character repeated keys. Uniqueness and entropy
depend on the operator. Keep motor power disconnected. The AP runs isolated HTTP with a
per-session form nonce. Do not bridge it to another network. Reenter the MQTT password for a
new host, port or TLS downgrade, and the Wi-Fi password for a changed SSID. Legacy partial
records need clearing or reprovisioning. Check the save response. Save, clear and timeout
leave the actuator gate inhibited until deliberate reset. A reset starts a new boot and loses
volatile state. Confirm retained E-STOP independently before any subsequent powered work.

**Production** — build only with the separately controlled, ignored `firmware/.provision/secrets.h`.
No bench defaults or portal. Supply five quoted C string macros from approved provisioning records.
Never copy a development password. Review the exact endpoint and CA fingerprint independently
against the commissioning inventory before building. The build input is the trust boundary.

| Macro | Requirement |
| --- | --- |
| `PRODUCTION_HOST` | Approved lowercase Azure DNS name ending in `.cloudapp.azure.com`, at most 63 bytes. Must literally match a DNS SAN. |
| `PRODUCTION_CA` | Single approved private CA **public** PEM with escaped newlines. Never supply its key. |
| `PRODUCTION_SSID`, `PRODUCTION_WIFI_PASSWORD` | Dedicated network, 1–32 byte SSID and 8–63 byte password. |
| `PRODUCTION_MQTT_PASSWORD` | Fresh random 20–64 byte credential for `esp32`, distinct from Wi-Fi. |

Any key in the `flybot` NVS namespace or unexpected read error blocks production startup.
Clear old settings under controlled isolated bench procedures before switching profiles. Protect
headers, build directories, ELF and binaries as credentials. No physical readout protection is assumed.

Production requires an operator with trusted physical serial access and independently verified UTC.
Send `utc <10-digit Unix seconds>` once per boot. The sample must be in [2026-01-01, 2147483647
Unix seconds). Monotonic elapsed time advances it for at most one hour. Expiry requires a supervised
reset and fresh sample. There is no unattended time bootstrap. A plausible but incorrect sample,
oscillator drift or hostile console access remains a risk. Bench SNTP is unauthenticated.

### Reproduce the offline checks

Run sequentially from `firmware` on D: with PlatformIO Core 6.1.18, Python 3.12, Git OpenSSL
3.5.4 and Mosquitto 2.1.4. Check each exit code before continuing. Use a clean synthetic workspace
with no operator headers. The loopback script refuses to overwrite an existing production header.
Omit `--synthetic-header` for just the broker matrix. Keep the generated test header out of real builds.

```powershell
$env:PLATFORMIO_CORE_DIR = 'D:\Tools\platformio'
$env:TEMP = $env:TMP = 'D:\Python\FlyBot\.tmp'
New-Item -ItemType Directory -Force $env:TEMP
$env:PYTHONDONTWRITEBYTECODE = '1'
$env:PATH = "D:\Tools\pio-venv\Scripts;D:\Tools\mingw64\bin;$env:PLATFORMIO_CORE_DIR\packages\toolchain-xtensa-esp32\bin;$env:PATH"
$sdk = "$env:PLATFORMIO_CORE_DIR\packages\framework-arduinoespressif32\tools\sdk\esp32"
python -B tools/tls_loopback.py --synthetic-header
pio test -e native
pio run -e esp32dev
$code = $LASTEXITCODE
if ($code) { throw "Bench failed ($code)" }
pio run -e production
g++ -std=c++14 -I include -I tools/tls_host -I "$sdk/include/mbedtls/mbedtls/include" tools/tls_host/check.cpp -o ../.tmp/verify.exe
../.tmp/verify.exe
xtensa-esp32-elf-objdump -d "$sdk/lib/libmbedx509.a" > ../.tmp/baseline.asm
xtensa-esp32-elf-objdump -Cd .pio/build/production/firmware.elf > ../.tmp/prod.asm
```

Inspect every release ELF against the [audit](../docs/firmware-readiness-audit.md#task-013b2-offline-verification).
Require the TLS parser call into the wrapper, its callback argument and both comparison branches.
Check literal pointers with `xtensa-esp32-elf-objdump -s --start-address=... --stop-address=...`.
Random keys, certificates and build metadata change hashes. Do not ship a synthetic image.

## Tests on the PC

```powershell
$env:PATH = "D:\Tools\mingw64\bin;$env:PATH"
D:\Tools\pio-venv\Scripts\pio test -e native
Set-Location ..
sim\.venv\Scripts\python -B firmware\tools\check_messages.py   # the C++-built messages vs the Python contract
sim\.venv\Scripts\python -B firmware\tools\check_config.py     # config.h vs edge_config.py
```

- `test_edge_unit`: tests the actuator interlock, deadline boundaries, edge logic, streams and sensing.
- `test_crosscheck`: replays `test/vectors/` (recorded from the Python edge module) and requires identical
  results: 100 040 control steps, 15 803 sensing steps, 8 972 arithmetic and 6 000 stream vectors.
- `test_messages`: 1 655 payloads against the Python contract's verdicts; writes 1 280 built messages to
  `.pio/messages_out.txt` for `check_messages.py`; tests of the I/O helpers.

Regenerate the vectors after any change to `sim/flybot_sim/edge.py`, `edge_sensing.py`, `edge_config.py`
or the contract schemas: `sim\.venv\Scripts\python -B firmware\tools\gen_vectors.py`.

Serial `stop` latches E-STOP. Release it with an authorized live MQTT mode command. The serial
console has no drive command. See the [bring-up gates](../docs/firmware-readiness-audit.md#staged-acceptance-plan).
