"""The pinned, isolated Claude Code CLI behind the model agents.

The evaluation protocol ("Model calls", "Isolated CLI configuration") asks that every model call
runs in a configuration that is pinned and restored before every run, so nothing outside the
frozen prompts reaches the model. Every call here runs:

- with a dedicated configuration directory (``CLAUDE_CONFIG_DIR``) that ``restore`` empties and
  refills before every run with the pinned ``settings.json`` and the login only;
- from a new empty working directory with a neutral random name, outside any repository, with no
  ``CLAUDE.md``, ``CLAUDE.local.md`` or ``AGENTS.md`` in it or above it;
- with an environment cut down to what the operating system and the network need: no
  ``ANTHROPIC_*`` or ``CLAUDE_*`` variable of the caller reaches it (an API key would bill the API,
  a parent Claude Code session's variables would change the CLI's behaviour);
- in safe mode (no CLAUDE.md, skills, installed plugins, hooks, MCP servers, custom commands,
  agents or output styles), with no built-in tools, an empty strict MCP configuration, the pinned
  user settings only, no slash commands, no session persistence, the full model id and a pinned
  effort.

Every reply's init message is checked against the pin (``EXPECTED_INIT``): the CLI version, the
model, the tools (only the structured-output tool the CLI adds for ``--json-schema``), no MCP
server, skill, slash command or installed plugin, and no API key. A reply that used paid overage
is refused too. A mismatch is an infrastructure failure, never retried.

The login is either a long-lived token from ``claude setup-token`` (``RTA_CLAUDE_OAUTH_TOKEN``,
passed as ``CLAUDE_CODE_OAUTH_TOKEN``; nothing is written) or a copy of the subscription login of
the user's own Claude Code (``claudeAiOauth`` in ``RTA_CLAUDE_LOGIN_FILE``). A copied login is
never refreshed by the isolated CLI: OAuth refresh tokens rotate, so a refresh here could sign the
user's own Claude Code out. ``login_wait`` makes the caller wait instead while the copied access
token is close to expiry, and takes the user's newer token as soon as their Claude Code refreshes
it. If the isolated CLI refreshed it anyway, ``after_call`` stops the run.
"""

from __future__ import annotations

import functools
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from pydantic import Field, SecretStr, field_validator

from rta.config import RtaSettings
from rta.detect.agents import MODEL, parse_envelope

EFFORT = "medium"
CLI_TIMEOUT_SECONDS = 300
# The CLI's own settings file in the isolated configuration directory. Safe mode and the flags
# below already switch most of this off; the file makes it explicit.
SETTINGS: dict[str, Any] = {"autoMemoryEnabled": False, "autoUpdates": False, "disableAllHooks": True}
# Variables set for every call, on top of the cut-down environment.
PINNED_ENV: dict[str, str] = {
    "CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1",
    "CLAUDE_CODE_DISABLE_CLAUDE_MDS": "1",
    "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
    "DISABLE_AUTOUPDATER": "1",
}
# Every argument after the executable except the two that carry the frozen texts
# (``--system-prompt`` and ``--json-schema``, hashed separately). The case goes in on stdin.
FLAGS: tuple[str, ...] = (
    "-p", "--model", MODEL, "--effort", EFFORT, "--tools", "", "--strict-mcp-config",
    "--mcp-config", '{"mcpServers":{}}', "--setting-sources", "user", "--safe-mode",
    "--disable-slash-commands", "--no-session-persistence", "--output-format", "stream-json", "--verbose",
)  # fmt: skip
# The parts of the CLI's init message that must hold for every call (the CLI version is checked
# against the pin file as well). Built-in plugins ship inside the CLI binary and load even in safe
# mode; installed ones do not, which ``check_init`` checks separately.
EXPECTED_INIT: dict[str, Any] = {
    "apiKeySource": "none",
    "mcp_servers": [],
    "model": MODEL,
    "output_style": "default",
    "permissionMode": "default",
    "skills": [],
    "slash_commands": [],
    "tools": ["StructuredOutput"],
}
# Recorded with every run (not checked: they come with the pinned CLI version).
RECORDED_INIT = ("agents", "plugins", "claude_code_version", "fast_mode_state")

