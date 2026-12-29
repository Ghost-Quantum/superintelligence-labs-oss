import pytest

from packages.tools import SandboxError, SandboxShell, ToolRegistry


def test_registry_decorator_and_call():
    registry = ToolRegistry()

    @registry.tool(description="Add two numbers")
    def add(a: int, b: int) -> int:
        return a + b

    assert registry.list_tools() == ["add"]
    assert registry.call("add", a=2, b=3) == 5
    assert registry.describe()[0]["parameters"] == ["a", "b"]


def test_registry_duplicate_and_unknown():
    registry = ToolRegistry()
    registry.register(lambda text: text, name="echo")
    with pytest.raises(ValueError):
        registry.register(lambda text: text, name="echo")
    with pytest.raises(KeyError):
        registry.call("missing", text="hi")


def test_registry_wrong_arguments_fail_before_running():
    registry = ToolRegistry()
    registry.register(lambda text: text, name="echo")
    with pytest.raises(TypeError):
        registry.call("echo", wrong="hi")


def test_builtin_echo_tool(registry):
    assert "echo" in registry
    assert registry.call("echo", text="hello labs") == "hello labs"


def test_sandbox_runs_allowlisted_command():
    assert SandboxShell().run("echo sandboxed") == "sandboxed"


def test_sandbox_blocks_unlisted_command():
    with pytest.raises(SandboxError):
        SandboxShell().run("rm -rf /")


def test_sandbox_metacharacters_are_inert_text():
    # shell=False: ';' and the rest are literal echo arguments.
    output = SandboxShell().run("echo hi; rm -rf /")
    assert output == "hi; rm -rf /"
