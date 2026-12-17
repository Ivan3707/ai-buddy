"""OpenAI-compatible adapter against a fake HTTP transport (no network)."""
import asyncio
from dataclasses import replace
import json

import httpx
import pytest

from fastapi.testclient import TestClient

from app.main import create_app
from app import metrics
from app.config import Settings, load_settings
from app.llm import LLMError, OpenAICompatibleLLM, TextDelta, ToolCall, Turn, Usage
from app.schemas import AgentChatRequest
from conftest import parse_sse, user_context

SETTINGS = Settings(provider="openai_compatible", base_url="https://llm.test/v1", api_key="k", model="m",
                    temperature=0.2)
TURN = Turn(AgentChatRequest(message="hi", user_context=user_context()), [], [{"role": "user", "content": "hi"}],
            [{"type": "function", "function": {"name": "propose_mentor_question"}}])


def sse_body(*chunks) -> bytes:
    lines = [": keep-alive", ""]
    lines += [f"data: {c if isinstance(c, str) else json.dumps(c)}\n" for c in chunks]
    return "\n".join(lines).encode()


@pytest.fixture
def priced(tmp_path):
    return replace(SETTINGS, budget_db=str(tmp_path / "ledger.db"),
                   prices_json='{"m":[1,2]}', rate_limit_per_minute=20)


def run(handler, settings):
    llm = OpenAICompatibleLLM(settings, transport=httpx.MockTransport(handler))

    async def collect():
        return [ev async for ev in llm.stream(TURN)]
    return asyncio.run(collect())


@pytest.mark.parametrize("chunks", [
    ["[DONE]"],
    [{"choices": [{"delta": {"content": "partial"}}]}],  # EOF before [DONE]
    [{"usage": {"prompt_tokens": 10, "completion_tokens": 0}}, "[DONE]"],
    [{"choices": [{"delta": {"content": " "}}]}, "[DONE]"],
])
def test_failed_generation_does_not_count_as_answer(priced, chat_body, chunks):
    transport = httpx.MockTransport(lambda r: httpx.Response(200, content=sse_body(*chunks)))
    client = TestClient(create_app(replace(priced, rag_mode="bm25"), llm=OpenAICompatibleLLM(priced, transport)))

    def count(name, **labels):
        return metrics.REGISTRY.get_sample_value(name, labels) or 0

    answered = count("ai_turns_total", finish_reason="answered")
    errors = count("ai_errors_total", code="llm_unavailable")
    events = parse_sse(client.post("/v1/chat/stream", json=chat_body("Отпуск")).text)
    assert events[-1][0] == "error" and events[-1][1]["code"] == "llm_unavailable"
    assert "done" not in dict(events) and "sources" in dict(events)
    assert count("ai_turns_total", finish_reason="answered") == answered
    assert count("ai_errors_total", code="llm_unavailable") == errors + 1


def test_streams_text_tool_call_fragments_and_usage(priced):
    seen = {}

    def handler(request: httpx.Request):
        seen["url"] = str(request.url)
        seen["auth"] = request.headers["authorization"]
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, content=sse_body(
            {"choices": [{"delta": {"content": "При"}}]},
            {"choices": [{"delta": {"content": "вет"}}]},
            {"choices": [{"delta": {"tool_calls": [{"index": 0, "function": {"name": "propose_mentor_question",
                                                                              "arguments": '{"quest'}}]}}]},
            {"choices": [{"delta": {"tool_calls": [{"index": 0, "function": {"arguments": 'ion":"Q"}'}}]}}]},
            {"choices": [], "usage": {"prompt_tokens": 10, "completion_tokens": 3, "prompt_tokens_details": {"cached_tokens": 8}}},
            "[DONE]"))

    events = run(handler, priced)
    assert events == [TextDelta("При"), TextDelta("вет"), Usage(10, 3, 8),
                      ToolCall("propose_mentor_question", '{"question":"Q"}')]
    assert seen["url"] == "https://llm.test/v1/chat/completions" and seen["auth"] == "Bearer k"
    body = seen["body"]
    assert body["stream"] and body["model"] == "m" and body["temperature"] == 0.2 and body["tools"]


@pytest.mark.parametrize("handler,code", [
    (lambda r: httpx.Response(401, content=b"bad key"), "llm_unavailable"),
    (lambda r: httpx.Response(200, content=sse_body({"error": {"message": "x"}})), "llm_unavailable"),
    (lambda r: httpx.Response(200, content=sse_body("{not json")), "llm_unavailable"),
])
def test_provider_failures_map_to_error_codes(handler, code, priced):
    with pytest.raises(LLMError) as e:
        run(handler, priced)
    assert e.value.code == code


