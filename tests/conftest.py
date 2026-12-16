import pytest


@pytest.fixture(autouse=True)
def _home_on_windows_too(tmp_path, monkeypatch):
    """Tests move the home folder with HOME, which Windows does not look at."""
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
