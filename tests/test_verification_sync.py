"""Offline serial console fixtures. No instance, service or live ledger access."""
import base64
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zlib

from tools import verification_sync as sync


def packet(row, name='INSTITUTE_CHECK'):
    raw = json.dumps(row, separators=(',', ':')).encode()
    return f'{name} {sync.digest(raw)} {base64.b64encode(zlib.compress(raw)).decode()}'


def check(at, ok=6):
    return packet(dict(at=at, ok=ok, total=6, checked=0))


def verifier(at, **kwargs):
    row = dict(at=at, cpus=30, manifest=sync.MANIFEST, release=sync.RELEASE, new_release=False,
               results={key: dict(start=101, end=102, state='verified', digest='a'*64)
                        for key in sync.FILES})
    row.update(kwargs)
    return 'INSTITUTE_V1 ' + json.dumps(row)


def cache(at):
    return {name: dict(at=at, failures=0, last_ok=at, rows=[]) for name in sync.watch.SOURCES}


class SerialTest(unittest.TestCase):
    def test_verifier_interrupts_compressed_frame(self):
        for message, name in ((check(170), 'INSTITUTE_CHECK'), (packet(cache(170), 'INSTITUTE_FEED'), 'INSTITUTE_FEED')):
            for offset in (0, 5, message.index(' '), message.index(' ')+1, message.rindex(' '),
                           message.rindex(' ')+1, len(message)-5, len(message)):
                with self.subTest(name=name, offset=offset):
                    text = message[:offset] + verifier(180) + '\r\n' + message[offset:]
                    rows = sync.records(text, 100, 200)
                    self.assertEqual(rows['INSTITUTE_V1']['at'], 180)
                    self.assertEqual(rows[name], sync.last(message, name))

    def test_verifier_newline_before_noise(self):
        rows = sync.records(check(170) + verifier(180) + '\nboot', 100, 200)
        self.assertEqual(rows['INSTITUTE_CHECK']['at'], 170)
        self.assertEqual(rows['INSTITUTE_V1']['at'], 180)

    def test_lost_label_multiple_frames_and_out_of_order(self):
        text = 'boot ' + check(170, 4).split(' ', 1)[1] + check(160) + '\n' + verifier(180) + verifier(140)
        rows = sync.records(text, 100, 200)
        self.assertEqual(rows['INSTITUTE_CHECK']['ok'], 4)
        self.assertEqual(rows['INSTITUTE_V1']['at'], 180)

    def test_invalid_new_frame_does_not_hide_valid_row(self):
        malformed = cache(191)
        malformed[sync.watch.ARXIV]['rows'] = [{}]
        text = '\n'.join([verifier(180), check(170, 5), packet(cache(160), 'INSTITUTE_FEED'),
                          verifier(190, results=[]), verifier(191, manifest='unknown'),
                          verifier(192, results={key: {} for key in sync.FILES}),
                          verifier(193, cpus=30.0), verifier(210), check(99), check(206),
                          check(192, True), check(194, 7), packet({'at': 195}),
                          packet(malformed, 'INSTITUTE_FEED'), packet(cache(220), 'INSTITUTE_FEED')])
        rows = sync.records(text, 100, 200)
        self.assertEqual(rows['INSTITUTE_V1']['at'], 180)
        self.assertEqual(rows['INSTITUTE_CHECK']['at'], 170)
        self.assertEqual(rows['INSTITUTE_FEED'], cache(160))

    def test_corruption_never_counts_as_a_receipt(self):
        label, sha, payload = check(170).split()
        for body in (f"{'0'*64} {payload}", f'{sha} {payload[:-5]}', f'{sha} {payload[:8]}!{payload[9:]}',
                     f"{sha} {base64.b64encode(base64.b64decode(payload) + b'x').decode()}",
                     packet(dict(at=170, ok=6, total=6, checked=float('nan')))):
            self.assertFalse(sync.records(f'{label} {body}', 100, 200))
        self.assertFalse(sync.records(verifier(180).split(' ', 1)[1], 100, 200))
        self.assertFalse(sync.records(check(170) + '!', 100, 200))
        self.assertFalse(sync.records(check(170).replace('CHECK', 'FEED'), 100, 200))
        self.assertFalse(sync.records(packet(cache(170)), 100, 200))

    def test_independent_clocks_and_expiry_across_syncs(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            key = 'b'*64
            folder = root/key
            folder.mkdir()
            pointer = root/'pointer.json'
            sync.funding.save(pointer, key)
            job = dict(started=100, expires=900)
            with patch.multiple(sync, ROOT=root, POINTER=pointer):
                def merge(text, now=200):
                    return sync.merge(folder, job, sync.records(text, 100, now), now)

                merge(verifier(170) + '\n' + check(180))
                self.assertEqual(merge(verifier(190))['feed_at'], 180)
                self.assertEqual(merge(verifier(160) + '\n' + check(150, 2))['at'], 190)
                self.assertEqual(sync.funding.read(folder/'rollup.json')['at'], 190)
                self.assertEqual(sync.display(460)['feeds'], 6)
                self.assertIsNone(sync.display(461)['feeds'])
                self.assertTrue(sync.display(461)['live'])
                merge(check(480, 0), 480)
                self.assertFalse(sync.display(480)['live'])
                self.assertEqual(sync.display(480)['feeds'], 0)
                self.assertEqual(merge('boot', 490)['feed_at'], 480)
                self.assertIsNone(sync.display(900)['feeds'])

    def test_older_cache_does_not_replace_newer_catalogue(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(sync.reference_desk, 'snapshot', return_value={}) as snapshot:
            output = Path(tmp)/'discovery.json'
            with patch.object(sync.watch, 'OUTPUT', output):
                sync.collect(cache(180), 100, 200)
                sync.collect(cache(140), 100, 200)
                self.assertEqual(sync.funding.read(output)['at'], 180)
                snapshot.assert_called_once()

    def test_newer_legacy_frame_cannot_replace_local_index(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp)/'discovery.json'
            local = dict(at=140, origin="local", items=[])
            sync.funding.save(output, local)
            with patch.object(sync.watch, "OUTPUT", output):
                sync.collect(cache(180), 100, 200)
            self.assertEqual(sync.funding.read(output), local)
            self.assertFalse(output.with_name("references.json").exists())