def test_network_errors_and_timeouts(priced):
    def refuse(request):
        raise httpx.ConnectError("refused")

    def slow(request):
        raise httpx.ReadTimeout("slow")

    with pytest.raises(LLMError) as e:
        run(refuse, priced)
    assert e.value.code == "llm_unavailable"
    with pytest.raises(LLMError) as e:
        run(slow, priced)
    assert e.value.code == "timeout"


def test_total_deadline(priced):
    settings = replace(priced, timeout_s=-1)
    with pytest.raises(LLMError) as e:
        run(lambda r: httpx.Response(200, content=sse_body({"choices": []})), settings)
    assert e.value.code == "timeout"


def test_load_settings():
    assert load_settings({}).mode == "mock"
    s = load_settings({"LLM_PROVIDER": "openai_compatible", "LLM_BASE_URL": "https://x/v1/", "LLM_API_KEY": "k",
                       "LLM_MODEL": "m", "LLM_TEMPERATURE": "0.3", "RAG_TOP_K": "2"})
    assert (s.mode, s.base_url, s.temperature, s.top_k) == ("llm", "https://x/v1", 0.3, 2)
    with pytest.raises(ValueError, match="LLM_API_KEY"):
        load_settings({"LLM_PROVIDER": "openai_compatible", "LLM_BASE_URL": "u", "LLM_MODEL": "m"})
    with pytest.raises(ValueError, match="LLM_PROVIDER"):
        load_settings({"LLM_PROVIDER": "gpt"})


def test_fallback_llm_only_before_first_output():
    from app.llm import FallbackLLM, make_llm

    class Scripted:
        def __init__(self, *events, error=None):
            self.events, self.error, self.calls = events, error, 0

        async def stream(self, turn):
            self.calls += 1
            for ev in self.events:
                yield ev
            if self.error:
                raise self.error

    def run_llm(llm):
        async def collect():
            return [ev async for ev in llm.stream(TURN)]
        return asyncio.run(collect())

    backup = Scripted(TextDelta("локально"))
    assert run_llm(FallbackLLM(Scripted(Usage(1, 0), error=LLMError("llm_unavailable")), backup, "m")) == \
        [Usage(1, 0), TextDelta("локально")]
    with pytest.raises(LLMError):  # already answered something: do not glue two answers
        run_llm(FallbackLLM(Scripted(TextDelta("Нача"), error=LLMError("timeout")), Scripted(), "m"))
    unused = Scripted()
    assert run_llm(FallbackLLM(Scripted(TextDelta("ok")), unused, "m")) == [TextDelta("ok")] and unused.calls == 0

    env = {"LLM_PROVIDER": "openai_compatible", "LLM_BASE_URL": "https://x/v1", "LLM_API_KEY": "k", "LLM_MODEL": "m",
           "LLM_FALLBACK_BASE_URL": "http://ollama:11434/v1/", "LLM_FALLBACK_MODEL": "qwen3.5:4b",
           "LLM_FALLBACK_EXTRA_BODY": '{"reasoning_effort": "none"}'}
    llm = make_llm(load_settings(env))
    assert isinstance(llm, FallbackLLM) and llm.fallback.s.base_url == "http://ollama:11434/v1"
    assert llm.fallback.s.api_key == "none" and llm.fallback.s.extra_body == {"reasoning_effort": "none"}
    assert isinstance(make_llm(load_settings({k: v for k, v in env.items() if "FALLBACK" not in k})), OpenAICompatibleLLM)


def test_unknown_price_blocks_before_http(priced):
    seen = []
    with pytest.raises(LLMError, match="budget"):
        run(lambda req: seen.append(req) or httpx.Response(200, content=sse_body("[DONE]")), replace(priced, prices_json="{}"))
    assert not seen


@pytest.mark.parametrize("changes", [
    {"budget_db": ""}, {"budget_db": str(__file__) + "/missing/db"}, {"prices_json": "bad"}, {"prices_json": '{"m":[0,1]}'},
    {"max_input_bytes": 100}, {"max_output_tokens": 0}, {"extra_body": {"n": 2}},
    {"extra_body": {"model": "other"}}, {"daily_token_budget": 1}, {"user_daily_units": 1},
])
def test_unbounded_or_unaffordable_request_is_never_sent(changes, priced):
    with pytest.raises(LLMError, match="budget"):
        run(lambda req: pytest.fail("HTTP attempted"), replace(priced, **changes))


def test_concurrent_users_compete_for_one_global_reservation(priced):
    settings = replace(priced, max_input_bytes=512, max_output_tokens=16, daily_units=544)
    seen = []

    async def handler(request):
        seen.append(request)
        await asyncio.sleep(0.05)
        return httpx.Response(200, content=sse_body("[DONE]"))

    async def attempt(user):
        llm = OpenAICompatibleLLM(settings, httpx.MockTransport(handler))
        req = AgentChatRequest(message="hi", user_context=user_context(user_id=user))
        return [event async for event in llm.stream(replace(TURN, request=req))]

    async def race():
        return await asyncio.gather(attempt("a"), attempt("b"), return_exceptions=True)

    results = asyncio.run(race())
    assert len(seen) == 1 and [] in results
    assert any(isinstance(e, LLMError) and e.code == "budget" for e in results)


