#!/usr/bin/env python3
"""Per-unit factory provisioning for the ESP32-C6 care device.

Run inside the ESP-IDF environment (needs esptool/espefuse/espsecure and
esp_idf_nvs_partition_gen). Prints the plan and touches nothing unless asked:

  --virt              rehearse the eFuse burns on a virtual chip (file in --out)
  --port COMx         write the encrypted images to a real unit
  --i-mean-it         burn real eFuses (one way: keys, secure boot, JTAG off)

Order follows the host-generated-key flow: keys and secure boot digest first,
encrypted images next, the "lock" eFuses last.
"""
import argparse
import base64
import csv
import hashlib
import json
import os
import secrets
import subprocess
import sys
from pathlib import Path

IDF = Path(os.environ.get('IDF_PATH', 'C:/esp-build/esp-idf'))
sys.path[:0] = [str(IDF / 'tools/esp_prov'), str(IDF / 'tools/esp_prov/security'),
                str(IDF / 'components/partition_table')]

PROV_USER = 'wifiprov'
TABLE_OFFSET = 0xD000           # CONFIG_PARTITION_TABLE_OFFSET
HERE = Path(__file__).resolve().parent


def make_identity(serial, rng=secrets.token_bytes):
    """Unit key, QR setup password and the SRP6a salt/verifier the chip keeps."""
    from srp6a import generate_salt_and_verifier
    if not serial or not serial.isalnum() or len(serial) > 23:
        raise ValueError('serial must be 1-23 letters/digits')
    password = base64.b32encode(rng(10)).decode().rstrip('=')
    salt, verifier = generate_salt_and_verifier(PROV_USER, password, len_s=16)
    return {'serial': serial, 'key': rng(32), 'password': password,
            'salt': salt, 'verifier': verifier}


def nvs_csv(ident):
    """CSV for nvs_partition_gen, namespace "id" (read by identity.c)."""
    rows = [('key', 'type', 'encoding', 'value'), ('id', 'namespace', '', ''),
            ('serial', 'data', 'string', ident['serial']),
            ('key', 'data', 'hex2bin', ident['key'].hex()),
            ('salt', 'data', 'hex2bin', ident['salt'].hex()),
            ('verifier', 'data', 'hex2bin', ident['verifier'].hex())]
    return '\n'.join(','.join(r) for r in rows) + '\n'


def qr_payload(ident):
    """Same fields the Espressif provisioning apps read from a QR code."""
    return json.dumps({'ver': 'v1', 'name': 'CARE_' + ident['serial'][-6:],
                       'username': PROV_USER, 'pop': ident['password'],
                       'transport': 'ble'}, separators=(',', ':'))


def key_fingerprint(key):
    return hashlib.sha256(key).hexdigest()[:16]


def log_unit(path, ident, mac=''):
    """units.csv: one row per unit. The key itself is NOT here, only its fingerprint."""
    new = not Path(path).exists()
    with open(path, 'a', newline='') as f:
        w = csv.writer(f)
        if new:
            w.writerow(['serial', 'mac', 'key_fp', 'qr'])
        w.writerow([ident['serial'], mac, key_fingerprint(ident['key']), qr_payload(ident)])


def partition_offsets(csv_path=HERE.parent / 'firmware/partitions.csv'):
    import gen_esp32part as g
    g.offset_part_table = TABLE_OFFSET
    table = g.PartitionTable.from_csv(Path(csv_path).read_text())
    table.verify()
    return {p.name: p.offset for p in table}


def efuse_plan(chip, fe_key, sb_key):
    """espefuse argument lists, in burn order."""
    return [
        ['burn_key', 'BLOCK_KEY0', str(fe_key), 'XTS_AES_128_KEY'],          # read-protected by espefuse
        ['burn_key_digest', 'BLOCK_KEY1', str(sb_key), 'SECURE_BOOT_DIGEST0'],
        ['burn_efuse',
         'SPI_BOOT_CRYPT_CNT', '7',            # flash encryption on, release
         'SECURE_BOOT_EN', '1',
         'DIS_PAD_JTAG', '1', 'DIS_USB_JTAG', '1', 'SOFT_DIS_JTAG', '7',
         'DIS_DOWNLOAD_MANUAL_ENCRYPT', '1',
         'DIS_DIRECT_BOOT', '1',
         'ENABLE_SECURITY_DOWNLOAD', '1'],     # ROM loader can't read flash or eFuse keys any more
    ]


