import subprocess
from types import SimpleNamespace

import pytest

from notes import media, notion, remote
from notes.store import Fatal, Job, Retry, cipher


class Session:
    def commit(self):
        pass


def job():
    return Job(
        id="ab",
        video_id="dQw4w9WgXcQ",
        parent="page",
        video_title="Demo",
        payload={},
        warnings=[],
        token=cipher.encrypt(b"secret").decode(),
        duration_sec=1200,
    )


@pytest.mark.parametrize("seconds", [float("inf"), float("nan"), -1, 0, None])
def test_duration(seconds):
    with pytest.raises(Fatal):
        media.duration(seconds)
    assert media.duration(1200) == 1200


def test_chunks():
    cues = [[i, "word " * 400] for i in range(32)]
    parts = media.chunks(cues)
    assert len(parts) > 1 and [cue for part in parts for cue in part] == cues


def test_synthesis(monkeypatch):
    j = job()
    j.payload = {"cues": [[0, "slide"]]}
    monkeypatch.setattr(
        media,
        "ask",
        lambda part: {
            "heading": "topic",
            "bullets": ["one"],
            "frames": [
                {"timestamp_sec": 3, "caption": "Graph explains the jump"},
                {"timestamp_sec": 4, "caption": ""},
                {"timestamp_sec": 1200, "caption": "out"},
            ],
        },
    )
    media.summarize(j, Session())
    assert len(j.payload["frames"]) == 1 and len(j.warnings) == 2


def test_real_frame(tmp_path):
    path = tmp_path / "film.mp4"
    subprocess.run(
        [
            "ffmpeg",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            "testsrc2=duration=2:size=160x90:rate=10",
            "-c:v",
            "mpeg4",
            str(path),
        ],
        check=True,
    )
    assert media.capture(path, 1).startswith(b"\xff\xd8")
    with pytest.raises((ValueError, subprocess.CalledProcessError)):
        media.capture(path, 3)


def test_frames_and_page(monkeypatch, tmp_path):
    j = job()
    j.payload = {
        "sections": [{"heading": "Topic", "bullets": ["First"]}],
        "requested": 2,
        "frames": [
            {"timestamp_sec": 1, "caption": "First diagram explains X"},
            {"timestamp_sec": 2, "caption": "Second"},
        ],
    }
    monkeypatch.setattr(media, "download", lambda *a: "movie")
    from test_visual import slide

    monkeypatch.setattr(media, "capture", lambda p, t: slide() if t == 1 else b"")
    media.extract(j, Session())
    assert len(j.warnings) == 1
    posts = []

    def api(token, method, path, **kwargs):
        posts.append((path, kwargs))
        if path == "pages":
            return {"url": "https://notion.so/abc"}
        return {"id": "upload"}

    monkeypatch.setattr(notion, "api", api)
    notion.publish(j, Session())
    assert j.result["frames_published"] == 1
    image = posts[-1][1]["json"]["children"][-1]["image"]
    assert image["caption"][0]["text"]["content"].endswith("First diagram explains X")
    assert image["file_upload"]["id"] == "upload"


def test_uncertain_write(monkeypatch):
    j = job()
    j.payload = {
        "creating": True,
        "requested": 0,
        "sections": [],
        "frames": [],
        "published": 0,
    }
    monkeypatch.setattr(notion, "find_page", lambda *args: None)
    with pytest.raises(Retry):
        notion.publish(j, Session())
    monkeypatch.setattr(notion, "find_page", lambda *args: "https://notion.so/found")
    notion.publish(j, Session())
    assert j.result["notion_page_url"].endswith("found")


@pytest.mark.parametrize("provider", ["llm", "youtube", "notion"])
def test_throttling(monkeypatch, provider):
    monkeypatch.setattr(remote, "pace", lambda *a: None)
    monkeypatch.setattr(
        remote.httpx,
        "request",
        lambda *a, **k: SimpleNamespace(status_code=429, headers={"Retry-After": "12"}),
    )
    with pytest.raises(Retry) as e:
        remote.request(provider, "GET", "https://example.com")
    assert e.value.delay == 12


