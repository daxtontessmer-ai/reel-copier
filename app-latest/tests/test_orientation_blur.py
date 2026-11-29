import json
import pathlib
import subprocess
import sys
import tempfile
import unittest

import numpy as np
import cv2
from PIL import Image

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from remake.frames import probe, read_frames
from remake.render import contain_blurred, render


def video_from_image(path, pixels):
    image = path.with_suffix('.png')
    Image.fromarray(pixels).save(image)
    subprocess.run(['ffmpeg', '-nostdin', '-v', 'error', '-y', '-loop', '1', '-framerate', '10',
                    '-i', str(image), '-t', '1', '-c:v', 'libx264', '-pix_fmt', 'yuv420p', str(path)], check=True)


def render_pair(root, size, clips):
    width, height = size
    spec = {'w': width, 'h': height, 'fps_num': 10, 'fps_den': 1, 'n_frames': 20,
            'audio': {'use_original': False},
            'slots': [{'id': i + 1, 'index': i, 'start': i * 10, 'end': (i + 1) * 10,
                       'fill': {'path': str(path), 'in': 0, 'pretimed': True, 'crop': [0.25, 0, .75, 1]}}
                      for i, path in enumerate(clips)]}
    output = root / f'out-{width}x{height}.mp4'
    render(spec, str(output), base=str(root))
    frames = list(read_frames(str(output)))
    assert len(frames) == 20
    return frames[2], frames[12]


class OrientationTests(unittest.TestCase):
    def test_background_is_blurred_while_foreground_keeps_detail(self):
        checker = ((np.indices((90, 160)).sum(axis=0) // 4) % 2 * 255).astype(np.uint8)
        frame = np.repeat(checker[:, :, None], 3, axis=2)
        result = contain_blurred(frame, 90, 160)
        # Background is above the contained center band; the foreground retains detail.
        self.assertLess(float(result[:40].std()), 20)
        self.assertGreater(float(result[65:95].std()), 60)

    def test_mixed_orientations_render_with_blurred_surround(self):
        with tempfile.TemporaryDirectory() as temp:
            root = pathlib.Path(temp)
            # Contrasting colored quadrants expose stretching, unwanted rotation, and hard black bars.
            portrait = np.full((160, 90, 3), [25, 200, 40], np.uint8)
            portrait[:80, :, :] = [230, 40, 30]
            landscape = np.full((90, 160, 3), [20, 80, 225], np.uint8)
            landscape[:, :80, :] = [225, 200, 25]
            p, l = root / 'portrait.mp4', root / 'landscape.mp4'
            video_from_image(p, portrait)
            video_from_image(l, landscape)
            pv, lv = render_pair(root, (90, 160), [p, l])
            # Portrait fills its matching canvas with its top and bottom colors intact.
            self.assertGreater(int(pv[25, 45, 0]), int(pv[25, 45, 1]) + 80)
            self.assertGreater(int(pv[135, 45, 1]), int(pv[135, 45, 0]) + 80)
            # Landscape fits in a central 90x51 band, with its left/right still distinct.
            self.assertGreater(int(lv[80, 15, 0]), int(lv[80, 15, 2]) + 80)
            self.assertGreater(int(lv[80, 75, 2]), int(lv[80, 75, 0]) + 80)
            self.assertGreater(float(lv[10].mean()), 15)  # blurred background, not black bars
            self.assertGreater(float(lv[150].mean()), 15)
            ph, lh = render_pair(root, (160, 90), [p, l])
            # Portrait fits as a central 51x90 band in landscape output.
            self.assertGreater(int(ph[15, 80, 0]), int(ph[15, 80, 1]) + 80)
            self.assertGreater(int(ph[75, 80, 1]), int(ph[75, 80, 0]) + 80)
            self.assertGreater(float(ph[:, 10].mean()), 15)
            self.assertGreater(float(ph[:, 150].mean()), 15)
            self.assertGreater(int(lh[45, 20, 0]), int(lh[45, 20, 2]) + 80)
            self.assertGreater(int(lh[45, 140, 2]), int(lh[45, 140, 0]) + 80)

    def test_phone_display_rotation_is_applied_before_reading_frames(self):
        with tempfile.TemporaryDirectory() as temp:
            root = pathlib.Path(temp)
            pixels = np.full((90, 160, 3), [20, 80, 225], np.uint8)
            pixels[:, :80] = [225, 200, 25]
            source, rotated = root / 'sensor.mp4', root / 'rotated.mp4'
            video_from_image(source, pixels)
            subprocess.run(['ffmpeg', '-nostdin', '-v', 'error', '-y', '-display_rotation', '90',
                            '-i', str(source), '-c', 'copy', str(rotated)], check=True)
            info = probe(str(rotated))
            self.assertEqual((90, 160), (info['w'], info['h']))
            frame = next(read_frames(str(rotated)))
            self.assertEqual((160, 90, 3), frame.shape)
            # Rotation turns the left/right regions into top/bottom regions.
            self.assertGreater(np.abs(frame[20].astype(float).mean(axis=0) - frame[140].astype(float).mean(axis=0)).max(), 80)


if __name__ == '__main__':
    unittest.main()
