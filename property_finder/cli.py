"""Uruchamianie scrapera z terminala."""

import argparse
import csv
import json
import sys
from datetime import datetime
from pathlib import Path

from pydantic import ValidationError

from .cache import DetailsCache
from .models import Estate, Market, Offer, OfferDetails, SearchCriteria, SearchResult, Sort, Transaction
from .parser import ParseError, parse_search
from .scraper import OtodomScraper, ScraperError

TODAY_MAX_PAGES = 20


def _positive(value: str) -> int:
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError("musi być większe od zera")
    return number


def _delay(value: str) -> float:
    number = float(value)
    if not 1 <= number <= 60:
        raise argparse.ArgumentTypeError("dozwolone od 1 do 60 sekund")
    return number


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="property-finder", description="Pobiera oferty z otodom.pl")
    p.add_argument("--transaction", choices=[t.value for t in Transaction], default="sprzedaz")
    p.add_argument("--estate", choices=[e.value for e in Estate], default="mieszkanie")
    p.add_argument("--location", default="cala-polska", help="np. mazowieckie/warszawa")
    for name in ("price", "price-per-m2", "area", "terrain-area", "build-year"):
        p.add_argument(f"--{name}-min", type=int)
        p.add_argument(f"--{name}-max", type=int)
    p.add_argument("--rooms", type=int, nargs="+", default=[], help="1-6, gdzie 6 = 6 lub więcej")
    p.add_argument("--market", choices=[m.value for m in Market])
    p.add_argument("--private-only", action="store_true", help="tylko oferty prywatne")
    p.add_argument("--sort", choices=[s.value for s in Sort], default="DEFAULT")
    p.add_argument("--pages", type=_positive, help="ile stron wyników, do 36 ofert każda (domyślnie 1, z --today 20)")
    p.add_argument("--today", action="store_true",
                   help="tylko oferty dodane dzisiaj (sortuje od najnowszych i kończy na pierwszej starszej)")
    p.add_argument("--details", action="store_true", help="pobierz też stronę każdej oferty")
    p.add_argument("--cache", type=Path, default=Path("data/szczegoly.json"),
                   help="plik z już pobranymi szczegółami ofert (używany z --details)")
    p.add_argument("--no-cache", action="store_true", help="nie czytaj ani nie zapisuj pamięci szczegółów")
    p.add_argument("--delay", type=_delay, default=2.0, help="przerwa między zapytaniami w sekundach")
    source = p.add_mutually_exclusive_group()
    source.add_argument("--links", action="store_true", help="tylko wypisz adresy do otwarcia w przeglądarce")
    source.add_argument("--import", dest="import_files", type=Path, nargs="+", metavar="PLIK",
                        help="wczytaj strony wyników zapisane z przeglądarki (filtry są pomijane)")
    p.add_argument("-o", "--output", type=Path, default=Path("data/oferty.json"), help=".json lub .csv")
    return p


def import_pages(paths: list[Path]) -> SearchResult:
    """Łączy zapisane strony wyników; niepoprawny plik daje ostrzeżenie."""
    result = SearchResult()
    offers: dict[int, Offer] = {}
    for path in paths:
        try:
            page = parse_search(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, ParseError) as e:
            result.warnings.append(f"pominięto {path}: {e}")
            continue
        result.skipped += page.skipped
        for offer in page.offers:
            offers.setdefault(offer.id, offer)
    result.offers = list(offers.values())
    result.total_items = len(offers)
    result.total_pages = len(paths) - len(result.warnings)
    return result


def save(result: SearchResult, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.suffix == ".json":
        path.write_text(result.model_dump_json(indent=2), encoding="utf-8")
        return
    offer_fields = [f for f in Offer.model_fields if f != "details"]
    detail_fields = list(OfferDetails.model_fields)
    with path.open("w", newline="", encoding="utf-8-sig") as f:  # BOM, żeby Excel czytał polskie znaki
        writer = csv.DictWriter(f, offer_fields + [f"details_{d}" for d in detail_fields])
        writer.writeheader()
        for offer in result.offers:
            row = offer.model_dump(mode="json")
            details = row.pop("details") or {}
            if details:
                details["attributes"] = json.dumps(details["attributes"], ensure_ascii=False)
            writer.writerow(row | {f"details_{k}": v for k, v in details.items()})


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    if args.output.suffix not in (".json", ".csv"):
        parser.error("plik wynikowy musi mieć rozszerzenie .json lub .csv")
    try:
        criteria = SearchCriteria(**{k: v for k, v in vars(args).items() if k in SearchCriteria.model_fields})
    except ValidationError as e:
        parser.error("; ".join(f"{'.'.join(map(str, x['loc']))} {x['msg']}".strip() for x in e.errors()))
    if args.today and (args.links or args.import_files):
        parser.error("--today nie działa z --links ani --import")
    pages = args.pages or (TODAY_MAX_PAGES if args.today else 1)
    since = datetime.now().astimezone().replace(hour=0, minute=0, second=0, microsecond=0) if args.today else None
    if args.links:
        for page in range(1, pages + 1):
            print(criteria.url(page))
        return 0
    try:
        if args.import_files:
            result = import_pages(args.import_files)
            if not result.total_pages:
                raise ParseError("; ".join(result.warnings))
        else:
            cache = DetailsCache(args.cache) if args.details and not args.no_cache else None
            with OtodomScraper(delay=args.delay, cache=cache) as scraper:
                result = scraper.search(criteria, max_pages=pages, details=args.details, since=since,
                                        progress=lambda msg: print(msg, file=sys.stderr))
    except (ScraperError, ParseError) as e:
        print(f"Błąd: {e}", file=sys.stderr)
        return 1
    save(result, args.output)
    if result.ignored_filters:
        print(f"Uwaga: Otodom zignorował filtry: {', '.join(result.ignored_filters)}", file=sys.stderr)
    for warning in result.warnings:
        print(f"Uwaga: {warning}", file=sys.stderr)
    print(f"Zapisano {len(result.offers)} z {result.total_items} ofert do {args.output} "
          f"(odrzucone rekordy: {result.skipped})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