@pytest.mark.parametrize("usage", [None, {"prompt_tokens": 1}, {"prompt_tokens": 1, "completion_tokens": -1}])
def test_retry_retains_reserve_with_incomplete_usage(usage, priced):
    settings = replace(priced, max_input_bytes=512, max_output_tokens=16, user_daily_units=545)
    assert run(lambda r: httpx.Response(200, content=sse_body({"usage": usage}, "[DONE]")), settings) == []
    with pytest.raises(LLMError, match="budget"):
        run(lambda r: pytest.fail("retry reached transport"), settings)


@pytest.mark.parametrize("cap", [1631, 1632])
def test_fallback_requires_its_own_reservation(cap, priced):
    from app.llm import make_llm

    settings = replace(priced, max_input_bytes=512, max_output_tokens=16, daily_units=cap,
                       prices_json='{"m":[1,2],"backup":[2,4]}', fallback_model="backup",
                       fallback_base_url="https://backup.test")
    llm = make_llm(settings)
    seen = []

    def handler(req):
        seen.append(json.loads(req.content)["model"])
        if len(seen) == 1:
            return httpx.Response(503)
        return httpx.Response(200, content=sse_body("[DONE]"))

    llm.primary.transport = llm.fallback.transport = httpx.MockTransport(handler)

    async def attempt():
        return [event async for event in llm.stream(TURN)]

    if cap == 1631:
        with pytest.raises(LLMError, match="budget"):
            asyncio.run(attempt())
        assert seen == ["m"]
    else:
        asyncio.run(attempt())
        assert seen == ["m", "backup"]


def test_minute_limit_survives_adapter_restart(priced):
    settings = replace(priced, rate_limit_per_minute=1)
    run(lambda r: httpx.Response(200, content=sse_body("[DONE]")), settings)
    with pytest.raises(LLMError, match="budget"):
        run(lambda r: pytest.fail("rate limit bypass"), settings)


def test_invalid_spending_cap_preserves_startup_and_blocks_generation(tmp_path):
    settings = load_settings({"LLM_PROVIDER": "openai_compatible", "LLM_MODEL": "m", "LLM_API_KEY": "k",
                              "LLM_BASE_URL": "https://llm.test", "LLM_DAILY_UNITS": "oops",
                              "LLM_PRICES_JSON": '{"m":[1,2]}', "LLM_BUDGET_DB": str(tmp_path / "ledger.db")})
    with pytest.raises(LLMError, match="budget"):
        run(lambda req: pytest.fail("HTTP attempted"), settings)


def test_intermediate_usage_cannot_release_reservation(priced):
    settings = replace(priced, max_input_bytes=512, max_output_tokens=16, daily_units=550)
    stream = sse_body({"usage": {"prompt_tokens": 1, "completion_tokens": 0}},
                      {"choices": [{"delta": {"content": "later"}}]}, "[DONE]")
    events = run(lambda req: httpx.Response(200, content=stream), settings)
    with pytest.raises(LLMError, match="budget"):
        run(lambda req: pytest.fail("spent intermediate refund"), settings)
    assert events == [TextDelta("later")]


@pytest.mark.parametrize("prompt,completion,units,tokens", [
    (520, 20, 560, 540),  # actual spend above both estimates
    (1, 17, 544, 528),  # breached output cap, do not release the rest
    (12, 2, 16, 14),  # trustworthy final counters replace the provisional ones
])
def test_final_cost_after_provisional_usage(priced, prompt, completion, units, tokens):
    from app.budget import status

    settings = replace(priced, max_input_bytes=512, max_output_tokens=16)
    stream = sse_body({"usage": {"prompt_tokens": 1, "completion_tokens": 0}},
                      {"choices": [{"delta": {"content": "later"}}]},
                      {"choices": [], "usage": {"prompt_tokens": prompt, "completion_tokens": completion}},
                      "[DONE]")
    assert run(lambda req: httpx.Response(200, content=stream), settings) == [
        TextDelta("later"), Usage(prompt, completion)]
    summary = status(settings)
    assert (summary["daily_units_used"], summary["daily_tokens_used"]) == (units, tokens)


@pytest.mark.parametrize("prices", [
    '{"m":[9,9],"m":[1,2]}',
    '{"m":[1,2],"backup":[NaN,1]}',
    '{"m":[1,Infinity]}',
])
def test_invalid_price_table_blocks_before_http(priced, prices):
    with pytest.raises(LLMError, match="budget"):
        run(lambda req: pytest.fail("invalid tariff accepted"), replace(priced, prices_json=prices))