# Variables of the caller that the CLI may see: what the operating system, the TLS stack and a
# proxy need. Everything else, ANTHROPIC_* and CLAUDE_* above all, is dropped.
_KEEP_ENV = {
    "APPDATA", "COMPUTERNAME", "COMSPEC", "HOME", "HOMEDRIVE", "HOMEPATH", "HTTPS_PROXY", "HTTP_PROXY",
    "LANG", "LC_ALL", "LOCALAPPDATA", "LOGNAME", "NO_PROXY", "NUMBER_OF_PROCESSORS", "OS", "PATH",
    "PATHEXT", "PROCESSOR_ARCHITECTURE", "PROGRAMDATA", "PROGRAMFILES", "PROGRAMFILES(X86)",
    "SSL_CERT_DIR", "SSL_CERT_FILE", "SYSTEMDRIVE", "SYSTEMROOT", "TEMP", "TMP", "TMPDIR", "USER",
    "USERNAME", "USERPROFILE", "WINDIR",
}  # fmt: skip
# Files that would add text to the model's context if the CLI found them in or above its working
# directory, and a repository marker (the working directory must be outside any repository).
_FORBIDDEN_ABOVE = ("CLAUDE.md", "CLAUDE.local.md", "AGENTS.md", ".git")
# Organisation-managed settings apply even in safe mode, so a machine that has them is refused.
_MANAGED_SETTINGS = {
    "win32": [Path(r"C:\Program Files\ClaudeCode")],
    "darwin": [Path("/Library/Application Support/ClaudeCode")],
}.get(sys.platform, [Path("/etc/claude-code")])

_USAGE_LIMIT = re.compile(
    r"usage limit|hit your (?:\w+ )*limit|(?:5-hour|five[ _-]hour|weekly|seven[ _-]day|opus) limit", re.I
)
_LOGIN_FAILED = re.compile(
    r"not logged in|run /login|invalid api key|authentication failed"
    r"|oauth token (?:has )?(?:expired|revoked)",
    re.I,
)
_RESET_EPOCH = re.compile(r"\|(\d{9,11})\b")
_VERSION = re.compile(r"^\s*(\d+\.\d+\.\d+)")
# A copied login is used only while its access token has at least this long left: the CLI
# refreshes a token close to expiry, and a refresh here would rotate the user's refresh token.
LOGIN_MARGIN_SECONDS = 15 * 60
LOGIN_POLL_SECONDS = 60

DEFAULT_HOME = Path.home() / ".rta" / "claude-agent"
DEFAULT_LOGIN_FILE = Path.home() / ".claude" / ".credentials.json"


# The file that marks a home directory as one this tool created (and may empty).
MARKER = ".rta-claude-home"
MARKER_TEXT = "Created by rta for the model agents' isolated Claude Code configuration. Safe to delete.\n"


def _private_dir(path: Path, *, restrict: bool = False) -> None:
    """Create ``path`` (and missing parents) so that only the current user can use it. POSIX: mode
    0700. Windows has no such mode: with ``restrict`` (the home), its access list is replaced by one
    entry for the current user, with inheritance from above removed; everything created in it
    (created without a mode, so it inherits) gets that one entry."""
    if sys.platform != "win32":
        path.mkdir(mode=0o700, parents=True, exist_ok=True)
        os.chmod(path, 0o700)
        return
    path.mkdir(parents=True, exist_ok=True)
    if restrict:
        _windows_owner_only(path)


@functools.cache
def _windows_sid() -> str:
    try:
        proc = subprocess.run(["whoami", "/user", "/fo", "csv", "/nh"], capture_output=True, timeout=60)  # noqa: S607
        sid = proc.stdout.decode("utf-8", "replace").strip().rsplit(",", 1)[-1].strip().strip('"')
    except (OSError, subprocess.TimeoutExpired):
        sid = ""
    if not sid.startswith("S-1-"):
        raise IsolationError("could not find the current user's Windows account (whoami /user)")
    return sid


def _windows_owner_only(path: Path) -> None:
    """Replace ``path``'s access list by full control for the current user alone: ``/reset`` drops
    the explicit entries, then inheritance is cut and the one entry granted."""
    for argv in (
        ["icacls", str(path), "/reset"],
        ["icacls", str(path), "/inheritance:r", "/grant:r", f"*{_windows_sid()}:(OI)(CI)F"],
    ):
        try:
            proc = subprocess.run(argv, capture_output=True, timeout=60)  # noqa: S603 - fixed argv, no shell
        except (OSError, subprocess.TimeoutExpired):
            proc = None
        if proc is None or proc.returncode != 0:
            raise IsolationError(f"could not make {path} private to the current user (icacls)")


