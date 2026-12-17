"""Shared virtual spend for one pilot installation, with one local SQLite volume."""
import asyncio
import json
import logging
import sqlite3
import time
from contextlib import closing, contextmanager
from dataclasses import dataclass
from pathlib import Path

from .config import Settings

MESSAGE = "Генерация ограничена лимитом расходов. Доступны поиск, статьи, формы, задания и связь с наставником."


class BudgetError(Exception):
    pass


def valid_usage(usage) -> bool:
    if not isinstance(usage, dict):
        return False
    i, o = usage.get("prompt_tokens"), usage.get("completion_tokens")
    return type(i) is int and i > 0 and type(o) is int and o >= 0


@dataclass(frozen=True)
class Reservation:
    path: str
    row: int
    input_price: int
    output_price: int
    input_limit: int
    output_limit: int

    async def settle(self, usage):
        if not valid_usage(usage):
            return  # incomplete counters, keep the full reservation
        i, o = usage["prompt_tokens"], usage["completion_tokens"]
        try:
            units = i * self.input_price + o * self.output_price
            tokens = i + o
            if i > self.input_limit or o > self.output_limit:
                # The provider violated the assumed bound. Record overruns, never issue a refund.
                units = max(units, self.input_limit * self.input_price + self.output_limit * self.output_price)
                tokens = max(tokens, self.input_limit + self.output_limit)
            await asyncio.to_thread(self._update, units, tokens)
        except (sqlite3.Error, OverflowError):
            logging.warning("Budget settlement unavailable, retaining reservation")

    def _update(self, units, tokens):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("UPDATE charges SET units=?, tokens=? WHERE id=?", (units, tokens, self.row))


@contextmanager
def _ledger(s: Settings):
    if not Path(s.budget_db).is_absolute():
        raise BudgetError
    with closing(sqlite3.connect(s.budget_db)) as db, db:
        db.execute("""CREATE TABLE IF NOT EXISTS charges (
            id INTEGER PRIMARY KEY, ts REAL, owner TEXT, units INTEGER, tokens INTEGER)""")
        db.execute("CREATE INDEX IF NOT EXISTS charge_time ON charges(ts)")
        yield db


def status(s: Settings) -> dict | None:
    try:
        with _ledger(s) as db:
            now = time.time()
            units, tokens = db.execute("SELECT sum(units), sum(tokens) FROM charges WHERE ts>=?",
                                       (now - now % 86400,)).fetchone()
        return {"daily_units_limit": s.daily_units, "daily_units_used": units or 0,
                "daily_tokens_limit": s.daily_token_budget, "daily_tokens_used": tokens or 0,
                "per_minute_limit": s.rate_limit_per_minute}
    except (BudgetError, sqlite3.Error, ValueError, OSError):
        return None


async def reserve(s: Settings, body: dict, user: str | None = None) -> Reservation:
    try:
        return await asyncio.to_thread(_reserve, s, body, user)
    except (sqlite3.Error, ValueError, TypeError, KeyError, OverflowError, OSError) as exc:
        raise BudgetError from exc


def _price_table(pairs):
    prices = {}
    for model, rates in pairs:
        if (not model or model in prices or not isinstance(rates, list) or len(rates) != 2
                or any(type(rate) is not int or rate <= 0 for rate in rates)):
            raise BudgetError
        prices[model] = rates
    return prices


def _reserve(s: Settings, body: dict, user: str | None) -> Reservation:
    # Virtual tariff assumes a hard provider input ceiling of max_input_bytes
    # tokens including framing. Only allow knobs that cannot add calls or tools.
    ip, op = json.loads(s.prices_json, object_pairs_hook=_price_table)[s.model]
    if (any(type(x) is not int or x <= 0 for x in (s.max_input_bytes, s.max_output_tokens))
            or set(s.extra_body) - {"reasoning", "reasoning_effort"}
            or len(json.dumps(body, ensure_ascii=False).encode()) > s.max_input_bytes
            or not 0 < body["max_tokens"] <= s.max_output_tokens):
        raise BudgetError
    units = s.max_input_bytes * ip + body["max_tokens"] * op
    tokens = s.max_input_bytes + body["max_tokens"]
    owner = "service" if user is None else "user:" + user
    quota = s.service_daily_units if user is None else s.user_daily_units
    with _ledger(s) as db:
        db.execute("BEGIN IMMEDIATE")
        now = time.time()
        day = now - now % 86400
        total, used, personal, recent = db.execute("""
            SELECT sum(units) FILTER (WHERE ts >= ?), sum(tokens) FILTER (WHERE ts >= ?),
                   sum(units) FILTER (WHERE ts >= ? AND owner = ?),
                   count(*) FILTER (WHERE ts > ? AND owner = ?)
            FROM charges WHERE ts >= ?
        """, (day, day, day, owner, now - 60, owner, min(day, now - 60))).fetchone()
        if ((total or 0) + units > s.daily_units or (personal or 0) + units > quota
                or (s.daily_token_budget and (used or 0) + tokens > s.daily_token_budget)
                or recent >= s.rate_limit_per_minute):
            raise BudgetError
        row = db.execute("INSERT INTO charges(ts,owner,units,tokens) VALUES(?,?,?,?)",
                         (now, owner, units, tokens)).lastrowid
        return Reservation(s.budget_db, row, ip, op, s.max_input_bytes, body["max_tokens"])
