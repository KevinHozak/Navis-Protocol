import json
import os

import pytest

from services import vault_index as index
from services.vault_access import MAX_DATA_BYTES, VaultAccessError, VaultPolicy
from services.vault_context import get_vault_context, rank_context
from test_vault_mcp import Wire, config


def test_direct_citations_win_and_dates_keep_their_meaning():
    day = "Journal/2026/03/2026-03-05.md"
    match = dict(path=day, sha256="one", start_line=4, end_line=6, snippet="Prior decision",
                 modified_at="2026-05-12T00:00:00Z")
    related = dict(path=day, line=8, excerpt="Similar wording", reason=["garden", "plants"])
    hits = rank_context([match, dict(match, path="Library/Copy.md"),
                         dict(match, path="Library/Guide.md", sha256="two")],
                        [related, dict(related, path="Library/Reading.md")])
    assert [item["evidence"] for item in hits] == ["direct", "direct", "inferred"]
    assert hits[0]["date"] == "2026-03-05" and hits[0]["end_line"] == 6
    assert hits[1]["date_basis"] == "modified"
    assert "date" not in hits[2] and hits[2]["start_line"] == 8
    assert all("sha256" not in item for item in hits)
    assert rank_context([match], [related], 1) == hits[:1]


@pytest.mark.parametrize("limit", [True, 0, 11, 1.5, "5"])
def test_context_bounds(limit):
    with pytest.raises(ValueError):
        rank_context([], [], limit)


def test_context_excludes_noncanonical_sources():
    assert rank_context([{"path": "Journal/2026/03/2026-02-30.md"}, {"path": "Operations/A.md"}], []) == []


@pytest.fixture
def corpus(tmp_path):
    root = tmp_path / "notes"
    for name, text in {
        "Journal/2026/02/2026-02-01.md": "Reflection\nI prefer garden tools.",
        "Journal/2026/02/2026-02-04.md": "I no longer prefer garden tools.",
        "Library/Reading.md": "Published: 2020-04-15\nGarden tools for beginners.",
        "Library/Copy.md": "Published: 2020-04-15\nGarden tools for beginners.",
        "Library/Related.md": "Gardening tools for pots.",
        "Library/Hidden/Private.md": "Garden tools DENIED_SENTINEL",
        "Operations/Task.md": "Garden tools OUTSIDE_SENTINEL",
    }.items():
        file = root / name
        file.parent.mkdir(exist_ok=True, parents=True)
        file.write_text(text, encoding="utf8")
    env = config(root, NAVIS_MCP_ALLOWED_ROOTS='["Journal","Library","Operations"]',
                 NAVIS_MCP_DENIED_PATHS='["Library/Hidden"]', NAVIS_MCP_STATE_DIR=str(tmp_path / "state"))
    policy = VaultPolicy.from_env(env)
    index.rebuild_index(policy, env["NAVIS_MCP_STATE_DIR"])
    return policy, env


def ask(corpus, query="garden tools", **kwargs):
    policy, env = corpus
    return get_vault_context(policy, env["NAVIS_MCP_STATE_DIR"], {"query": query, **kwargs})


def test_cited_results_and_conflicting_views(corpus):
    result = ask(corpus)
    data = result["data"]
    hits = data["matches"]
    assert len(hits) == len({row["sha256"] for row in hits}) == 4
    assert hits[-1]["evidence"] == "inferred" and hits[-1]["reason"] == ["garden", "tools"]
    assert hits[-1]["date_basis"] == "modified"
    assert all(row["evidence"] == "direct" for row in hits[:-1])
    assert "SENTINEL" not in json.dumps(result)
    assert {s["kind"] for s in data["signals"]} == {"possible_conflict", "possible_revision"}
    conflict, = [s for s in data["signals"] if s["kind"] == "possible_conflict"]
    assert {hits[conflict[key]["rank"] - 1]["date"] for key in ("source", "other")} == {
        "2026-02-01", "2026-02-04"}
    newer = hits[conflict["source"]["rank"] - 1]
    assert newer["date"] == "2026-02-04" and newer["excerpt"].startswith("I no longer")
    article, = [h for h in hits if h["date_basis"] == "published"]
    assert article["date"] == "2020-04-15" and article["date_line"] == 1
    assert len(json.dumps(result).encode()) <= MAX_DATA_BYTES


def test_scope_quotes_and_freshness(corpus):
    result = ask(corpus, '"garden tools"', root="Library")
    assert result["coverage"]["index_state"] == "current_for_scope"
    assert len(result["data"]["matches"]) == 1
    assert not result["data"]["signals"]
    assert ask(corpus, root="Operations")["data"]["matches"] == []
    with pytest.raises(VaultAccessError, match="not_found"):
        ask(corpus, root="Library/Hidden")
    (corpus[0].root / "Library/Reading.md").write_text("changed")
    with pytest.raises(VaultAccessError, match="index_stale"):
        ask(corpus)
    assert len(ask(corpus, root="Journal")["data"]["matches"]) == 2


