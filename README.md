# property_finder

Scraper ofert z otodom.pl (strona internetowa w Pythonie powstanie w kolejnym kroku).

## Instalacja

    python -m venv .venv
    source .venv/bin/activate
    pip install -e '.[dev]'

## Użycie

    property-finder --transaction sprzedaz --estate mieszkanie \
        --location mazowieckie/warszawa --price-max 900000 --area-min 40 \
        --rooms 2 3 --pages 2 -o data/warszawa.csv

Format wyniku zależy od rozszerzenia: `.json` albo `.csv`. `--details` pobiera też
stronę każdej oferty (opis, współrzędne, rok budowy itd.), czyli jedno zapytanie na ofertę.
Lokalizacja to ścieżka z adresu Otodom, np. `malopolskie/krakow`. Wszystkie opcje: `--help`.

### Nowości z dzisiaj

    property-finder --location mazowieckie/warszawa --rooms 2 3 --today -o data/dzis.csv

`--today` sortuje od najnowszych i zapisuje tylko oferty dodane dzisiaj (wg daty `created_at`,
w czasie lokalnym). Pobieranie kończy się na pierwszej stronie, na której jest starsza oferta
(inwestycje deweloperskie tego nie wyzwalają); bez `--pages` pobiera maksymalnie 20 stron.
Ogłoszenia odświeżone lub podbite zachowują starą datę dodania, więc się nie pojawią.

### Gdy Otodom blokuje scraper (403)

    property-finder --location mazowieckie/warszawa --price-max 900000 --rooms 2 3 --pages 3 --links
    property-finder --import strony/*.html -o data/warszawa.csv

Otwórz wypisane adresy w przeglądarce i zapisz każdą stronę (Ctrl+S) do katalogu `strony/`.
Jeśli zmienisz filtry lub stronę klikaniem w serwisie, odśwież ją (F5) przed zapisaniem,
bo inaczej plik może zawierać poprzednie wyniki.

Z kodu:

    from property_finder.models import SearchCriteria
    from property_finder.scraper import OtodomScraper

    with OtodomScraper() as scraper:
        result = scraper.search(SearchCriteria(location="malopolskie/krakow", rooms=[2]))

## Zasady działania

- Czytamy tylko publiczne strony HTML dozwolone w `robots.txt`, po kolei, z przerwą między zapytaniami.
- Przy odmowie dostępu (np. 403) scraper kończy pracę; nie próbuje obchodzić blokad.
- Rekordy, których link nie zgadza się z ofertą, są odrzucane (Otodom wstawia do wyników fałszywe wpisy).
- Filtry, które Otodom zignorował, trafiają do `ignored_filters` i są wypisywane jako ostrzeżenie.

## Testy

    pytest
