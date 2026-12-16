# FlyBot on an Azure Ubuntu VM

Task 012B commissioned the [production release and recovery checks](../../docs/azure-commissioning.md)
on Ubuntu Server 24.04 LTS x86-64. The operator left the VM deallocated and external
MQTT blocked. Use this runbook for an approved restart, maintenance or repeat deployment.

**Existing revision 10 host** — follow the [coordinated upgrade](../../docs/release-readiness.md)
before any activation, resume or rollback. A pointer switch alone cannot migrate retained mode.

The brain uses the designed neural circuit and embeds the SQLite writer and the optional
Telegram poller. A separate FastAPI service reads SQLite on loopback. One Next.js process
proxies history and serves authenticated control and SSE through Caddy. Mosquitto serves
local peers on loopback and has a separate ESP32 TLS listener.

## Size and cost

| Starting size | Compute | Suggested persistent storage | Use |
| --- | --- | --- | --- |
| Minimum Standard_B2ls_v2 | 2 vCPU, 4 GiB RAM, 30% base CPU performance | 64 GiB managed Standard SSD OS disk | Initial designed-circuit demo. Stage builds while the control services are idle. |
| Recommended Standard_D4as_v5 | 4 vCPU, 16 GiB RAM, non-burstable | 64 GiB managed OS disk plus 64 GiB managed SSD for history and snapshots | Builds, sustained live control and evaluating the hybrid with headroom. |
| Budget middle option Standard_D2as_v5 | 2 vCPU, 8 GiB RAM, non-burstable | 64 GiB managed OS disk, optional separate data disk | One robot with builds scheduled outside operation. |

