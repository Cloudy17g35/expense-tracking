# Instrukcje projektu

## Raport wydatków (`/raport`)

- **Wyzwalanie na żądanie:** Raport generuje komenda `/raport` w Telegramie (na żądanie użytkownika, bez automatycznego harmonogramu cron). Domyślnie dotyczy bieżącego miesiąca (z opcjonalnym wskazaniem miesiąca, analogicznie do `/suma`).
- **Pełna widoczność dla użytkowników:** Każdy uprawniony użytkownik widzi wszystkie wydatki całego gospodarstwa domowego (wszystkich osób z `USERS`). Raport jest wysyłany na wspólny czat grupy (`ALLOWED_CHAT_ID`).
- **Pełna transparentność dla Claude:** Model Claude (konfigurowany przez `ANTHROPIC_API_KEY` i `CLAUDE_MODEL`, jak przy odczycie paragonów) dostaje pełne dane o wydatkach — bez ukrywania czy ograniczania szczegółów do samych sum kategorii: pełną listę wydatków z okresu (kto, data, kategoria, opis/sklep, kwota w PLN, źródło), limity z zakładki `Limity` oraz porównanie z wcześniejszymi miesiącami.
- **Format odpowiedzi:** Maksymalnie 3–4 zwięzłe zdania po polsku — na co idą pieniądze oraz co konkretnego można zrobić/poprawić.
- **Prywatność logów:** Repozytorium jest publiczne, więc w logach (np. GitHub Actions) nie wolno wypisywać treści raportu, opisów wydatków, imion ani kwot.
