from apps.api.main import health, run_task


def test_health():
    body = health()
    assert body["status"] == "ok"
    assert body["agents"] == ["agent-1"]


def test_run_task_echo():
    body = run_task("echo hello api")
    assert body["success"] is True
    assert body["output"] == "hello api"
    assert body["phases"] == ["observe", "plan", "act", "reflect"]