class ClaudeCliSettings(RtaSettings):
    """Where the isolated CLI lives and how it logs in."""

    executable: str = Field(default="claude", validation_alias="RTA_CLAUDE_EXECUTABLE")
    # The configuration and working directories; outside the repository.
    home: Path = Field(default=DEFAULT_HOME, validation_alias="RTA_CLAUDE_HOME")
    login_file: Path = Field(default=DEFAULT_LOGIN_FILE, validation_alias="RTA_CLAUDE_LOGIN_FILE")
    oauth_token: SecretStr | None = Field(default=None, validation_alias="RTA_CLAUDE_OAUTH_TOKEN")

    @field_validator("home", "login_file", mode="before")
    @classmethod
    def _expand(cls, value: Any) -> Any:
        return Path(value.strip()).expanduser() if isinstance(value, str) else value

    @field_validator("oauth_token", mode="before")
    @classmethod
    def _blank_is_unset(cls, value: Any) -> Any:
        return (value.strip() or None) if isinstance(value, str) else value


class ModelRunFailed(RuntimeError):
    """An infrastructure failure: the model run fails (evaluation protocol, "When a run fails")."""


class IsolationError(ModelRunFailed):
    """The isolated configuration cannot be set up as pinned, or no longer holds; no call is made."""


class PinMismatch(ModelRunFailed):
    """The configuration differs from the pin (``rta/detect/model_pin.json``) or a call's init
    message differs from it; the run is refused."""


ReplyKind = Literal["ok", "usage_limit", "transient", "refusal", "mismatch", "login"]


@dataclass(frozen=True)
class CliReply:
    """One CLI invocation's outcome. ``ok`` carries the structured answer and the answering model;
    whether the answer is valid for the case is the caller's check."""

    kind: ReplyKind
    answer: Any = None
    model: str | None = None
    detail: str = ""
    resets_at: float | None = None  # usage limit: when the window resets (epoch seconds)
    usage: Mapping[str, Mapping[str, int]] = field(default_factory=dict)
    init: Mapping[str, Any] = field(default_factory=dict)
    seconds: float = 0.0


def cut_down_env(environ: Mapping[str, str]) -> dict[str, str]:
    """The caller's variables the CLI may see (case-insensitive, as on Windows)."""
    return {k: v for k, v in environ.items() if k.upper() in _KEEP_ENV}


def argv(executable: Sequence[str], system: str, schema: Mapping[str, Any]) -> list[str]:
    return [*executable, *FLAGS, "--system-prompt", system, "--json-schema", canonical(schema)]


def canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def check_init(init: Mapping[str, Any], cli_version: str) -> list[str]:
    """What in a call's init message differs from the pin (names only, no values)."""
    problems = [key for key, value in EXPECTED_INIT.items() if init.get(key) != value]
    if init.get("claude_code_version") != cli_version:
        problems.append("claude_code_version")
    plugins = init.get("plugins")
    if not isinstance(plugins, list) or any(
        not isinstance(p, dict) or p.get("path") != "builtin" for p in plugins
    ):
        problems.append("plugins (an installed plugin loaded)")
    return problems


