"""The fraud-playbook knowledge base: the playbooks, the gateway's knowledge-base tools on FakeMeko
and scripted transports, the ``rta playbooks`` command, and the explanation in the pipeline,
which must not change any decision (no network)."""

from __future__ import annotations

import asyncio
import email.message
import http.client
import json
import urllib.error
import urllib.request
from collections import Counter
from collections.abc import Mapping
from pathlib import Path
from typing import Any, ClassVar
from uuid import UUID

import pytest

from rta.cli import main
from rta.detect.run import replay_world
from rta.memory import Datapacks, FakeMeko, MemoryGateway, QuotaLedger, TransportFailed
from rta.memory.gateway import multipart, post_form
from rta.memory.transport import check_reply
from rta.playbooks import (
    PLAYBOOK_DIR,
    PlaybookLibrary,
    load_playbooks,
    parse,
    parse_passage,
    passage,
    upload_playbooks,
)
from rta.world import TUNING_SEEDS

PACKS = Datapacks(UUID("37849a1a-0000-4000-8000-000000000001"), UUID("6ee5ba35-0000-4000-8000-000000000002"))
SECTIONS = ("Signs", "Step-up", "Hold", "Analyst review")
# The protocol's wave-3 playbooks (stolen-cookie replay, push bombing) appear in no playbook passage.
HELD_OUT_WORDS = ("cookie", "push", "fatigue", "session", "token theft")


def run(coro: Any) -> Any:
    return asyncio.run(coro)


def gateway(transport: Any = None, **kwargs: Any) -> MemoryGateway:
    return MemoryGateway(transport or FakeMeko(), PACKS, agent_id="rta-playbooks", **kwargs)


