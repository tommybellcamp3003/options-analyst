import socket

from options_analyst import launch


def test_port_in_use_detects_listener():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        s.listen()
        port = s.getsockname()[1]
        assert launch.port_in_use("127.0.0.1", port)


def test_already_running_only_opens_browser(monkeypatch):
    opened = []
    monkeypatch.setattr(launch, "port_in_use", lambda h, p: True)
    monkeypatch.setattr(launch, "is_dashboard", lambda h, p: True)
    monkeypatch.setattr(launch.webbrowser, "open", opened.append)
    assert launch.main(["--port", "8123"]) == 0
    assert opened == ["http://127.0.0.1:8123"]


def test_launcher_listens_on_localhost_only():
    assert launch.HOST == "127.0.0.1"


def test_project_root_holds_pyproject():
    assert (launch.PROJECT_ROOT / "pyproject.toml").exists()


def test_other_program_on_port_is_not_mistaken_for_dashboard(monkeypatch):
    opened = []
    monkeypatch.setattr(launch, "port_in_use", lambda h, p: True)
    monkeypatch.setattr(launch, "is_dashboard", lambda h, p: False)
    monkeypatch.setattr(launch.webbrowser, "open", opened.append)
    assert launch.main(["--port", "8123"]) == 1
    assert opened == []


def test_is_dashboard_false_for_non_http_listener():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        s.listen()
        assert not launch.is_dashboard("127.0.0.1", s.getsockname()[1])


def test_slow_start_tells_user_where_to_go(monkeypatch, capsys):
    monkeypatch.setattr(launch, "port_in_use", lambda h, p: False)
    launch.open_when_ready("http://127.0.0.1:8123", "127.0.0.1", 8123, timeout=0.05).join(2)
    assert "http://127.0.0.1:8123" in capsys.readouterr().out
