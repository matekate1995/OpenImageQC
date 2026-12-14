"""Optional MediaPipe Solutions v0.10.21 helper for bounding hands and faces.

Only used on demand. Geometry is an aid to zooming, NOT a hand-defect classifier.
"""
from __future__ import annotations

import numpy as np
import mediapipe as mp
from PIL import Image


class MediaPipeBoxes:
    def __init__(self):
        if not hasattr(mp, "solutions"):
            raise RuntimeError("Нужен mediapipe==0.10.21 (новые версии удалили mp.solutions)")
        self.hands = mp.solutions.hands.Hands(static_image_mode=True, max_num_hands=4, min_detection_confidence=0.4)
        self.faces = mp.solutions.face_detection.FaceDetection(model_selection=1, min_detection_confidence=0.5)

    def detect(self, image: Image.Image) -> list[dict]:
        small = image.copy()
        small.thumbnail((1100, 1100))
        rgb = np.asarray(small.convert("RGB"))
        regions = []
        found = self.hands.process(rgb)
        for hand in found.multi_hand_landmarks or []:
            xs = [lm.x for lm in hand.landmark]
            ys = [lm.y for lm in hand.landmark]
            regions.append(self._region("hand", min(xs), min(ys), max(xs), max(ys)))
        found_f = self.faces.process(rgb)
        for face in found_f.detections or []:
            bbox = face.location_data.relative_bounding_box
            regions.append(self._region("face", bbox.xmin, bbox.ymin, bbox.xmin + bbox.width, bbox.ymin + bbox.height))
        return regions

    @staticmethod
    def _region(label, x1, y1, x2, y2):
        return {"label": label, "x1": max(0, min(1000, round(x1 * 1000))),
                "y1": max(0, min(1000, round(y1 * 1000))),
                "x2": max(0, min(1000, round(x2 * 1000))), "y2": max(0, min(1000, round(y2 * 1000)))}