@pytest.mark.parametrize("args", [{"limit": True}, {"limit": 11}, {"root": None}, {"root": "../Library"},
                                  {"query": ""}, {"query": "x" * 513}, {"discovery": True}])
def test_validation(corpus, args):
    with pytest.raises(VaultAccessError):
        ask(corpus, **args)


def test_deadline_and_limit(corpus):
    policy, env = corpus
    with pytest.raises(VaultAccessError, match="deadline_exceeded"):
        get_vault_context(policy, env["NAVIS_MCP_STATE_DIR"], {"query": "garden"}, deadline=0)
    result = ask(corpus, limit=1)
    assert result["truncated"] and len(result["data"]["matches"]) == 1
    assert all(s["kind"] != "possible_conflict" for s in result["data"]["signals"])


def test_context_stdio_opt_in(corpus):
    policy, env = corpus
    name = "get_vault_context"
    before = {p: p.read_bytes() for p in policy.root.rglob("*.md")}
    for enabled in ("0", "1"):
        wire = Wire(dict(env, NAVIS_MCP_ENABLE_CONTEXT=enabled, NAVIS_MCP_ENABLE_JOURNAL_APPEND="0"))
        try:
            wire.start()
            tools = {t["name"]: t for t in wire.call("tools/list")["result"]["tools"]}
            assert "append_journal_entry" not in tools
            call = {"name": name, "arguments": {"query": "garden tools"}}
            response = wire.call("tools/call", call)["result"]
            if enabled == "0":
                assert name not in tools and response["structuredContent"]["error"]["code"] == "unknown_tool"
            else:
                assert tools[name]["annotations"]["readOnlyHint"]
                assert not tools[name]["annotations"]["openWorldHint"]
                assert response["structuredContent"] == ask(corpus)
                assert "SENTINEL" not in json.dumps(response)
                call["arguments"]["root"] = "Library/Hidden"
                assert wire.call("tools/call", call)["result"]["isError"]
                call["arguments"] = {"query": "garden", "write": True}
                assert wire.call("tools/call", call)["result"]["isError"]
        finally:
            assert not wire.close()
    assert before == {p: p.read_bytes() for p in policy.root.rglob("*.md")}


def test_empty_after_candidate_limit_is_not_result_truncation(corpus):
    policy, env = corpus
    for i in range(22):
        (policy.root / f"Library/Extra{i}.md").write_text("sleeping\nwalks")
    index.rebuild_index(policy, env["NAVIS_MCP_STATE_DIR"])
    response = ask(corpus, "sleep walk")
    assert response["data"]["matches"] == []
    assert response["coverage"]["related_candidate_limit_reached"]
    assert not response["truncated"]


def test_hidden_claims_and_modification_time_do_not_imply_reversal(corpus):
    policy, env = corpus
    (policy.root / "Journal/2026/02/2026-02-04.md").write_text(
        "Garden tools.\n~~~\nI no longer prefer garden tools.\n~~~\n<!-- I used to prefer garden tools. -->")
    (policy.root / "Library/Copy.md").write_text("I no longer prefer garden tools.")
    index.rebuild_index(policy, env["NAVIS_MCP_STATE_DIR"])
    assert not ask(corpus)["data"]["signals"]


def test_same_metadata_change_fails_closed_for_inferred_source(corpus):
    path = corpus[0].root / "Library/Related.md"
    before = path.stat()
    path.write_bytes(path.read_bytes().replace(b"pots", b"beds"))
    os.utime(path, ns=(before.st_atime_ns, before.st_mtime_ns))
    with pytest.raises(VaultAccessError, match="index_stale"):
        ask(corpus)


def test_context_response_budget_and_duplicate_content(corpus):
    policy, env = corpus
    for i in range(12):
        (policy.root / f"Library/Long{i}.md").write_text("lantern " + "\U0001f331" * 500 + str(i), encoding="utf8")
    index.rebuild_index(policy, env["NAVIS_MCP_STATE_DIR"])
    response = ask(corpus, "lantern", limit=10)
    assert 0 < len(response["data"]["matches"]) < 10 and response["truncated"]
    assert len(json.dumps(response, ensure_ascii=False).encode()) <= MAX_DATA_BYTES


def test_revoked_policy_cannot_reuse_index(corpus):
    _, env = corpus
    policy = VaultPolicy.from_env(dict(env, NAVIS_MCP_ALLOWED_ROOTS='["Journal"]'))
    with pytest.raises(VaultAccessError, match="index_stale"):
        ask((policy, env))
