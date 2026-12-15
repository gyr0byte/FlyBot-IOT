# Task 013A ESP32 commissioning readiness and hardware safety audit

**Hardware commissioning remains blocked.** See [013B.3 engineering verification](#task-013b3-engineering-verification) for current software evidence. Physical acceptance and on-device TLS and provisioning gates remain open. Keep motor power isolated and external production MQTT blocked through the staged acceptance gates.

Audit baseline: `f3175def9b70ed80a1935c470888ddba19cbd123`. This report uses tracked source, installed package metadata, manufacturer documentation and focused local checks. Physical measurements, firmware flashing, live ESP32 MQTT and Azure operation remain outside the evidence. The operator left the VM deallocated with external TCP 8883 blocked. [Cloud commissioning record](azure-commissioning.md)

The inventory, source line references and findings below describe the Task 013A baseline. The [Task 013B.1 closure](#task-013b1-software-closure) records the changes and current gates.

## Firmware architecture and subsystem inventory

The Arduino entry point prepares the hardware and task watchdog, starts station mode, draws a nonzero boot ID and starts the tasks. Core 1 owns the reflex, sensor and UI tasks. Core 0 owns communications. The Arduino loop services the serial console. Network and sensor inputs reach the reflex through a shared queue. The reflex normally owns the motor driver, with a separate serial-test demand entering its final actuator branch. [Entry point](../firmware/src/main.cpp#L14-L36) · [Tasks and queues](../firmware/src/tasks.cpp#L300-L308)

| Subsystem | Status | Implementation and evidence boundary |
| --- | --- | --- |
| ESP32 initialization | Implemented | Serial, hardware startup, station mode, random boot ID and watchdog setup in [`setup()`](../firmware/src/main.cpp#L14-L32). Actual boot and reset behavior require the board. |
| GPIO configuration | Implemented | ADC, interrupt, PWM, direction, standby, LED and button setup in [`hw::begin()`](../firmware/src/hw.cpp#L69-L110). Physical pin levels are unverified. |
| Wi-Fi | Implemented | Station connect, first-join timeout and reconnect backoff in [`comms_task()`](../firmware/src/net.cpp#L270-L339). |
| Provisioning portal | Partial | A local AP serves a captive HTTP form to save or forget settings. Setup input validation, persistence and motor inhibition need the checks below. [Portal handlers and startup](../firmware/src/portal.cpp#L45-L151) |
| MQTT connection and reconnect | Implemented | ESP-IDF client config, clean session, subscriptions and reconnect. Subscription results and delivery of safety inputs to the reflex are unchecked. [MQTT event handler](../firmware/src/net.cpp#L155-L226) |
| TLS verification | Partial | Root PEM and default hostname checking are configured for TLS. The installed X.509 library omits certificate date checks. [`mqtt_start()`](../firmware/src/net.cpp#L195-L225) |
| Sensor acquisition and processing | Implemented | Hardware ADC and echo ISR, nonblocking echo timeout, odour baseline/EMA and distance median. Calibration and fault discrimination remain unverified. [Hardware sensing](../firmware/src/hw.cpp#L113-L167) · [Filters](../firmware/lib/flybot_edge/src/sensing.cpp) |
| Differential-drive output | Partial | Signed direction and dual 20 kHz PWM with trim, inversion, cap and standby. The serial test bypasses the normal mixer and final state gate. [Driver output](../firmware/src/hw.cpp#L50-L64) · [Reflex output](../firmware/src/tasks.cpp#L110-L119) |
| Robot state machine | Implemented | Boot, cloud, manual, fallback, escape, sleep and e-stop are implemented in [`Edge::enter_mode_state()`](../firmware/lib/flybot_edge/src/edge.cpp#L143-L159) and [`Edge::update()`](../firmware/lib/flybot_edge/src/edge.cpp#L378-L434). |
| TTL and sequence validation | Partial | Flat JSON validation, per-stream sequences and receive-relative TTL storage exist. Stored commands can cross modes, and mixer ramping can extend output beyond expiry. [Parsers](../firmware/lib/flybot_io/src/messages.cpp#L583-L654) · [Streams](../firmware/lib/flybot_edge/src/streams.cpp#L46-L76) · [Command handling](../firmware/lib/flybot_edge/src/edge.cpp#L169-L215) |
| Watchdog and fallback | Partial | A 500 ms auto watchdog, local wander and three-command recovery are implemented. Manual's 500 ms stop is missing for longer valid TTLs. A nominal 5 s task watchdog resets execution and does not independently remove torque. [Edge watchdog](../firmware/lib/flybot_edge/src/edge.cpp#L378-L445) · [Task watchdog](../firmware/src/main.cpp#L19-L20) |
| E-stop and recovery | Partial | The normal edge gives accepted e-stop immediate zero output. The transport, debug path and reboot behavior cannot yet support a commissioning safety claim. [Mode handling](../firmware/lib/flybot_edge/src/edge.cpp#L143-L185) · [Actuator gate](../firmware/src/tasks.cpp#L110-L119) |
| Looming and escape | Implemented | Approach estimate, ego-motion subtraction, turning suppression, reverse and turn phases. Physical response and stopping distance require measurement. [Distance input and escape](../firmware/lib/flybot_edge/src/edge.cpp#L242-L280) · [Escape output](../firmware/lib/flybot_edge/src/edge.cpp#L364-L419) |
| Habituation and dishabituation | Implemented | Response depression, decay and stronger-stimulus recovery in [`Edge::on_loom()`](../firmware/lib/flybot_edge/src/edge.cpp#L325-L361). |
| Sleep and wake | Implemented | Sleep refresh, mode priority and a 15 s sleep watchdog in [`Edge::on_sleep()`](../firmware/lib/flybot_edge/src/edge.cpp#L213-L228) and [`Edge::update()`](../firmware/lib/flybot_edge/src/edge.cpp#L391-L399). Wake can lead to fallback when the brain stays silent. |
| Reward and punishment | Implemented | Pull-up inputs, debounce, release-triggered reward/punishment and a chord filtered from rewards. The chord requests setup. [UI task](../firmware/src/tasks.cpp#L263-L286) |
| Battery monitoring | Partial | Divider conversion, smoothing, warning and a 6.4 V cutoff latched for the boot. Actual scaling, sag margin and BMS behavior are unverified. [ADC conversion](../firmware/src/hw.cpp#L115-L136) · [Battery latch](../firmware/lib/flybot_edge/src/edge.cpp#L285-L300) |
| Telemetry and events | Implemented | Sensor QoS 0, retained status QoS 1, buffered QoS 1 events and rewards, sequence and boot ID on robot-originated frames. Counts and timing need actual hardware evidence. [Sensor publication](../firmware/src/tasks.cpp#L214-L225) · [Comms publishing](../firmware/src/net.cpp#L44-L79) |
| Ping/pong and command latency | Implemented | 1 Hz ping and rolling median. The command correlation measures receipt against sensor send time before edge acceptance or wheel output. [Incoming timing](../firmware/src/net.cpp#L105-L136) · [Ping](../firmware/src/net.cpp#L244-L253) |
| Nonvolatile settings | Partial | Preferences saves Wi-Fi and broker settings. Host, TLS, port and passwords can override build defaults. The username, CA root and AP password come from the build. Some storage write results are unchecked. [`settings_load()` and `settings_save()`](../firmware/src/settings.cpp#L24-L73) |

“Implemented” describes source coverage. Flashing, reset pin levels, physical response, board TLS acceptance and calibrated sensor behavior cannot be established from static inspection.

## Prioritized findings

### P0 — Safety-critical blockers (7)

| ID | Evidence and impact | Proposed resolution and gate |
| --- | --- | --- |
| P0-1 Serial motor override bypasses e-stop | [`console.cpp:97–112`](../firmware/src/console.cpp#L97-L112) creates a timed test demand. [`tasks.cpp:110–119`](../firmware/src/tasks.cpp#L110-L119) routes that demand directly to `hw::motors(..., true)` and gates it only on portal and battery cut. It can enable output in boot, sleep or e-stop and bypass obstacle handling. The console stop only cancels the override, which can expose the underlying demand. | Disable direct motor drive in the commissioning image, or route an explicitly armed bench command through the same final inhibit. E-stop, boot, sleep, portal, unsafe battery and physical isolation must dominate any diagnostic path. Verify actual output, including diagnostic cancellation. |
| P0-2 Valid e-stop can be dropped before the reflex | [`net.cpp:120–152`](../firmware/src/net.cpp#L120-L152) forwards mode through the same queue as movement and errors and ignores the enqueue result. [`tasks.cpp:48–66`](../firmware/src/tasks.cpp#L48-L66) uses a zero-wait queue with 64 entries. Full queue means a received stop or link update can be lost at the application boundary. QoS 1 confirms MQTT delivery, with actuator application still separate. | Give a validated stop a bounded, fail-closed path independent of ordinary input capacity. Prevent later queued commands or reconnect from clearing an accepted stop. Saturate ordinary input on the host and bench, including at reconnect. |
| P0-3 Old motion can be used across mode changes | [`edge.cpp:143–215`](../firmware/lib/flybot_edge/src/edge.cpp#L143-L215) leaves stored demands across mode transitions and accepts/caches motor or manual frames even in states that ignore their output. The portable probe produced positive output after releasing e-stop without a fresh motor frame. [`tasks.cpp:91–94`](../firmware/src/tasks.cpp#L91-L94) assigns dequeue time to the whole batch. [`net.cpp:105–128`](../firmware/src/net.cpp#L105-L128) checks no retained flag on motor, manual or sleep replay. | Invalidate incompatible demands and fallback recovery counters on mode and link boundaries. Require fresh compatible commands after clear or wake. Measure TTL from local receive time, drop expired queued motion and reject retained replay for contract-nonretained control topics. Keep retained `cmd/mode` handling. |
| P0-4 TTL and manual watchdog fail to enforce the stated stop | [`edge.cpp:396–425`](../firmware/lib/flybot_edge/src/edge.cpp#L396-L425) checks the 500 ms watchdog only in cloud. [`live()`](../firmware/lib/flybot_edge/src/edge.cpp#L437-L446) returns a zero target at expiry, which [the mixer](../firmware/lib/flybot_edge/src/edge.cpp#L57-L77) approaches by ramping. The probe saw command output 0.77 at 300 ms expiry, and nonzero manual output at 505 ms with a schema-permitted 1000 ms TTL. Contract §5.1(2) requires manual stop at 500 ms or expiry, whichever comes first. | Enforce the earlier manual deadline and an immediate zero for expiry-driven stop. Preserve intended auto fallback and ordinary acceleration, and test the last valid tick and first expired tick on both paths with no looming stimulus. |
| P0-5 Loss of retained mode across power cycle can enable fallback | [`main.cpp:14–32`](../firmware/src/main.cpp#L14-L32) starts a fresh edge at boot. [`edge.cpp:143–166`](../firmware/lib/flybot_edge/src/edge.cpp#L143-L166) and [boot exit](../firmware/lib/flybot_edge/src/edge.cpp#L383-L389) allow offline fallback after warm-up and the 10 s link deadline, for example when Wi-Fi is up and MQTT is unavailable. The C++ probe held a received e-stop across a same-boot reconnect. The cold-boot probe output forward motion at the 60 s odour-ready threshold. A retained e-stop can only act after receipt. | Require positive operator arming or keep independent motor power isolation throughout startup/reset and connection uncertainty during commissioning. Any change to deployed default offline fallback or retained-mode semantics requires separate approval. Do not infer an e-stop from an unknown broker state. |
| P0-6 Portal inhibition is asserted after a blocking operation | [`net.cpp:289–298`](../firmware/src/net.cpp#L289-L298) stops MQTT, then calls `portal::start()` before setting the shared portal flag. [`portal.cpp:116–134`](../firmware/src/portal.cpp#L116-L134) performs a synchronous Wi-Fi scan first. During that interval the reflex can still issue ordinary or fallback output. | Inhibit motors and cancel test and normal demands before changing radio state. Keep inhibition across the portal and reboot. Test the transition while there is a pending demand, with motor power isolated. |
| P0-7 Unknown or stale range permits forward motion | [`hw.cpp:138–169`](../firmware/src/hw.cpp#L138-L169) skips triggering while ECHO is high. Without a pending echo, no fresh range result is passed to the edge. [`tasks.cpp:96–108`](../firmware/src/tasks.cpp#L96-L108) only updates distance on a poll result. [Obstacle and fallback logic](../firmware/lib/flybot_edge/src/edge.cpp#L449-L487) permits forward demand when range is absent. The same value can represent open space or a disconnected sensor. | Bench-test unplugged, stuck-high, stuck-low, stale and close-range conditions. Define a conservative commissioning inhibit for unverified range health. A broader change to no-echo or fallback semantics requires approval since legitimate open space also produces no echo. |

Software e-stop is a functional mode, with limits described above. Commissioning needs an accessible, independent, correctly rated means to physically interrupt the motor supply (`VM`) while leaving logic powered for observation. Verify that it removes drive even with the CPU stalled and `STBY` incorrectly high. The documented GPIO23 pull-down protects an undriven standby line only if fitted and effective. Monitor standby and drive behavior during power-on, reset, brownout, watchdog and asymmetric power sequencing before enabling motor power.

### P1 — Commissioning blockers (4)

| ID | Evidence and impact | Proposed resolution and gate |
| --- | --- | --- |
| P1-1 Certificate date validation is disabled in the installed SDK | [`net.cpp:195–224`](../firmware/src/net.cpp#L195-L224) waits for plausible time and supplies the CA. The installed ESP32 Arduino 2.0.17 SDK `sdkconfig` leaves `CONFIG_MBEDTLS_HAVE_TIME_DATE` unset. Both time predicates in its prebuilt `libmbedx509.a` disassemble to return zero. Thus time availability does not enforce certificate validity dates. [ESP-IDF 4.4 certificate expiry configuration](https://docs.espressif.com/projects/esp-idf/en/v4.4.4/esp32/api-reference/kconfig.html#config-mbedtls-have-time-date) | Propose an approved, reproducible date-checking SDK or TLS build path. Confirm the linked code enables date checks. A project preprocessor flag alone cannot change the already-built library. Require board rejection of expired and future-dated certificates as well as wrong-host and untrusted chains. |
| P1-2 Production profile can be overridden by saved settings | [`settings.cpp:24–61`](../firmware/src/settings.cpp#L24-L61) gives saved host, port, TLS and passwords precedence. [The portal](../firmware/src/portal.cpp#L75-L105) allows unchecking TLS and uses local HTTP on the setup AP. No encrypted NVS configuration was found in the inspected SDK. A saved development profile can select plaintext or the wrong broker, and only certain write failures propagate. | Require the production profile to fail closed on the transport and endpoint policy, verify effective settings and the result of writes, and keep separate bench/production credentials. Use a strong unique setup AP credential, restrict provisioning to an isolated bench with motors disconnected, and assess device-at-rest controls before distributing production credentials. |
| P1-3 Physical electrical compatibility is unconfirmed | The design assumes a classic ESP32, 3.3 V GPIO, documented dividers, a known ultrasonic variant, a suitable power supply and a correctly rated driver, motor and pack. No measured current, pin voltage, cutoff or reset trace is available. See the electrical check below. | Identify the actual parts, verify the analog and digital voltage margins, power topology and expected peak current, then prove the independent motor cutoff and benign boot/reset behavior before attaching powered motors. |
| P1-4 Recalibration does not establish a stopped baseline | [`console.cpp:127–129`](../firmware/src/console.cpp#L127-L129) requests recalibration. [`tasks.cpp:178–191`](../firmware/src/tasks.cpp#L178-L191) restarts the channels and resets `ready_sent` to false before comparison. The false transition is therefore not posted by this branch, and the edge only gates initial boot on odour readiness. A running robot can continue or fall back while collecting its clean-air baseline. | Require a stopped, isolated calibration state and fresh readiness before rearming. Bench-check baseline repeatability and keep the modelling and learning rules unchanged. |

### P2 — Important correctness or reliability issues (3)

| ID | Evidence and impact | Proposed resolution |
| --- | --- | --- |
| P2-1 Watchdog supervision and task health lack bounds | [`main.cpp:19–20`](../firmware/src/main.cpp#L19-L20) and [`tasks.cpp:72–120`](../firmware/src/tasks.cpp#L72-L120) ignore watchdog return codes and drain inputs before each actuator write. [Task creation](../firmware/src/tasks.cpp#L300-L308) ignores allocation/start results. The nominal task watchdog cannot substantiate stop latency if execution stalls or task startup fails. | Check task/queue/watchdog setup, bound the early non-safety queue work, and measure worst-case command-to-output time and reset-to-standby time. Keep the physical cutoff independent. |
| P2-2 Network failures and queued telemetry are underspecified | [`net.cpp:155–226`](../firmware/src/net.cpp#L155-L226) announces link-up after issuing subscriptions, without waiting for successful acknowledgements. Client-start failure can leave a handle before retry. [`publish()`](../firmware/src/net.cpp#L44-L49) asks the MQTT outbox to store messages even at QoS 0, and the event ring drops oldest when full. Delivery and timing are not equivalent to actuator acknowledgement. | Instrument subscriptions, failures, queue pressure, stale epoch handling and LWT reconnect. Clean up failed client startup and use explicit freshness/drop policy for telemetry. Keep credentials out of diagnostics. |
| P2-3 Reported values do not establish physical stop or latency | [`tasks.cpp:118–128`](../firmware/src/tasks.cpp#L118-L128) timestamps software output after driver writes. [Shared telemetry](../firmware/src/tasks.cpp#L145-L158) reports the edge demand even when overridden or inhibited. [Command RTT](../firmware/src/net.cpp#L105-L113) is captured before hardware application. | Label each timestamp and telemetry source, instrument applied standby/PWM and measured motor response on the bench, and publish physical latency only from those measurements. |

### P3 — Nonblocking improvement (1)

| ID | Evidence and impact | Proposed resolution |
| --- | --- | --- |
| P3-1 Legacy bring-up instructions predate this audit | [Firmware README](../firmware/README.md#tests-on-the-pc) lists an old host compiler path and the [hardware checklist](hardware-bringup.md#8-motors-wheels-off-the-ground-plan-step-63) assumes the serial motor test is suitable for lifted wheels. These examples are historical and can be mistaken for commissioning instructions for the current image. | In Task 013B reconcile the bench instructions with the corrected actuator gate and the D: tools. Use the staged gates below for commissioning decisions. |

## Electrical compatibility and physical confirmation

The wiring table is a design reference. The tracked pin constants have no duplicate assignments. Confirm the actual module markings, breakout wiring and harness before using these values. No pin change is proposed by this audit. [Pin map](pin-map.md) · [Firmware constants](../firmware/include/config.h#L18-L46)

| Area | What is documented or calculated | What the operator must confirm |
| --- | --- | --- |
| ESP32 and reset pins | PlatformIO targets classic `esp32dev`. GPIO2 (LED), GPIO5 (buzzer) and GPIO15/MTDO (punish button) are strapping pins. GPIO14 is a JTAG-capable input in this design, and GPIO4 is the right direction output. GPIO16/17 are optional encoders and can be occupied by PSRAM on other modules. | Exact board/module, flash size, USB bridge and power schematic. Check strap levels during reset with peripherals connected, buttons released and no buzzer or motor-driver input loading that changes boot mode. Keep encoders disabled until pin availability and output levels are verified. [Espressif schematic checklist](https://docs.espressif.com/projects/esp-hardware-design-guidelines/en/latest/esp32/schematic-checklist.html) |
| ADC | GPIO34/35/36/39 are input-only without internal pulls on classic ESP32. All sensing uses ADC1, avoiding classic ESP32 ADC2 access conflicts with Wi-Fi. Code uses 12-bit readings, eight-sample calibrated millivolt averaging and 11 dB attenuation. Espressif lists 150–2450 mV as the recommended accuracy region at 11 dB. Input limits and accuracy are separate. | Confirm part-specific GPIO electrical limits, divider tolerance, eFuse calibration behavior, input source impedance, clipping and noise during Wi-Fi and motor load. Verify each ADC voltage against a meter. [Espressif ADC guide](https://docs.espressif.com/projects/esp-idf/en/v4.4.4/esp32/api-reference/peripherals/adc.html) |
| Dual MQ-3 channels | Design uses 5 V for each module and 10 kΩ/20 kΩ for each AO. A 5.00 V AO would yield 3.33 V ideal at the pin, beyond the ADC accuracy region and above the nominal 3.3 V rail. The module's real worst-case output is unknown. For Winsen MQ-3B specifically, the heater specification is 5.0 ± 0.1 V, up to 900 mW, with a 48 h-plus preheat test condition. The firmware's 60 s baseline timer serves a different purpose. | Identify both modules, their heater requirements and analog output circuitry. Measure worst-case AO and divider output before connecting to the ADC, including power sequencing. If the measured margin or accuracy fails, keep it disconnected and agree any required protection or divider correction before wiring. Size the 5 V supply for both heaters and verify stable warm-up. [Winsen MQ-3B datasheet](https://www.winsen-sensor.com/d/files/manual/mq-3b.pdf) |
| LDR and battery ADC | GPIO36 uses an LDR divider supplied from 3.3 V, with 0.10 V and 2.80 V as current firmware calibration endpoints. GPIO39 uses 100 kΩ/47 kΩ in the design. Ideal pin voltages for 8.4, 6.8 and 6.4 V pack voltages are 2.69, 2.17 and 2.05 V. Full-pack voltage exceeds the recommended accuracy band in the reference above. | Confirm LDR orientation and monotonic range, actual resistor values and ADC protection with the ESP32 off and pack present. Identify chemistry, cell count, pack limits and per-cell BMS protection. Validate reading error and the cutoff under sag using a current-limited reference supply. |
| Ultrasonic | The design specifies HC-SR04P at 3.3 V on GPIO18/19. Firmware assumes a 3.3 V-compatible ECHO. The exact module revision and a board-specific datasheet have not been established. The 5 V HC-SR04 contingency wiring in the checklist applies only to a confirmed matching module. | Verify model, permissible supply, that 3.3 V TRIG is accepted, and ECHO high level/overshoot with a scope before connecting GPIO19. Match protection to the measured module. Confirm valid near range, missed echoes and recovery from trigger/echo faults. |
| Driver, motors and isolation | Design uses TB6612FNG logic VCC at 3.3 V and VM from the pack via BMS, fuse and switch. Toshiba states operating VCC 2.7–5.5 V and VM 2.5–13.5 V. The 1.2 A per-channel and 3.2 A brief single-pulse figures are absolute limits under specified conditions. The 0.85 duty cap does not limit stall current. | Confirm breakout, both motor voltage ratings and start/stall current, pack/BMS/fuse and cutoff ratings, board thermal margin and common ground. Measure standby with power off, power-on and reset. Check decoupling and bulk capacitance at the driver, supply dips, ground return noise and buck response with simultaneous loads. Verify that USB and buck power cannot backfeed. [Toshiba TB6612FNG datasheet](https://toshiba.semicon-storage.com/info/datasheet_en_20141001.pdf?did=10660) · [ESP32 DevKitC power options](https://docs.espressif.com/projects/esp-idf/en/v4.4/esp32/hw-reference/esp32/get-started-devkitc.html) |
| Buttons, LEDs and buzzer | GPIO14/15 use internal pull-ups and active-low buttons. GPIO13 drives the proposed 5 V WS2812B data input. GPIO5 drives the buzzer transistor in the drawing. These connections are outside the pure edge model. | Confirm pull-ups, switch wiring and reset behavior, LED input-high margin for the exact LED and whether level shifting is needed, and buzzer type/drive and startup load. |

The documented 6 V motor and 2S pack assumptions are design targets. They do not identify the actual motor, battery or BMS.

## Firmware and simulator parity

| Surface | Finding |
| --- | --- |
| Thresholds and rates | The current checker compared 49 edge thresholds and reported one intentional difference. Hardware waits 60 s for odour baseline, while simulation defaults to 5 s. Physics and reflex both target 5 ms, ultrasonic 40 ms and sensor telemetry 50 ms. Actual FreeRTOS timing, interrupts and contention are outside the model. [Thresholds](../sim/flybot_sim/edge_config.py) · [Hardware timing](../firmware/include/config.h#L116-L124) |
| Motor mix, watchdog and states | Shared 0.08 dead zone, 0.85 duty cap, 6 units/s ramp, boot decisions, 500 ms cloud watchdog and three good commands for fallback recovery. Separate hardware direction inversion, trim and PWM/STBY have no simulator equivalent. Cached commands, manual expiry and unknown-range movement are shared concerns from P0. The UART override, ESP32 receive queue and physical power faults are firmware-only paths. [C++ edge](../firmware/lib/flybot_edge/src/edge.cpp) · [Python edge](../sim/flybot_sim/edge.py) |
| Obstacles, escape and learning-related reflexes | The shared model uses a 12 cm forward gate in cloud/manual, distance-dependent fallback, 400 ms reverse and 450 ms turn at full escape response, plus habituation decay and dishabituation. It has a single forward ranger. Physical blind spots, braking distance, ADC and echo faults are outside historical parity vectors. The reflex's measured echo-end-to-PWM update time and the simulator's step time have different boundaries. [Firmware sensing](../firmware/lib/flybot_edge/src/sensing.cpp) · [Simulator sensing](../sim/flybot_sim/edge_sensing.py) |
| Sleep, odour and battery | Same 15 s sleep refresh timeout and common odour smoothing, late warm-up baseline and adaptation rules. Both use 6.8 V warning and 6.4 V latching cutoff thresholds. Simulator battery and light models do not exercise pack, ADC or power hardware. |
| Schemas and streams | Both use revision 10 topics and schema fields including robot boot ID, per-topic sequences and command-sender identity. C++ uses its own strict parsers and bounded stream table. Retained mode and lower non-robot uptime follow the contract rules. Sequence validation by itself cannot enforce cross-session freshness or age of queued commands. [Message contract](message-contract.md#6-receiver-rules-sequence-numbers-reboots-duplicates) · [C++ parsers](../firmware/lib/flybot_io/src/messages.cpp#L583-L654) |
| Evidence limits | The earlier host suite recorded 32 passing tests and replayed 100,040 control steps. The focused audit probes exercise selected logical cases. Neither covers the physical PWM gate, ESP32 task behavior, wiring or the Azure path. [Historical firmware checks](firmware-summary.md#test-results) |

## Azure MQTT and TLS readiness

The installed SDK selects MQTT 3.1.1. The ESP32 role and broker ACL permit the robot's telemetry, status, events, ping and button reward, and delivery of its permitted commands and pong. Clean sessions resubscribe on reconnect. `cmd/mode` and `cmd/sleep` use QoS 1, while motor/manual and pong use QoS 0. The offline LWT and online status are retained QoS 1 with a 5 s keepalive. The LWT is prepared again at reconnect. The deployed 8883 listener is password-authenticated and role-separated with TLS 1.2 minimum, and loopback commissioning confirmed host-side trust only. [MQTT role and connection rules](message-contract.md#4-mqtt-users-and-access-control) · [Broker listener config](../infra/azure/mosquitto.conf) · [Azure evidence](azure-commissioning.md#mqtt-and-web-acceptance)

Use the exact commissioned Azure DNS hostname, dedicated `esp32` account, TCP 8883 and the private CA's **public trust anchor**. The firmware's CA-backed TLS branch leaves hostname checking enabled. It gates startup on plausible time after NTP, while P1-1 prevents actual date verification with the current SDK. Incorrect passwords should fail broker authentication, and an untrusted chain or wrong hostname should fail certificate verification. Validate those failures on hardware as well as expired and not-yet-valid certificates after P1-1 is corrected. Keep real Wi-Fi/MQTT values in ignored local provisioning and operator-controlled storage. The tracked console prints connection identifiers and does not need passwords in logs. Keep 8883 blocked pending separate permission and the safety gates. [ESP-MQTT 4.4 configuration](https://docs.espressif.com/projects/esp-idf/en/release-v4.4/esp32/api-reference/protocols/mqtt.html)

## Task 013B scope and build prerequisites

Retain the existing firmware architecture, revision 10 message layout, pins and learning rules. Start with a single authoritative actuator inhibit and stop delivery path, then tighten command lifetime and mode boundaries, portal entry and controlled recalibration. Add focused regressions for the P0 rows. Bring back an explicit proposal before changing default fallback, pin assignments, deployment architecture or SDK dependencies. The production TLS gate additionally requires a verifiably date-checking binary and validated provisioning.

The Windows environment has PlatformIO Core 6.1.18, the `espressif32@6.9.0` platform, the `esp32dev` Arduino target (Arduino-ESP32 2.0.17, ESP-IDF 4.4 family), the Xtensa toolchain `8.4.0+2021r2-patch5` and cached NeoPixel 1.12.3. The project uses GNU++17 on device and `min_spiffs.csv`. The existing native environment is `native@1.2.1` with GNU++14 and Unity. Packages and compiler were present on D:. The ignored `firmware/include/secrets.h` was absent. The build can use the tracked placeholder header, which can lead to the setup AP. For a commissioned build use a protected ignored local configuration and approved credentials. Verify actual target, flash size and selected SDK before upload. [Build pins](../firmware/platformio.ini) · [Template](../firmware/include/secrets.example.h)

After Task 013B corrections, the local build and native check commands are:

```powershell
Set-Location 'D:\Python\FlyBot\firmware'
$fwTemp = 'D:\Python\FlyBot\.tmp\task-013b'
New-Item -ItemType Directory -Force -Path $fwTemp | Out-Null
$env:TEMP = $fwTemp
$env:TMP = $fwTemp
$env:PIP_CACHE_DIR = 'D:\Tools\cache\pip'
$env:PLATFORMIO_CORE_DIR = 'D:\Tools\platformio'
$env:PATH = "D:\Tools\mingw64\bin;$env:PATH"
$pio = 'D:\Tools\pio-venv\Scripts\pio.exe'
& $pio test -e native
& $pio run -e esp32dev
```

PlatformIO uses the pinned toolchain/cache on D: and writes build outputs under `firmware/.pio`. Record each exit code. A successful compile is a prerequisite for review. For a separately approved isolated flash after the safety gates, first confirm the COM port and disconnect the TB6612 motor supply, then use the existing [upload and 115200-baud monitor commands](../firmware/README.md#build-and-flash-tools-on-d-see-claudemd).

## Staged acceptance plan

| Stage | Pass gate | Stop condition |
| --- | --- | --- |
| 1. Unpowered inspection | Identify all part numbers and ratings. Match the harness and divider values to the pin map. Confirm isolation, grounds, protection, strap loads and polarity before attaching power. | Missing ratings, ambiguous wiring, unintended continuity or no verified independent cutoff. |
| 2. ESP32-only startup | With the motor supply physically disconnected, verify boot ID and reset reason at 115200 baud, effective config, portal entry/exit, expected GPIO behavior and a repeatable watchdog reset. Use a scope to verify standby and zero demand across power-on, reset and CPU fault. | Any unexpected enable pulse, repeated resets, unsafe power path or inability to hold inhibit. |
| 3. Sensor calibration | With motor power isolated, verify the rail under heater load. Check left/right MQ-3 direction in at least 4 of 5 trials after stable baseline. Check ultrasonic at known distances against the checklist tolerance (about 2 cm and 5% beyond 1 m), LDR monotonic response, and battery indication within 0.05 V near the thresholds. Verify sensor loss behavior. | An input outside its measured safe voltage range, clipping near required operating points, unstable baseline, missed near obstacle without an inhibit, or incorrect cutoff. |
| 4. Isolated motor test | After clearing the motor/electrical blockers, lift the wheels, use current-limited power and keep the independent cutoff reachable. Verify direction, zero output, standby, configured cap and current margin. Repeat the cutoff check during motion and a simulated control failure. | Output while inhibited, wrong direction, unexpected motion, excessive current, reset, heat, or ineffective cutoff. |
| 5. Secure cloud connectivity | Under separate operator approval, start Azure with the robot still isolated. Verify services, history and retained e-stop before allowing 8883 for the authorized network. On the board, accept only the intended authenticated TLS server. Reject wrong credentials, wrong host, untrusted chain, expired and future-dated certificates, and test unavailable time sync without plaintext fallback. | Missing retained stop, wrong release or exposure, unexpected connection on any negative case, or effective settings differing from the approved profile. |
| 6. Integrated safety acceptance | With wheels lifted and cutoff at hand, log standby and PWM during e-stop, watchdog, TTL, fallback, battery cutoff, disconnect and reconnect. Require zero drive by the next 5 ms reflex iteration after the validated stop reaches the inhibit, including under queue load. In manual with no looming stimulus, require zero output on the first tick at or after the earlier of TTL or 500 ms. Measure transport delay separately. Exercise broker restart, delayed and duplicate commands, retained e-stop and explicit recovery with a fresh command. | Any motor demand crossing an inhibit, unexpected rearm, lost stop, missed deadline or unexplained reset. Keep the robot off the ground until all traces pass. |

## Verification in this audit

PlatformIO version query, threshold comparison, Python edge probe, C++ portable edge probe and both X.509 disassembly checks passed. The probes reproduced selected source findings, including stale demand on mode release, offline fallback, residual output at TTL and manual output beyond 500 ms. The C++ compile used only the portable edge and stream sources on the Windows host. The installed SDK binary was inspected in place. A full firmware build, physical flashing and Azure testing were outside Task 013A.

## Task 013B.1 software closure

The clean starting tip was `070c7b0066faa115f7d11c6b3cc1ba632334be52`. The native baseline probe compiled and exited 0 after reproducing four unsafe observations. The source-path safety assertions exited 1 with four failures. Their evidence covers the UART branch, shared queue path, portal ordering and range predicates.

| Finding | Baseline evidence | Software disposition |
| --- | --- | --- |
| P0-1 | `m` could call the motor driver with enable asserted regardless of edge E-STOP. | Removed direct UART drive. Serial `stop` asserts the same latched inhibit as MQTT. Reboot and the watchdog diagnostic inhibit before waiting. |
| P0-2 | Valid mode frames used a zero-wait send to the 64-entry input queue with no recovery on queue full. | MQTT validates and sequences mode in the synchronized actuator gate and lowers standby in the same critical section. The gate retains stop and transition revisions across rapid stop/release and reconnect. The portable test covers full-queue generations and a superseded reflex snapshot. |
| P0-3 | A command cached before or during E-STOP produced positive output after explicit release. Dequeue supplied its TTL origin. | Mode, link, sleep, fallback, calibration and range-fault boundaries invalidate old demand and reset ramp state. Queued movement carries local receipt time, a gate generation and the referenced sensor sample time. Motor/manual commands must reference a recent sensor sent after the applicable boundary. Retained motor, manual and sleep deliveries are discarded. A live, sequence-valid authorized mode change clears E-STOP and fresh control is required before cloud or manual motion. |
| P0-4 | At 300 ms TTL expiry the mixed output was 0.77. At 505 ms a manual demand with valid 1000 ms TTL still drove. | The earlier of TTL and the 500 ms watchdog is exclusive. Command expiry clears mixed output immediately. Independently authorized escape and fallback retain their own rules. Tests cover the millisecond before, at and after expiry, queued delay and crossing the 32-bit uptime boundary. |
| P0-5 | At 60 s the offline cold-start probe drove forward after warm-up with no echo and no broker mode evidence. | Cold startup remains inhibited pending MQTT mode discovery and calibration. The ESP32 requires a successful QoS 1 mode SUBACK before starting the default-mode wait. Online initial auto can fall back with valid range after mode discovery. An established auto session retains local fallback across link loss with verified range. Live E-STOP release does not arm fallback. |
| P0-6 | The setup portal started a synchronous Wi-Fi scan before publishing its shared inhibit. | Portal request lowers standby immediately and holds it through the scan and until restart. P1-4 uses the same inhibit before restarting MQ-3 warm-up. Only the current calibration generation can finish it. |
| P0-7 | Missing echoes counted as clear, and a stuck-high input could leave the last sample live indefinitely. | Both raw and filtered echoes must be within 2–400 cm. An invalid sample or age greater than 200 ms inhibits all movement, including fallback and escape. A new valid sample restores range eligibility. Cloud/manual also require a fresh command, while an already authorized fallback may resume on verified range. |

### Final output and residual safety limits

GPIO 23's output latch is loaded low before configuring the pin as an output and before setting motor directions and attaching PWM. Only the reflex writes motor PWM and raises STBY. It checks edge authorization, range, time, calibration, portal and battery before PWM and rechecks after PWM under the same ESP32 spinlock used for synchronous inhibit. A stop committed between those checks lowers STBY and prevents the old reflex snapshot from raising it. The Toshiba truth table gives high-impedance motor outputs at STBY low. Verify the documented external 10 kΩ pull-down through reset and brownout, and independently isolate the TB6612 VM supply. High-impedance standby allows coasting. [TB6612FNG datasheet, p. 4](https://toshiba-semicon-storage.com/info/TB6612FNG_datasheet_en_20141001.pdf?did=10660&prodName=TB6612FNG#page=4) · [Pin map](pin-map.md)

After a mode frame is validated and accepted in the critical section, STBY is cleared by the same code path with one GPIO register write and zero reflex queue waits. PWM is cleared on the next serviced reflex iteration, nominally 5 ms. There is no measured wall-clock ceiling for MQTT transport, callback scheduling, lock acquisition, stalled firmware or physical stopping time. Bench work must scope STBY and PWM under load, verify the external pull-down and independent cutoff with the MCU reset or unpowered, and test unplugged, stuck-low, stuck-high and stale echo.

Revision 10 motor/manual frames echo `rs` without echoing `bid`. Clearing the in-memory ledger at boot and on link changes and requiring a recent current-context sample eliminates reuse of known old samples. A delayed frame whose `rs` collides with a newly emitted sequence after reboot cannot be authenticated to the current boot by this wire format. An E-STOP is RAM-latched in the current boot. Across power loss it depends on the retained broker copy, with cold startup inhibited before broker mode discovery. A stop published while the link is down cannot reach the robot at that time. An independent physical cutoff remains the commissioning gate.

The shared lifecycle and range changes apply to the digital twin, including the 5 s simulated and 60 s physical warm-up difference. Simulator edge timing still uses simulated uptime. Echo faults now change future trajectories and potentially experimental outcomes. The frozen protocol, source bundle, seeds, dataset and outputs keep their original attribution.

### Verification results

| Check | Exit | Result |
| --- | --- | --- |
| MinGW compile of the Task 013A `edge_probe.cpp` against the starting `edge.cpp` and `streams.cpp`, then execution | 0 / 0 | Reproduced P0-3, both P0-4 deadlines and P0-5. |
| `sim/.venv/Scripts/python.exe -B .tmp/task-013b1/baseline_paths.py` | 1 | Failed on the unsafe source paths for P0-1, P0-2, P0-6 and P0-7. |
| `sim/.venv/Scripts/python.exe -B firmware/tools/gen_vectors.py` | 0 | Regenerated 25 firmware parity fixtures using their existing fixed tests and seeds. |
| `D:\Tools\pio-venv\Scripts\pio.exe test -e native` | 0 | 36 passed across edge, message and cross-language parity tests. |
| `D:\Tools\pio-venv\Scripts\pio.exe run -e esp32dev` | 0 | The installed SDK linked an image using placeholder settings. |
| `sim/.venv/Scripts/python.exe -B firmware/tools/check_messages.py` and `firmware/tools/check_config.py` | 0 / 0 | 1,280 generated messages matched. All 49 thresholds matched except the intentional warm-up difference. |
| From `sim`, `.venv/Scripts/python.exe -B -m pytest -p no:cacheprovider --basetemp D:\Python\FlyBot\.tmp\task-013b1\pytest-final -m 'not broker' -q` | 0 | 365 passed, five broker tests deselected. |
| From `sim`, `.venv/Scripts/python.exe -B ../.tmp/task-013b1/run_local_mqtt.py` | 0 | Five tests passed against an authenticated, isolated, nonpersistent Mosquitto listener on loopback. This exercised the Python simulator and MQTT driver. |

Task 013B.2 should establish a reproducible TLS binary with certificate-date verification and close effective provisioning and endpoint policy. Scheduled bench work still requires motor power isolation, verification of the real GPIO and watchdog behavior, and measured calibration, cutoff, and E-STOP timing before powered trials.

## Task 013B.2 offline verification

**Commissioning stays blocked.** The P1-1 and P1-2 rows above describe the Task 013A baseline.
The production software now addresses both findings. Device acceptance remains open.
See [provisioning and reproduction](../firmware/README.md#provisioning-and-tls).

### P1-1 and the linked verification path

Reproduced on esp32dev with PlatformIO Core 6.1.18, espressif32 6.9.0, Arduino 2.0.17
(3.20017.241212+sha.dcc1105b), ESP-IDF 4.4.7, Mbed TLS 2.28.7, Xtensa GCC
8.4.0+2021r2-patch5, esptool 4.5.1 and NeoPixel 1.12.3. SDK sdkconfig leaves
CONFIG_MBEDTLS_HAVE_TIME_DATE and CONFIG_ESP_TLS_INSECURE unset. In libmbedx509.a,
both mbedtls_x509_time_is_past and mbedtls_x509_time_is_future execute entry,
movi.n a2, 0 and retw.n. The stock bench image still has this limitation.

[ESP-TLS](https://docs.espressif.com/projects/esp-idf/en/v4.4.7/esp32/api-reference/protocols/esp_tls.html)
retains required CA and hostname verification. The production linker wraps the external
restartable verifier reference from libmbedtls_2.a to install the Mbed TLS path callback.
The wrapper requires the exact configured host, CA and clock, rejects unexpected competing
callbacks and delegates to the original verifier. The callback adds errors for every path
member outside its inclusive UTC interval and requires an exact DNS SAN and explicit serverAuth
EKU on a non-CA leaf. Existing errors survive. See the upstream
[TLS call](https://github.com/Mbed-TLS/mbedtls/blob/v2.28.7/library/ssl_tls.c) and
[chain flag handling](https://github.com/Mbed-TLS/mbedtls/blob/v2.28.7/library/x509_crt.c).
This acts during certificate verification before MQTT CONNECT. No second connection, preflight
probe, global SDK modification or application-only feature define is involved.

A pinned [IDF source build](https://docs.espressif.com/projects/esp-idf/en/v4.4.7/esp32/api-reference/kconfig.html#config-mbedtls-have-time-date)
can enable the native predicates. [Arduino as a component](https://docs.espressif.com/projects/arduino-esp32/en/latest/esp-idf_component.html)
could retain Arduino APIs while rebuilding IDF. Both require another SDK build and board validation.
No compatible maintained drop-in with proven active date checks was established.
[Arduino 3.x](https://docs.espressif.com/projects/arduino-esp32/en/latest/migration_guides/2.x_to_3.0.html)
changes LEDC and timer interfaces and the IDF generation, requiring MQTT, PWM and watchdog review.
Retain the pinned stack for this correction. Its maintenance age and reliance on a specific external
call are risks. Requalify dependencies and recheck every linked release before deployment.

Final synthetic production ELF SHA-256
650ed977e02bdafcadc30923566109519b5df014461fd1d81577a5b45d13b21b,
BIN 18afd34bcd5d1838f642f05b048302aeeec9bb7ba9914d5ceb5d1851ad4cf2b7.
Xtensa objdump showed the following addresses in this build.

| Location (hex) | Evidence |
| --- | --- |
| 4011fb29 in mbedtls_ssl_parse_certificate | call8 to wrapper 400d6778 |
| 400d67b2, 400d67c3 | Loads literal 400d0470 (cc670d40 little endian, callback 400d67cc), passes it to original verifier 40135bc4 |
| 400d67db | Calls current at 400d6668, which calls gmtime_r at 400d66ed |
| 400d67ee and 400d680a | Both load 400d0478 (a0321740, compare at 401732a0) for valid_from and valid_to, offsets 144 and 168 |
| 400d67f9 and 400d6815 | Conditional OR of FUTURE (0x200) and EXPIRED (1) into verification flags |

### P1-2 and safety boundaries

Production fixes TLS 8883, esp32, a reviewed Azure FQDN and one private trust anchor in the
separate build input. It refuses all saved bench entries, storage errors and invalid effective
settings. No production HTTP server, credential writes, plaintext downgrade or SNTP. The local
operator supplies UTC once per boot. A one-hour monotonic lifetime bounds dependence on drift.
The console and operator are trusted, with no proof against false plausible time. A trusted
unattended source remains unresolved. Bench NTP cannot provide that assurance.

Invalid settings enter the terminal portal inhibit before Wi-Fi join. Clock absence prevents MQTT
startup and expiry after startup triggers that inhibit. Certificate flags and broker refusals
latch stop. There is no link authorization before authenticated connection and mode SUBACK.
Ordinary loss of a previously authorized connection can still invoke local fallback. This is
why independent isolation remains necessary. Mode, generation, queue invalidation, calibration,
GPIO, PWM, FreeRTOS and watchdog behavior retain the 013B.1 design. Portal save, clear and
timeout cannot restart into a fresh latch. Verify actual error delivery, reconnects, retained stop,
inhibit timing and resets on hardware. A power cycle still loses RAM E-STOP.

Bench HTTP requires an isolated AP and unique random setup key. Writes check NVS operations,
commit and readback. Incomplete records fail validation. A failed final commit can leave completed
values in storage. Inspect and clear uncertain state before deliberate reset. No transactional
rollback or power-loss qualification is claimed. The ESP32 supports
[NVS encryption](https://docs.espressif.com/projects/esp-idf/en/v4.4.7/esp32/api-reference/storage/nvs_flash.html),
[flash encryption](https://docs.espressif.com/projects/esp-idf/en/v4.4.7/esp32/security/flash-encryption.html)
and [Secure Boot](https://docs.espressif.com/projects/esp-idf/en/v4.4.7/esp32/security/secure-boot-v2.html)
with revision-specific prerequisites. This SDK disables Secure Boot and flash encryption,
and no encrypted NVS setup was found. Silicon revision and eFuses are unverified. Assume
physical extraction of bench NVS and production firmware secrets, and possible firmware
replacement. Secure Boot alone does not provide confidentiality. Require separate device
custody, key lifecycle and security review before distributing credentials. No eFuses changed.

### Acceptance and handoff

All rows need isolated ESP32 acceptance. Host results below use Python SSL and Mosquitto on
ephemeral IPv4 loopback, native policy tests with fake NVS, or MinGW 14.3.0 with SDK headers,
a simulated clock and a verifier stub calling the actual production callback.

| Case | Offline result |
| --- | --- |
| Trusted, current, correct host | MQTT CONNACK accepted. Callback accepted both inclusive boundaries while retaining a preexisting chain error. |
| Expired | SSL error 10 and callback EXPIRED, including simulated expired anchor |
| Future | SSL error 9 and callback FUTURE |
| Wrong hostname | SSL error 62, wrapper and SAN mismatch rejected |
| Untrusted CA | SSL error 20 |
| Missing or malformed CA | Both rejected at host trust loading |
| Wrong MQTT password | TLS succeeded, CONNACK refused (5) |
| Saved plaintext | Native endpoint rejects TLS off and port 1883 |
| Wrong production host | Native approved-name mismatch and localhost rejected |
| Invalid or unavailable UTC | Missing, bounds, repeat sample and expiry rejected |
| Failed provisioning | All ten simulated save failure positions and erase failure reported |
| Stale development settings | Nonclean namespace rejected by native policy. Incomplete bench read rejected. |
| Incorrect server usage | Client-only leaf SSL error 26, missing explicit EKU rejected by callback |

Both images built after rerunning sequentially following a shared build-directory collision.
Production used 76,172/327,680 bytes static RAM and 957,845/1,966,080 flash.
Bench used 77,392 RAM and 1,024,101 flash. Runtime TLS heap and task stack margins remain
unmeasured. All 39 native tests passed, including 013B.1 safety and vector regressions.
All 1,280 generated messages matched and 49 thresholds matched with the expected warm-up difference.

**Task 013B.3 gate.** Revision 10 is insufficient. Clean sessions, clearing the sent ledger,
generation invalidation and recent-sample checks limit replay, but a delayed publisher can
deliver an old reply after reconnect when the new boot has reused rs. TLS authenticates the
peer and cannot identify the originating sensor boot. Seek approval to require the sensor
bid alongside rs on motor and manual commands. Brain and dashboard must copy the pair from
the same sensor frame, invalidate cached frames on boot change and withhold commands until
a fresh pair exists. Firmware and simulator must reject missing or mismatched IDs before
updating stream or motion state. Preserve TTL, sequence and generation checks. Coordinate
versioned schemas, contract package, strict parsers, fixtures and all peers with motors isolated.
No legacy acceptance on the armed path. Test delayed old replies with identical rs across reboot,
including manual control, plus boot-ID collision risk with the current random 32-bit ID.
No contract change here. Keep physical and Azure commissioning blocked pending separate
authorization, these gates and the staged safety plan.

## Task 013B.3 engineering verification

### Replay and compatibility

At `6ff70955ce7b392b20e0d1596ec91a55bc9ac7c4`, the deterministic
`test_reused_sequence_after_reboot` baseline failed. Two simulator boots reached
105 ms with the same sensor sequence. Delivering the saved v1 reply to the second
boot installed (0.8, 0.8) through 405 ms. The regression now sends the first
boot's v2 reply and requires no installed command. Connection boundaries alone
cannot distinguish these frames.

[Revision 11](message-contract.md#36-flybot01cmdmode) changes motor v1 to v2,
manual v2 to v3 and mode v2 to v3. The last change closes the cross-sender case
where a delayed live mode command could release a later stop. Only live releases
with a recent current-boot sample can change mode. Replayed Auto or Manual
cannot release a latch. On first discovery a retained non-stop inhibits startup.
No retained mode still has the two-second discovery default. A malformed mode,
including a legacy stop, inhibits the edge. A retained E-STOP survives through
broker persistence. A local RAM latch alone does not survive reset. A later
publication can replace the broker's retained request. Check actual robot status.

The edge checks the echoed pair against its issuance log, generation, context
boundary and 500 ms watchdog. It rechecks queued work and computes expiry from
callback receipt. Mode, reconnect, calibration, range loss and recovery, sleep
and stop transitions fence movement. A zero pair with zero wheels cancels the
selected drive without a sample. E-STOP bypasses the queue. Established local
fallback remains eligible on ordinary loss. Sleep and wake have no boot echo.
A delayed sleep request can affect availability, but waking clears demand and
requires fresh control. Pong is diagnostic only. A random nonzero 32-bit ID has
a one-in-4,294,967,295 pairwise collision risk under independent uniform draws.
A repeated ID and sequence cannot be distinguished. This mitigates replay. It cannot authenticate publisher intent.

The brain echoes the frame that produced its decision. The dashboard server
validates a single sensor snapshot and rejects browser metadata. Broker loss,
robot identity and mode changes fence grants. Manual requires matching robot
status. Logger command details keep the echoed ID without changing SQLite
tables or inventing IDs for historical records. Reliability counts sender
sequence gaps separately from edge admission. See the [research boundary](progress.md#task-013b3-coordinated-engineering-revision-2026-12-15)
and [coordinated rollback](azure-commissioning.md#task-013b3-coordinated-release-and-rollback).

### Findings register

| Finding | Software disposition | Still required on the device |
| --- | --- | --- |
| P2-1 | Checked watchdog setup, registration and feeds, both queues and all four task starts. Startup barrier holds STBY until complete. At most eight ordinary inputs per reflex pass. Stop and final generation gate remain independent. | Inject resource failures, saturate input, scope STBY through resets and measure deadlines, free heap and each stack high-water mark. |
| P2-2 | One client per connection, fresh LWT and clean session. All five distinct subscription IDs must return requested QoS. Missing ACK triggers recycle after ten seconds. Failed registration or start destroys the handle. Epoch and handle filter callbacks. | Verify SDK event payloads, disconnects, TLS fault delivery, LWT, reconnect, pressure and task-join behavior. |
| P2-3 | Console separates requested demand, mixer, authorized output, signed PWM counts written and STBY command. An inhibit zeros authorized output even if a PWM register still holds duty. Escape latency ends at the software decision. | Measure pin levels, transport delay, stop time, current and actual wheel response with independent instrumentation. |
| P3-1 | Updated standalone D: workflow, serial stop, release sequence and isolation checklist. | Supervisor sign-off at every physical stage. |

Comms takes only the newest sensor sample from a single slot. Overwrites, generation
changes and age at least one 50 ms period discard samples. QoS 0 sensors and pings
use direct publishing without outbox storage. Socket writes can still take time.
Sensor age includes that delay. The event ring drops oldest on overflow. QoS 1
enqueue backs off above 8 KiB and status is retried. Client destruction can lose
in-flight events. Check input, output, telemetry drop and retry counters. Receipt,
PUBACK, software authorization and measured motion are separate observations.
The nominal 5 ms task period is no measured physical stop bound.

### Host evidence

Synthetic D: workspace, loopback-only Mosquitto, pinned stack as in 013B.2.
No physical board, production credentials or cloud activity. Native tests use
portable policy and injected failures, not an RTOS scheduler. All 43 passed,
including sustained queue load, startup failures, subscriptions, epoch, expiry,
inhibited output, provisioning and parity. Generated 1,655 parser cases (500 valid),
1,280 matching C++ messages and 49 thresholds with only the intended warm-up
difference. The nine-case host TLS matrix and compiled callback harness passed.
A valid supervised serial UTC sample lasts strictly less than one hour. Invalid
elapsed time or expiry cannot revive the clock. Reset and a new independently
verified sample are necessary. No unattended trust source is provided.

| Synthetic image | Static RAM / 327,680 | Flash / 1,966,080 |
| --- | ---: | ---: |
| esp32dev | 77,864 (23.8%) | 1,026,749 (52.2%) |
| production | 76,652 (23.4%) | 960,673 (48.9%) |

Final synthetic production ELF SHA-256
`4b66acdb9cc231fb394671737638dd741c25c28e4898b0474c30ca14f6b45013`.
Xtensa disassembly in `mbedtls_ssl_parse_certificate` at 401205f1 calls wrapper
400d6e84. Literal 400d0490 loads callback 400d6ed8 before the call at 400d6ecf
to verifier 4013668c. The callback calls trusted time at 400d6eea and gmtime_r
at 400d6f0e. Both fields (offsets 144 and 168) reach compare 40173d88 via
literal 400d0498. Conditional ORs at 400d6f64 and 400d6f7f preserve existing
errors and add FUTURE and EXPIRED. Recheck the actual deployment image.

The simulator suite passed 375 tests including five broker cases. All 182 ACL
checks passed. Node ran four command tests and Next.js passed type checking and
production build. The final Chromium and MQTT smoke passed 56/56, including
21/21 manual samples, TTL on browser loss, history and E-STOP. The isolated
reconnect test observed HTTP 503 while disconnected and no replay. Earlier
runs caught a stale ACL revision label, four falsely counted losses from
context rejection, a stop-to-mode grant race and a release request during
a missing echo. The latter was inhibited. A requested mode can still fail
to apply during a safety transition. Check robot status and obtain a fresh
frame before requesting release again. Never auto-retry a release.

The brain suite passed 468 tests including shared contract, logger, mixed historical
and current SQLite commands, synthetic import and the isolated bot integration.
The latter rejected a manual command carrying another boot identity at the same
sequence. FastAPI emitted a Starlette test-client deprecation warning. Simulator
and brain totals overlap in shared contract tests. No historical trial was run.
The local production archive rehearsal uses the existing archive selection and
`check-release.py` to load the schemas and initialize the designed circuit.
