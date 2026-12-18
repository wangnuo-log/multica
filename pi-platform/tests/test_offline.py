import hashlib
from io import BytesIO
import json
from pathlib import Path
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import offline


class OfflineTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.tag = 'pi-release/test:1'
        self.config = json.dumps({'rootfs': {'diff_ids': [self.digest(b'layer')]}}).encode()
        self.image = self.digest(self.config)
        (self.root / 'stack.ids').write_text(self.tag + ' ' + self.image)
        (self.root / 'images.json').write_text(json.dumps({'services': {'test': {'image': self.tag}}}))
        services = patch.object(offline, 'SERVICES', ('test',))
        services.start()
        self.addCleanup(services.stop)

    @staticmethod
    def digest(data):
        return 'sha256:' + hashlib.sha256(data).hexdigest()

    def pack(self, layer=b'layer', tag=None):
        manifest = [{'RepoTags': [tag or self.tag], 'Config': 'config', 'Layers': ['layer']}]
        with tarfile.open(self.root / 'test.tar', 'w') as tar:
            for path, data in [('config', self.config), ('manifest.json', json.dumps(manifest).encode()),
                               ('layer', layer)]:
                info = tarfile.TarInfo(path)
                info.size = len(data)
                tar.addfile(info, BytesIO(data))

    def test_valid(self):
        self.pack()
        self.assertEqual(offline.check_images(self.root), {self.tag: self.image})

    def test_corrupted_layer(self):
        self.pack(layer=b'corrupt')
        with self.assertRaisesRegex(ValueError, 'Layer mismatch'):
            offline.check_images(self.root)

    def test_wrong_version(self):
        self.pack(tag='pi-release/test:2')
        with self.assertRaisesRegex(ValueError, 'Wrong tag'):
            offline.check_images(self.root)

    def test_missing_service(self):
        (self.root / 'images.json').write_text('{"services":{}}')
        with self.assertRaisesRegex(ValueError, 'inventory'):
            offline.check_images(self.root)
