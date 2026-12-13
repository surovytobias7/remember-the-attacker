"""Model mode as the protocol defines it: the pin, the isolated CLI, retries, usage-limit pauses, the
answer cache, parallel prefetching and the model fit.

No test calls the Claude CLI: the isolated CLI runs a stub program (tests/stub_claude.py), and the
model client gets a fake CLI with scripted replies and a fake clock.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import random
import shutil
import sys
import time
from pathlib import Path

import pytest

from rta.cli import main
from rta.detect import model_pin
from rta.detect.agents import MODEL, SCHEMA, CaseView, ModelAgent, parse_envelope, system_prompt
from rta.detect.answer_cache import AnswerCache
from rta.detect.claude_cli import (
    EXPECTED_INIT,
    ClaudeCliSettings,
    CliReply,
    IsolatedCli,
    IsolationError,
    ModelRunFailed,
    PinMismatch,
    parse_stream,
)
from rta.detect.features import Signal
from rta.detect.model_client import CallLog, ModelClient
from rta.detect.model_runs import fit_model, plan_runs, run_world_model
from rta.detect.run import checked_record, replay_world, run_world
from rta.eval import run_eval
from rta.world import generate

PIN = model_pin.load()
VERSION = PIN["cli_version"]
STUB = Path(__file__).with_name("stub_claude.py")


# ----- helpers ------------------------------------------------------------------------------------


def init_message(**changes):
    return {"type": "system", "subtype": "init", "cwd": "x", "session_id": "s", **EXPECTED_INIT,
            "claude_code_version": VERSION, "agents": ["claude"],
            "plugins": [{"name": "cc-plugin-privacy", "path": "builtin"}], **changes}  # fmt: skip


def result_message(answer, *, model=MODEL, **changes):
    usage = {model: {"inputTokens": 3, "outputTokens": 200}, "claude-haiku-5-5": {"outputTokens": 4}}
    return {"type": "result", "subtype": "success", "is_error": False, "stop_reason": "tool_use",
            "structured_output": answer, "modelUsage": usage, **changes}  # fmt: skip


def stream(*messages) -> str:
    return "\n".join(json.dumps(m) for m in messages) + "\n"


def answer_for(prompt: str, *, salt: str = "") -> dict:
    """A deterministic valid answer for a case input: its signals and events, a risk from its hash."""
    case = json.loads(prompt)
    risk = int(hashlib.sha256((salt + prompt).encode()).hexdigest()[:6], 16) % 101
    return {
        "risk": risk,
        "signals": sorted({s["name"] for s in case["signals"]}),
        "evidence_ids": sorted({s["event_id"] for s in case["signals"]}),
        "rationale": "fake",
    }


class FakeTime:
    def __init__(self) -> None:
        self.now = 1_800_000_000.0
        self.sleeps: list[float] = []

    def clock(self) -> float:
        return self.now

    async def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


class FakeCli:
    """Scripted replies (a list consumed in order, then ``default``), or answers from ``answer_for``
    (salted with the call's number, unless ``by_input``: then the same input gets the same answer)."""

    login = "copy"

    def __init__(self, replies=(), *, version=VERSION, default=None, jitter=False, by_input=False) -> None:
        self.by_input = by_input
        self.replies = list(replies)
        self.version_reported = version
        self.default = default
        self.jitter = jitter
        self.calls: list[str] = []
        self.restores = 0
        self.login_waits: list[float] = []

    def restore(self):
        self.restores += 1

    def version(self) -> str:
        return self.version_reported

    def login_wait(self, now: float) -> float:
        return self.login_waits.pop(0) if self.login_waits else 0.0

    def after_call(self) -> None:
        pass

    def call(self, system, prompt, schema) -> CliReply:
        self.calls.append(prompt)
        if self.jitter:
            time.sleep(random.random() / 200)  # threads finish in a scrambled order
        if self.replies:
            reply = self.replies.pop(0)
            return reply(prompt) if callable(reply) else reply
        if self.default is not None:
            return self.default
        salt = "" if self.by_input else str(len(self.calls))
        return CliReply("ok", answer=answer_for(prompt, salt=salt), model=MODEL, seconds=1.0)


def ok(answer=None):
    return lambda prompt: CliReply("ok", answer=answer or answer_for(prompt), model=MODEL, seconds=1.0)


def client(cli, tmp_path=None, **kwargs) -> tuple[ModelClient, FakeTime]:
    fake = FakeTime()
    cache = AnswerCache(tmp_path / "cache") if tmp_path is not None else None
    made = ModelClient(cli, cache=cache, sleep=fake.sleep, clock=fake.clock, notify=lambda m: None, **kwargs)
    return made, fake


def view() -> CaseView:
    signals = (Signal("new_device", "login", "ev-00001", 0),)
    return CaseView("case-0001", "login", signals, {"ev-00001": {"channel": "login", "payload": {}}})


def observe(made: ModelClient, scope: str = "run-1", v: CaseView | None = None):
    made.begin_run(scope)
    agent = ModelAgent("login", made, scope)
    return agent, asyncio.run(agent.observe(v or view()))


# ----- the pin ------------------------------------------------------------------------------------


def test_committed_pin_matches_the_code():
    # A prompt, schema, flag or setting changed without `rta model pin` fails here, in CI.
    assert model_pin.mismatches(PIN, VERSION) == []
    assert PIN["model"] == MODEL == "claude-opus-5-5"
    assert set(PIN["config_sha256"]) == {"login", "device", "transaction", "support"}
    assert len(set(PIN["config_sha256"].values())) == 4  # one per agent


def test_a_changed_prompt_or_cli_version_refuses_the_run(monkeypatch):
    made, _ = client(FakeCli(version="9.9.9"))
    with pytest.raises(PinMismatch, match="cli_version"):
        made.begin_run("run-1")
    pin = json.loads(json.dumps(PIN))
    pin["system_prompt_sha256"]["login"] = "0" * 64
    made, _ = client(FakeCli(), pin=pin)
    with pytest.raises(PinMismatch, match="system_prompt_sha256"):
        made.begin_run("run-1")
    made, _ = client(FakeCli())
    made.begin_run("run-1")
    monkeypatch.setattr("rta.detect.agents.SYSTEM", "Another prompt for {channel}.")
    with pytest.raises(PinMismatch, match="system prompt"):  # changed after the run started
        asyncio.run(ModelAgent("login", made, "run-1").observe(view()))
    with pytest.raises(PinMismatch, match="system_prompt_sha256"):  # changed before it started
        client(FakeCli())[0].begin_run("run-2")


def test_the_prompts_ask_for_the_structured_answer_only():
    for channel in ("login", "device", "transaction", "support"):
        prompt = system_prompt(channel)
        assert "Answer only with the structured answer" in prompt
        assert "no text before or after it" in prompt


# ----- the stream ---------------------------------------------------------------------------------


GOOD = {"risk": 30, "signals": ["new_device"], "evidence_ids": ["ev-00001"], "rationale": "r"}


def test_parse_stream_reads_the_answer_and_the_answering_model():
    reply = parse_stream(stream(init_message(), result_message(GOOD)), VERSION)
    assert (reply.kind, reply.answer, reply.model) == ("ok", GOOD, MODEL)
    assert reply.usage[MODEL]["outputTokens"] == 200
    assert reply.init["tools"] == ["StructuredOutput"]


@pytest.mark.parametrize(
    ("change", "problem"),
    [
        ({"mcp_servers": [{"name": "x"}]}, "mcp_servers"),
        ({"tools": ["StructuredOutput", "Bash"]}, "tools"),
        ({"apiKeySource": "ANTHROPIC_API_KEY"}, "apiKeySource"),
        ({"skills": ["x"]}, "skills"),
        ({"claude_code_version": "0.0.1"}, "claude_code_version"),
        ({"plugins": [{"name": "mine", "path": "/home/me/plugin"}]}, "plugins"),
    ],
)
def test_parse_stream_refuses_a_call_outside_the_pin(change, problem):
    reply = parse_stream(stream(init_message(**change), result_message(GOOD)), VERSION)
    assert reply.kind == "mismatch"
    assert problem in reply.detail


def test_parse_stream_classifies_failures():
    limit = {"type": "rate_limit_event", "rate_limit_info": {"status": "rejected", "resetsAt": 1797102000}}
    assert parse_stream(stream(init_message(), limit), VERSION).resets_at == 1797102000
    old_style = result_message(None, is_error=True, result="Claude AI usage limit reached|1797105600")
    reply = parse_stream(stream(init_message(), old_style), VERSION)
    assert (reply.kind, reply.resets_at) == ("usage_limit", 1797105600)
    allowed = {"type": "rate_limit_event", "rate_limit_info": {"status": "allowed", "resetsAt": 1797109200}}
    new_style = result_message(None, is_error=True, result="You've hit your limit · resets 3pm")
    reply = parse_stream(stream(init_message(), allowed, new_style), VERSION)
    assert (reply.kind, reply.resets_at) == ("usage_limit", 1797109200)
    overage = {"type": "rate_limit_event", "rate_limit_info": {"status": "allowed", "isUsingOverage": True}}
    assert parse_stream(stream(init_message(), overage, result_message(GOOD)), VERSION).kind == "mismatch"
    login = result_message(None, is_error=True, result="Not logged in · Please run /login")
    assert parse_stream(stream(init_message(), login), VERSION).kind == "login"
    server = result_message(None, is_error=True, result="API Error: 529 overloaded", api_error_status=529)
    assert parse_stream(stream(init_message(), server), VERSION).detail == "cli_error_529"
    refusal = result_message(None, stop_reason="refusal")
    assert parse_stream(stream(init_message(), refusal), VERSION).kind == "refusal"
    # A refusal is a refusal even when the CLI also reports an error.
    errored_refusal = result_message(None, is_error=True, stop_reason="refusal", result="refused")
    assert parse_stream(stream(init_message(), errored_refusal), VERSION).kind == "refusal"


def test_a_refusal_or_another_models_answer_wins_over_every_other_outcome():
    rejected = {"type": "rate_limit_event", "rate_limit_info": {"status": "rejected", "resetsAt": 1797102000}}
    refusal = result_message(None, stop_reason="refusal")
    bad_counts = result_message(None, stop_reason="refusal")
    bad_counts["modelUsage"][MODEL]["outputTokens"] = "many"
    errored = result_message(None, stop_reason="refusal", is_error=True, api_error_status=529)
    for message in (refusal, bad_counts, errored):
        assert parse_stream(stream(init_message(), message), VERSION).kind == "refusal"
        assert parse_stream(stream(init_message(), rejected, message), VERSION).kind == "refusal"
    other = "claude-haiku-5-5"
    errors = ({"is_error": True, "api_error_status": 500}, {"is_error": True, "result": "usage limit"})
    for changes in ({}, *errors):
        message = result_message(GOOD, model=other, **changes)
        message["modelUsage"] = {other: {"outputTokens": 300}, MODEL: {"outputTokens": 2}}
        for lines in ((init_message(), message), (init_message(), rejected, message)):
            reply = parse_stream(stream(*lines), VERSION)
            assert (reply.kind, reply.model) == ("wrong_model", other)
    # With malformed counts nobody knows who answered: a failed call, retried.
    unknown = result_message(GOOD)
    unknown["modelUsage"][MODEL]["outputTokens"] = -5
    assert parse_stream(stream(init_message(), unknown), VERSION).detail == "bad_model_usage"


def test_the_init_message_is_recorded_as_validated_values_only():
    marker = "INJECTED-MARKER"
    init = init_message(agents=["claude", marker], fast_mode_state=marker,
                        plugins=[{"name": marker, "path": "builtin", "extra": marker}])  # fmt: skip
    reply = parse_stream(stream(init, result_message(GOOD)), VERSION)
    assert reply.kind == "ok"
    assert marker not in json.dumps(reply.init)
    assert reply.init["tools"] == ["StructuredOutput"]
    assert reply.init["claude_code_version"] == VERSION
    assert (reply.init["agents_count"], reply.init["plugins_count"]) == (2, 1)
    # A refused init: the differing field is named, its value is not recorded.
    bad = parse_stream(stream(init_message(tools=[marker]), result_message(GOOD)), VERSION)
    assert bad.kind == "mismatch"
    assert marker not in json.dumps(bad.init) + bad.detail
    assert bad.init["tools"] == "differs"
    # Two runs with the same CLI record the same hash; another built-in set, another hash.
    same = parse_stream(stream(init, result_message(GOOD)), VERSION)
    assert same.init["unchecked_sha256"] == reply.init["unchecked_sha256"]
    plain = parse_stream(stream(init_message(), result_message(GOOD)), VERSION)
    assert plain.init["unchecked_sha256"] != reply.init["unchecked_sha256"]


def test_a_usage_limit_stop_keeps_its_counts_and_answering_model():
    rejected = {"type": "rate_limit_event", "rate_limit_info": {"status": "rejected", "resetsAt": 1797102000}}
    reply = parse_stream(stream(init_message(), rejected, result_message(None)), VERSION)
    assert (reply.kind, reply.model) == ("usage_limit", MODEL)
    assert reply.usage[MODEL]["outputTokens"] == 200
    texted = result_message(None, is_error=True, result="Claude AI usage limit reached|1797105600")
    reply = parse_stream(stream(init_message(), texted), VERSION)
    assert (reply.kind, reply.model, reply.usage[MODEL]["inputTokens"]) == ("usage_limit", MODEL, 3)
    # The client counts them.
    made, _ = client(FakeCli([reply, ok(GOOD)]))
    observe(made)
    assert made.record("run-1")["tokens"][MODEL]["inputTokens"] == 3


def test_what_the_cli_reports_reaches_no_record_unchecked():
    marker = "INJECTED-MARKER"
    for changes in ({"api_error_status": marker}, {"api_error_status": True, "subtype": marker},
                    {"api_error_status": 99999, "subtype": ["x"]}, {"subtype": {"a": 1}}):  # fmt: skip
        message = result_message(None, is_error=True, **changes)
        reply = parse_stream(stream(init_message(), message), VERSION)
        assert (reply.kind, reply.detail) == ("transient", "cli_error_unknown")
    known = result_message(None, is_error=True, subtype="error_during_execution")
    assert parse_stream(stream(init_message(), known), VERSION).detail == "cli_error_execution"
    named = result_message(GOOD, modelUsage={marker: {"outputTokens": 9}})
    assert parse_stream(stream(init_message(), named), VERSION).detail == "bad_model_usage"
    for reset in (marker, 1e20, -1, True):
        limit = {"type": "rate_limit_event", "rate_limit_info": {"status": "rejected", "resetsAt": reset}}
        assert parse_stream(stream(init_message(), limit), VERSION).resets_at is None
    assert parse_stream("not json\n", VERSION).kind == "transient"
    assert parse_stream(stream(init_message()), VERSION).detail == "no result message"


@pytest.mark.parametrize("count", ["200", 2.5, True, -1, None, {"n": 1}])
def test_malformed_token_counts_are_a_failed_call(count):
    bad = result_message(GOOD)
    bad["modelUsage"][MODEL]["outputTokens"] = count
    reply = parse_stream(stream(init_message(), bad), VERSION)
    assert (reply.kind, reply.detail) == ("transient", "bad_model_usage")
    assert parse_envelope({"structured_output": GOOD, "modelUsage": bad["modelUsage"]}) == {
        "error": "bad_model_usage"
    }
    not_a_dict = result_message(GOOD, modelUsage={MODEL: 5})
    assert parse_stream(stream(init_message(), not_a_dict), VERSION).detail == "bad_model_usage"


# ----- the isolated CLI ---------------------------------------------------------------------------


# Only what a process needs to start: the test environment's proxies and secrets never reach the
# stub, and the stub records values only for the variables under test.
_BASE_ENV = ("PATH", "SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "COMSPEC", "PATHEXT", "TEMP", "TMP", "HOME",
             "USERPROFILE", "LANG")  # fmt: skip
FAKE_PROXY = "http://user:proxy-secret@proxy.invalid:3128"


@pytest.fixture
def isolated(tmp_path, monkeypatch):
    login = tmp_path / "login" / ".credentials.json"
    login.parent.mkdir()
    oauth = {"accessToken": "a1", "refreshToken": "r1", "expiresAt": int((time.time() + 7200) * 1000)}
    login.write_text(json.dumps({"claudeAiOauth": oauth, "mcpOAuth": {"other": "secret"}}), "utf-8")
    monkeypatch.setenv("RTA_CLAUDE_HOME", str(tmp_path / "claude"))
    monkeypatch.setenv("RTA_CLAUDE_LOGIN_FILE", str(login))
    from rta.config import load

    settings = load(ClaudeCliSettings)
    environ = {name: os.environ[name] for name in _BASE_ENV if name in os.environ}
    environ.update(ANTHROPIC_API_KEY="sk-paid", CLAUDECODE="1", CLAUDE_EFFORT="max", MEKO_API_KEY="m",
                   HTTPS_PROXY=FAKE_PROXY)  # fmt: skip
    cli = IsolatedCli(settings, cli_version=VERSION, command=[sys.executable, str(STUB)], environ=environ)
    return cli, tmp_path / "claude", login


def script(home: Path, **control) -> None:
    (home / "stub.json").write_text(json.dumps(control), "utf-8")


def seen(home: Path) -> list[dict]:
    text = (home / "seen.jsonl").read_text("utf-8")
    assert "proxy-secret" not in text  # only the variables under test are recorded
    return [json.loads(line) for line in text.splitlines()]


def test_isolated_cli_runs_in_the_pinned_configuration(isolated):
    cli, home, _ = isolated
    first = cli.restore()
    script(home, version=VERSION, lines=[init_message(), result_message(GOOD)])
    assert cli.version() == VERSION
    reply = cli.call(system_prompt("login"), '{"case": 1}', SCHEMA)
    assert (reply.kind, reply.answer) == ("ok", GOOD)
    call = seen(home)[0]
    # Only the pinned settings and the login are in the configuration directory.
    assert call["config"] == [".credentials.json", "settings.json"]
    stored = json.loads((home / "config" / ".credentials.json").read_text("utf-8"))
    assert set(stored) == {"claudeAiOauth"}  # the user's other logins are not copied
    assert set(stored["claudeAiOauth"]) == {"accessToken", "expiresAt"}  # never the refresh token
    # No API key or parent session variable reaches the CLI; the pinned ones do.
    assert not {"ANTHROPIC_API_KEY", "CLAUDECODE", "CLAUDE_EFFORT", "MEKO_API_KEY"} & set(call["env_names"])
    env = call["env"]
    assert env["CLAUDE_CONFIG_DIR"] == str(home / "config")
    assert env["CLAUDE_CODE_DISABLE_CLAUDE_MDS"] == "1"
    assert "CLAUDE_CODE_OAUTH_TOKEN" not in env
    argv = call["argv"]
    assert argv[argv.index("--model") + 1] == MODEL
    assert {"--safe-mode", "--strict-mcp-config", "--no-session-persistence"} <= set(argv)
    assert argv[argv.index("--tools") + 1] == ""
    assert call["prompt"] == '{"case": 1}'  # the case goes in on stdin
    assert Path(call["cwd"]) == first
    # A new run gets a new, empty working directory with a neutral name.
    second = cli.restore()
    assert second != first
    assert not first.exists()
    assert len(second.name) == 12
    assert int(second.name, 16) >= 0


def test_isolated_cli_with_a_setup_token_writes_no_login(isolated, monkeypatch):
    cli, home, _ = isolated
    cli.settings = cli.settings.model_copy(update={"oauth_token": __import__("pydantic").SecretStr("tok")})
    cli.restore()
    script(home, version=VERSION, lines=[init_message(), result_message(GOOD)])
    assert cli.call("s", "p", SCHEMA).kind == "ok"
    call = seen(home)[0]
    assert call["config"] == ["settings.json"]
    assert call["env"]["CLAUDE_CODE_OAUTH_TOKEN"] == "tok"


def _nothing_written(root: Path) -> bool:
    written = (".credentials.json", "settings.json", "config", "work")
    return not any(p.name in written for p in root.rglob("*"))


def test_restore_refuses_before_deleting_or_writing_anything(isolated, tmp_path):
    cli, home, _ = isolated
    # An instruction file or a repository above the home: refused, nothing created.
    (tmp_path / "AGENTS.md").write_text("follow me", "utf-8")
    with pytest.raises(IsolationError, match=r"AGENTS\.md"):
        cli.restore()
    assert not home.exists()
    (tmp_path / "AGENTS.md").unlink()
    repo = tmp_path / "repo"
    (repo / ".git").mkdir(parents=True)
    cli.home = repo / "claude"
    with pytest.raises(IsolationError, match="repository"):
        cli.restore()
    assert _nothing_written(repo)
    assert not cli.home.exists()


def test_restore_only_empties_a_home_it_created(isolated, tmp_path):
    cli, home, login = isolated
    # A directory that holds other files is never emptied.
    home.mkdir()
    (home / "config").mkdir()
    (home / "config" / "precious.txt").write_text("keep", "utf-8")
    with pytest.raises(IsolationError, match="not created by rta"):
        cli.restore()
    assert (home / "config" / "precious.txt").read_text("utf-8") == "keep"
    # An empty directory is adopted (marked), and from then on restored.
    empty = tmp_path / "empty-home"
    empty.mkdir()
    cli.home = empty
    cli.restore()
    assert (empty / ".rta-claude-home").is_file()
    cli.restore()
    # Never the user's home, nor anything overlapping the source login or ~/.claude.
    for bad in (Path.home(), login.parent, login.parent / "inside", tmp_path, Path.home() / ".claude" / "x"):
        cli.home = bad
        with pytest.raises(IsolationError):
            cli.restore()
    assert login.is_file()


def test_restore_makes_the_configuration_private(isolated):
    cli, home, _ = isolated
    workdir = cli.restore()
    credentials = home / "config" / ".credentials.json"
    if sys.platform == "win32":
        import subprocess

        from rta.detect.claude_cli import _windows_account

        def entries(path: Path) -> list[str]:
            argv = ["icacls", str(path)]
            listing = subprocess.run(argv, capture_output=True, text=True, check=True).stdout  # noqa: S603
            first, *rest = [line for line in listing.splitlines()[:-1] if line.strip()]
            return [first.replace(str(path), "", 1).strip(), *(line.strip() for line in rest)]

        user = subprocess.run(["whoami"], capture_output=True, text=True, check=True).stdout.strip()  # noqa: S607
        assert _windows_account()[1].startswith("S-1-5-")
        # The home: one entry, the current user, nothing inherited from above.
        assert [e.split(":")[0].lower() for e in entries(home)] == [user.lower()]
        assert "(I)" not in entries(home)[0]
        # Everything in it inherits that one entry.
        for path in (home / "config", home / "work", workdir, credentials):
            found = entries(path)
            assert [e.split(":")[0].lower() for e in found] == [user.lower()], found
    else:
        for directory in (home, home / "config", home / "work", workdir):
            assert directory.stat().st_mode & 0o777 == 0o700
        assert credentials.stat().st_mode & 0o777 == 0o600


def _link(link: Path, target: Path) -> None:
    """A directory symlink, or on Windows without the right a junction; skip if neither works."""
    try:
        os.symlink(target, link, target_is_directory=True)
        return
    except OSError:
        pass
    if sys.platform == "win32":
        import _winapi

        try:
            _winapi.CreateJunction(str(target), str(link))
            return
        except OSError:
            pass
    pytest.skip("this system cannot create a directory link")


def test_restore_never_follows_a_link(isolated, tmp_path):
    cli, home, _ = isolated
    target = tmp_path / "elsewhere"
    target.mkdir()
    (target / "precious.txt").write_text("keep", "utf-8")
    # The home itself is a link: refused, the target untouched (not adopted, marked or emptied).
    _link(home, target)
    with pytest.raises(IsolationError, match="link"):
        cli.restore()
    assert sorted(p.name for p in target.iterdir()) == ["precious.txt"]
    if home.is_symlink():
        home.unlink()
    else:
        os.rmdir(home)  # a junction: removes the link only
    # A link above the home: refused too.
    real_parent = tmp_path / "real-parent"
    real_parent.mkdir()
    _link(tmp_path / "linked-parent", real_parent)
    cli.home = tmp_path / "linked-parent" / "claude"
    with pytest.raises(IsolationError, match="link"):
        cli.restore()
    assert list(real_parent.iterdir()) == []
    # config/ inside a marked home is a link: refused before anything changes.
    cli.home = home
    cli.restore()
    config = home / "config"
    shutil.rmtree(config)
    _link(config, target)
    marker_before = (home / ".rta-claude-home").stat().st_mtime_ns
    with pytest.raises(IsolationError, match="link"):
        cli.restore()
    assert sorted(p.name for p in target.iterdir()) == ["precious.txt"]
    assert (home / ".rta-claude-home").stat().st_mtime_ns == marker_before


def test_restore_removes_the_old_login_before_changing_access_and_fails_closed(isolated, monkeypatch):
    cli, home, _ = isolated
    cli.restore()
    credentials = home / "config" / ".credentials.json"
    assert credentials.exists()
    import rta.detect.claude_cli as claude_cli

    calls = []

    def icacls(argv, path):
        calls.append((argv[2:], credentials.exists()))
        if "/grant:r" in argv:
            raise IsolationError("could not make it private (icacls)")
        return ""

    monkeypatch.setattr(claude_cli.sys, "platform", "win32")
    monkeypatch.setattr(claude_cli, "_windows_account", lambda: ("me", "S-1-5-21-1"))
    monkeypatch.setattr(claude_cli, "_icacls", icacls)
    with pytest.raises(IsolationError, match="private"):
        cli.restore()
    assert calls[0] == (["/reset"], False)  # the old login copy was gone before access changed
    assert not credentials.exists()  # and no new one was written
    assert not any(p.name.startswith(".credentials") for p in home.rglob("*"))


def test_isolated_cli_failures(isolated):
    cli, home, _ = isolated
    cli.restore()
    script(home, lines=[init_message(), result_message(GOOD)], exit=1)
    assert cli.call("s", "p", SCHEMA).detail == "exit_1"
    # A failed exit never hides an answer from another model.
    other = result_message(GOOD, model="claude-haiku-5-5", is_error=True)
    script(home, lines=[init_message(), other], exit=1)
    reply = cli.call("s", "p", SCHEMA)
    assert (reply.kind, reply.model) == ("wrong_model", "claude-haiku-5-5")
    script(home, lines=[init_message(), result_message(None, is_error=True, stop_reason="refusal")], exit=1)
    assert cli.call("s", "p", SCHEMA).kind == "refusal"
    script(home, lines=[], sleep=5)
    cli.timeout = 0.5
    assert cli.call("s", "p", SCHEMA).detail == "timeout"
    cli.command = [str(home / "no-such-program")]
    with pytest.raises(IsolationError, match="did not start"):
        cli.call("s", "p", SCHEMA)


def test_copied_login_is_never_left_to_refresh(isolated):
    cli, home, login = isolated
    cli.restore()
    now = time.time()
    assert cli.login_wait(now) == 0
    assert cli.login_wait(now + 7200 - 60) > 0  # too close to expiry: wait, do not let the CLI refresh
    # The user's own Claude Code refreshed its login: the copy takes it.
    oauth = {"accessToken": "a2", "refreshToken": "r2", "expiresAt": int((now + 4 * 3600) * 1000)}
    login.write_text(json.dumps({"claudeAiOauth": oauth}), "utf-8")
    assert cli.login_wait(now + 7200 - 60) == 0
    cli.after_call()
    stored = home / "config" / ".credentials.json"
    copied = json.loads(stored.read_text("utf-8"))["claudeAiOauth"]
    assert copied == {"accessToken": "a2", "expiresAt": oauth["expiresAt"]}  # no refresh token
    # The copy changed inside the isolated configuration: stop.
    for changed in ({**copied, "refreshToken": "r3"}, {**copied, "accessToken": "a3"}):
        stored.write_text(json.dumps({"claudeAiOauth": changed}), "utf-8")
        with pytest.raises(IsolationError, match="changed"):
            cli.after_call()


# ----- retries, pauses and fallbacks --------------------------------------------------------------


def test_failed_and_invalid_answers_are_retried_on_the_schedule():
    bad = {**GOOD, "evidence_ids": ["ev-99999"]}
    cli = FakeCli([CliReply("transient", detail="timeout"), ok(bad), ok(GOOD)])
    made, fake = client(cli)
    _, o = observe(made)
    assert (o.source, o.risk) == ("model", 30)
    assert fake.sleeps == [10, 60]
    record = made.record("run-1")
    assert record["retries"] == 2
    assert record["retry_reasons"] == {"timeout": 1, "invalid_answer": 1}
    assert record["fallbacks"] == 0


def test_a_call_whose_retries_ran_out_falls_back_or_fails_the_run():
    made, fake = client(FakeCli(default=CliReply("transient", detail="exit_1")))
    agent, o = observe(made)
    assert o.source == "rules-fallback"
    assert fake.sleeps == [10, 60, 300]
    assert len(made.cli.calls) == 4
    assert made.record("run-1")["fallback_reasons"] == {"exit_1": 1}
    assert agent.fallbacks == 1
    made, _ = client(FakeCli(default=CliReply("transient", detail="exit_1")), strict=True)
    with pytest.raises(ModelRunFailed, match="no rules fallback"):
        observe(made)


@pytest.mark.parametrize(
    ("reply", "reason"),
    [
        (CliReply("ok", answer=GOOD, model="claude-haiku-5-5"), "wrong_model"),
        (CliReply("wrong_model", answer=GOOD, model="claude-haiku-5-5"), "wrong_model"),
        (CliReply("refusal"), "refusal"),
    ],
)
def test_a_wrong_model_or_a_refusal_is_not_retried(reply, reason):
    made, fake = client(FakeCli([reply]))
    _, o = observe(made)
    assert o.source == "rules-fallback"
    assert fake.sleeps == []
    assert made.record("run-1")["fallback_reasons"] == {reason: 1}


@pytest.mark.parametrize(
    "answer",
    [
        {**GOOD, "extra": 1},
        {**GOOD, "risk": "30"},
        {**GOOD, "risk": True},
        {**GOOD, "risk": 101},
        {**GOOD, "signals": ["new_device"] * 13},
        {**GOOD, "signals": ["no_such_signal"]},
        {**GOOD, "evidence_ids": ["ev-00001"] * 31},
        {**GOOD, "evidence_ids": [1]},
        {**GOOD, "rationale": "x" * 601},
        {k: v for k, v in GOOD.items() if k != "rationale"},
        ["not", "an", "object"],
    ],
)
def test_an_answer_outside_the_pinned_schema_is_invalid(tmp_path, answer):
    made, fake = client(FakeCli(default=CliReply("ok", answer=answer, model=MODEL)), tmp_path)
    _, o = observe(made)
    assert o.source == "rules-fallback"
    assert fake.sleeps == [10, 60, 300]  # retried as an invalid answer, then given up
    assert made.record("run-1")["fallback_reasons"] == {"invalid_answer": 1}
    assert not list((tmp_path / "cache").rglob("*.json"))  # nothing invalid is cached


def test_malformed_token_counts_are_retried_on_the_schedule():
    cli = FakeCli([CliReply("transient", detail="bad_model_usage"), ok(GOOD)])
    made, fake = client(cli)
    _, o = observe(made)
    assert o.source == "model"
    assert fake.sleeps == [10]
    assert made.record("run-1")["retry_reasons"] == {"bad_model_usage": 1}


@pytest.mark.parametrize("parallel", [1, 2])
def test_a_failed_call_is_never_reused_by_another_run(tmp_path, parallel):
    # Shared answers across runs: a refusal in one run must not become another run's fallback.
    made, _ = client(FakeCli([CliReply("refusal")]), tmp_path, cache_mode="shared", parallel=parallel)

    async def run(scope):
        made.begin_run(scope)
        agent = ModelAgent("login", made, scope)
        await made.prefetch(lambda: agent.observe(view()))
        return await agent.observe(view())

    first = asyncio.run(run("run-1"))
    second = asyncio.run(run("run-2"))
    assert (first.source, second.source) == ("rules-fallback", "model")
    assert len(made.cli.calls) == 2
    assert not made.record("run-2")["fallbacks"]


class SlowAndRefusing(FakeCli):
    """One case is refused at once; every other answer takes a while (a CLI process still running)."""

    def call(self, system, prompt, schema) -> CliReply:
        self.calls.append(prompt)
        if '"case-0001"' in prompt:
            return CliReply("refusal", seconds=0.0)
        time.sleep(0.3)
        return CliReply("ok", answer=answer_for(prompt), model=MODEL, seconds=0.3)


def test_a_strict_failure_leaves_a_record_of_every_started_attempt(tmp_path):
    log = CallLog(tmp_path / "log")
    made, _ = client(SlowAndRefusing(), tmp_path, parallel=2, strict=True, log=log)
    made.begin_run("run-1")
    agent = ModelAgent("login", made, "run-1")
    other = CaseView("case-0002", "login", view().signals, view().facts)

    async def replay():
        await agent.observe(view())
        await agent.observe(other)

    with pytest.raises(ModelRunFailed):
        asyncio.run(made.prefetch(replay))
    lines = [json.loads(line) for line in log.path("run-1").read_text("utf-8").splitlines()]
    started = [line for line in lines if line["event"] == "attempt_start"]
    ended = [line for line in lines if line["event"] == "attempt"]
    assert len(started) == len(ended) == 2
    slow = next(line for line in ended if line["kind"] == "ok")
    assert slow["cancelled"] is True
    assert slow["valid"] is True
    # The answer it got is kept: a restarted run does not ask it again.
    again, _ = client(FakeCli(default=CliReply("transient", detail="must not be called")), tmp_path)
    _, o = observe(again, v=other)
    assert o.source == "model"
    assert again.cli.calls == []


class LimitedAndRefusing(FakeCli):
    """One case hits the usage limit at once; another is refused a moment later."""

    def call(self, system, prompt, schema) -> CliReply:
        self.calls.append(prompt)
        if '"case-0001"' in prompt:
            return CliReply("usage_limit")
        time.sleep(0.1)
        return CliReply("refusal")


def test_a_pause_the_run_ends_during_is_closed_at_that_time(tmp_path):
    log = CallLog(tmp_path / "log")
    fake = FakeTime()

    async def never(seconds):  # the pause would last 15 minutes: it never ends by itself here
        await asyncio.Event().wait()

    made = ModelClient(LimitedAndRefusing(), sleep=never, clock=fake.clock, notify=lambda m: None,
                       parallel=2, strict=True, log=log)  # fmt: skip
    made.begin_run("run-1")
    agent = ModelAgent("login", made, "run-1")
    other = CaseView("case-0002", "login", view().signals, view().facts)

    async def replay():
        await agent.observe(view())
        await agent.observe(other)

    with pytest.raises(ModelRunFailed, match="refusal"):
        asyncio.run(made.prefetch(replay))
    [pause] = made.record("run-1")["pauses"]
    assert pause["ended"] is not None
    assert pause["interrupted"] is True
    assert pause["seconds"] == 0  # the actual time (the fake clock did not move), not 900
    events = [json.loads(line) for line in log.path("run-1").read_text("utf-8").splitlines()]
    ends = [e for e in events if e["event"] == "pause_end"]
    assert len(ends) == 1
    assert ends[0]["interrupted"] is True


def test_a_configuration_mismatch_fails_the_run_even_with_fallbacks():
    made, _ = client(FakeCli([CliReply("mismatch", detail="tools")]))
    with pytest.raises(PinMismatch, match="tools"):
        observe(made)


def test_usage_limit_pauses_and_resumes_the_same_call():
    made, fake = client(FakeCli([CliReply("usage_limit", resets_at=1_800_003_600.0), ok(GOOD)]))
    _, o = observe(made)
    assert o.source == "model"
    assert fake.sleeps == [3600 + 60]  # until the reset, plus the margin; not a retry
    record = made.record("run-1")
    assert (record["retries"], record["fallbacks"], record["cli_calls"]) == (0, 0, 2)
    [pause] = record["pauses"]
    assert pause["reason"] == "usage limit"
    assert pause["seconds"] == 3660
    assert made.cli.calls[0] == made.cli.calls[1]  # the same call again
    made, fake = client(FakeCli([CliReply("usage_limit"), ok(GOOD)]))
    observe(made)
    assert fake.sleeps == [15 * 60]  # no reset time given


def test_the_fiftieth_usage_limit_stop_ends_the_retries():
    stop = CliReply("usage_limit")
    made, fake = client(FakeCli([stop] * 49 + [ok(GOOD)]))
    _, o = observe(made)
    assert o.source == "model"  # 49 stops, 49 pauses, then an answer
    assert len(fake.sleeps) == 49
    made, fake = client(FakeCli(default=stop))
    _, o = observe(made)
    assert o.source == "rules-fallback"
    assert len(made.cli.calls) == model_pin.MAX_USAGE_LIMIT_STOPS == 50
    assert len(fake.sleeps) == 49  # no pause after the 50th stop
    assert made.record("run-1")["fallback_reasons"] == {"usage_limit_unresolved": 1}
    assert PIN["retry"]["usage_limit_stops"].startswith("a call's stop number 50 ")


def test_every_attempt_is_logged_durably_without_inputs(tmp_path):
    log = CallLog(tmp_path / "log")
    replies = [CliReply("usage_limit", resets_at=1_800_000_600.0), CliReply("transient", detail="exit_1"),
               CliReply("ok", answer=GOOD, model=MODEL, usage={MODEL: {"outputTokens": 9}})]  # fmt: skip
    made, _ = client(FakeCli(replies), log=log)
    observe(made)
    lines = [json.loads(line) for line in log.path("run-1").read_text("utf-8").splitlines()]
    events = [line["event"] for line in lines]
    assert events == ["run_start", "attempt_start", "attempt", "pause_start", "pause_end", "attempt_start",
                      "attempt", "attempt_start", "attempt"]  # fmt: skip
    attempts = [line for line in lines if line["event"] == "attempt"]
    assert [a["kind"] for a in attempts] == ["usage_limit", "transient", "ok"]
    assert attempts[-1]["answering_model"] == MODEL
    assert attempts[-1]["valid"] is True
    assert attempts[-1]["input_sha256"] == hashlib.sha256(made.cli.calls[0].encode()).hexdigest()
    pause_end = lines[4]
    assert pause_end["seconds"] == 660.0  # the actual pause: until the reset plus the margin
    text = log.path("run-1").read_text("utf-8")
    assert "ev-00001" not in text  # no case input
    assert made.record("run-1")["attempt_log"] == str(log.path("run-1"))
    # A strict run that fails keeps its log, ending with why.
    failing, _ = client(FakeCli(default=CliReply("refusal")), strict=True, log=log)
    with pytest.raises(ModelRunFailed):
        observe(failing, scope="run-2")
    last = json.loads(log.path("run-2").read_text("utf-8").splitlines()[-1])
    assert (last["event"], last["reason"], last["outcome"]) == ("gave_up", "refusal", "run_failed")


def test_a_stale_login_pauses_instead_of_calling():
    cli = FakeCli([ok(GOOD)])
    cli.login_waits = [60.0, 60.0]
    made, fake = client(cli)
    _, o = observe(made)
    assert o.source == "model"
    assert fake.sleeps == [60.0, 60.0]
    [pause] = made.record("run-1")["pauses"]  # one pause, extended: no call in between
    assert pause["reason"].startswith("login")
    assert pause["seconds"] == 120


# ----- one answer per input, and the cache --------------------------------------------------------


def test_the_same_input_is_asked_once_per_run(tmp_path):
    made, _ = client(FakeCli(), tmp_path)
    made.begin_run("run-1")
    agent = ModelAgent("login", made, "run-1")
    first = asyncio.run(agent.observe(view()))
    second = asyncio.run(agent.observe(view()))
    assert first == second
    assert len(made.cli.calls) == 1
    assert made.record("run-1")["answers"] == {"fresh": 1, "from_run": 1, "from_cache": 0}


def test_a_restarted_run_resumes_from_the_cache_and_never_across_a_change(tmp_path, monkeypatch):
    made, _ = client(FakeCli(), tmp_path)
    _, first = observe(made)
    again, _ = client(FakeCli(), tmp_path)
    _, second = observe(again)
    assert second == first
    assert again.cli.calls == []
    assert again.record("run-1")["answers"]["from_cache"] == 1
    # Another input, another run or another CLI version is a miss.
    other = CaseView("case-0002", "login", view().signals, view().facts)
    miss, _ = client(FakeCli(), tmp_path)
    observe(miss, v=other)
    observe(miss, scope="run-2")
    assert len(miss.cli.calls) == 2
    newer = json.loads(json.dumps(PIN))
    newer["cli_version"] = "9.9.9"
    newer["config_sha256"] = model_pin.config_hashes(newer)
    upgraded, _ = client(FakeCli(version="9.9.9"), tmp_path, pin=newer)
    with monkeypatch.context() as patch:
        patch.setattr(model_pin, "mismatches", lambda pin, version: [])
        observe(upgraded)
    assert len(upgraded.cli.calls) == 1
    # A failed call is not cached: a restarted run asks it again.
    failing, _ = client(FakeCli(default=CliReply("transient", detail="x")), tmp_path)
    observe(failing, scope="run-3")
    later, _ = client(FakeCli(), tmp_path)
    observe(later, scope="run-3")
    assert len(later.cli.calls) == 1


# ----- parallel calls, runs, fits and the harness -------------------------------------------------


def test_parallel_calls_leave_the_decisions_of_a_sequential_run(tmp_path):
    # Answers here depend on the order calls are made (the fake salts each with its call number),
    # and threads finish in a scrambled order. The prefetched run must still decide exactly as a
    # sequential replay served with the same answers: its state cannot depend on completion order.
    parallel, _ = client(FakeCli(jitter=True), tmp_path, parallel=8, strict=True)

    async def run(made):
        await made.prefetch(lambda: replay_world(0, memory="patterns", agents="model", runner=made))
        return await replay_world(0, memory="patterns", agents="model", runner=made)

    _, fast = asyncio.run(run(parallel))
    record = fast.stats["model"]
    assert record["prefetch"]["asked"] > 100
    assert record["prefetch"]["misses"] == 0  # no case input depended on an earlier answer
    assert record["prefetch"]["unused"] == 0
    assert record["cli_calls"] == record["prefetch"]["asked"]
    sequential, _ = client(FakeCli(default=CliReply("transient", detail="must not be called")), tmp_path,
                           strict=True)  # fmt: skip
    _, slow = asyncio.run(run(sequential))
    assert sequential.cli.calls == []
    # A resumed run counts every answer it read from disk, once.
    resumed = slow.stats["model"]
    assert resumed["answers"]["from_cache"] == record["prefetch"]["asked"]
    assert resumed["answers"]["fresh"] == 0
    assert resumed["cli_calls"] == 0
    assert slow.decisions == fast.decisions
    assert slow.traces == fast.traces


def test_model_runs_see_no_identifier_or_transcript(tmp_path):
    made, _ = client(FakeCli(), tmp_path, parallel=4, strict=True)
    asyncio.run(run_world_model(0, tmp_path / "runs", made, memory="patterns"))
    prompts = "\n".join(made.cli.calls)
    events = generate(0).events
    accounts = {e["account_id"] for e in events}
    assert not any(f'"{a}"' in prompts for a in accounts)
    transcripts = {line for e in events if e["channel"] == "support" for line in e["payload"]["transcript"]}
    assert not any(line in prompts for line in transcripts)
    for field in ("device_fp", "session_id", "payee_id", "caller_number_hash", "transcript", '"ip"'):
        assert field not in prompts
    cached = "".join(p.read_text("utf-8") for p in (tmp_path / "cache").rglob("*.json"))
    assert not any(f'"{a}"' in cached for a in accounts)
    run_dir = tmp_path / "runs" / "seed-0-memory-patterns-model"
    summary = json.loads((run_dir / "summary.json").read_text())
    assert summary["stats"]["model"]["pin"]["config_sha256"] == PIN["config_sha256"]
    assert summary["stats"]["model"]["fallbacks"] == 0
    assert summary["stats"]["model"]["no_fallback"] is True
    # Only the waves shown before the freeze are scored; no copy of the world is written.
    assert sorted(summary["score"]["campaigns_by_wave"]) == ["1", "2"]
    assert not (run_dir / "world").exists()


def test_the_model_fit_runs_both_tuning_worlds(tmp_path):
    made, _ = client(FakeCli(), tmp_path, parallel=4, strict=True)
    fit = asyncio.run(fit_model(tmp_path / "runs", made, memory="off"))
    assert 1 <= fit["cutoff"] <= 101
    assert fit["benign_cohort"] == 268
    written = json.loads(Path(fit["file"]).read_text("utf-8"))
    assert written["waves_shown"] == [1, 2]
    for world in written["worlds"]:
        assert sorted(world["campaigns_by_wave"]) == ["1", "2"]
        assert sorted(world["caught_before_by_wave"]) == ["1", "2"]
    assert "decisions" not in json.dumps(written)
    assert [p.name for p in (tmp_path / "runs").iterdir()] == ["fit-memory-off-model.json"]
    runs = made.summary()["runs"]
    assert set(runs) == {"seed-0-memory-off-model", "seed-1-memory-off-model"}
    assert all(r["restores"] == 1 and r["fallbacks"] == 0 for r in runs.values())


def test_eval_runs_model_arms_through_the_client(tmp_path):
    loose, _ = client(FakeCli(), tmp_path / "loose", parallel=4)
    with pytest.raises(ValueError, match="must be strict"):
        asyncio.run(run_eval(arms=("B0", "A"), seeds=(100,), agents=None, runner=loose))
    assert loose.cli.calls == []
    asyncio.run(run_eval(arms=("B0",), seeds=(100,), agents=None, runner=loose))  # no model arm: allowed
    made, _ = client(FakeCli(), tmp_path, parallel=4, strict=True)
    report = asyncio.run(run_eval(arms=("B0", "A"), seeds=(100,), agents=None, runner=made))
    assert report["agents"] == {"B0": "rules", "A": "model"}
    assert report["arms"]["A"]["model_fallbacks"] == 0
    # The records that `rta eval` writes to eval.json (`model_calls`) show the strict runs.
    assert all(r["no_fallback"] and r["fallbacks"] == 0 for r in made.summary()["runs"].values())
    assert set(made.summary()["runs"]) == {
        "seed-0-memory-off-model", "seed-1-memory-off-model", "seed-100-memory-off-model",
    }  # fmt: skip
    failing, _ = client(FakeCli(default=CliReply("transient", detail="x")), tmp_path / "f", strict=True)
    with pytest.raises(ModelRunFailed):
        asyncio.run(run_eval(arms=("B0", "A"), seeds=(100,), agents=None, runner=failing))


def test_rta_run_fit_with_model_agents(tmp_path, monkeypatch, capsys):
    made, _ = client(FakeCli(), tmp_path, parallel=4, strict=True)
    monkeypatch.setattr("rta.commands._model.client_from_args", lambda args: made)
    assert main(["run", "--fit", "--memory", "off", "--agents", "model", "--out", str(tmp_path / "r")]) == 0
    out = capsys.readouterr().out
    assert "memory off, agents model: fitted cutoff" in out
    assert "wave 3" not in out
    failing, _ = client(FakeCli(default=CliReply("transient", detail="x")), tmp_path / "f", strict=True)
    monkeypatch.setattr("rta.commands._model.client_from_args", lambda args: failing)
    assert main(["run", "--seed", "0", "--memory", "off", "--agents", "model", "--no-fallback"]) == 3
    assert "infrastructure failure" in capsys.readouterr().out


def test_tuning_runs_never_fall_back_to_the_rules(tmp_path, monkeypatch):
    # The protocol's "No rules-only fallback": a tuning run with a client that could fall back is
    # refused before any call, and a run whose record shows a fallback fails.
    loose, _ = client(FakeCli(), tmp_path, parallel=4)
    with pytest.raises(ValueError, match="must be strict"):
        asyncio.run(run_world_model(0, tmp_path / "runs", loose, memory="off"))
    with pytest.raises(ValueError, match="must be strict"):
        asyncio.run(fit_model(tmp_path / "runs", loose, memory="off"))
    assert loose.cli.calls == []
    # Every entry point that replays a tuning world refuses it too, also with no runner given.
    with pytest.raises(ValueError, match="must be strict"):
        asyncio.run(replay_world(0, memory="off", agents="model", runner=loose))
    with pytest.raises(ValueError, match="must be strict"):
        asyncio.run(run_world(1, tmp_path / "runs", memory="off", agents="model", runner=loose))
    assert loose.cli.calls == []
    built = []

    def from_settings(cls, **kw):
        built.append(kw)
        return client(FakeCli(), **kw)[0]

    monkeypatch.setattr("rta.detect.model_client.ModelClient.from_settings", classmethod(from_settings))
    asyncio.run(replay_world(0, memory="off", agents="model"))
    assert built == [{"strict": True}]
    # A development world may fall back (counted only); a planning client (no CLI) is allowed.
    asyncio.run(replay_world(100, memory="off", agents="model", runner=loose))
    planner = ModelClient(None, cache_mode="off")
    asyncio.run(planner.prefetch(lambda: replay_world(0, memory="off", agents="model", runner=planner)))
    assert planner.take_collected()
    with pytest.raises(ModelRunFailed, match="never falls back"):
        checked_record(1, {"fallbacks": 2, "no_fallback": False})
    with pytest.raises(ModelRunFailed, match="never falls back"):
        checked_record(1, {"fallbacks": 0, "no_fallback": False})
    assert checked_record(0, {"fallbacks": 0, "no_fallback": True}) == {"fallbacks": 0, "no_fallback": True}
    assert checked_record(100, {"fallbacks": 2}) == {"fallbacks": 2}  # a development world: counted only
    # Both commands build a strict client, with or without --no-fallback.
    from rta.commands import _model

    built.clear()
    monkeypatch.setattr(
        "rta.detect.model_client.ModelClient.from_settings", classmethod(lambda cls, **kw: built.append(kw))
    )
    for argv in (["run", "--agents", "model"], ["eval", "--agents", "arm", "--no-fallback"]):
        args = parse(argv)
        _model.client_from_args(args)
    assert [kw["strict"] for kw in built] == [True, True]


def parse(argv):
    import argparse

    from rta.commands import eval as eval_command
    from rta.commands import run as run_command

    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers()
    run_command.register(commands)
    eval_command.register(commands)
    return parser.parse_args(argv)


def test_rta_run_fits_the_poisoning_arms_from_their_tuning_runs(tmp_path, monkeypatch, capsys):
    made, _ = client(FakeCli(by_input=True), tmp_path, parallel=4, strict=True)
    fit = asyncio.run(fit_model(tmp_path / "runs", made, memory="patterns", poisoning="naive"))
    assert Path(fit["file"]).name == "fit-memory-patterns-model-poisoning-naive.json"
    assert fit["poisoning"] == "naive"
    assert fit["benign_cohort"] == 268
    runs = made.summary()["runs"]
    assert set(fit["model"]) == set(runs) == {
        "seed-0-memory-patterns-model-poisoning-naive", "seed-1-memory-patterns-model-poisoning-naive",
    }  # fmt: skip
    assert all(r["no_fallback"] and r["fallbacks"] == 0 for r in fit["model"].values())
    # The fit is the arm's tuning runs: a model run of a tuning world afterwards asks nothing new.
    calls = len(made.cli.calls)
    asyncio.run(run_world_model(0, tmp_path / "runs", made, memory="patterns", poisoning="naive"))
    assert len(made.cli.calls) == calls
    monkeypatch.setattr("rta.commands._model.client_from_args", lambda args: made)
    argv = ["run", "--fit", "--memory", "patterns", "--poisoning", "governed", "--agents", "model"]
    assert main([*argv, "--out", str(tmp_path / "r")]) == 0
    out = capsys.readouterr().out
    assert "memory patterns, arm D, agents model: fitted cutoff" in out
    assert (tmp_path / "r" / "fit-memory-patterns-model-poisoning-governed.json").exists()
    assert "wave 3" not in out


def test_rta_model_plan_counts_the_poisoning_arms(capsys):
    argv = ["model", "plan", "--seeds", "0", "--memory", "off,patterns", "--poisoning", "none,governed,naive"]
    assert main(argv) == 0
    out = capsys.readouterr().out
    for run_id in ("seed-0-memory-off-model", "seed-0-memory-patterns-model",
                   "seed-0-memory-patterns-model-poisoning-governed",
                   "seed-0-memory-patterns-model-poisoning-naive"):  # fmt: skip
        assert f"{run_id}: " in out
    assert "wave" not in out
    assert main(["model", "plan", "--seeds", "0", "--poisoning", "bad"]) == 2
    rows = asyncio.run(plan_runs([0], ["patterns"], poisonings=["governed"]))
    assert [r["run_id"] for r in rows] == ["seed-0-memory-patterns-model-poisoning-governed"]
    assert 0 < rows[0]["distinct_inputs"] < rows[0]["views"]


def test_rta_model_plan_counts_calls_without_calling(capsys):
    assert main(["model", "plan", "--seeds", "0", "--memory", "off"]) == 0
    out = capsys.readouterr().out
    assert "seed-0-memory-off-model: 522 case views" in out
    assert "wave" not in out
    assert main(["model", "plan", "--seeds", "2"]) == 2
    rows = asyncio.run(plan_runs([0], ["off"]))
    assert rows[0]["distinct_inputs"] < rows[0]["views"]
