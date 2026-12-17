"""Personalized chat must never reuse generated answers, even with a legacy TTL."""
from fastapi.testclient import TestClient

from app.config import Settings, load_settings
from app.retrieval import BM25Retriever, Doc
from app.llm import TextDelta
from app.main import create_app
from conftest import parse_sse, user_context


class StatusModel:
    def __init__(self):
        self.counter = 0

    async def stream(self, turn):
        self.counter += 1
        yield TextDelta(f"Статус {self.counter} [1].")


def test_generated_answers_are_isolated_across_users_status_and_access_changes():
    app = create_app(load_settings({"RAG_MODE": "bm25", "ANSWER_CACHE_TTL_SECONDS": "60"}), llm=StatusModel())
    client = TestClient(app)
    first = user_context()
    second = user_context(user_id="u-2", team="Вторая")
    changed = user_context(tasks=[{**first["tasks"][0], "status": "on_review"}])
    roles = user_context(allowed_actions=[])
    for n, ctx in enumerate([first, second, changed, roles, first], 1):
        body = {"message": "Как оформить отпуск?", "user_context": ctx}
        events = dict(parse_sse(client.post("/v1/chat/stream", json=body).text))
        assert events["sources"]["sources"][0]["id"] == "leave"
        assert events["delta"]["text"] == f"Статус {n} [1]."
        assert not events["done"].get("cached")


def test_staff_answers_and_reloaded_articles_are_fresh():
    class Reader:
        async def stream(self, turn):
            team = turn.request.user_context.my_interns
            name = team[0].name if team else "нет"
            yield TextDelta(f"{name}, {turn.hits[0].doc.text} [1]")

    def index(version):
        return BM25Retriever([Doc("leave", "Отпуск", "/leave", "Отпуск " + version)])

    app = create_app(Settings(rag_mode="bm25"), retriever=index("v1"), llm=Reader())
    client = TestClient(app)

    def answer(team):
        ctx = user_context(role="buddy", my_interns=team)
        body = {"message": "Отпуск", "user_context": ctx}
        result = dict(parse_sse(client.post("/v1/chat/stream", json=body).text))
        return result["delta"]["text"]

    assert "Иван, Отпуск v1" in answer([{"name": "Иван"}])
    assert "нет, Отпуск v1" in answer([])
    app.state.retriever = index("v2")
    assert "нет, Отпуск v2" in answer([])