@pytest.mark.parametrize("alternate", [True, False])
def test_caption_fallback(monkeypatch, alternate):
    j = job()
    tracks = {
        "en": [{"ext": "json3", "url": "empty"}],
        "de": [{"ext": "json3", "url": "second"}],
    }
    monkeypatch.setattr(media, "fetch", lambda j: {"duration": 20, "subtitles": tracks})

    def get(provider, method, url, **kw):
        if url == "empty":
            return SimpleNamespace(json=lambda: __import__("json").loads(""))
        if not alternate:
            raise Retry("VIDEO_UNAVAILABLE")
        return SimpleNamespace(
            json=lambda: {"events": [{"tStartMs": 1000, "segs": [{"utf8": "diagram"}]}]}
        )

    monkeypatch.setattr(media, "request", get)
    monkeypatch.setattr(media, "speech", lambda j, s: [[2, "audio"]])
    media.transcribe(j, Session())
    assert j.payload["cues"] == ([[1, "diagram"]] if alternate else [[2, "audio"]])

    def limited(*a, **kw):
        raise Retry("YOUTUBE_RATE_LIMIT")

    monkeypatch.setattr(media, "request", limited)
    with pytest.raises(Retry, match="RATE_LIMIT"):
        media.transcribe(j, Session())


def test_missing_fragment(monkeypatch):
    monkeypatch.setattr(
        media.YouTube, "extract_info", lambda self, *a, **kw: self.params
    )
    assert media.fetch(job())["skip_unavailable_fragments"] is False


def test_download_error(monkeypatch):
    j = job()
    j.payload = {"frames": [{"timestamp_sec": 3, "caption": "Graph"}]}

    def broken(*a):
        raise OSError()

    monkeypatch.setattr(media, "download", broken)
    media.extract(j, Session())
    assert j.warnings[0]["timestamp_sec"] == 3 and not j.payload["frames"]


def test_pre_send(monkeypatch):
    j = job()
    j.payload = {"sections": [], "frames": [], "requested": 0}
    monkeypatch.setattr(remote, "pace", lambda *a: None)
    calls = []

    def send(method, url, **kw):
        if method == "POST":
            calls.append(url)
            if len(calls) == 1:
                raise remote.httpx.ConnectTimeout("not sent")
        return SimpleNamespace(
            status_code=200, json=lambda: {"url": "https://notion.so/success"}
        )

    monkeypatch.setattr(remote.httpx, "request", send)
    with pytest.raises(Retry):
        notion.publish(j, Session())
    assert not j.payload["creating"]
    notion.publish(j, Session())
    assert len(calls) == 2


def test_fractional_frame_times(monkeypatch):
    j = job()
    j.payload = {"cues": [[126.56, "The grid rotates."]]}
    monkeypatch.setattr(
        media,
        "ask",
        lambda part: {
            "heading": "Rotation",
            "bullets": ["The axes rotate."],
            "frames": [
                {"timestamp_sec": ts, "caption": "The grid illustrates rotation."}
                for ts in [126.56, True, float("nan"), float("inf"), -0.1, 1200.01]
            ],
        },
    )
    media.summarize(j, Session())
    assert [f["timestamp_sec"] for f in j.payload["frames"]] == [126.56]
    assert j.payload["requested"] == 6
    assert all(w["timestamp_sec"] in (None, -0.1, 1200.01) for w in j.warnings)


@pytest.mark.parametrize(
    "ts,clock", [(126.56, "2:06.56"), (60.0, "1:00"), (0.125, "0:00.125")]
)
def test_caption_clock(monkeypatch, ts, clock):
    monkeypatch.setattr(notion, "api", lambda *a, **k: {"id": "file"})
    image = notion.upload(
        "fixture",
        {"timestamp_sec": ts, "caption": "Chart explains growth.", "jpeg": "anBn"},
    )
    assert (
        image["image"]["caption"][0]["text"]["content"]
        == clock + " · Chart explains growth."
    )


