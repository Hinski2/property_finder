"""Pobieranie stron Otodom: po kolei, z przerwami i ponawianiem chwilowych błędów."""

import time
from collections.abc import Callable
from datetime import datetime

from curl_cffi import requests

from .cache import DetailsCache
from .models import Offer, SearchCriteria, SearchResult, Sort
from .parser import ParseError, parse_details, parse_search

RETRY_STATUSES = {429, 500, 502, 503, 504}
MAX_RETRY_WAIT = 60.0


class ScraperError(Exception):
    """Nie udało się pobrać strony."""


def _newer_than(offers: list[Offer], since: datetime | None) -> tuple[list[Offer], bool]:
    """Oferty dodane od `since` i informacja, czy trafiliśmy już na starszą.

    Wyniki są od najnowszych, więc starsza oferta kończy poszukiwania. Inwestycje
    deweloperskie mają własne daty i nie są sygnałem stopu.
    """
    if since is None:
        return offers, False
    kept = [o for o in offers if o.created_at >= since]
    return kept, any(o.created_at < since and o.estate != "INVESTMENT" for o in offers)


class OtodomScraper:
    def __init__(self, delay: float = 2.0, retries: int = 3, session: requests.Session | None = None,
                 cache: DetailsCache | None = None):
        self.delay = delay
        self.retries = retries
        self.cache = cache
        self._last_request: float | None = None
        # impersonate podszywa się pod przeglądarkę (TLS/HTTP2 fingerprint i nagłówki)
        self._client = session or requests.Session(impersonate="chrome", headers={"Accept-Language": "pl"}, timeout=30)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self._client.close()

    def _get(self, url: str) -> str:
        for attempt in range(self.retries + 1):
            if self._last_request is not None:
                time.sleep(max(0.0, self._last_request + self.delay - time.monotonic()))
            wait = self.delay * 2**attempt
            try:
                response = self._client.get(url)
            except requests.exceptions.RequestException as e:
                error = f"błąd połączenia: {e}"
            else:
                if response.ok:
                    return response.text
                error = f"HTTP {response.status_code}"
                if response.status_code not in RETRY_STATUSES:
                    raise ScraperError(f"{error} dla {url}")
                retry_after = response.headers.get("Retry-After", "")
                if retry_after.isdigit():
                    wait = max(wait, int(retry_after))
            finally:
                self._last_request = time.monotonic()
            if wait > MAX_RETRY_WAIT:
                raise ScraperError(f"{error}; serwis każe czekać {wait:.0f} s ({url})")
            if attempt < self.retries:
                time.sleep(wait)
        raise ScraperError(f"{error} dla {url} (prób: {self.retries + 1})")

    def search(self, criteria: SearchCriteria, max_pages: int = 1, details: bool = False,
               since: datetime | None = None, progress: Callable[[str], None] | None = None) -> SearchResult:
        """Pobiera do `max_pages` stron wyników.

        Z `since` zwraca tylko oferty dodane od tej chwili: wymusza sortowanie od
        najnowszych i przestaje pobierać strony po pierwszej, na której są starsze.
        `progress` dostaje krótkie komunikaty o postępie pobierania szczegółów.
        Ctrl+C w trakcie pobierania szczegółów zachowuje to, co już mamy.

        Błąd pierwszej strony jest zgłaszany wyjątkiem. Późniejsze błędy kończą
        pobieranie, ale zebrane oferty zostają, a powód trafia do `warnings`.
        """
        if since:
            criteria = criteria.model_copy(update={"sort": Sort.NEWEST})
        result = parse_search(self._get(criteria.url(1)), criteria.filters())
        result.offers, finished = _newer_than(result.offers, since)
        offers = {offer.id: offer for offer in result.offers}
        for page in range(2, min(max_pages, result.total_pages) + 1):
            if finished:
                break
            try:
                parsed = parse_search(self._get(criteria.url(page)))
            except (ScraperError, ParseError) as e:
                result.warnings.append(f"przerwano na stronie {page}: {e}")
                break
            result.skipped += parsed.skipped
            parsed.offers, finished = _newer_than(parsed.offers, since)
            for offer in parsed.offers:
                offers.setdefault(offer.id, offer)  # oferty przesuwają się między stronami
        result.offers = list(offers.values())

        if details:
            try:
                self._fetch_details(result, progress)
            except KeyboardInterrupt:
                result.warnings.append("przerwano przez użytkownika; część ofert bez szczegółów")
            finally:
                if self.cache:
                    self.cache.save()
        return result

    def _fetch_details(self, result: SearchResult, progress: Callable[[str], None] | None) -> None:
        todo = [o for o in result.offers if o.estate != "INVESTMENT"]
        for number, offer in enumerate(todo, 1):
            if self.cache and (cached := self.cache.get(offer.id)):
                offer.details = cached
                continue
            if progress:
                progress(f"szczegóły ofert: {number}/{len(todo)}")
            try:
                offer.details = parse_details(self._get(offer.url))
            except ParseError as e:
                result.warnings.append(f"brak szczegółów oferty {offer.id}: {e}")
            except ScraperError as e:
                result.warnings.append(f"brak szczegółów oferty {offer.id}: {e}")
                if "HTTP 404" not in str(e) and "HTTP 410" not in str(e):
                    result.warnings.append("przerwano pobieranie szczegółów")
                    break
            else:
                if self.cache:
                    self.cache.put(offer.id, offer.details)
