# ESP32-C6 care device: secure firmware, factory provisioning, hub queue, fall logic

The building blocks for a small family of home-care devices: radar sensors on a
XIAO ESP32-C6, a LoRa help button on Meshtastic, a Linux hub (RK3576 class) and
an edge camera with a pose model. Each piece is the part that is easy to get
wrong and expensive to fix after 300 units have shipped.

## Status

| Part | Where it has run |
|---|---|
| `firmware/` (ESP-IDF 5.3.1) | **Compiles** with zero warnings, Secure Boot v2 signing on. Built for **ESP32-S3** because the ESP32-C6 toolchain isn't installed on this machine yet; the code has no S3-specific parts. **Not run on a C6.** |
| Status ring logic, OTA self-test verdict (C) | Host tests pass (`-Wall -Wextra -Wconversion -Werror`) |
| `tools/factory_provision.py` | Host tests pass, including a full run against a **virtual** ESP32-C6 eFuse block (espefuse `--virt`). Never run on a real chip. |
| `hub/` (Python 3, stdlib only) | Host tests pass: power-cut / kill -9, network drop, duplicate packets, local HTTP API |
| `vision/fall_logic.py` | Host tests pass on synthetic pose sequences. Real accuracy has to be measured on the camera's own pose output in real rooms. |

## Firmware

**Keys stay on the chip.** Each unit gets its own 32-byte API key at the factory.
It sits in an `identity` NVS partition that is NVS-encrypted; the NVS key sits in
`id_keys`, which is flash-encrypted with a per-chip XTS-AES key burned into a
read-protected eFuse. The device signs each request with HMAC-SHA256 over
timestamp, path and body (`api.c`), so the key itself never goes over the air.

**Debug port closed.** The release config (`sdkconfig.release`) and the factory
script disable pad JTAG and USB-JTAG, turn off manual encryption in download mode,
and leave the ROM loader only in *secure download mode*, which can't read flash
or eFuse keys. USB serial stays for the factory test.

**Signed OTA with rollback.** Secure Boot v2 (RSA-3072) checks the bootloader and
every app, including an OTA image before its slot is marked bootable. Anti-rollback
refuses a lower `secure_version`. A new image boots in `PENDING_VERIFY` and must
reach the API with a valid signature (`selftest.h`):

| API answer to the first signed call | Result |
|---|---|
| 2xx | keep the image |
| 400 / 401 / 403 (our key or request is broken) | roll back now |
| no network, 5xx, 429 ... | keep trying; a reset before the verdict also rolls back |

**Wi-Fi set-up: BLE, not a set-up access point.** Provisioning uses ESP-IDF's
`wifi_provisioning` over BLE with security 2 (SRP6a + AES-GCM). The phone stays on
its own network, and there is no open access point to find. The factory stores only
the SRP salt and verifier; the set-up password is printed on the QR plate, never
in the firmware. The app also writes the home link token through a `link` endpoint
in the same encrypted session.

**Status ring.** `halo.c`: amber while an alert is open (also when offline: the
alert is queued), green once a carer picks it up, grey after 30 s without Wi-Fi,
blue otherwise. Stale acks for an older alert are ignored. WS2812 driven by RMT.

## Factory provisioning

`tools/factory_provision.py --serial CD000123` prints the plan and touches nothing.
`--virt` rehearses every eFuse burn on a virtual chip, `--port` writes images,
`--i-mean-it` burns real eFuses. Per unit:

1. new API key, set-up password, SRP salt/verifier; NVS image encrypted with its own key
2. new flash-encryption key, burned with the secure boot key digest
3. bootloader, partition table, app and `id_keys` encrypted on the host, then written
4. lock: flash encryption release, secure boot, JTAG off, secure download mode
5. `units.csv` gets serial, key fingerprint and QR payload. The keys go to a
   separate file for the API import, and the flash key is deleted.

## Hub

* `eventq.py`: SQLite in WAL mode with `synchronous=FULL`. Every event is stored
  before it is sent, delivered at least once in order, and carries an
  `Idempotency-Key` so the API drops repeats.
* `uplink.py`: drains the queue with backoff (2 s doubling to 5 min, with jitter).
  A rejected event (4xx) is set aside so it can't block the alarms behind it.
* `bridge.py`: `mosquitto_sub` → Meshtastic JSON packets. "HELP" from a Tag
  becomes a help event with its last position; a packet heard by two gateways is
  queued once.
* `systemd/`: both services `Restart=always`, read-only filesystem except the queue.

**Hub image (RK3576).** Plan: Armbian build framework (or the vendor Debian if the
board support is better there), read-only root with an overlay, a separate
writable `/var/lib/care` for the queue, mosquitto plus these two services, and
the platform team's app on top. On the board I would check: boot time to
"queue accepting", that the queue survives pulling the power during writes, the
LoRa gateway's packet loss at range, Wi-Fi/Ethernet failover, and the OTA path
for the image itself.

## Fall logic

Works on the camera's pose model output (17 COCO keypoints per frame), so no video
leaves the device. It looks for a fast downward drop of the hip centre (in torso
lengths per second, so distance from the camera doesn't matter), then the torso
tipping past 60° within 1.5 s, then still down after 4 s. Tested: fall, fall far
from the camera, fall then getting straight up, two falls, lost frames; and
sitting down, bending over, lying down slowly, dropping into a chair then leaning
back. Every threshold is a constructor argument, to be tuned on the real camera,
mounting height and rooms.

## Build and test

```
make test IDF_PY=<ESP-IDF python>      # C + Python host tests
cd firmware && idf.py set-target esp32c6 build
```

Building signed firmware needs `firmware/secure_boot_signing_key.pem` (not in git;
`espsecure.py generate_signing_key --version 2 --scheme rsa3072`).

## Check on hardware

* The C6 build itself, and the bootloader size with secure boot on (partition table moved to 0xD000 for room).
* eFuse names and order against `espefuse summary` on a real C6, before the first real burn.
* `esptool write_flash` in secure download mode (no stub) on the factory line.
* Meshtastic JSON field names on the firmware version actually used on the Tags.
* Fall thresholds on real pose output.

## License

MIT
