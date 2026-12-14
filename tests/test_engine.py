import json
import errno
import sys
import types
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image, ImageDraw

from qc_engine import (QualityEngine, Settings, crop_area, display_image,
                       files_in, local_checks)

MOCK_API = {'openai': types.SimpleNamespace(OpenAI=lambda **_: object())}
STATS = {"input_tokens": 700, "output_tokens": 40, "estimated_usd": 0.0007}


def make_image(path: Path, color=(180, 160, 110)):
    path.parent.mkdir(parents=True, exist_ok=True)
    im = Image.new('RGB', (2400, 1800), color)
    d = ImageDraw.Draw(im)
    d.ellipse([250, 150, 1400, 1650], fill=(0, 80, 90))
    im.save(path, quality=92)


class EngineTests(unittest.TestCase):
    def test_image_and_regions(self):
        with tempfile.TemporaryDirectory() as tmp:
            img_path = Path(tmp) / 'portrait.png'
            im = Image.new('RGBA', (1600, 1000), (255, 255, 255, 0))
            d = ImageDraw.Draw(im)
            d.rectangle([500, 200, 950, 750], fill=(220, 140, 80, 255))
            im.save(img_path)
            im2 = display_image(img_path)
            self.assertEqual(im2.mode, 'RGB')
            self.assertEqual(im2.size, (1600, 1000))
            cropped = crop_area(im2, {"x1": 250, "y1": 250, "x2": 700, "y2": 800})
            self.assertIsNotNone(cropped)
            self.assertLess(cropped.width, 1600)
            warn, hashv = local_checks(im2)
            self.assertTrue(any('Мп' in w for w in warn))
            self.assertIsInstance(hashv, int)
            self.assertIsNone(crop_area(im2, {"x1": 0, "y1": 200, "x2": 0, "y2": 300}))

    def test_pipeline_moves_unmodified_originals_and_crops(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / 'input'; source.mkdir()
            out = source / 'QC_results'
            p1 = source / 'image0.jpg'
            p2 = source / 'subfolder' / 'image1.jpg'
            make_image(p1)
            make_image(p2, color=(182, 160, 110))
            paths = files_in(source, out)
            self.assertEqual(len(paths), 2)
            original_data = {str(p.relative_to(source)): p.read_bytes() for p in paths}
            notes = []
            s = Settings(root=source, output=out, move_originals=True, second_pass=True)
            e = QualityEngine(s, 'fake', lambda k, v: notes.append((k, v)), threading.Event())
            hits = []
            def fake_call(client, im, prompt, size):
                hits.append((prompt, size))
                if len(hits) == 1:
                    return {"status": "GOOD", "category": "none", "reason": "ok", "regions": []}, dict(STATS)
                if len(hits) == 2:
                    return {"status": "REVIEW", "category": "hands", "reason": "possible", "regions": [{"label": "hand", "x1": 300, "y1": 200, "x2": 600, "y2": 700}]}, dict(STATS)
                return {"status": "BAD", "category": "hands", "reason": "distortion", "regions": []}, dict(STATS)
            e._call = fake_call
            with patch.dict(sys.modules, MOCK_API):
                e.run(paths)
            self.assertEqual([r['status'] for r in e.records], ["GOOD", "BAD"])
            self.assertEqual(len(hits), 3)
            q1 = source / 'GOOD' / 'image0.jpg'
            q2 = source / 'BAD' / 'subfolder' / 'image1.jpg'
            self.assertTrue(q1.is_file())
            self.assertTrue(q2.is_file())
            self.assertFalse(p1.exists())
            self.assertFalse(p2.exists())
            self.assertEqual(q1.read_bytes(), original_data['image0.jpg'])
            self.assertEqual(q2.read_bytes(), original_data['subfolder/image1.jpg'])
            self.assertTrue((out / 'results.csv').is_file())
            self.assertTrue((out / 'results.json').is_file())
            self.assertEqual(files_in(source, out), [])
            self.assertEqual(e.records[0]['sorted_file'], 'GOOD/image0.jpg')
            self.assertEqual(e.records[1]['sorted_file'], 'BAD/subfolder/image1.jpg')

    def test_test_mode_then_all_merges_report(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            make_image(root / 'one.jpg')
            make_image(root / 'two.jpg', color=(181, 160, 110))
            out = root / 'QC_results'
            s = Settings(root=root, output=out, move_originals=True, second_pass=False)
            def fake_call(*args):
                return {"status": "GOOD", "category": "none", "reason": "ok", "regions": []}, dict(STATS)
            e1 = QualityEngine(s, 'fake', lambda *args: None, threading.Event())
            e1._call = fake_call
            with patch.dict(sys.modules, MOCK_API):
                e1.run(files_in(root, out)[:1])
            self.assertEqual(len(files_in(root, out)), 1)
            e2 = QualityEngine(s, 'fake', lambda *args: None, threading.Event())
            e2._call = fake_call
            with patch.dict(sys.modules, MOCK_API):
                e2.run(files_in(root, out))
            all_results = json.loads((out / 'results.json').read_text(encoding='utf-8'))
            self.assertEqual(len(e2.run_records), 1)
            self.assertEqual(len(all_results), 2)
            self.assertEqual(len(list((root / 'GOOD').glob('*.jpg'))), 2)

    def test_collision_preserves_existing_file_and_renames_incoming(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            original = root / 'same.jpg'
            make_image(original)
            prior = root / 'GOOD' / 'same.jpg'
            prior.parent.mkdir()
            prior.write_bytes(b'EXISTING IS UNCHANGED')
            engine = QualityEngine(Settings(root, root / 'QC_results'), 'fake', lambda *args: None, threading.Event())
            path = engine._move_original(original, 'GOOD')
            self.assertEqual(path, 'GOOD/same__2.jpg')
            self.assertEqual(prior.read_bytes(), b'EXISTING IS UNCHANGED')
            self.assertTrue((root / path).is_file())
            self.assertFalse(original.exists())
            self.assertEqual(files_in(root, root / 'QC_results'), [])

    def test_drive_without_hardlinks_uses_exclusive_safe_fallback(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            original = root / 'same.jpg'
            make_image(original)
            orig_bytes = original.read_bytes()
            engine = QualityEngine(Settings(root, root / 'QC_results'), 'fake', lambda *args: None, threading.Event())
            with patch('qc_engine.os.link', side_effect=OSError(errno.EOPNOTSUPP, 'hardlinks unavailable')):
                path = engine._move_original(original, 'REVIEW')
            self.assertEqual(path, 'REVIEW/same.jpg')
            self.assertEqual((root / path).read_bytes(), orig_bytes)
            self.assertFalse(original.exists())

    def test_error_does_not_move_original_and_is_retryable(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            original = root / 'broken.jpg'
            make_image(original)
            data = original.read_bytes()
            s = Settings(root, root / 'QC_results')
            engine = QualityEngine(s, 'fake', lambda *args: None, threading.Event())
            engine._call = lambda *args: (_ for _ in ()).throw(ValueError('temporary service failure'))
            with patch.dict(sys.modules, MOCK_API):
                engine.run([original])
            self.assertEqual(engine.records[0]['status'], 'ERROR')
            self.assertEqual(engine.records[0]['sorted_file'], 'broken.jpg')
            self.assertTrue(original.is_file())
            self.assertEqual(data, original.read_bytes())
            self.assertEqual(files_in(root, s.output), [original])

    def test_skip_sorted_folders_and_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for subfolder in ('GOOD', 'REVIEW', 'BAD', 'ERROR', 'QC_results'):
                make_image(root / subfolder / 'skip.jpg')
            make_image(root / 'source' / 'include.jpg')
            paths = files_in(root, root / 'QC_results')
            self.assertEqual([p.relative_to(root).as_posix() for p in paths], ['source/include.jpg'])

    def test_stop(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            img = root / 'x.jpg'
            Image.new('RGB', (200, 200), 'white').save(img)
            stop = threading.Event(); stop.set()
            s = Settings(root=root, output=root / 'QC_results')
            e = QualityEngine(s, 'fake', lambda *args: None, stop)
            with patch.dict(sys.modules, MOCK_API):
                e.run([img])
            self.assertEqual(e.run_records, [])
            self.assertTrue(img.is_file())


if __name__ == '__main__':
    unittest.main()
