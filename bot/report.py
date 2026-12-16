"""Miesięczny raport wydatków generowany przez Claude na komendę /raport."""

import calendar
import logging
from collections import defaultdict
from datetime import date
from decimal import Decimal
from typing import Protocol

import anthropic
from pydantic import BaseModel, Field

from bot.categories import CATEGORIES
from bot.money import BASE_CURRENCY, format_amount
from bot.receipt import DEFAULT_MODEL, FALLBACK_BETA, supports_fallback
from bot.sheets import ExpenseRow
from bot.summary import month_title

log = logging.getLogger(__name__)

MAX_SENTENCES = 4
HISTORY_MONTHS = 6

SYSTEM_PROMPT = """Analizujesz wydatki domowe gospodarstwa domowego w PLN i piszesz krótki \
raport na Telegrama po polsku.

Dostajesz pełne dane o wydatkach z wybranego miesiąca: podsumowanie kategorii wraz z limitami, \
podział na osoby, pełną listę wydatków (data, osoba, kategoria, opis/sklep, kwota, źródło) oraz \
porównanie z wcześniejszymi miesiącami.

Napisz odpowiedź złożoną z 3 do 4 zwięzłych zdań po polsku:
- Pierwsze 1-2 zdania: na co głównie idą pieniądze w tym okresie (konkretne kategorie, sklepy lub \
wzorce, przekroczenia limitów, różnice względem wcześniejszych miesięcy; uwzględnij czy miesiąc \
jest w trakcie czy zakończony).
- Kolejne 1-2 zdania: co konkretnego można zrobić lub poprawić (praktyczne wnioski oparte wprost \
na danych z listy wydatków, bez ogólników).

Bez list wypunktowanych, nagłówków, emotikon i formatowania Markdown."""


class _ReportOutput(BaseModel):
    sentences: list[str] = Field(
        description=(
            "Od 3 do 4 zwięzłych zdań po polsku: na co idą pieniądze i co konkretnego można zrobić."
        )
    )


class ExpenseReporter(Protocol):
    def generate(
        self,
        rows: list[ExpenseRow],
        year: int,
        month: int,
        limits: dict[str, Decimal],
        today: date,
    ) -> str | None: ...


def normalize_report(output: _ReportOutput) -> str | None:
    """Łączy maksymalnie 4 niepuste zdania z odpowiedzi modelu."""
    sentences = [" ".join(s.split()) for s in output.sentences if s.strip()]
    if not sentences:
        return None
    return " ".join(sentences[:MAX_SENTENCES])


