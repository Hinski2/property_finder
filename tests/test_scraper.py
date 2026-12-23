import csv
import json
from datetime import datetime, timezone
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

import pytest
from pydantic import ValidationError

from property_finder import scraper as scraper_module
from property_finder.cache import DetailsCache
from property_finder.cli import import_pages, save
from property_finder.models import SearchCriteria
from property_finder.parser import ParseError, parse_search
from property_finder.scraper import OtodomScraper, ScraperError


def item(id, **changes):
    return {
        "id": id, "title": f"Oferta {id}", "slug": f"oferta-ID{id}", "href": f"[lang]/ad/oferta-ID{id}",
        "estate": "FLAT", "transaction": "SELL", "dateCreated": "2026-12-01T13:44:08Z",
        "totalPrice": {"value": 500000, "currency": "PLN"}, "areaInSquareMeters": 50.5, "rentPrice": None,
        "location": {"address": {"street": {"name": "ul. Długa", "number": None}},
                     "reverseGeocoding": {"locations": [{"fullName": "Kraków, małopolskie"}]}},
    } | changes


DECOY = item(9, href="hpr/[lang]/ad/inna-oferta-ID9P5lni", dateCreated="1999-02-29 00:00:01")


def html(props):
    return f'<script id="__NEXT_DATA__" type="application/json">{json.dumps({"props": {"pageProps": props}})}</script>'


def results(items, pages=1, applied=None):
    return html({"data": {"searchAds": {"items": items, "pagination": {"totalItems": 99, "totalPages": pages}}},
                 "filteringQueryParams": applied or {}})


DETAILS = html({"ad": {"description": "<p>Opis</p>", "location": {"coordinates": {"latitude": 50.0, "longitude": 19.9}},
                       "attributes": {"build_year": "2020"}}})


@pytest.fixture
def sleeps(monkeypatch):
    calls = []
    monkeypatch.setattr(scraper_module.time, "sleep", calls.append)
    return calls


class Response:
    def __init__(self, status_code, text="", headers=None):
        self.status_code, self.text, self.headers = status_code, text, headers or {}
        self.ok = status_code < 400


class FakeSession:
    def __init__(self, handler):
        self.handler = handler

    def get(self, url):
        parts = urlsplit(url)
        params = {k: v[0] for k, v in parse_qs(parts.query).items()}
        return self.handler(SimpleNamespace(url=url, path=parts.path, params=params))

    def close(self):
        pass


def make(handler, **kwargs):
    return OtodomScraper(session=FakeSession(handler), **kwargs)


def test_url():
    url = urlsplit(SearchCriteria(location="malopolskie/krakow", price_max=9, rooms=[3, 2], sort="PRICE_ASC").url(2))
    assert url.path == "/pl/wyniki/sprzedaz/mieszkanie/malopolskie/krakow"
    assert parse_qs(url.query) == {"limit": ["36"], "page": ["2"], "priceMax": ["9"],
                                   "roomsNumber": ["[TWO,THREE]"], "by": ["PRICE"], "direction": ["ASC"]}


@pytest.mark.parametrize("bad", [{"price_min": 2, "price_max": 1}, {"rooms": [7]}, {"location": "../ajax"},
                                 {"estate": "pokoj", "transaction": "sprzedaz"}])
def test_invalid_criteria(bad):
    with pytest.raises(ValidationError):
        SearchCriteria(**bad)


def test_parse_skips_decoy_and_reads_fields():
    result = parse_search(results([item(1), DECOY]))
    assert [o.id for o in result.offers] == [1] and result.skipped == 1
    offer = result.offers[0]
    assert offer.url == "https://www.otodom.pl/pl/oferta/oferta-ID1"
    assert (offer.price, offer.area, offer.location, offer.street) == (500000, 50.5, "Kraków, małopolskie", "ul. Długa")


def test_ignored_filters():
    requested = {"market": "SECONDARY", "priceMax": 5, "roomsNumber": ["TWO", "THREE"]}
    page = results([], applied={"market": "ALL", "priceMax": 5, "roomsNumber": ["THREE", "TWO"]})
    assert parse_search(page, requested).ignored_filters == ["market"]


def test_changed_page_is_an_error():
    with pytest.raises(ParseError):
        parse_search("<html>captcha</html>")
    with pytest.raises(ParseError):
        parse_search(results([item(i, href="nowy/format") for i in range(5)]))


