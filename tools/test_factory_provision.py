import contextlib
import csv
import hashlib
import importlib.util
import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import factory_provision as fp  # noqa: E402

HAVE_IDF_TOOLS = all(importlib.util.find_spec(m) for m in ('espefuse', 'espsecure', 'esp_idf_nvs_partition_gen'))


class Identity(unittest.TestCase):
    def test_fields(self):
        a = fp.make_identity('CD000123')
        self.assertEqual(len(a['key']), 32)
        self.assertEqual(len(a['salt']), 16)
        self.assertEqual(len(a['verifier']), 384)          # 3072-bit group
        self.assertEqual(len(a['password']), 16)
        b = fp.make_identity('CD000124')
        self.assertNotEqual(a['key'], b['key'])
        self.assertNotEqual(a['password'], b['password'])

    def test_verifier_matches_srp6a(self):
        import srp6a
        a = fp.make_identity('CD000123')
        N, g = srp6a.get_ng(srp6a.NG_3072)
        x = srp6a.calculate_x(hashlib.sha512, a['salt'], fp.PROV_USER, a['password'])
        self.assertEqual(int.from_bytes(a['verifier'], 'big'), pow(g, x, N))

    def test_bad_serial(self):
        for s in ('', 'CD-0001', 'X' * 24, 'CD 1'):
            with self.assertRaises(ValueError):
                fp.make_identity(s)

    def test_nvs_csv_round_trip(self):
        a = fp.make_identity('CD000123')
        rows = list(csv.reader(io.StringIO(fp.nvs_csv(a))))
        self.assertEqual(rows[0], ['key', 'type', 'encoding', 'value'])
        self.assertEqual(rows[1], ['id', 'namespace', '', ''])
        got = {r[0]: r[3] for r in rows[2:]}
        enc = {r[0]: r[2] for r in rows[2:]}
        self.assertEqual(enc, {'serial': 'string', 'key': 'hex2bin', 'salt': 'hex2bin', 'verifier': 'hex2bin'})
        self.assertEqual(got['serial'], 'CD000123')
        self.assertEqual(bytes.fromhex(got['key']), a['key'])
        self.assertEqual(bytes.fromhex(got['salt']), a['salt'])
        self.assertEqual(bytes.fromhex(got['verifier']), a['verifier'])

    def test_qr(self):
        a = fp.make_identity('CD000123')
        q = json.loads(fp.qr_payload(a))
        self.assertEqual(q, {'ver': 'v1', 'name': 'CARE_000123', 'username': 'wifiprov',
                             'pop': a['password'], 'transport': 'ble'})

    def test_log_has_fingerprint_not_key(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / 'units.csv'
            a, b = fp.make_identity('CD1'), fp.make_identity('CD2')
            fp.log_unit(p, a)
            fp.log_unit(p, b)
            text = p.read_text()
            rows = list(csv.reader(io.StringIO(text)))
            self.assertEqual(rows[0], ['serial', 'mac', 'key_fp', 'qr'])
            self.assertEqual(len(rows), 3)
            self.assertEqual(rows[1][2], hashlib.sha256(a['key']).hexdigest()[:16])
            self.assertNotIn(a['key'].hex(), text)
            self.assertNotIn(b['key'].hex(), text)


class Layout(unittest.TestCase):
    def test_offsets(self):
        off = fp.partition_offsets()
        self.assertEqual(off['identity'], 0x18000)
        self.assertEqual(off['id_keys'], 0x1B000)
        self.assertEqual(off['ota_0'], 0x20000)
        self.assertEqual(off['ota_1'], 0x200000)
        self.assertLessEqual(off['ota_1'] + 0x1E0000, 0x400000)


@unittest.skipUnless(HAVE_IDF_TOOLS, 'run inside the ESP-IDF python env')
class VirtualChip(unittest.TestCase):
    """Whole flow against a virtual ESP32-C6 eFuse block: nothing real is burned."""

    def test_rehearsal(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            pem = d / 'sb.pem'
            subprocess.run([sys.executable, '-m', 'espsecure', 'generate_signing_key', '--version', '2',
                            '--scheme', 'rsa3072', str(pem)], check=True, capture_output=True)
            with contextlib.redirect_stdout(io.StringIO()):
                fp.main(['--serial', 'CD000777', '--out', str(d / 'out'), '--virt', '--quiet',
                         '--sb-key', str(pem), '--build', str(d / 'nobuild')])
            unit = d / 'out/CD000777'
            self.assertFalse((unit / 'fe_key.bin').exists())       # flash key not left on disk
            self.assertFalse((unit / 'identity.csv').exists())
            self.assertEqual((unit / 'identity.bin').stat().st_size, 0x3000)
            self.assertTrue((unit / 'keys/id_keys.bin').exists())

            r = subprocess.run([sys.executable, '-m', 'espefuse', '--chip', 'esp32c6', '--virt',
                                '--path-efuse-file', str(unit / 'virt_efuse.bin'), 'summary',
                                '--format', 'json'], check=True, capture_output=True, text=True)
            e = json.loads(r.stdout[r.stdout.index('{'):])
            val = lambda k: e[k]['value']  # noqa: E731
            self.assertEqual(e['SPI_BOOT_CRYPT_CNT']['raw_value'], '0x7')    # 3 bits: can't be turned off
            self.assertTrue(val('SECURE_BOOT_EN'))
            self.assertTrue(val('DIS_PAD_JTAG'))
            self.assertTrue(val('DIS_USB_JTAG'))
            self.assertTrue(val('ENABLE_SECURITY_DOWNLOAD'))
            self.assertTrue(val('DIS_DOWNLOAD_MANUAL_ENCRYPT'))
            self.assertIn('XTS_AES_128_KEY', str(val('KEY_PURPOSE_0')))
            self.assertIn('SECURE_BOOT_DIGEST0', str(val('KEY_PURPOSE_1')))
            self.assertFalse(e['BLOCK_KEY0']['readable'])       # flash key can't be read back

            keys = [json.loads(line) for line in (d / 'out/keys_for_api.jsonl').read_text().splitlines()]
            units = list(csv.reader(io.StringIO((d / 'out/units.csv').read_text())))
            self.assertEqual(keys[0]['serial'], 'CD000777')
            self.assertEqual(units[1][2], hashlib.sha256(bytes.fromhex(keys[0]['key'])).hexdigest()[:16])


if __name__ == '__main__':
    unittest.main()