def run(cmd, really, quiet=False):
    print('  $', ' '.join(cmd))
    if really:
        subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL if quiet else None)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--serial', required=True)
    ap.add_argument('--chip', default='esp32c6')
    ap.add_argument('--build', type=Path, default=HERE.parent / 'firmware/build')
    ap.add_argument('--sb-key', type=Path, default=HERE.parent / 'firmware/secure_boot_signing_key.pem')
    ap.add_argument('--out', type=Path, default=Path('factory_out'))
    ap.add_argument('--port')
    ap.add_argument('--virt', action='store_true')
    ap.add_argument('--i-mean-it', action='store_true')
    ap.add_argument('--quiet', action='store_true')
    a = ap.parse_args(argv)

    py = sys.executable
    out = a.out / a.serial
    out.mkdir(parents=True, exist_ok=True)
    ident = make_identity(a.serial)
    off = partition_offsets()

    # identity NVS, encrypted with its own key block (id_keys)
    (out / 'identity.csv').write_text(nvs_csv(ident))
    subprocess.run([py, '-m', 'esp_idf_nvs_partition_gen', 'encrypt', str(out / 'identity.csv'),
                    'identity.bin', '0x3000', '--keygen', '--keyfile', 'id_keys.bin',
                    '--outdir', str(out)], check=True, stdout=subprocess.DEVNULL)
    (out / 'identity.csv').unlink()                       # holds the key in clear

    # per-unit flash encryption key, generated here, burned, then deleted
    fe_key = out / 'fe_key.bin'
    fe_key.write_bytes(secrets.token_bytes(32))

    images = [('bootloader', a.build / 'bootloader/bootloader.bin', 0x0),
              ('partition table', a.build / 'partition_table/partition-table.bin', TABLE_OFFSET),
              ('otadata', a.build / 'ota_data_initial.bin', off['otadata']),
              ('app', a.build / 'care_device.bin', off['ota_0']),
              ('id_keys', out / 'keys/id_keys.bin', off['id_keys'])]
    enc = []
    for name, src, addr in images:
        dst = out / (Path(src).stem + '.enc.bin')
        if Path(src).exists():
            subprocess.run([py, '-m', 'espsecure', 'encrypt_flash_data', '--aes_xts', '--keyfile', str(fe_key),
                            '--address', hex(addr), '--output', str(dst), str(src)], check=True,
                           stdout=subprocess.DEVNULL)
        enc.append((hex(addr), str(dst)))
    enc.append((hex(off['identity']), str(out / 'identity.bin')))   # NVS-encrypted, not flash-encrypted

    efuse = [py, '-m', 'espefuse', '--chip', a.chip, '--do-not-confirm']
    if a.virt:
        efuse += ['--virt', '--path-efuse-file', str(out / 'virt_efuse.bin')]
    elif a.port:
        efuse += ['--port', a.port]
    burn = a.virt or a.i_mean_it
    plan = efuse_plan(a.chip, fe_key, a.sb_key)

    print(f'unit {a.serial}  key_fp {key_fingerprint(ident["key"])}')
    print('1. keys + secure boot digest' + ('' if burn else '  (dry run)'))
    for step in plan[:2]:
        run(efuse + step, burn, a.quiet)
    print('2. encrypted images' + ('' if a.port else '  (dry run, no --port)'))
    run([py, '-m', 'esptool', '--chip', a.chip, '--port', a.port or 'PORT', 'write_flash', '--force']
        + [x for pair in enc for x in pair], bool(a.port), a.quiet)
    print('3. lock' + ('' if burn else '  (dry run)'))
    run(efuse + plan[2], burn, a.quiet)
    if burn:
        run(efuse + ['summary'], True, a.quiet)

    fe_key.unlink()
    log_unit(a.out / 'units.csv', ident)
    # the API needs each unit's key: hand this file to the backend import, then delete it
    with open(a.out / 'keys_for_api.jsonl', 'a') as f:
        f.write(json.dumps({'serial': a.serial, 'key': ident['key'].hex()}) + '\n')
    print(f'QR: {qr_payload(ident)}')


if __name__ == '__main__':
    main()