def test_pagination_deduplicates_and_never_opens_decoy(sleeps):
    seen = []

    def handler(request):
        seen.append(request.url)
        if "/oferta/" in request.path:
            return Response(200, text=DETAILS)
        return Response(200, text=results(
            {"1": [item(1), DECOY], "2": [item(1), item(2)]}[request.params["page"]], pages=2))

    result = make(handler).search(SearchCriteria(), max_pages=10, details=True)
    assert [o.id for o in result.offers] == [1, 2]
    assert result.offers[0].details.description == "Opis"
    assert len(seen) == 4 and not any("P5lni" in url for url in seen)
    assert len(sleeps) == 3 and all(1.5 < s <= 2 for s in sleeps)


def test_retry_after_then_success(sleeps):
    responses = [Response(429, headers={"Retry-After": "7"}), Response(200, text=results([item(1)]))]
    assert len(make(lambda r: responses.pop(0)).search(SearchCriteria()).offers) == 1
    assert 7 in sleeps


def test_forbidden_is_not_retried(sleeps):
    calls = []

    def handler(request):
        calls.append(1)
        return Response(403)

    with pytest.raises(ScraperError, match="403"):
        make(handler).search(SearchCriteria())
    assert len(calls) == 1


def test_later_failure_keeps_offers(sleeps):
    def handler(request):
        if request.params["page"] == "2":
            return Response(403)
        return Response(200, text=results([item(1)], pages=3))

    result = make(handler).search(SearchCriteria(), max_pages=3)
    assert len(result.offers) == 1 and "stronie 2" in result.warnings[0]


def test_since_stops_at_first_older_offer(sleeps):
    seen = []

    def handler(request):
        seen.append(request.params)
        page = [item(1, dateCreated="2026-12-23T10:00:00Z"), item(2, dateCreated="2026-12-22T23:00:00Z"),
                item(3, estate="INVESTMENT", dateCreated="2025-01-01T00:00:00Z")]
        return Response(200, text=results(page, pages=5))

    since = datetime(2026, 12, 23, tzinfo=timezone.utc)
    result = make(handler).search(SearchCriteria(), max_pages=5, since=since)
    assert [o.id for o in result.offers] == [1]
    assert len(seen) == 1 and seen[0]["by"] == "LATEST"


def test_since_ignores_old_investment_and_continues(sleeps):
    def handler(request):
        page = [item(1, estate="INVESTMENT", dateCreated="2025-01-01T00:00:00Z")]
        page.append(item(int(request.params["page"]) + 1, dateCreated="2026-12-23T10:00:00Z"))
        return Response(200, text=results(page, pages=2))

    result = make(handler).search(SearchCriteria(), max_pages=2, since=datetime(2026, 12, 23, tzinfo=timezone.utc))
    assert [o.id for o in result.offers] == [2, 3]


def test_details_cache_skips_known_offers(sleeps, tmp_path):
    seen = []

    def handler(request):
        seen.append(request.path)
        if "/oferta/" in request.path:
            return Response(200, text=DETAILS)
        return Response(200, text=results([item(1), item(2)]))

    path = tmp_path / "cache.json"
    for expected_detail_requests in (2, 0):
        seen.clear()
        result = make(handler, cache=DetailsCache(path)).search(SearchCriteria(), details=True)
        assert [o.details.description for o in result.offers] == ["Opis", "Opis"]
        assert sum("/oferta/" in p for p in seen) == expected_detail_requests


def test_interrupt_keeps_results_and_cache(sleeps, tmp_path):
    def handler(request):
        if "/oferta/" not in request.path:
            return Response(200, text=results([item(1), item(2)]))
        if request.path.endswith("ID2"):
            raise KeyboardInterrupt
        return Response(200, text=DETAILS)

    path = tmp_path / "cache.json"
    result = make(handler, cache=DetailsCache(path)).search(SearchCriteria(), details=True)
    assert [o.details is not None for o in result.offers] == [True, False]
    assert "przerwano przez użytkownika" in result.warnings[0]
    assert DetailsCache(path).get(1) is not None


def test_csv(tmp_path):
    path = tmp_path / "x" / "o.csv"
    save(parse_search(results([item(1)])), path)
    with path.open(encoding="utf-8-sig") as f:
        assert next(csv.DictReader(f))["location"] == "Kraków, małopolskie"


def test_import_merges_pages_and_reports_bad_files(tmp_path):
    (tmp_path / "1.html").write_text(results([item(1), DECOY]), encoding="utf-8")
    (tmp_path / "2.html").write_text(results([item(1), item(2)]), encoding="utf-8")
    (tmp_path / "3.html").write_text("<html></html>", encoding="utf-8")
    result = import_pages(sorted(tmp_path.glob("*.html")))
    assert [o.id for o in result.offers] == [1, 2] and result.skipped == 1
    assert len(result.warnings) == 1 and "3.html" in result.warnings[0]
