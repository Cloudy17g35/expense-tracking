from datetime import date, datetime
from decimal import Decimal
from types import SimpleNamespace
from typing import Any

import anthropic
import httpx
import pytest

from bot.report import (
    ClaudeExpenseReporter,
    _ReportOutput,
    build_report_input,
    normalize_report,
)
from bot.sheets import ExpenseRow
from tests.fakes import TZ


def make_row(
    expense_id: str,
    day: date,
    who: str,
    category: str,
    description: str,
    amount_pln: str,
    source: str = "ręcznie",
    currency: str = "PLN",
    amount: str | None = None,
) -> ExpenseRow:
    pln = Decimal(amount_pln)
    orig = Decimal(amount) if amount is not None else pln
    return ExpenseRow(
        expense_id=expense_id,
        day=day,
        who=who,
        category=category,
        description=description,
        amount=orig,
        currency=currency,
        rate=Decimal(1),
        amount_pln=pln,
        source=source,
        added=datetime(day.year, day.month, day.day, 12, 0, tzinfo=TZ),
    )


def test_build_report_input_includes_full_details_limits_and_history() -> None:
    rows = [
        make_row("1", date(2026, 9, 10), "Ania", "Spożywcze i domowe", "Lidl", "800.00"),
        make_row("2", date(2026, 10, 5), "Tomek", "Samochód", "Orlen", "600.00"),
        make_row(
            "3",
            date(2026, 11, 2),
            "Ania",
            "Spożywcze i domowe",
            "Biedronka\nzakupy",
            "1200.00",
            source="zdjęcie",
        ),
        make_row(
            "4",
            date(2026, 11, 5),
            "Tomek",
            "Rozrywka i jedzenie na mieście",
            "",
            "84.69",
            currency="EUR",
            amount="20.00",
        ),
    ]
    limits = {
        "Spożywcze i domowe": Decimal("1000"),
        "Sport": Decimal("300"),
    }

    text = build_report_input(rows, 2026, 11, limits, date(2026, 11, 18))

    assert (
        "Okres: Listopad 2026 (2026-11), miesiąc w trakcie — stan na 2026-11-18 (dzień 18 z 30)"
        in text
    )
    assert "Suma wydatków: 1 284,69 zł (liczba pozycji: 2)" in text
    assert "- Spożywcze i domowe: 1 200,00 zł (limit: 1 000,00 zł, 120% [PRZEKROCZONY])" in text
    assert "- Sport: 0,00 zł (limit: 300,00 zł, 0%)" in text
    assert "- Ania: 1 200,00 zł (1 poz.)" in text
    assert "- Tomek: 84,69 zł (1 poz.)" in text
    assert "- 2026-09 (Wrzesień 2026): 800,00 zł [Spożywcze i domowe: 800,00 zł]" in text
    assert "- 2026-10 (Październik 2026): 600,00 zł [Samochód: 600,00 zł]" in text
    assert (
        "- 2026-11-02 | Ania | Spożywcze i domowe | Biedronka zakupy | 1 200,00 zł | zdjęcie"
        in text
    )
    assert (
        "- 2026-11-05 | Tomek | Rozrywka i jedzenie na mieście | (brak opisu) | "
        "84,69 zł (oryg. 20,00 €) | ręcznie" in text
    )
    assert "2026-10-05 | Tomek" not in text


def test_build_report_input_marks_finished_month_and_limits_history() -> None:
    rows = [
        make_row(f"m{m}", date(2026, m, 1), "Ania", "Inne", f"sklep {m}", "100")
        for m in range(1, 10)
    ]
    text = build_report_input(rows, 2026, 9, {}, date(2026, 11, 18))

    assert "Okres: Wrzesień 2026 (2026-09), miesiąc zakończony" in text
    assert "2026-01" not in text
    assert "2026-02" not in text
    for m in range(3, 9):
        assert f"2026-0{m}" in text


def test_normalize_report_caps_to_four_sentences() -> None:
    output = _ReportOutput(
        sentences=[" Zdanie 1. ", "", "Zdanie\n2.", "Zdanie 3.", "Zdanie 4.", "Zdanie 5."]
    )
    assert normalize_report(output) == "Zdanie 1. Zdanie 2. Zdanie 3. Zdanie 4."
    assert normalize_report(_ReportOutput(sentences=["  ", ""])) is None


def test_claude_reporter_calls_parse_and_handles_fallback_and_errors(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    recorded: list[dict[str, Any]] = []

    class FakeMessages:
        def __init__(self, outcome: Any) -> None:
            self._outcome = outcome

        def parse(self, **kwargs: Any) -> Any:
            recorded.append(kwargs)
            if isinstance(self._outcome, Exception):
                raise self._outcome
            return self._outcome

    def make_reporter(model: str, outcome: Any) -> ClaudeExpenseReporter:
        reporter = ClaudeExpenseReporter("test-key", model=model)
        fake_client = SimpleNamespace(beta=SimpleNamespace(messages=FakeMessages(outcome)))
        monkeypatch.setattr(reporter, "_client", fake_client)
        return reporter

    rows = [make_row("1", date(2026, 11, 1), "Ania", "Inne", "test", "50")]

    ok = SimpleNamespace(
        stop_reason="end_turn",
        parsed_output=_ReportOutput(sentences=["Zdanie 1.", "Zdanie 2.", "Zdanie 3."]),
    )
    assert (
        make_reporter("claude-opus-5-5", ok).generate(rows, 2026, 11, {}, date(2026, 11, 18))
        == "Zdanie 1. Zdanie 2. Zdanie 3."
    )
    assert recorded[-1]["betas"] == ["server-side-fallback-2026-07-01"]
    assert recorded[-1]["fallbacks"] == "default"

    assert make_reporter("claude-haiku-5-5", ok).generate(
        rows, 2026, 11, {}, date(2026, 11, 18)
    ) == ("Zdanie 1. Zdanie 2. Zdanie 3.")
    assert recorded[-1]["betas"] is anthropic.omit
    assert recorded[-1]["fallbacks"] is anthropic.omit

    refusal = SimpleNamespace(stop_reason="refusal", parsed_output=None)
    assert (
        make_reporter("claude-opus-5-5", refusal).generate(rows, 2026, 11, {}, date(2026, 11, 18))
        is None
    )

    req = httpx.Request("POST", "https://api.anthropic.com/v1/messages")
    resp_400 = httpx.Response(400, request=req)
    bad = anthropic.BadRequestError("bad", response=resp_400, body=None)
    assert (
        make_reporter("claude-opus-5-5", bad).generate(rows, 2026, 11, {}, date(2026, 11, 18))
        is None
    )

    resp_401 = httpx.Response(401, request=req)
    auth = anthropic.AuthenticationError("auth", response=resp_401, body=None)
    assert (
        make_reporter("claude-opus-5-5", auth).generate(rows, 2026, 11, {}, date(2026, 11, 18))
        is None
    )
