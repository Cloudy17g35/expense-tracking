# Plan: płatności Revolut → bot wydatków (automatycznie)

Status: **odłożone**, nic nie jest jeszcze zaimplementowane.

## Cel

Każda płatność kartą Revolut sama trafia do arkusza `Wydatki` i do grupy na Telegramie. Kwota i sklep pochodzą z powiadomienia Revoluta na Androidzie, a kategoria jest ustalana automatycznie na podstawie sklepu.

## Format powiadomienia Revoluta (Android)

```
Tytuł:  Smasher Burgers
Treść:  🍽️ Wydano 107,50 zł
        Saldo PLN: 1 006,54 zł
```

- **Tytuł** to nazwa sklepu.
- **Emoji** to kategoria Revoluta: 🛒 zakupy, 🍽️ restauracje, 🌍 ogólne.
- **Kwota**: przecinek dziesiętny, spacja jako separator tysięcy (może być spacja nierozdzielająca).
- Do sprawdzenia: jak wyglądają płatności w obcej walucie, zwroty, wpływy i przelewy. Te trzy ostatnie trzeba odfiltrować.

## Najważniejsza przeszkoda i rozwiązanie

Telefon **nie może** wysłać wiadomości do grupy przez API bota:

- Bot nie dostaje w `getUpdates` własnych wiadomości ani wiadomości od innych botów.
- `handle_update` przyjmuje tylko wiadomości od osób z `USERS`.
- Cron uruchamia bota tylko co około 5 minut.

**Rozwiązanie:** telefon wywołuje workflow GitHuba bezpośrednio przez `repository_dispatch`. Nie potrzeba serwera, a wpis pojawia się po około 30–60 sekundach.

```
Powiadomienie Revolut
  → MacroDroid (wyzwalacz: powiadomienie z aplikacji Revolut)
  → POST https://api.github.com/repos/<owner>/expense-tracking/dispatches
      {"event_type": "revolut",
       "client_payload": {"title": "...", "text": "...", "user": "<telegram_user_id>", "ts": "..."}}
  → .github/workflows/revolut.yml → python -m bot.revolut
  → kategoria → wiersz w „Wydatki” → potwierdzenie w grupie (z przyciskami)
```

## Automatyczne kategorie

Kategoria jest ustalana po kolei, do pierwszego trafienia:

1. **Zakładka `Sklepy` w arkuszu.** Kolumny: fragment nazwy sklepu i kategoria. Na start zawiera reguły startowe:
   - Biedronka, Lidl, Żabka, Koral… → Spożywcze i domowe
   - Orlen, BP, Shell… → Samochód
   - Rossmann, Hebe, apteki → Zdrowie i uroda
   - Zara, H&M, CCC → Odzież i obuwie
   - kina, restauracje → Rozrywka i jedzenie na mieście

   Reguły można edytować w arkuszu, bez zmian w kodzie.
2. **Uczenie się z poprawek.** Kliknięcie „Zmień kategorię” przy wpisie ze źródłem `revolut` dopisuje sklep do zakładki `Sklepy`.
3. **Emoji Revoluta.** 🛒 → Spożywcze, 🍽️ → Rozrywka i jedzenie na mieście itd. 🌍 nie daje wskazówki.
4. *(opcjonalnie)* Claude Haiku zgaduje kategorię nieznanego sklepu.
5. **Jeśli nic nie pasuje**: istniejący mechanizm „❓ do wyboru” z przyciskami.

## Zmiany w kodzie

| Plik | Zmiana |
|---|---|
| `bot/merchants.py` (nowy) | dopasowanie sklepu do reguł, mapa emoji → kategoria, normalizacja nazw |
| `bot/revolut.py` (nowy) | parsowanie powiadomienia (`Wydano <kwota> <waluta>`), filtrowanie wpływów i przelewów, zapis wiersza (źródło `revolut`, ID `rev-<ts>`), potwierdzenie w grupie |
| `bot/sheets.py` | `ExpenseStore`: `merchant_rules()` i `learn_merchant()`; stała `MERCHANTS_WORKSHEET = "Sklepy"` |
| `bot/sheet_setup.py` | `setup_merchants()`: zakłada zakładkę z regułami startowymi tylko wtedy, gdy jej nie ma |
| `bot/handlers.py` | przy `CB_SET_CATEGORY`: jeśli `source == "revolut"`, zapamiętaj sklep |
| `bot/money.py` | ewentualnie więcej walut (GBP, USD…; NBP ma kursy) |
| `.github/workflows/revolut.yml` (nowy) | `on: repository_dispatch: types: [revolut]` |
| `tests/` | testy parsera, reguł, uczenia, workflow; `FakeStore` z nowymi metodami |
| `README.md` | sekcja o Revolucie |

### Pułapki do pilnowania

- **Bez `concurrency` w `revolut.yml`.** GitHub trzyma w kolejce tylko jedno oczekujące uruchomienie na grupę i anuluje starsze. Dwie szybkie płatności oznaczałyby utratę jednej z nich. Dopisywanie wierszy jest bezpieczne bez blokady.
- **Dane z `client_payload` przekazywać przez `env:`**, nigdy przez `${{ }}` wewnątrz `run:`. To chroni przed wstrzyknięciem kodu przez nazwę sklepu.
- **Nie logować treści powiadomień**, bo repo jest publiczne. Logować tylko liczniki, jak w `__main__.py`.
- **Duplikaty:** płatność Revolutem i zdjęcie paragonu z tego samego zakupu dadzą dwa wpisy. Rozwiązanie: ostrzeżenie, gdy w ciągu kilku godzin pojawi się ta sama kwota.
- **Nieudane uruchomienie oznacza utraconą płatność**, bo nie ma ponawiania. GitHub wyśle maila o błędzie; wtedy trzeba dodać wydatek ręcznie.
- **Kwota z separatorem tysięcy** może zawierać ` ` lub ` `.

## Konfiguracja telefonu (MacroDroid)

1. **Wyzwalacz:** *Notification received*, aplikacja Revolut.
2. **Akcja *Text manipulation*:** w tytule i treści zamień regexem `[\r\n"\\]` na spację, żeby nie zepsuć JSON-a.
3. **Akcja *HTTP request*:**
   - metoda POST na adres `repository_dispatch`;
   - nagłówki: `Authorization: Bearer <token>`, `Accept: application/vnd.github+json`;
   - treść jak w schemacie wyżej.
4. **Uprawnienia:** daj MacroDroid dostęp do powiadomień i wyłącz dla niego optymalizację baterii.

## Podział pracy

**Claude:** cały kod, testy (ruff, mypy w trybie strict, pytest), workflow, README i dokładna instrukcja do MacroDroid.

**Ty (około 30 minut):**

1. Przykłady powiadomień: płatność w obcej walucie, zwrot, wpływ i przelew. Zwykła płatność w zł już jest.
2. Przegląd zmian, commit i push.
3. Fine-grained token GitHuba: tylko to repo, *Contents: read & write*.
4. *Actions → Init sheet*, żeby dodać zakładkę `Sklepy`.
5. Konfiguracja MacroDroid.
6. Test: drobna płatność.

## Szacunek

Kod z testami zajmie jeden wieczór, konfiguracja telefonu około 30 minut.