def parse_stream(text: str, cli_version: str) -> CliReply:
    """Classify the CLI's ``stream-json`` output. Never raises."""
    init: dict[str, Any] | None = None
    result: dict[str, Any] | None = None
    rejected_reset: float | None = None
    last_reset: float | None = None
    overage = False
    for line in text.splitlines():
        try:
            message = json.loads(line)
        except ValueError:
            continue
        if not isinstance(message, dict):
            continue
        kind = message.get("type")
        if kind == "system" and message.get("subtype") == "init" and init is None:
            init = message
        elif kind == "rate_limit_event":
            info = message.get("rate_limit_info") or {}
            if isinstance(info, dict):
                reset = info.get("resetsAt")
                last_reset = float(reset) if isinstance(reset, int | float) else last_reset
                overage = overage or bool(info.get("isUsingOverage"))
                if info.get("status") == "rejected":
                    rejected_reset = last_reset if last_reset is not None else 0.0
        elif kind == "result":
            result = message
    seen = {k: init.get(k) for k in (*EXPECTED_INIT, *RECORDED_INIT)} if init else {}
    if overage:
        return CliReply("mismatch", detail="the call used paid overage", init=seen)
    if init is not None:
        problems = check_init(init, cli_version)
        if problems:
            return CliReply("mismatch", detail="init differs from the pin: " + ", ".join(problems), init=seen)
    if rejected_reset is not None:
        return CliReply("usage_limit", detail="rate_limit_event rejected", resets_at=rejected_reset or None)
    if result is None:
        return CliReply("transient", detail="no result message", init=seen)
    usage = _usage(result)
    if usage is None:
        return CliReply("transient", detail="bad_model_usage", init=seen)
    text_out = f"{result.get('result') or ''} {result.get('subtype') or ''}"
    # A refusal is an infrastructure failure, never retried: it takes precedence over an error.
    if result.get("stop_reason") == "refusal":
        return CliReply("refusal", detail="the model refused", usage=usage, init=seen)
    if result.get("is_error"):
        if _USAGE_LIMIT.search(text_out):
            match = _RESET_EPOCH.search(text_out)
            reset = float(match.group(1)) if match else last_reset
            return CliReply("usage_limit", detail="usage limit reached", resets_at=reset, usage=usage)
        if _LOGIN_FAILED.search(text_out) or result.get("api_error_status") == 401:
            return CliReply("login", detail="the CLI is not logged in", usage=usage)
        status = result.get("api_error_status")
        return CliReply("transient", detail=f"cli_error_{status or result.get('subtype') or 'unknown'}",
                        usage=usage, init=seen)  # fmt: skip
    if init is None:
        return CliReply("transient", detail="no init message", usage=usage)
    parsed = parse_envelope(result)
    if "error" in parsed:
        return CliReply("transient", detail=parsed["error"], usage=usage, init=seen)
    return CliReply("ok", answer=parsed["answer"], model=parsed["model"], usage=usage, init=seen)


def _usage(result: Mapping[str, Any]) -> dict[str, dict[str, int]] | None:
    """Token counts per model; None when the CLI reported a count that is not a whole number (the
    reply then counts as a failed call, retried on the schedule)."""
    usage = result.get("modelUsage")
    if usage is None:
        return {}
    if not isinstance(usage, dict):
        return None
    keys = ("inputTokens", "outputTokens", "cacheReadInputTokens", "cacheCreationInputTokens")
    out: dict[str, dict[str, int]] = {}
    for model, counts in usage.items():
        if not isinstance(counts, dict):
            return None
        values = {k: counts.get(k, 0) for k in keys}
        if any(isinstance(v, bool) or not isinstance(v, int) or v < 0 for v in values.values()):
            return None
        out[str(model)] = values
    return out


