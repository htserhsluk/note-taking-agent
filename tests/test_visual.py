import cv2
import numpy as np

from notes import visual


def slide(label="A", blur=False):
    image = np.zeros((360, 640), np.uint8)
    cv2.putText(image, label, (50, 220), cv2.FONT_HERSHEY_SIMPLEX, 5, 255, 10)
    if blur:
        image = cv2.GaussianBlur(image, (35, 35), 12)
    return cv2.imencode(".jpg", image)[1].tobytes()


def test_skips_blank_blurred_and_duplicate_slides():
    seen = []
    for bad in (slide(""), slide(blur=True), b"bad"):
        assert visual.select(lambda ts, data=bad: data, 10, 20, seen) is None
    assert visual.select(lambda ts: slide(), 10, 20, seen) == (10, slide())
    assert visual.select(lambda ts: slide(), 11, 20, seen) is None
    assert visual.select(lambda ts: slide("B"), 12, 20, seen)[0] == 12


def test_transition_keeps_actual_capture_time():
    def capture(ts):
        assert 0 <= ts < 2
        return slide(blur=ts == 0)

    ts, image = visual.select(capture, 0, 2, [])
    assert 0 < ts <= 1 and image == slide()