class Metered(FakeMeko):
    """FakeMeko posing as a transport that spends quota, like the live one."""

    def __init__(self, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.spends_quota = True


class Scripted:
    """A transport that answers from a script, and records any file sent to an upload form."""

    spends_quota = False

    def __init__(self, answers: Mapping[str, list[Any]]) -> None:
        self.answers = {tool: list(items) for tool, items in answers.items()}
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.files: list[tuple[str, dict[str, str], str, bytes, str]] = []

    async def call(self, tool: str, args: Mapping[str, Any]) -> Any:
        self.calls.append((tool, dict(args)))
        if tool == "conversation_create":
            return {"id": "c" * 32}
        return self.answers[tool].pop(0)

    async def upload_file(
        self, url: str, fields: Mapping[str, str], filename: str, data: bytes, kind: str
    ) -> None:
        self.files.append((url, dict(fields), filename, data, kind))

    async def aclose(self) -> None:
        return None


# ----- the playbooks -----------------------------------------------------------------------------


def test_the_playbooks_cover_the_challenge_with_response_steps() -> None:
    books = load_playbooks()
    assert [b.playbook_id for b in books] == [
        "PB-AITM", "PB-STUFFING", "PB-LOOKALIKE", "PB-MULE", "PB-SIM-SWAP", "PB-SUPPORT",
    ]  # fmt: skip
    for book in books:
        assert tuple(s.heading for s in book.sections) == SECTIONS, book.filename
        assert all(s.text for s in book.sections)
        assert book.title.startswith(f"{book.playbook_id}: ")
        assert b"\r" not in book.data  # the same bytes (and hash) on every platform
        assert "Synthetic playbook written for this project" in book.data.decode()


def test_no_playbook_mentions_a_held_out_wave_3_playbook() -> None:
    for path in PLAYBOOK_DIR.glob("pb-*.md"):
        text = path.read_text("utf-8").lower()
        assert not [w for w in HELD_OUT_WORDS if w in text], path.name


def test_a_file_in_another_form_is_refused() -> None:
    with pytest.raises(ValueError, match="starts with"):
        parse("x.md", b"no title\n## A\ntext\n")
    with pytest.raises(ValueError, match="id"):
        parse("x.md", b"# No id here\n## A\ntext\n")
    with pytest.raises(ValueError, match="distinct"):
        parse("x.md", b"# PB-X: t\n## A\none\n## A\ntwo\n")
    with pytest.raises(ValueError, match="only one"):
        parse("x.md", b"# PB-X: t\n## A\n### deeper\n")
    book = parse("x.md", b"# PB-X: A title\r\n\r\nIntro.\r\n## A\r\none\r\n")
    assert book.data == b"# PB-X: A title\n\nIntro.\n## A\none\n"
    assert [(s.heading, s.text) for s in book.sections] == [("A", "one")]


def test_a_passage_from_meko_is_tied_to_its_playbook_section() -> None:
    library = PlaybookLibrary()
    book = library.playbooks[0]
    # The form of a live passage (spike test_06): the breadcrumb, a blank line, the section.
    text = passage(book, book.sections[2])
    assert text.startswith(f"Section: {book.title} > Hold\n\n")
    assert parse_passage(text) == (book.title, "Hold")
    found = library.identify(text)
    assert found is not None
    assert (found[0].playbook_id, found[1].heading) == (book.playbook_id, "Hold")
    assert (
        library.identify("Section: Synthetic ATO Fraud Playbook > PB-03 Recovery lockout window\n\nx") is None
    )
    assert library.identify(f"Section: {book.title}\n\nthe intro") is None  # no section
    assert library.identify("a confirmed pattern's memory text") is None


def test_explain_prefers_meko_passages_then_ranks_in_process() -> None:
    library = PlaybookLibrary()
    aitm, mule = library.playbooks[0], library.playbooks[3]
    passages = [
        ("Section: some other document > Signs\n\nnot ours", 0.99),
        (passage(aitm, aitm.sections[1]), None),
        (passage(mule, mule.sections[0]), 0.4),
        (passage(aitm, aitm.sections[0]), 0.4),
    ]
    found = library.explain(passages, "anything")
    assert found is not None
    assert found.as_trace() == {"playbook_id": "PB-MULE", "section": "Signs", "score": 0.4, "source": "meko"}
    unscored = library.explain(passages[:2], "anything")
    assert unscored is not None
    assert (unscored.playbook_id, unscored.section, unscored.score) == (
        "PB-AITM",
        "Step-up",
        None,
    )
    local = library.explain([], "new payee added; large transfer to a recently added payee")
    assert local is not None
    assert (local.playbook_id, local.section, local.source) == (
        "PB-MULE",
        "Signs",
        "local",
    )
    assert library.explain([], "") is None
    assert library.explain([], "zzz qqq") is None


# ----- the gateway and FakeMeko ------------------------------------------------------------------


def test_playbooks_upload_index_and_search_on_fakemeko_through_the_gateway() -> None:
    fake = FakeMeko()

    async def scenario() -> tuple[list[Any], Any, Any]:
        gw = gateway(fake)
        uploads = await upload_playbooks(gw, load_playbooks())
        again = await upload_playbooks(gw, load_playbooks()[:1])
        return uploads + again, await gw.search_knowledge("caller from an unregistered number", 2), gw

    uploads, recall, _ = run(scenario())
    assert [u.state for u in uploads] == ["completed"] * 7
    assert [u.already_uploaded for u in uploads] == [False] * 6 + [True]
    assert len(recall.hits) == 2
    assert all(h.source == "knowledge_base" for h in recall.hits)
    found = PlaybookLibrary().identify(recall.hits[0].text)
    assert found is not None
    assert found[0].playbook_id == "PB-SUPPORT"
    assert recall.hits[0].score is not None
    assert recall.hits[0].score >= recall.hits[1].score
    tools = Counter(tool for tool, _ in fake.calls)
    assert tools["knowledgebase_upload_document"] == 7
    assert tools["knowledgebase_document_status"] == 7
    assert all(args["datapack_id"] == str(PACKS.patterns) for tool, args in fake.calls if "knowledge" in tool)


def test_context_search_returns_passages_only_once_documents_exist() -> None:
    fake = FakeMeko()

    async def scenario() -> tuple[Any, Any]:
        gw = gateway(fake)
        await gw.write_pattern("p-1", "confirmed account takeover pattern: new payee added")
        before = await gw.recall_pattern_candidates("new payee added", 3)
        await upload_playbooks(gw, load_playbooks())
        return before, await gw.recall_pattern_candidates("new payee added", 3)

    before, after = run(scenario())
    assert [h.source for h in before.hits] == ["memory"]
    assert [h.source for h in after.hits] == ["memory", "knowledge_base", "knowledge_base", "knowledge_base"]
    assert after.hits[0] == before.hits[0]  # the memory bucket is unchanged


def test_knowledge_base_calls_are_metered(tmp_path: Path) -> None:
    ledger = QuotaLedger(tmp_path / "ledger.jsonl")

    async def scenario() -> None:
        gw = gateway(Metered(), ledger=ledger, throttle=None)
        await upload_playbooks(gw, load_playbooks()[:2])
        await gw.search_knowledge("new payee")

    run(scenario())
    assert ledger.used("kb_upload") == 2
    assert ledger.used("kb_search") == 3  # two status polls, counted as searches to be safe, and one search


def test_status_is_polled_until_the_document_is_done() -> None:
    script = Scripted({
        "knowledgebase_upload_document": [
            {"key": "k/doc.md", "url": "https://s3.example/up", "fields": {"a": "b"}}
        ],
        "knowledgebase_document_status": [{"state": "PENDING"}, {"document_status": "processing"},
                                          {"status": "COMPLETED"}],
    })  # fmt: skip
    waits: list[float] = []

    async def sleep(seconds: float) -> None:
        waits.append(seconds)

    uploads = run(upload_playbooks(gateway(script), load_playbooks()[:1], polls=5, wait=2.0, sleep=sleep))
    assert [(u.key, u.state) for u in uploads] == [("k/doc.md", "completed")]
    assert waits == [2.0, 2.0]
    book = load_playbooks()[0]
    assert script.files == [("https://s3.example/up", {"a": "b"}, book.filename, book.data, "text/markdown")]
    upload = next(args for tool, args in script.calls if tool == "knowledgebase_upload_document")
    assert upload["size"] == len(book.data)
    assert len(upload["content_hash"]) == 64


def test_a_file_meko_already_has_is_not_sent_again() -> None:
    script = Scripted({
        # As Meko's tool description documents it: an empty url and no fields.
        "knowledgebase_upload_document": [{"key": "k/doc.md", "already_uploaded": True, "url": ""}],
        "knowledgebase_document_status": [{"state": "completed"}],
    })  # fmt: skip
    uploads = run(upload_playbooks(gateway(script), load_playbooks()[:1]))
    assert uploads[0].already_uploaded
    assert script.files == []


def test_an_upload_is_never_recorded_or_replayed() -> None:
    class Recording(FakeMeko):
        cassette = object()

    with pytest.raises(ValueError, match="never recorded or replayed"):
        run(gateway(Recording()).upload_document("pb.md", b"# PB-X: t\n"))


def test_knowledge_base_answers_are_read_in_their_documented_form() -> None:
    upload = check_reply("knowledgebase_upload_document", {
        "document_key": "k", "already_uploaded": False, "url": "https://s3/x", "fields": {"policy": "p"},
        "datapack_id": "d", "hint": "server text",
    })  # fmt: skip
    assert upload == {"key": "k", "already_uploaded": False, "url": "https://s3/x", "fields": {"policy": "p"}}
    assert check_reply("knowledgebase_document_status", {"state": "COMPLETED", "message": "x"}) == {
        "state": "completed"
    }
    search = check_reply("knowledgebase_search", {"results": [
        {"id": "r", "chunk_text": "Section: t > h\n\nx", "rerank_score": 0.58, "distance": 0.43},
    ], "count": 1})  # fmt: skip
    assert search == {"results": [{"id": "r", "chunk_text": "Section: t > h\n\nx", "score": 0.58}]}
    for fields in ({}, None, "absent"):
        answer = {"key": "k", "already_uploaded": True, "url": ""}
        if fields != "absent":
            answer["fields"] = fields
        assert check_reply("knowledgebase_upload_document", answer) == {"key": "k", "already_uploaded": True}
    context = check_reply("context_search", {"results": {
        "memory": [{"id": "m", "memory": "x", "score": 0.5, "rerank_score": 0.9}],
        "knowledge_base": [{"id": "r", "chunk_text": "Section: t > h\n\nx", "rerank_score": 0.7}],
        "conversation": None,
    }})  # fmt: skip
    assert context == {"results": {
        "memory": [{"id": "m", "memory": "x", "score": 0.5}],
        "knowledge_base": [{"id": "r", "chunk_text": "Section: t > h\n\nx", "score": 0.7}],
    }}  # fmt: skip
    for tool, bad in [
        ("knowledgebase_upload_document", {"url": "https://s3/x"}),
        ("knowledgebase_upload_document", {"key": "k", "url": "https://s3/x"}),
        ("knowledgebase_upload_document", {"key": "k", "already_uploaded": "no"}),
        ("knowledgebase_upload_document", {"key": "k", "url": "https://s3/x", "fields": {"a": 1}}),
        ("knowledgebase_document_status", {"state": ""}),
        ("knowledgebase_search", {"results": [{"chunk_text": "no id"}]}),
        ("knowledgebase_search", {"results": None}),
    ]:
        with pytest.raises(TransportFailed, match="details withheld"):
            check_reply(tool, bad)


def test_the_upload_form_is_https_only_and_its_failure_holds_no_credential(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with pytest.raises(TransportFailed, match="not HTTPS"):
        run(post_form("http://s3.example/up", {}, "f.md", b"x", "text/markdown"))
    import rta.memory.gateway as gateway_module

    monkeypatch.setattr(gateway_module, "_send_form", lambda request: 403)
    with pytest.raises(TransportFailed) as error:
        run(
            post_form("https://s3.example/up?X-Amz-Signature=secret", {"policy": "secret"}, "f.md", b"x", "t")
        )
    assert "HTTP 403" in str(error.value)
    assert "secret" not in str(error.value)
    assert error.value.__cause__ is None
    assert error.value.__context__ is None


@pytest.mark.parametrize(
    "failure",
    [http.client.BadStatusLine("server text secret"), http.client.InvalidURL("secret"), OSError("secret")],
)
def test_any_failed_post_raises_the_fixed_error(failure: Exception, monkeypatch: pytest.MonkeyPatch) -> None:
    class Opener:
        def open(self, request: Any, timeout: float) -> Any:
            raise failure

    monkeypatch.setattr(urllib.request, "build_opener", lambda *handlers: Opener())
    with pytest.raises(TransportFailed) as error:
        run(post_form("https://s3.example/up?X-Amz-Signature=secret", {}, "f.md", b"x", "t"))
    assert "HTTP 0" in str(error.value)
    assert "secret" not in str(error.value)
    assert error.value.__cause__ is None
    assert error.value.__context__ is None


def test_a_redirect_after_the_post_is_a_failed_upload(monkeypatch: pytest.MonkeyPatch) -> None:
    import io
    import urllib.response

    from rta.memory.gateway import _send_form

    class Redirects(urllib.request.BaseHandler):
        """Answers every HTTPS request with a redirect to a plain-HTTP address."""

        followed: ClassVar[list[str]] = []
        handler_order = 100  # before urllib's own HTTP and HTTPS handlers, so nothing leaves

        def https_open(self, request: urllib.request.Request) -> Any:
            headers = email.message.Message()
            headers["Location"] = "http://elsewhere.example/"
            answer = urllib.response.addinfourl(io.BytesIO(b""), headers, request.full_url, 302)
            answer.msg = "Found"  # type: ignore[attr-defined]  # what http.client's answer carries
            return answer

        def http_open(self, request: urllib.request.Request) -> Any:
            self.followed.append(request.full_url)
            return urllib.response.addinfourl(io.BytesIO(b""), email.message.Message(), request.full_url, 200)

    real = urllib.request.build_opener
    monkeypatch.setattr(urllib.request, "build_opener", lambda *handlers: real(*handlers, Redirects))
    request = urllib.request.Request("https://s3.example/up", data=b"x", method="POST")
    assert _send_form(request) == 302  # refused: not followed, so not read as a stored file
    assert Redirects.followed == []


def test_the_multipart_body_puts_the_file_last() -> None:
    body, boundary = multipart({"key": "k/f.md", "policy": "p"}, "f.md", b"# PB-X: t\n", "text/markdown")
    parts = body.split(f"--{boundary}".encode())
    assert b'name="key"\r\n\r\nk/f.md' in parts[1]
    assert b'name="policy"\r\n\r\np' in parts[2]
    assert b'name="file"; filename="f.md"\r\nContent-Type: text/markdown\r\n\r\n# PB-X: t\n' in parts[3]
    assert parts[-1] == b"--\r\n"
    tricky, other = multipart({"a": "rta-x"}, "f.md", b"rta-" + b"0" * 40, "t")
    assert other.encode() not in tricky.split(b"\r\n", 1)[1].replace(f"--{other}".encode(), b"")


# ----- the command -------------------------------------------------------------------------------


@pytest.mark.parametrize("mode", ["fake", "replay", "record"])
def test_upload_refuses_every_mode_but_live_without_opening_a_gateway(
    mode: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    import rta.memory

    def refuse(*args: Any, **kwargs: Any) -> None:
        raise AssertionError("no gateway may be opened")

    monkeypatch.setattr(rta.memory, "open_gateway", refuse)
    monkeypatch.setenv("RTA_MEKO_MODE", mode)
    assert main(["playbooks", "upload", "--spend-quota"]) == 2
    assert "needs RTA_MEKO_MODE=live; nothing was uploaded" in capsys.readouterr().out


def test_upload_in_live_mode_without_its_settings_uploads_nothing(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    import rta.memory

    monkeypatch.setattr(rta.memory, "open_gateway", lambda *a, **k: pytest.fail("no gateway may be opened"))
    monkeypatch.setenv("RTA_MEKO_MODE", "live")
    assert main(["playbooks", "upload", "--spend-quota"]) == 2
    assert "nothing was uploaded" in capsys.readouterr().out
    with pytest.raises(SystemExit):
        main(["playbooks", "upload"])  # --spend-quota is required


def test_a_failed_live_upload_reports_what_was_done(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    import rta.memory
    from rta.memory import MekoError

    class FailsSecond(FakeMeko):
        uploads = 0

        async def call(self, tool: str, args: Mapping[str, Any], **kwargs: Any) -> Any:
            if tool == "knowledgebase_upload_document":
                self.uploads += 1
                if self.uploads == 2:
                    raise MekoError(tool, "fixed text", None)
            return await super().call(tool, args, **kwargs)

    monkeypatch.setattr(rta.memory, "open_gateway", lambda settings, agent_id: gateway(FailsSecond()))
    monkeypatch.setenv("RTA_MEKO_MODE", "live")
    monkeypatch.setenv("MEKO_API_KEY", "mko_tkn_test-not-a-real-key")
    monkeypatch.setenv("RTA_DATAPACK_SIGNALS", str(PACKS.signals))
    monkeypatch.setenv("RTA_DATAPACK_PATTERNS", str(PACKS.patterns))
    assert main(["playbooks", "upload", "--spend-quota"]) == 1
    out = capsys.readouterr().out
    assert "PB-AITM         completed" in out
    assert "The upload stopped: knowledgebase_upload_document failed: fixed text" in out
    assert "1 of 6 playbooks indexed." in out


def test_search_runs_on_fakemeko_and_refuses_live_without_consent(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["playbooks", "search", "support call from an unregistered number", "--limit", "1"]) == 0
    out = capsys.readouterr().out
    assert "FakeMeko" in out
    assert "PB-SUPPORT > " in out
    monkeypatch.setenv("RTA_MEKO_MODE", "live")
    assert main(["playbooks", "search", "anything"]) == 2
    assert "--spend-quota" in capsys.readouterr().out
    monkeypatch.setenv("RTA_MEKO_MODE", "replay")
    assert main(["playbooks", "search", "anything", "--spend-quota"]) == 2


def test_list_names_every_playbook_and_section(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["playbooks", "list"]) == 0
    out = capsys.readouterr().out
    assert all(b.playbook_id in out for b in load_playbooks())
    assert "Analyst review" in out


# ----- the pipeline: explanation only ------------------------------------------------------------

ARMS = [
    ("off", "none"),
    ("signals", "none"),
    ("patterns", "none"),
    ("patterns", "governed"),
    ("patterns", "naive"),
]


def _searches(result: Any) -> tuple[int, int]:
    return result.stats["memory_recalls"], result.stats["turns_logged"]


@pytest.mark.parametrize("seed", TUNING_SEEDS)
@pytest.mark.parametrize(("memory", "poisoning"), ARMS)
def test_playbooks_change_no_decision_of_any_arm(seed: int, memory: str, poisoning: str) -> None:
    _, plain = run(replay_world(seed, memory=memory, poisoning=poisoning))
    _, explained = run(replay_world(seed, memory=memory, poisoning=poisoning, playbooks=True))
    dump = lambda rows: json.dumps(rows, sort_keys=True).encode()  # noqa: E731
    assert dump(explained.decisions) == dump(plain.decisions)
    assert dump(explained.injected_decisions) == dump(plain.injected_decisions)
    assert _searches(explained) == _searches(plain)
    assert explained.stats["memory_writes"] == plain.stats["memory_writes"]
    # The traces differ only by the playbook explanation, which every update carries.
    assert all("playbook" not in t for t in plain.traces)
    assert dump([{k: v for k, v in t.items() if k != "playbook"} for t in explained.traces]) == dump(
        plain.traces
    )
    sources = explained.stats["playbooks"]["explained_updates"]
    assert sum(sources.values()) == len(explained.traces) > 0
    assert set(sources) == ({"meko"} if memory == "patterns" else {"local"})
    assert "playbooks" not in plain.stats
    uploaded = explained.stats["playbooks"]["uploaded"]
    assert [u["state"] for u in uploaded] == (["completed"] * 6 if memory == "patterns" else [])


def test_playbooks_add_no_search_call_and_name_the_section_in_the_turn() -> None:
    import rta.detect.run as run_module

    fakes: list[FakeMeko] = []
    original = run_module.FakeMeko

    def recorded(**kwargs: Any) -> FakeMeko:
        fakes.append(original(**kwargs))
        return fakes[-1]

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(run_module, "FakeMeko", recorded)
        run(replay_world(0, memory="patterns"))
        _, explained = run(replay_world(0, memory="patterns", playbooks=True))
    plain_calls, explained_calls = (Counter(tool for tool, _ in fake.calls) for fake in fakes)
    added = explained_calls - plain_calls
    assert added == Counter({"knowledgebase_upload_document": 6, "knowledgebase_document_status": 6})
    assert not plain_calls - explained_calls
    turns = [
        json.loads(args["metadata"]) for tool, args in fakes[1].calls if tool == "conversation_add_message"
    ]
    assert [t["playbook"] for t in turns] == [t["playbook"] for t in explained.traces]
    first = explained.traces[0]["playbook"]
    assert first["source"] == "meko"
    assert first["section"] in SECTIONS
    assert first["score"] > 0