Capacity and disk allocations are starting estimates. B-series can throttle after CPU credits
run out. Monitor credit balance and brain tick/lag together on burstable VMs. Next.js builds use
parallel workers and their peak RAM depends on the toolchain. Keep builds away from live
control on small VMs, watch RSS and free space, and move to the larger size if builds exhaust
memory. Keep at least the active and prior build with their virtual environments.
[Azure Bsv2 sizes](https://learn.microsoft.com/azure/virtual-machines/sizes/general-purpose/bsv2-series) ·
[Azure Dasv5 sizes](https://learn.microsoft.com/azure/virtual-machines/sizes/general-purpose/dasv5-series)

The repository's measured hybrid benchmark ran on a Windows i7-8750H laptop. It measured
4.25 ms median and 5.72 ms p99 per 50 ms tick over 600 ticks, with a 58.9 MiB process peak
working set. This benchmark excludes broker latency, the logger, Next.js and Caddy.
Task 012B records [VM utilization and same-VM simulator results](../../docs/azure-commissioning.md#cloud-digital-twin).
Production IOPS, build peak memory and physical ESP32 latency remain unmeasured.
At 20 sensor messages/s the logger can see 1.73 million sensor rows per day before commands,
brain state or indexes. Monitor database size, disk free space and retention on real data.
The existing seven-day raw-data prune runs on brain startup. For long uptimes, schedule
operator-reviewed pruning using the existing logger CLI during a maintenance window.
[FlyWire benchmark](../../analysis/flywire/RUNTIME.md#runtime-verification)

## Portal and network preparation for a repeat deployment

1. In **Subscriptions**, confirm that the intended subscription is active, that you can
   create the resources, and that the region has quota for the selected VM family. In
   **Cost Management**, check actual credits, if any, and create alerts for a budget before
   committing. Estimate VM hours, OS/data disks, snapshots, Standard public IP and outbound
   transfer using the pricing calculator. Budget alerts notify. Review costs as resources
   accumulate. [Azure pricing calculator](https://azure.microsoft.com/pricing/calculator/) ·
   [Azure budgets](https://learn.microsoft.com/azure/cost-management-billing/costs/tutorial-acm-create-budgets)
2. Create a resource group for this deployment, then choose **Virtual machines → Create →
   Azure virtual machine**. Select the region, **Canonical Ubuntu Server 24.04 LTS (x64 Gen2)**,
   an approved available size, and a named administrator with **SSH public key** auth.
   Upload only an existing public key. Save and protect the private key locally. Use a
   managed, persistent OS disk. Select **None** for public inbound ports at creation.
   [Portal quickstart](https://learn.microsoft.com/azure/virtual-machines/linux/quick-create-portal) ·
   [Ubuntu Azure images](https://learn.microsoft.com/azure/virtual-machines/linux/create-upload-ubuntu)
3. Associate a **Standard static IPv4** with the NIC and an NSG with the NIC or subnet.
   Use it as the explicit outbound method for this single-VM design and confirm egress
   to apt, Node.js, package registries, ACME and Telegram, plus DNS and time sync.
   The commissioned dashboard used the Azure-provided DNS hostname. For custom hostnames,
   create DNS **A** records after provisioning is approved. Publish AAAA records only if
   IPv6 has been deliberately configured and tested.
   Use a broker hostname of at most 63 bytes for the firmware.
   [Public IP settings](https://learn.microsoft.com/azure/virtual-network/ip-services/virtual-network-public-ip-address) ·
   [Azure outbound access](https://learn.microsoft.com/azure/virtual-network/ip-services/default-outbound-access)
4. Initially allow only TCP 22 from the administrator's public IP (typically /32). Verify
   the VM's SSH host key using a trusted out-of-band source before accepting it on the client.
   Check key login in a second session before changing firewall or SSH settings. Keep
   password SSH disabled. Open web access after local checks and TLS setup. Treat external
   MQTT as a separate hardware commissioning step.

| Inbound | Listener | Allow from |
| --- | --- | --- |
| TCP 22 | SSH administration | Administrator IP or management CIDR |
| TCP 80 | Caddy redirect and ACME HTTP challenge | Internet if using public HTTPS |
| TCP 443 | Caddy HTTPS dashboard and SSE | Internet, or approved clients if the certificate challenge still works |
| TCP 8883 | Mosquitto TLS | Blocked externally on the commissioned VM. Only open for an approved hardware test and restrict to the authorized ESP32 network |
| None | 1883 on 127.0.0.1, 3000 on 127.0.0.1, 8000 on 127.0.0.1 | Host-local only |

No MQTT WebSocket listener is needed. The Caddy admin socket is local and access-controlled.
Mirror the NSG restrictions in Ubuntu UFW. Replace the example CIDRs and keep an SSH session open.

```bash
admin_cidr=192.0.2.10/32
sudo ufw default deny incoming
sudo ufw default allow outgoing
sudo ufw allow from "$admin_cidr" to any port 22 proto tcp
sudo ufw enable
sudo ufw status verbose

# Add web access after local configuration checks. Mirror the rules in the Azure NSG.
sudo ufw allow 80/tcp
sudo ufw allow 443/tcp
```

5. For the recommended VM, create and attach a managed SSD for /var/lib/flybot through
   the portal. Identify the **new empty** disk by its Azure LUN, lsblk and blkid before
   formatting. Mount by filesystem UUID, add the fstab entry before initializing application
   state, and verify findmnt and a rehearsal reboot. Avoid nofail for this data mount so a
   missing disk cannot silently start a new database. Add AssertPathIsMountPoint=/var/lib/flybot
   under [Unit] in the brain and history service drop-ins when using this layout. Keep
   /var/lib/mosquitto on the persistent OS disk in both layouts.
   [Attach and mount an Azure managed disk](https://learn.microsoft.com/azure/virtual-machines/linux/attach-disk-portal)
6. When idle, use **Stop** in the portal and check **Stopped (deallocated)**. A guest
   shutdown can leave the VM allocated and billable. Disks, snapshots and some networking
   resources can still incur charges. Copy and verify encrypted backups before deleting a
   dedicated resource group. Review retained disks, IPs, backups and external DNS separately.
   [Azure power states and billing](https://learn.microsoft.com/azure/virtual-machines/states-billing)

## Install prerequisites and create the layout

Use the Ubuntu Noble repositories for Python **3.12.x**, Mosquitto **2.0.x** and Caddy **2.x**
with the distribution's security updates. Pin Node to **24.24.0 LTS**, verified against the
published SHA256. Review security updates for the pinned Node patch before staging and update
the pin and checksum together if approved. The Python requirements are pinned in
brain/requirements.txt. Next.js is installed with npm ci and the committed lockfile. The release
builder requires binary Python wheels for Linux x86-64, including NumPy, PyYAML, rpds-py and
pydantic-core. The npm lock includes the GNU Linux x64 SWC binary. The build uses distro
glibc and SQLite. It does not require PlatformIO, Arduino, Playwright browsers, pygame,
the analysis venv or a C++ compiler for application runtime. Recheck Linux wheel availability
on the target before enabling the services.
[Node v24.24.0 release and checksum](https://nodejs.org/en/blog/release/v24.24.0)

The Windows broker launchers and password generator use Windows executable names, drive
paths and a local WebSocket listener. On Ubuntu use the distro units, mosquitto_passwd,
absolute Linux state paths and the separate broker configuration. Python's default MQTT
settings still come from the checkout's .env on Windows. The brain unit sets FLYBOT_ENV_FILE
to its loaded credential. The dashboard reads its own credential file, and release builds
come from tracked source plus Linux dependencies. Do not copy the Windows venv, node_modules,
.next or development Mosquitto database onto the VM.

On a fresh VM with web and MQTT still closed at the NSG, install prerequisites. Do not run
the stop step against an unrelated existing broker or web host.

```bash
sudo apt update
sudo apt install ca-certificates curl git openssl sqlite3 xz-utils ufw \
  python3.12 python3.12-venv mosquitto mosquitto-clients caddy
sudo systemctl stop caddy mosquitto
```

| Location | Owner and access |
| --- | --- |
| /opt/flybot/releases/<sha>, /opt/flybot/runtimes, /opt/flybot/current | Root-owned releases and runtime after staging; the unprivileged deployment operator builds each new release and its venv |
| /etc/flybot/{brain,dashboard}.env | Root, 0600; systemd passes read-only credentials only to the consuming unit |
| /etc/flybot/caddy.env | Root, 0600; hostname only |
| /var/lib/flybot/history | flybot-brain:flybot-data, 2750; brain writes the SQLite database and WAL files, history receives group read access |
| /var/lib/flybot/snapshots | flybot-brain, 0700; separate designed and optional hybrid subdirectories |
| /var/lib/mosquitto | Mosquitto, 0750 via systemd StateDirectory; contains the retained state |
| /etc/mosquitto/flybot | root:mosquitto, 0750; ACL, broker passwords and MQTT TLS key readable by Mosquitto |
| /var/lib/caddy, /run/caddy, /var/cache/flybot-dashboard | Caddy certificate state and private admin socket, plus a distinct writable Next cache |
| /var/lib/flybot/flywire | Optional authorized generated runtime, root-managed read-only for the brain |
| systemd journal, /var/backups/flybot | Journald for service logs and root-only backup staging |

Create the accounts, state directories and release roots after confirming the selected data
disk is mounted. Existing account names must belong to this deployment before reusing them.

```bash
for account in flybot-brain flybot-history flybot-dashboard; do
  id "$account" >/dev/null 2>&1 || sudo useradd --system --user-group --no-create-home --shell /usr/sbin/nologin "$account"
done
getent group flybot-data >/dev/null || sudo groupadd --system flybot-data
sudo install -d -m 0755 /opt/flybot /opt/flybot/releases /opt/flybot/runtimes /var/lib/flybot
sudo install -d -m 0750 /etc/flybot
sudo install -d -o flybot-brain -g flybot-data -m 2750 /var/lib/flybot/history
sudo install -d -o flybot-brain -g flybot-brain -m 0700 /var/lib/flybot/snapshots /var/lib/flybot/snapshots/designed
sudo install -d -g mosquitto -m 0750 /etc/mosquitto/flybot /etc/mosquitto/flybot/tls
sudo install -d -m 0700 /var/backups/flybot
```

## Configure credentials, broker and Caddy

Use a clean checkout of the signed release commit on the VM, acquired through authorized Git
or copied over verified SSH. The checkout excludes .env, broker state, TLS keys, neural
snapshots and experimental datasets. Use the commands below from its repository root.
For an existing target, compare the source and destination, back up the existing configuration
and deliberately merge any update. Leave application secrets out of account environment,
CLI arguments, journal entries and browser-side variables.

```bash
copy_once() {
  local source=$1 destination=$2
  shift 2
  if sudo test -e "$destination" || sudo test -L "$destination"; then
    printf 'Keeping existing %s; compare with %s before updating.\n' "$destination" "$source"
  else
    sudo install "$@" "$source" "$destination"
  fi
}
copy_once infra/azure/templates/brain.env.example /etc/flybot/brain.env -m 0600
copy_once infra/azure/templates/dashboard.env.example /etc/flybot/dashboard.env -m 0600
copy_once infra/azure/templates/caddy.env.example /etc/flybot/caddy.env -m 0600
copy_once infra/azure/mosquitto.conf /etc/mosquitto/flybot.conf -m 0644
copy_once infra/mosquitto/acl /etc/mosquitto/flybot/acl -g mosquitto -m 0640
sudo install -d -m 0755 /etc/systemd/system/{mosquitto,caddy}.service.d
copy_once infra/azure/systemd/mosquitto-flybot.conf /etc/systemd/system/mosquitto.service.d/50-flybot.conf -m 0644
copy_once infra/azure/systemd/caddy-flybot.conf /etc/systemd/system/caddy.service.d/50-flybot.conf -m 0644
for unit in flybot-brain flybot-history flybot-dashboard; do
  copy_once "infra/azure/systemd/$unit.service" "/etc/systemd/system/$unit.service" -m 0644
done
# On a new host, inspect and back up the package Caddyfile, then explicitly replace it once.
sudo diff -u /etc/caddy/Caddyfile infra/azure/Caddyfile || test "$?" = 1
copy_once /etc/caddy/Caddyfile /etc/caddy/Caddyfile.before-flybot -m 0644
sudo install -m 0644 infra/azure/Caddyfile /etc/caddy/Caddyfile
```

Build two Mosquitto password files using interactive mosquitto_passwd prompts. Choose
independent random values, for example 32 random bytes as hex in a protected password manager.
Initialize each file with -c exactly once. For later additions or changes omit -c. Reapply
ownership and permissions after edits. The local ACL can include the sim role, with a separate
local password, for authorized commissioning through a private tunnel or on the VM.
Never copy the old dashboard MQTT password. Staging starts with newly generated credentials.

```bash
add_mqtt_account_once() {
  local password_file=$1 account=$2
  if sudo test -f "$password_file"; then
    sudo grep -q "^$account:" "$password_file" || sudo mosquitto_passwd "$password_file" "$account"
  else
    sudo mosquitto_passwd -c "$password_file" "$account"
  fi
}
local_pw=/etc/mosquitto/flybot/passwd-local
esp32_pw=/etc/mosquitto/flybot/passwd-esp32
add_mqtt_account_once "$local_pw" brain
add_mqtt_account_once "$local_pw" dashboard
add_mqtt_account_once "$local_pw" bot
add_mqtt_account_once "$esp32_pw" esp32
sudo chown root:mosquitto "$local_pw" "$esp32_pw"
sudo chmod 0640 "$local_pw" "$esp32_pw"
sudoedit /etc/flybot/brain.env /etc/flybot/dashboard.env /etc/flybot/caddy.env
```

Enter the matching brain, dashboard and bot MQTT passwords locally. Set the hostname in
caddy.env and the exact external HTTPS origin in dashboard.env, with no trailing slash.
Choose an independent dashboard login password and signing secret. Generate a fresh
32-byte hex signing secret using openssl rand -hex 32 in a private session, or use a
password manager. Store it only in the protected dashboard.env. Plan to change the signing
secret whenever sessions must be invalidated. Stop all other Telegram pollers before adding
an optional token and authorized private chat to brain.env. The embedded poller uses
outbound HTTPS and its own broker role. Leave both Telegram settings unset until credentials
are available. Follow the [production handoff](../../docs/telegram-commissioning.md#production-handoff).

For rotation, stop the dashboard, change its account in passwd-local interactively, edit
dashboard.env with the same new value, and reapply the file protections. Reload Mosquitto
to load the updated password. A reload may leave existing authenticated MQTT connections
open. Restart Mosquitto after an orderly maintenance stop if old sessions must be invalidated,
then confirm the retained e-stop and check the new dashboard login and telemetry. The
password files for all other roles stay intact. Rotate session signing independently and
restart the single dashboard process to invalidate previous browser sessions. Transfer ESP32
credentials only to the authorized operator over verified SSH or a secure secret-sharing
channel. Keep the firmware's ignored secrets.h and setup portal credentials protected.

### TLS for the ESP32

Use a separate MQTT server certificate issued by a trusted CA for the broker hostname, with
a matching DNS SAN and serverAuth usage. The simplest controlled setup uses an offline private
MQTT CA whose public root is provisioned on the ESP32. Alternatively use an approved public
CA chain and provision its trust anchor. Keep the CA private key offline. Caddy independently
maintains public HTTPS on 80/443 and has no access to the MQTT key.

If using a private CA, generate the broker's server key and CSR on the VM. Send only the CSR
to the authorized offline signer over verified SSH. Sign a limited-lifetime server certificate
with the exact broker DNS SAN, key usage and extended key usage. Return only the signed leaf
and any intermediate certificates. Example for an approved offline root and the same hostname
on both machines:

```bash
# On the VM, within the protected MQTT TLS directory.
# Run in an administrative shell and replace the example DNS name before creating the CSR.
mqtt_host=mqtt.example.invalid
cd /etc/mosquitto/flybot/tls
umask 077
if [[ ! -e server.key && ! -e server.csr ]]; then
  openssl req -new -newkey rsa:2048 -noenc -keyout server.key -out server.csr \
    -subj "/CN=$mqtt_host" -addext "subjectAltName=DNS:$mqtt_host"
else
  printf 'Existing MQTT key or CSR kept. Use a new name for renewal.\n' >&2
fi

# On the offline signing machine, after verifying the CSR's key and hostname.
# One-time root creation if an approved offline root does not already exist.
umask 077
if [[ ! -e root-ca.key && ! -e root-ca.pem ]]; then
  openssl req -x509 -newkey rsa:3072 -sha256 -days 1825 \
    -subj '/CN=FlyBot MQTT Root' -keyout root-ca.key -out root-ca.pem \
    -addext 'basicConstraints=critical,CA:TRUE,pathlen:0' \
    -addext 'keyUsage=critical,keyCertSign,cRLSign'
fi

# Sign with the offline root. The private root key stays encrypted on the signing machine.
mqtt_host=mqtt.example.invalid
printf 'subjectAltName=DNS:%s\nbasicConstraints=critical,CA:FALSE\nkeyUsage=critical,digitalSignature,keyEncipherment\nextendedKeyUsage=serverAuth\n' \
  "$mqtt_host" > mqtt-ext.cnf
openssl x509 -req -in server.csr -CA root-ca.pem -CAkey root-ca.key -CAcreateserial \
  -sha256 -days 90 -extfile mqtt-ext.cnf -out server.pem
openssl verify -purpose sslserver -verify_hostname "$mqtt_host" -CAfile root-ca.pem server.pem
```

Install fullchain.pem with the leaf first and any issuing intermediates next. A leaf signed
directly by the trusted root needs just the leaf in fullchain.pem. Use root:mosquitto and 0640
for fullchain.pem and server.key under the restricted TLS directory. Update renewed files
atomically within that directory and reload Mosquitto after verifying hostname, dates,
key match and chain. Clients verify against the trust anchor. Mutual TLS is not required:
the external listener uses only the esp32 account with TLS-encrypted password authentication.
[Broker TLS settings](https://mosquitto.org/man/mosquitto-conf-5.html)

For a first install signed directly by the root, use the following from the VM after
verifying the returned certificate. Use a vetted concatenated chain file in place of
server.pem if the signer supplied intermediates.

```bash
sudo install -o root -g mosquitto -m 0640 server.pem /etc/mosquitto/flybot/tls/fullchain.pem
sudo chown root:mosquitto /etc/mosquitto/flybot/tls/server.key
sudo chmod 0640 /etc/mosquitto/flybot/tls/server.key
```

With the ESP32 disconnected from the motors, configure mqtts on 8883, the DNS broker name,
the esp32 account and its unique MQTT password. Compile the **public root PEM** into
SECRET_MQTT_CA_PEM in the ignored secrets.h. Saved portal settings override the embedded
hostname, port, TLS flag and credentials, but the trust root comes from the compiled
firmware. Provisioning or replacing that root requires a build and flash. Change the
example portal password and exit setup mode. NTP must set the clock before TLS can connect.
The current ESP-IDF 4.4 client sets cert_pem and leaves the skip-hostname-check flag false.
No firmware change was required by this audit. Before connecting motors, verify the actual
board rejects a wrong name and an untrusted chain and connects with a valid chain after NTP.
If it fails, investigate the configured DNS name, selected CA and chain, board time, and the
pinned MQTT/TLS transport before proposing a targeted firmware change.
[ESP-IDF 4.4 MQTT verification](https://docs.espressif.com/projects/esp-idf/en/release-v4.4/esp32/api-reference/protocols/mqtt.html)

## Stage, activate and verify a release

Set release_sha to the full reviewed signed SHA. Check repository authorization and SSH
signature trust using the team's signer configuration. Serve one Next.js process for
session state and command ordering. Build secrets remain in /etc/flybot and the systemd
credentials directory. The application is not run as the administrator.

### Rehearse packaging before provisioning

Use the staging scripts from the selected release's checkout. In a fresh scratch
directory, extract the same allowlisted archive used by the production builder.
The archive ships the contract Markdown and JSON Schemas alongside both consumers,
and includes the designed circuit data. The optional FlyWire YAML is included to
support a separately approved deployment of its generated runtime.
Broker ACL installation, systemd unit installation and operator scripts use the
verified checkout. The release carries the broker readiness helper used by systemd.

```bash
# Use a fresh, existing scratch directory on the permitted development volume.
set -o pipefail
bash infra/azure/archive-release.sh "$release_sha" | tar -xf - -C "$scratch_release"
cd "$scratch_release"
python3.12 -m venv .venv
.venv/bin/python -IB -m pip install --only-binary=:all: -r brain/requirements.txt
.venv/bin/python -IB infra/azure/check-release.py
cd dashboard
unset NODE_PATH NODE_OPTIONS
export NEXT_TELEMETRY_DISABLED=1
npm ci
npm run typecheck
npm run build
```

On Windows, use Git Bash for the archive command and the scratch venv's
`.venv/Scripts/python.exe` in place of `.venv/bin/python`. Create the venv with
the existing Python 3.12 interpreter. Use fresh dependencies, keep caches on D:,
and leave the development checkout's environment files outside the scratch release.
The checker runs in Python isolated mode, loads every schema and initializes the
designed controller from files in the extracted release. Dashboard typechecking
and build cover its direct JSON imports.

### Stage and activate on Ubuntu

```bash
git verify-commit "$release_sha"
bash infra/azure/install-node.sh
bash infra/azure/stage-release.sh "$release_sha"
sudo systemctl daemon-reload
sudo systemctl cat mosquitto caddy flybot-brain flybot-history flybot-dashboard
# Install the certificate and key and finish the credentials before starting Mosquitto.
sudo systemctl enable --now mosquitto
sudo bash infra/azure/activate-release.sh "$release_sha"
# Verify after the active release path exists.
sudo systemd-analyze verify /etc/systemd/system/flybot-{brain,history,dashboard}.service
# Use the real dashboard name from caddy.env.
sudo -u caddy env FLYBOT_DASHBOARD_HOST="$dashboard_host" \
  caddy validate --config /etc/caddy/Caddyfile --adapter caddyfile
sudo systemctl enable flybot-brain flybot-history flybot-dashboard
sudo systemctl enable --now caddy
bash infra/azure/health.sh
```

The activation script stops release consumers, lets the brain save its snapshot,
atomically switches current and restarts application services. Mosquitto remains running
during an application switch. A failed staging build leaves a separate directory and never
switches the active release. Investigate it before removing the specific failed staging
directory or stage a new commit. Any infrastructure config changes are installed separately
with a reviewed diff and backup.

Confirm that the Caddy hostname and origin agree, Caddy can obtain and renew its certificate,
the browser receives a Secure session cookie, and the dashboard EventSource receives live
updates after login and reconnect. Caddy supplies forwarded host, protocol and client
headers and flushes text/event-stream without adding proxy buffers. The FastAPI endpoint
is served only on loopback and the public history path requires dashboard authentication.
Do not add a public reverse proxy route to FastAPI.
[Caddy reverse proxy and SSE](https://caddyserver.com/docs/caddyfile/directives/reverse_proxy) ·
[Caddy automatic HTTPS](https://caddyserver.com/docs/automatic-https)

```bash
# From an authorized external client with the public MQTT trust root.
openssl s_client -connect "$mqtt_host:8883" -servername "$mqtt_host" \
  -CAfile root-ca.pem -verify_hostname "$mqtt_host" -verify_return_error </dev/null
curl --fail --head "https://$dashboard_host/"
sudo journalctl -u mosquitto -u flybot-brain -u flybot-history -u flybot-dashboard -u caddy -n 120 --no-pager
df -h /var/lib/flybot /var/lib/mosquitto /opt/flybot
```

Record authenticated live messages and history through the dashboard, and check that 1883,
3000, 8000 and any WebSocket port are unreachable from outside. Keep the ESP32's motors
disabled while validating TLS, fallback and retained e-stop across broker, brain and VM
restarts. Verify broker retention with the latest topic value read from a fresh authorized
subscriber and confirm it at the edge. Leaving the broker disconnected can trigger edge
watchdog fallback. Use hardware motor isolation during maintenance and keep an operator
in control of any subsequent resume. The unit files and release procedure never publish
mode changes or delete retained state.

The brain waits for an authenticated loopback CONNACK, then reconnects on broker loss.
The dashboard can keep serving history while MQTT reconnects. The read service needs
SQLite access to the committed database and the live WAL/SHM files in WAL mode. Check them
as flybot-history when commissioning group permissions. If the writer is absent while the
sidecars must be recreated, history can be unavailable until the writer returns. Keep those
permissions read-only and leave the history endpoint private. Service journals, dashboard
freshness/lag and the health endpoint show different kinds of failure.

## Backup, recovery and rollback

Make an online SQLite backup using the SQLite backup operation, which includes committed WAL
content. Avoid copying a live database file by itself. For a coordinated backup, isolate the
robot, then stop dashboard, history and brain, wait for the snapshot save, and stop Mosquitto
cleanly to flush retained state. Save the verified SHA, disk and package versions, the SQLite
backup, neural snapshots and broker database. Store approved configuration and private
credentials in a separate encrypted backup. Keep the offline MQTT CA key separate from
the VM and its backups. Archive before package changes and retain an encrypted copy off
the VM. A managed disk snapshot with no application quiesce is at most crash-consistent.

```bash
backup=$(sudo mktemp -d /var/backups/flybot/flybot.XXXXXXXX)
sudo test -s /var/lib/flybot/history/flybot.sqlite3
sudo sqlite3 -readonly /var/lib/flybot/history/flybot.sqlite3 ".backup '$backup/history.sqlite3'"
sudo sqlite3 -readonly "$backup/history.sqlite3" 'PRAGMA quick_check;'
readlink /opt/flybot/current | sudo tee "$backup/release" >/dev/null

# For a coordinated backup, do the service stop above before copying these files.
sudo cp -a /var/lib/flybot/snapshots /var/lib/mosquitto/mosquitto.db "$backup/"
sudo chmod 0700 "$backup"
```

For ordinary rollback, isolate the hardware and activate the previous staged SHA with
activate-release.sh, then run health and acceptance checks again. It keeps the same database,
snapshots and broker state. Check database and snapshot compatibility before selecting an older
application. Never restore an incompatible schema or snapshot over active writers.

For recovery, keep hardware isolated and relevant services stopped. Verify SQLite quick_check,
backup provenance and release fingerprints. Move the existing database and any -wal and
-shm sidecars to a newly named, root-only quarantine directory on the same filesystem
before installing a verified database copy as flybot-brain:flybot-data, 0640. For snapshot
or broker recovery, preserve current files in quarantine and restore only the verified
versions, owned by flybot-brain or mosquitto respectively. Restore broker persistence only
with Mosquitto stopped and a compatible broker version. A historical broker backup can
contain an old mode, including auto. Check the recovered retained mode with the motors
isolated before any robot is allowed back on the broker. Restore secrets and certificate files
with the original restrictive permissions, and validate Caddy and MQTT TLS before opening
access. Restart the broker first, then the application and Caddy, and repeat the health,
authenticated telemetry and retention checks.

| Symptom | Check |
| --- | --- |
| MQTT refuses the brain or dashboard | Check the matching local account and password file, ACL, credential file permissions and journal. |
| ESP32 TLS never connects | Check NTP, DNS SAN, CA trust and saved portal values, then inspect the local TLS handshake. |
| HTTPS certificate fails | Check DNS, ACME reachability, NSG/UFW, host clock and caddy journal. |
| Login works but controls return 403 | Check exact DASHBOARD_ORIGIN, scheme and forwarded headers, then sign in again. |
| FastAPI errors or stale history | Check loopback service, logger activity, group traversal, SQLite WAL sidecars and disk space. |
| Slow control or failed build | Check load, B-series credits, available RAM, disk and brain tick/lag before operating. |

## Optional FlyWire hybrid

Deploy the designed neural controller first. Enable the hybrid only after separate approval,
authorized pinned-source regeneration and verification. Provision the generated runtime under
/var/lib/flybot/flywire/runtime-783, owned by root and readable by the brain account. Derive
a protected /etc/flybot/brain-hybrid.yaml from this release's brain/config/flywire.yaml.
Change only neural.circuit to the generated directory and persistence.dir to a separate
/var/lib/flybot/snapshots/flywire-783 directory. Use a systemd brain drop-in to replace
ExecStart with that config. Run the existing runtime verifier, confirm hashes and provenance,
and benchmark on the VM before enabling it. Do not accept hybrid snapshots in the designed
directory. The frozen comparative package, circuit policy and results are separate.
[FlyWire runtime, provenance and verification](../../analysis/flywire/RUNTIME.md)

## Resume the commissioned VM

After a separately authorized startup, keep the robot disconnected and TCP 8883 blocked.
Check the active release, all five systemd units, public HTTPS and authentication, and
historical sensor records. Read the retained mode from a fresh authorized subscriber and
confirm the original e-stop before allowing hardware connectivity. Recovery after a broker
restart was observed in Task 012B. Automatic startup after Azure deallocation is still open.
Follow the [Task 013 safety gates](../../docs/azure-commissioning.md#task-013-handoff) before
opening external MQTT or energizing the motors.
