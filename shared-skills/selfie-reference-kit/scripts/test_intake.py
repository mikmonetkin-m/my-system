"""Offline checks of photo intake; uses synthetic fixtures, never personal photos."""
import hashlib
import io
import json
from pathlib import Path
import tempfile
import threading
import time
import unittest
import zipfile

from PIL import Image
from intake import prepare, wait_for_zip


def jpeg(color='red', orientation=None):
    image = Image.new('RGB', (80, 120), color)
    output = io.BytesIO()
    exif = Image.Exif()
    if orientation is not None:
        exif[274] = orientation
    image.save(output, format='JPEG', exif=exif)
    return output.getvalue()


class IntakeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.inputs = self.root / 'inputs'
        self.inputs.mkdir()
        self.out = self.root / 'result'

    def test_duplicates_orientation_originals_and_preview(self):
        data = jpeg(orientation=6)
        (self.inputs / 'a.jpg').write_bytes(data)
        (self.inputs / 'copy.jpg').write_bytes(data)
        result = prepare([self.inputs], self.out)
        self.assertEqual(result['counts'], {'images': 1, 'duplicates': 1, 'errors': 0})
        item = result['images'][0]
        self.assertEqual((item['width'], item['height']), (120, 80))
        self.assertEqual((self.out / item['original']).read_bytes(), data)
        self.assertEqual(item['sha256'], hashlib.sha256(data).hexdigest())
        self.assertIsNone(item['visual_review'])
        with Image.open(self.out / result['preview']) as preview:
            preview.verify()

    def test_zip_preserves_nested_files_rejects_traversal_and_reports_corruption(self):
        archive = self.root / 'photos.zip'
        with zipfile.ZipFile(archive, 'w') as z:
            z.writestr('nested/person.jpg', jpeg())
            z.writestr('../escape.jpg', jpeg('green'))
            z.writestr('bad.jpg', b'not an image')
        result = prepare([archive], self.out)
        self.assertEqual(result['counts'], {'images': 1, 'duplicates': 0, 'errors': 2})
        self.assertEqual(result['status'], 'incomplete_intake')
        self.assertFalse((self.root / 'escape.jpg').exists())
        self.assertTrue((self.out / 'manifest.json').is_file())

    def test_existing_result_and_recursive_output_are_rejected(self):
        self.out.mkdir()
        marker = self.out / 'approved.txt'
        marker.write_text('keep')
        with self.assertRaises(ValueError):
            prepare([self.inputs], self.out)
        self.assertEqual(marker.read_text(), 'keep')
        with self.assertRaises(ValueError):
            prepare([self.inputs], self.inputs / 'result')

    def test_fifty_unique_photos_are_catalogued(self):
        for i in range(50):
            (self.inputs / f'{i:02}.jpg').write_bytes(jpeg((i * 5, i * 3, i * 2)))
        result = prepare([self.inputs], self.out)
        self.assertEqual(result['counts'], {'images': 50, 'duplicates': 0, 'errors': 0})
        self.assertEqual(result['status'], 'awaiting_visual_review')
        stored = json.loads((self.out / 'manifest.json').read_text())
        self.assertEqual(len(stored['images']), 50)

    def test_missing_input_does_not_report_success(self):
        result = prepare([self.root / 'missing.zip'], self.out)
        self.assertEqual(result['status'], 'incomplete_intake')
        self.assertEqual(result['counts']['images'], 0)
        self.assertFalse((self.out / 'sources-preview.jpg').exists())

    def test_upload_finishes_before_zip_is_accepted(self):
        stream = io.BytesIO()
        with zipfile.ZipFile(stream, 'w') as z:
            z.writestr('photo.jpg', jpeg())
        data = stream.getvalue()
        path = self.root / 'upload.zip'
        path.write_bytes(data[:100])

        def finish():
            time.sleep(0.05)
            path.write_bytes(data)

        writer = threading.Thread(target=finish)
        writer.start()
        try:
            wait_for_zip(path, timeout=1, poll=0.02)
        finally:
            writer.join()
        self.assertTrue(zipfile.is_zipfile(path))

    def test_unfinished_upload_is_not_accepted(self):
        path = self.root / 'unfinished.zip'
        path.write_bytes(b'PK\x03\x04unfinished')
        with self.assertRaises(ValueError):
            wait_for_zip(path, timeout=0.03, poll=0.01)


if __name__ == '__main__':
    unittest.main()