def test_same_title_recovery(monkeypatch):
    j = job()
    j.payload = {"sections": [], "frames": [], "requested": 0}
    sent = {}

    def api(token, method, path, **kw):
        if path == "pages":
            sent.update(kw["json"])
            kw["before_send"]()
            raise Retry("NOTION_NETWORK")
        if path == "search":
            assert kw["json"]["query"] == "Demo"
            return {
                "results": [
                    {
                        "id": k,
                        "url": "https://notion.so/" + k,
                        "parent": {"page_id": "page"},
                    }
                    for k in ["wrong", "correct"]
                ]
            }
        if path.startswith("blocks/"):
            return {
                "results": sent["children"][:1]
                if "correct" in path
                else [notion.block("paragraph", "Other")]
            }
        return {}

    monkeypatch.setattr(notion, "api", api)
    with pytest.raises(Retry):
        notion.publish(j, Session())
    assert sent["properties"]["title"]["title"] == notion.rich("Demo")
    notion.publish(j, Session())
    assert j.result["notion_page_url"].endswith("/correct")


def test_hindi_and_hinglish_resume(monkeypatch):
    j = job()
    cues = [
        [i, "सदिश की दिशा और लंबाई बदलती है। Ab matrix multiply karo."]
        for i in range(1200)
    ]
    j.payload = {"cues": cues}
    parts = media.chunks(cues)
    assert [cue for part in parts for cue in part] == cues
    assert all(
        sum(len(line.encode()) + 24 for _, line in part) <= 12000 for part in parts
    )
    seen = []

    def ask(part):
        seen.append(part[0][0])
        if len(seen) == 2:
            raise Retry("LLM_RATE_LIMIT")
        return {
            "heading": str(seen[-1]),
            "bullets": ["Example", "example "],
            "frames": [],
        }

    monkeypatch.setattr(media, "ask", ask)
    with pytest.raises(Retry):
        media.summarize(j, Session())
    media.summarize(j, Session())
    assert seen.count(0) == 1 and seen[1] == seen[2]
    assert [x["heading"] for x in j.payload["sections"]] == [
        str(part[0][0]) for part in parts
    ]
    assert j.payload["sections"][0]["bullets"] == ["Example"]


def test_no_captions_no_speech(monkeypatch):
    monkeypatch.setattr(media, "fetch", lambda j: {"duration": 1200})
    monkeypatch.setattr(media, "speech", lambda j, s: [])
    with pytest.raises(Fatal, match="NO_SPEECH"):
        media.transcribe(job(), Session())


@pytest.mark.parametrize("seconds", [1200.01, 10801, 43200, 86400])
def test_long_recording(monkeypatch, seconds):
    monkeypatch.setattr(media, "fetch", lambda j: {"duration": seconds})
    monkeypatch.setattr(media, "captions", lambda info: [[seconds - 1, "last slide"]])
    j = job()
    media.transcribe(j, Session())
    assert j.duration_sec == seconds
    assert j.payload["cues"] == [[seconds - 1, "last slide"]]


def test_audio_resume(monkeypatch):
    j = job()
    j.duration_sec = 601
    monkeypatch.setattr(media, "fetch", lambda *args, **kw: None)
    starts = []

    def segment(path, offset):
        starts.append(offset)
        if len(starts) == 2:
            raise Retry("LLM_RATE_LIMIT")
        return [{"start": 0.5, "text": "audio"}]

    monkeypatch.setattr(media, "audio_segment", segment)
    with pytest.raises(Retry):
        media.speech(j, Session())
    assert media.speech(j, Session()) == [
        [0.5, "audio"],
        [300.5, "audio"],
        [600.5, "audio"],
    ]
    assert starts == [0, 300, 300, 600]


@pytest.mark.parametrize(
    "bullets,frames",
    [("Speed", []), (["Speed", 2], []), (["Speed"], {}), (["Speed"], [None])],
)
def test_invalid_summary_never_checkpointed(monkeypatch, bullets, frames):
    j = job()
    j.payload = {"cues": [[0, "Motion"]]}
    monkeypatch.setattr(
        media,
        "ask",
        lambda part: {"heading": "Motion", "bullets": bullets, "frames": frames},
    )
    with pytest.raises(Retry, match="INVALID_SUMMARY"):
        media.summarize(j, Session())
    assert "sections" not in j.payload