def build_report_input(
    rows: list[ExpenseRow],
    year: int,
    month: int,
    limits: dict[str, Decimal],
    today: date,
) -> str:
    """Buduje pełny kontekst wydatków do analizy przez Claude."""
    selected = sorted(
        (r for r in rows if r.day.year == year and r.day.month == month),
        key=lambda r: (r.day, r.added, r.expense_id),
    )
    by_category: dict[str, Decimal] = defaultdict(Decimal)
    by_person: dict[str, Decimal] = defaultdict(Decimal)
    count_by_person: dict[str, int] = defaultdict(int)
    for row in selected:
        by_category[row.category] += row.amount_pln
        by_person[row.who] += row.amount_pln
        count_by_person[row.who] += 1
    total = sum(by_category.values(), Decimal(0))

    days_in_month = calendar.monthrange(year, month)[1]
    if (year, month) == (today.year, today.month):
        period_status = (
            f"miesiąc w trakcie — stan na {today.isoformat()} (dzień {today.day} z {days_in_month})"
        )
    elif (year, month) < (today.year, today.month):
        period_status = "miesiąc zakończony"
    else:
        period_status = f"miesiąc przyszły (stan na {today.isoformat()})"

    lines = [
        f"Okres: {month_title(year, month)} ({year:04d}-{month:02d}), {period_status}",
        f"Suma wydatków: {format_amount(total)} (liczba pozycji: {len(selected)})",
        "",
        "Kategorie i limity:",
    ]

    order = {c.name: c.number for c in CATEGORIES}
    all_categories = sorted(set(by_category) | set(limits), key=lambda n: (order.get(n, 99), n))
    for name in all_categories:
        amount = by_category.get(name, Decimal(0))
        line = f"- {name}: {format_amount(amount)}"
        if (limit := limits.get(name)) is not None:
            percent = int(amount * 100 / limit)
            status = " [PRZEKROCZONY]" if amount > limit else ""
            line += f" (limit: {format_amount(limit)}, {percent}%{status})"
        lines.append(line)

    lines += ["", "Podział na osoby:"]
    for who, amount in sorted(by_person.items(), key=lambda kv: -kv[1]):
        lines.append(f"- {who}: {format_amount(amount)} ({count_by_person[who]} poz.)")

    earlier: dict[tuple[int, int], dict[str, Decimal]] = defaultdict(lambda: defaultdict(Decimal))
    for row in rows:
        key = (row.day.year, row.day.month)
        if key < (year, month):
            earlier[key][row.category] += row.amount_pln

    lines += ["", "Wcześniejsze miesiące (porównanie):"]
    if not earlier:
        lines.append("- Brak wcześniejszych miesięcy w arkuszu.")
    else:
        for prev_year, prev_month in sorted(earlier)[-HISTORY_MONTHS:]:
            cats = earlier[(prev_year, prev_month)]
            prev_total = sum(cats.values(), Decimal(0))
            breakdown = ", ".join(
                f"{cat}: {format_amount(amt)}"
                for cat, amt in sorted(cats.items(), key=lambda kv: -kv[1])
            )
            lines.append(
                f"- {prev_year:04d}-{prev_month:02d} ({month_title(prev_year, prev_month)}): "
                f"{format_amount(prev_total)} [{breakdown}]"
            )

    lines += [
        "",
        "Pełna lista wydatków w okresie "
        "(data | kto | kategoria | opis/sklep | kwota PLN | źródło):",
    ]
    for row in selected:
        desc = " ".join(row.description.split()) or "(brak opisu)"
        amount_text = format_amount(row.amount_pln)
        if row.currency != BASE_CURRENCY:
            amount_text += f" (oryg. {format_amount(row.amount, row.currency)})"
        lines.append(
            f"- {row.day.isoformat()} | {row.who} | {row.category} | {desc} | "
            f"{amount_text} | {row.source}"
        )

    return "\n".join(lines)


class ClaudeExpenseReporter:
    def __init__(self, api_key: str, model: str = DEFAULT_MODEL) -> None:
        self._client = anthropic.Anthropic(api_key=api_key, max_retries=3)
        self._model = model
        self._fallback = supports_fallback(model)

    def generate(
        self,
        rows: list[ExpenseRow],
        year: int,
        month: int,
        limits: dict[str, Decimal],
        today: date,
    ) -> str | None:
        payload = build_report_input(rows, year, month, limits, today)
        try:
            response = self._client.beta.messages.parse(
                model=self._model,
                max_tokens=4096,
                betas=[FALLBACK_BETA] if self._fallback else anthropic.omit,
                fallbacks="default" if self._fallback else anthropic.omit,
                output_config={"effort": "low"},
                system=SYSTEM_PROMPT,
                messages=[{"role": "user", "content": payload}],
                output_format=_ReportOutput,
            )
        except anthropic.BadRequestError as error:
            log.warning("Claude odrzucił zapytanie o raport: %s", error.message)
            return None
        except (anthropic.AuthenticationError, anthropic.PermissionDeniedError):
            log.error("Claude API: nieprawidłowy klucz ANTHROPIC_API_KEY lub brak uprawnień")
            return None

        if response.stop_reason in ("refusal", "max_tokens") or response.parsed_output is None:
            log.warning("Brak raportu (stop_reason=%s)", response.stop_reason)
            return None
        return normalize_report(response.parsed_output)