class IsolatedCli:
    """The CLI in its pinned, isolated configuration. ``command`` replaces the executable (tests run
    a stub program through it); ``environ`` replaces the caller's environment."""

    def __init__(
        self,
        settings: ClaudeCliSettings,
        *,
        cli_version: str,
        command: Sequence[str] | None = None,
        environ: Mapping[str, str] | None = None,
        timeout: float = CLI_TIMEOUT_SECONDS,
    ) -> None:
        self.settings = settings
        self.cli_version = cli_version
        self.command = list(command) if command is not None else [settings.executable]
        self.environ = dict(os.environ if environ is None else environ)
        self.timeout = timeout
        self.home = settings.home.expanduser()
        self.config_dir = self.home / "config"
        self.workdir: Path | None = None
        self._copied_refresh: str | None = None

    @property
    def login(self) -> Literal["token", "copy"]:
        return "token" if self.settings.oauth_token is not None else "copy"

    # ----- configuration ------------------------------------------------------------------------

    def restore(self) -> Path:
        """Empty the configuration directory and refill it with the pinned settings and the login,
        and make a new empty working directory with a neutral name. Returns the working directory.

        Every check comes before anything is deleted or written: the home must be a dedicated
        directory (new, empty, or marked as created by this tool), outside any repository, with
        no instruction file above it, and apart from the user's own Claude Code login and
        configuration. The home is made private to the user (``_private_dir``)."""
        for base in _MANAGED_SETTINGS:
            if (base / "managed-settings.json").exists() or (base / "managed-mcp.json").exists():
                raise IsolationError(f"organisation-managed Claude Code settings exist under {base}")
        login = self._source_login() if self.login == "copy" else None
        home = self._prepare_home()
        for directory in (self.config_dir, home / "work"):
            shutil.rmtree(directory, ignore_errors=True)
            if directory.exists():
                raise IsolationError(f"could not empty {directory} (is a CLI process still running?)")
        _private_dir(self.config_dir)
        (self.config_dir / "settings.json").write_text(canonical(SETTINGS) + "\n", encoding="utf-8")
        if login is not None:
            self._write_login(login)
        _private_dir(home / "work")
        workdir = home / "work" / secrets.token_hex(6)
        _private_dir(workdir)
        for directory in (workdir, *workdir.parents):
            found = [name for name in _FORBIDDEN_ABOVE if (directory / name).exists()]
            if found:
                raise IsolationError(f"{', '.join(found)} in {directory}, above the CLI's working directory")
        self.workdir = workdir
        return workdir

    def _prepare_home(self) -> Path:
        """Validate the home before anything in it is touched, then create or adopt it (with the
        marker file) and make it private. Returns the resolved home."""
        if not self.home.is_absolute():
            raise IsolationError("RTA_CLAUDE_HOME must be an absolute path")
        home = self.home.resolve()
        user_home = Path.home().resolve()
        if home == Path(home.anchor) or home == user_home:
            raise IsolationError("RTA_CLAUDE_HOME must be a dedicated directory, not a home or a root")
        login_dir = self.settings.login_file.expanduser().resolve().parent
        for protected in dict.fromkeys((login_dir, user_home / ".claude")):
            if home == protected or protected in home.parents or home in protected.parents:
                raise IsolationError(
                    f"RTA_CLAUDE_HOME overlaps {protected}, which holds your own Claude Code login or"
                    " configuration; choose a separate directory"
                )
        for directory in (home, *home.parents):
            found = [name for name in _FORBIDDEN_ABOVE if (directory / name).exists()]
            if found:
                raise IsolationError(
                    f"{', '.join(found)} in {directory}: RTA_CLAUDE_HOME must be outside any repository,"
                    " with no instruction file in it or above it"
                )
        if home.is_symlink() or (home.exists() and not home.is_dir()):
            raise IsolationError(f"RTA_CLAUDE_HOME {home} is not a plain directory")
        marker = home / MARKER
        if home.exists() and not marker.is_file() and any(home.iterdir()):
            raise IsolationError(
                f"{home} already holds files and was not created by rta (no {MARKER}); choose a new or"
                " empty directory for RTA_CLAUDE_HOME"
            )
        _private_dir(home, restrict=True)
        if not marker.is_file():
            marker.write_text(MARKER_TEXT, encoding="utf-8")
        for sub in ("config", "work"):
            if (home / sub).is_symlink():
                raise IsolationError(f"{home / sub} is a link; refusing to delete through it")
        self.home = home
        self.config_dir = home / "config"
        return home

    def env(self) -> dict[str, str]:
        env = cut_down_env(self.environ)
        env.update(PINNED_ENV)
        env["CLAUDE_CONFIG_DIR"] = str(self.config_dir)
        if self.settings.oauth_token is not None:
            env["CLAUDE_CODE_OAUTH_TOKEN"] = self.settings.oauth_token.get_secret_value()
        return env

    def version(self) -> str:
        """The installed CLI's version, as the isolated CLI reports it (no model call)."""
        try:
            proc = subprocess.run(  # noqa: S603 - fixed argv, no shell
                [*self.command, "--version"],
                capture_output=True,
                env=self.env(),
                timeout=60,
                cwd=self.workdir,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise IsolationError(f"the Claude Code CLI did not start: {type(exc).__name__}") from None
        match = _VERSION.match(proc.stdout.decode("utf-8", "replace"))
        if proc.returncode != 0 or match is None:
            raise IsolationError("the Claude Code CLI did not report its version")
        return match.group(1)

    # ----- login --------------------------------------------------------------------------------

    def _source_login(self) -> dict[str, Any]:
        try:
            data = json.loads(self.settings.login_file.read_text("utf-8"))
        except (OSError, ValueError):
            raise IsolationError(
                f"no Claude Code login to copy in {self.settings.login_file}; log in with `claude`, or set"
                " RTA_CLAUDE_OAUTH_TOKEN from `claude setup-token`"
            ) from None
        oauth = data.get("claudeAiOauth") if isinstance(data, dict) else None
        if not isinstance(oauth, dict) or not oauth.get("accessToken") or not oauth.get("expiresAt"):
            raise IsolationError(f"{self.settings.login_file} holds no Claude subscription login")
        return oauth

    def _copied_login(self) -> dict[str, Any] | None:
        try:
            oauth = json.loads((self.config_dir / ".credentials.json").read_text("utf-8"))["claudeAiOauth"]
        except (OSError, ValueError, KeyError, TypeError):
            return None
        return oauth if isinstance(oauth, dict) else None

    def _write_login(self, oauth: Mapping[str, Any]) -> None:
        target = self.config_dir / ".credentials.json"
        staged = target.with_name(f".credentials.{secrets.token_hex(4)}.tmp")
        # Owner-only from the moment it exists (POSIX); on Windows the private home's access list
        # applies to everything in it.
        descriptor = os.open(staged, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            handle.write(json.dumps({"claudeAiOauth": dict(oauth)}))
        try:
            os.replace(staged, target)
        except OSError:
            staged.unlink(missing_ok=True)
            raise
        self._copied_refresh = str(oauth.get("refreshToken"))

    def login_wait(self, now: float) -> float:
        """Seconds to wait before the next call may start: 0 when the login is fresh enough. Takes
        the user's newer login when their own Claude Code has refreshed it."""
        if self.login == "token":
            return 0.0
        copy = self._copied_login()
        try:
            source = self._source_login()
        except IsolationError:
            source = None
        if source is not None and (copy is None or source["expiresAt"] > copy.get("expiresAt", 0)):
            try:
                self._write_login(source)
                copy = source
            except OSError:
                pass  # a CLI process holds the file open; the copy in place is checked below
        if copy is None:
            raise IsolationError("the isolated configuration lost its login")
        left = float(copy.get("expiresAt", 0)) / 1000 - now
        return 0.0 if left > LOGIN_MARGIN_SECONDS else float(LOGIN_POLL_SECONDS)

    def after_call(self) -> None:
        """Stop if the isolated CLI refreshed the copied login: the user's own Claude Code may then
        hold a refresh token that no longer works."""
        if self.login == "token":
            return
        copy = self._copied_login()
        if (
            copy is not None
            and self._copied_refresh is not None
            and copy.get("refreshToken") != self._copied_refresh
        ):
            raise IsolationError(
                "the isolated CLI refreshed the copied login; if your own Claude Code asks you to log in"
                " again, run `claude` and /login. Use RTA_CLAUDE_OAUTH_TOKEN (from `claude setup-token`)"
                " to avoid this"
            )

    # ----- calls --------------------------------------------------------------------------------

    def call(self, system: str, prompt: str, schema: Mapping[str, Any]) -> CliReply:
        """One CLI call with the pinned configuration. Never raises for a failed call; a CLI that
        does not start at all raises ``IsolationError``."""
        if self.workdir is None:
            raise IsolationError("restore() must run before the first call")
        start = time.monotonic()
        try:
            proc = subprocess.run(  # noqa: S603 - fixed argv, no shell
                argv(self.command, system, schema), input=prompt.encode("utf-8"), capture_output=True,
                cwd=self.workdir, env=self.env(), timeout=self.timeout,
            )  # fmt: skip
        except subprocess.TimeoutExpired:
            return CliReply("transient", detail="timeout", seconds=time.monotonic() - start)
        except OSError as exc:
            raise IsolationError(f"the Claude Code CLI did not start: {type(exc).__name__}") from None
        seconds = time.monotonic() - start
        reply = parse_stream(proc.stdout.decode("utf-8", "replace"), self.cli_version)
        # A failed exit makes an answer from the pinned model untrustworthy (retried), but an answer
        # from another model stays one: that is an infrastructure failure, never hidden by a retry.
        wrong_model = reply.kind == "ok" and reply.model != MODEL
        if proc.returncode != 0 and (reply.kind == "transient" or (reply.kind == "ok" and not wrong_model)):
            reply = CliReply(
                "transient", detail=f"exit_{proc.returncode}", usage=reply.usage, init=reply.init
            )
        return CliReply(**{**reply.__dict__, "seconds": seconds})
