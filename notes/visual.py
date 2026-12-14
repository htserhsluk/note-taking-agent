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


def simple_shape(data):
    """Describe isolated, flat shapes without guessing their meaning."""
    image = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
    if image is None:
        return None
    # Limit analysis to high-contrast silhouettes on a plain white slide.
    mask = (image.min(axis=2) < 210).astype(np.uint8)
    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if len(contours) != 1:
        return None
    contour = contours[0]
    area = cv2.contourArea(contour)
    x, y, w, h = cv2.boundingRect(contour)
    if not 0.04 < area / mask.size < 0.75 or not (
        x and y and x + w < mask.shape[1] and y + h < mask.shape[0]
    ):
        return None
    interior = cv2.erode(mask, np.ones((7, 7), np.uint8))
    mean, std = cv2.meanStdDev(image, mask=interior)
    if std.max() > 10 or cv2.countNonZero(interior) < 0.8 * area:
        return None
    vertices = len(cv2.approxPolyDP(contour, 0.02 * cv2.arcLength(contour, True), True))
    _, radius = cv2.minEnclosingCircle(contour)
    if area / (np.pi * radius**2) > 0.96:
        shape = "circle"
    elif (
        vertices == 3
        and abs(cv2.contourArea(cv2.convexHull(contour)) - area) < 0.02 * area
    ):
        shape = "triangle"
    elif area / (w * h) > 0.96:
        shape = "rectangle"
    else:
        return None
    channels = mean.flatten()
    color = ""
    if channels.max() < 45:
        color = "black "
    elif channels.max() > 150 and np.partition(channels, 1)[1] < 70:
        color = ("blue ", "green ", "red ")[int(channels.argmax())]
    return color + shape
