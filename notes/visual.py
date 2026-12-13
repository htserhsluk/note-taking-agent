"""Choose original JPEGs near cues, comparing decoded pixels only."""

import cv2
import numpy as np


def select(capture, timestamp, duration, seen):
    for delta in (0, 0.5, -0.5, 1):
        actual = timestamp + delta
        if not 0 <= actual < duration:
            continue
        data = capture(actual)
        if not data:
            continue
        gray = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_GRAYSCALE)
        if gray is None:
            continue
        small = cv2.resize(gray, (320, 180), interpolation=cv2.INTER_AREA)
        if small.std() < 5 or cv2.Laplacian(small, cv2.CV_32F).var() < 12:
            continue
        # A sparse slide edit can matter even when most pixels match.
        if any(np.mean(cv2.absdiff(small, old) > 24) < 0.002 for old in seen):
            continue
        seen.append(small)
        return actual, data
    return None