def test_long_page_keeps_every_section_and_room_for_frames():
    sections = [{"heading": f"Part {i}", "bullets": ["line"] * 5} for i in range(360)]
    blocks = notion.study_blocks(sections, 40)
    assert len(blocks) <= 59
    assert all(len(block[block["type"]]["rich_text"]) <= 100 for block in blocks)
    combined = "".join(
        t["text"]["content"] for b in blocks for t in b[b["type"]]["rich_text"]
    )
    assert all(f"Part {i}" in combined for i in range(360))


def test_long_lecture_prompt():
    cues = [[t, f"term {t}"] for t in range(0, 6 * 3600, 2)]
    assert media.prompt_cues([[0, "Explanation"], [4, "This graph"]]) == [
        [0, "Explanation"],
        [4, "This graph"],
    ]
    packed = media.prompt_cues(cues)
    assert len(packed) <= len(cues) // 3
    assert " ".join(line for _, line in packed) == " ".join(line for _, line in cues)
    assert all(
        line.startswith(f"term {t}") and int(line.split()[-1]) - t < 8
        for t, line in packed
    )
    assert media.prompt_cues([[1, "a"], [50, "b"]]) == [[1, "a"], [50, "b"]]
    assert media.prompt_cues([[0, "a" * 250], [1, "b" * 250]]) == [
        [0, "a" * 250],
        [1, "b" * 250],
    ]


def test_skip_unnecessary_inference(monkeypatch):
    monkeypatch.setattr(
        media, "local", lambda *a, **kw: pytest.fail("unnecessary vision")
    )
    assert (
        media.describe("jpeg", "Time complexity is linear.")
        == "Time complexity is linear."
    )


def test_caption_translation_and_fallback():
    assert media.frame_context([[5, "यह वृत्त है"]], 5, "A circle.") == "A circle."
    assert (
        media.frame_context([[0, "Intro"]], 100, "Unrelated speculation")
        == "See the linked frame."
    )


def test_shifted_frame_uses_actual_cue(monkeypatch):
    j = job()
    j.payload = {
        "frames": [{"timestamp_sec": 5, "caption": "Guess"}],
        "cues": [[5, "Before."], [6, "After."]],
    }
    monkeypatch.setattr(media, "download", lambda *a: "movie")
    monkeypatch.setattr(media.visual, "select", lambda *a: (6, b"jpeg"))
    media.extract(j, Session())
    assert j.payload["frames"][0]["caption"] == "After."


@pytest.mark.parametrize(
    ("speech", "vision"),
    [
        ("A triangle.", "There is no triangle."),
        ("This is not a triangle.", "A triangle."),
        ("The diagram lacks a circle.", "A circle."),
    ],
)
def test_no_false_positive_on_negation(monkeypatch, speech, vision):
    monkeypatch.setattr(media, "local", lambda *a, **kw: {"response": vision})
    assert media.describe("jpeg", speech) == speech


def test_frame_checkpoint_resume(monkeypatch):
    from test_visual import slide

    j = job()
    j.status = "EXTRACTING_FRAMES"
    j.payload = {
        "frames": [{"timestamp_sec": i, "caption": "slide"} for i in (1, 2, 3)]
    }
    monkeypatch.setattr(media, "download", lambda *a: "movie")
    calls = []

    def capture(path, ts):
        calls.append(ts)
        if ts == 3 and calls.count(3) == 1:
            raise Retry("LOST")
        return slide(str(ts))

    monkeypatch.setattr(media, "capture", capture)
    with pytest.raises(Retry):
        media.extract(j, Session())
    assert j.units >= 1 and 68 < j.progress < 88
    media.extract(j, Session())
    assert calls.count(1) == 1 and len(j.payload["frames"]) == 3
    assert "captured" not in j.payload


def test_section_progress(monkeypatch):
    j = job()
    j.status = "SUMMARIZING"
    j.payload = {"cues": [[1, "a" * 9000], [2, "b" * 9000]]}

    def ask(part):
        if part[0][0] == 2:
            raise Retry("STOP")
        return {"heading": "Done", "bullets": ["hello"], "frames": []}

    monkeypatch.setattr(media, "ask", ask)
    with pytest.raises(Retry):
        media.summarize(j, Session())
    assert j.units == 1 and j.total == 2 and 35 < j.progress < 68
