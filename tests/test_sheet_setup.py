from unittest.mock import MagicMock

from bot.categories import CATEGORIES
from bot.sheet_setup import SUMMARY_MONTHS, column, setup_limits, summary_rows
from bot.sheets import LIMITS_WORKSHEET


def test_column_letters() -> None:
    assert [column(i) for i in (1, 2, 8, 9, 26, 27)] == ["A", "B", "H", "I", "Z", "AA"]


def test_summary_layout() -> None:
    rows = summary_rows()
    assert rows[0] == ["Miesiąc", *[c.name for c in CATEGORIES], "Razem"]
    assert len(rows) == 2 + SUMMARY_MONTHS
    assert all(len(r) == len(rows[0]) for r in rows)
    assert rows[1][1] == '=IFERROR(1/(1/VLOOKUP(B$1,Limity!$A:$B,2,FALSE)),"")'
    assert rows[2][0] == "=DATE(YEAR(TODAY()),MONTH(TODAY()),1)"
    assert rows[3][0] == "=EDATE(A3,-1)"
    assert rows[2][1] == (
        "=SUMIFS(Wydatki!$I:$I,Wydatki!$D:$D,B$1,"
        'Wydatki!$B:$B,">="&$A3,Wydatki!$B:$B,"<"&EDATE($A3,1))'
    )
    assert rows[-1][-1].startswith("=SUMIFS(Wydatki!$I:$I,Wydatki!$B:$B")


def test_semicolon_variant_for_comma_decimal_locales() -> None:
    rows = summary_rows(";")
    assert rows[0][1] == "Spożywcze i domowe"
    assert rows[1][1] == '=IFERROR(1/(1/VLOOKUP(B$1;Limity!$A:$B;2;FALSE));"")'
    assert rows[3][0] == "=EDATE(A3;-1)"
    assert "," not in "".join(v for row in rows for v in row if v.startswith("="))


def test_existing_limits_get_only_missing_categories() -> None:
    spreadsheet = MagicMock()
    ws = spreadsheet.worksheet.return_value
    ws.title = LIMITS_WORKSHEET
    spreadsheet.worksheets.return_value = [ws]

    ws.col_values.return_value = ["Kategoria", *[c.name for c in CATEGORIES if c.name != "Sport"]]
    setup_limits(spreadsheet)
    ws.append_rows.assert_called_once_with([["Sport", ""]], table_range="A1")

    ws.append_rows.reset_mock()
    ws.col_values.return_value = ["Kategoria", *[c.name for c in CATEGORIES]]
    setup_limits(spreadsheet)
    ws.append_rows.assert_not_called()
    ws.update.assert_not_called()
    spreadsheet.add_worksheet.assert_not_called()
