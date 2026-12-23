# property_finder

Narzędzie do pobierania ofert nieruchomości z [otodom.pl](https://www.otodom.pl) do pliku JSON lub CSV.
Strony pobiera przez [curl_cffi](https://github.com/lexiforest/curl_cffi), który wysyła zapytania
z odciskiem TLS i nagłówkami zwykłej przeglądarki Chrome. Strona internetowa w Pythonie powstanie w kolejnym kroku.

## Instalacja

Wymagany Python 3.11+.

    python -m venv .venv
    source .venv/bin/activate
    pip install -e '.[dev]'

## Użycie

    property-finder --transaction sprzedaz --estate mieszkanie \
        --location mazowieckie/warszawa --price-max 900000 --area-min 40 \
        --rooms 2 3 --pages 2 -o data/warszawa.csv

Wynik trafia do pliku `.json` albo `.csv` (zależnie od rozszerzenia `-o`; domyślnie `data/oferty.json`).
Wszystkie opcje: `property-finder --help`.

| Opcja | Znaczenie |
| --- | --- |
| `--transaction` | `sprzedaz` (domyślnie) lub `wynajem` |
| `--estate` | `mieszkanie` (domyślnie), `dom`, `dzialka`, `lokal`, `haleimagazyny`, `garaz`, `pokoj` |
| `--location` | ścieżka z adresu Otodom, np. `malopolskie/krakow`; domyślnie `cala-polska` |
| `--price-min/-max`, `--price-per-m2-min/-max`, `--area-min/-max`, `--terrain-area-min/-max`, `--build-year-min/-max` | zakresy |
| `--rooms 2 3` | liczba pokoi (1-6, gdzie 6 = 6 lub więcej) |
| `--market` | `PRIMARY` (rynek pierwotny) lub `SECONDARY` (wtórny) |
| `--private-only` | tylko oferty prywatne |
| `--sort` | `DEFAULT`, `LATEST`, `PRICE_ASC`, `PRICE_DESC` |
| `--pages N` | ile stron wyników pobrać (36 ofert na stronę); domyślnie 1 |
| `--details` | pobiera też stronę każdej oferty (opis, współrzędne, rok budowy itd.), czyli jedno dodatkowe zapytanie na ofertę; już pobrane szczegóły są brane z pamięci podręcznej |
| `--cache PLIK` | plik z pamięcią szczegółów (domyślnie `data/szczegoly.json`) |
| `--no-cache` | nie czyta ani nie zapisuje pamięci szczegółów |
| `--delay S` | przerwa między zapytaniami, 1-60 s (domyślnie 2) |
| `--today` | tylko oferty dodane dzisiaj, patrz niżej |

### Nowości z dzisiaj

    property-finder --location mazowieckie/warszawa --rooms 2 3 --today -o data/dzis.csv

`--today` sortuje od najnowszych i zapisuje tylko oferty dodane dzisiaj (wg daty `created_at`,
w czasie lokalnym). Pobieranie kończy się po pierwszej stronie, na której jest starsza oferta
(inwestycje deweloperskie tego nie wyzwalają); bez `--pages` pobiera maksymalnie 20 stron.
Ogłoszenia odświeżone lub podbite zachowują starą datę dodania, więc się nie pojawią.
Opcji nie można łączyć z `--links` ani `--import`.
### Pamięć podręczna szczegółów

Z `--details` szczegóły każdej oferty są zapisywane w `data/szczegoly.json` (klucz to ID oferty).
Kolejne uruchomienia pobierają tylko szczegóły ofert, których jeszcze nie ma w pliku, więc nie
powtarzają zapytań i nie czekają między nimi. Szczegóły nie są odświeżane; żeby pobrać je ponownie,
usuń plik albo użyj `--no-cache`. Ceny i inne dane z listy wyników są zawsze aktualne.
