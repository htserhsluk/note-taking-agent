from tools import start


def test_free_profile():
    cpu = start.compose(False)
    assert cpu[-4:] == ["-f", "compose.yaml", "-f", "compose.free.yaml"]
    assert start.compose(True) == cpu + ["-f", "compose.gpu.yaml"]


def test_existing_settings(tmp_path):
    env = tmp_path / ".env"
    env.write_text("TOKEN_KEY=existing")
    start.initialize(tmp_path)
    assert env.read_text() == "TOKEN_KEY=existing"
