"""Wyciąganie danych z JSON-a (__NEXT_DATA__) osadzonego w stronach Otodom."""

import json
import re
from typing import Any

from pydantic import ValidationError

from .models import BASE_URL, Offer, OfferDetails, SearchResult

_NEXT_DATA = re.compile(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', re.S)
_PATHS = {"[lang]/ad/": "oferta", "[lang]/investment/": "inwestycja"}


class ParseError(Exception):
    """Strona ma inną strukturę, niż oczekujemy."""


def _page_props(html: str) -> dict[str, Any]:
    match = _NEXT_DATA.search(html)
    if not match:
        raise ParseError("brak danych __NEXT_DATA__ (zmiana strony albo blokada)")
    try:
        return json.loads(match[1])["props"]["pageProps"]
    except (ValueError, KeyError, TypeError) as e:
        raise ParseError("nieczytelne dane __NEXT_DATA__") from e


def _offer_url(item: dict[str, Any]) -> str | None:
    """Adres oferty lub None, gdy link nie pasuje do rekordu.

    Otodom dokleja do wyników kopię prawdziwej oferty z cudzym linkiem i datą
    1999-02-29. Takich linków nie wolno otwierać ani zapisywać.
    """
    slug = item.get("slug")
    for prefix, path in _PATHS.items():
        if slug and item.get("href") == prefix + slug:
            return f"{BASE_URL}/pl/{path}/{slug}"
    return None


def _parse_item(item: dict[str, Any]) -> Offer | None:
    url = _offer_url(item)
    if url is None:
        return None

    def value(key: str) -> Any:
        return (item.get(key) or {}).get("value")

    location = item.get("location") or {}
    places = (location.get("reverseGeocoding") or {}).get("locations") or []
    street = (location.get("address") or {}).get("street") or {}
    images = item.get("images") or []
    try:
        return Offer(
            id=item["id"],
            title=item["title"],
            url=url,
            estate=item["estate"],
            transaction=item.get("transaction"),
            price=value("totalPrice"),
            currency=(item.get("totalPrice") or {}).get("currency"),
            price_per_m2=value("pricePerSquareMeter"),
            rent=value("rentPrice"),
            area=item.get("areaInSquareMeters"),
            terrain_area=item.get("terrainAreaInSquareMeters"),
            rooms=item.get("roomsNumber"),
            floor=item.get("floorNumber"),
            location=places[-1].get("fullName") if places else None,
            street=" ".join(filter(None, (street.get("name"), street.get("number")))) or None,
            is_private=bool(item.get("isPrivateOwner")),
            agency=(item.get("agency") or {}).get("name"),
            created_at=item["dateCreated"],
            image=images[0].get("url") if images else None,
        )
    except (KeyError, ValidationError):
        return None


def parse_search(html: str, requested: dict[str, Any] | None = None) -> SearchResult:
    props = _page_props(html)
    try:
        ads = props["data"]["searchAds"]
        items, pagination = ads["items"], ads["pagination"]
        total_items, total_pages = pagination["totalItems"], pagination["totalPages"]
    except (KeyError, TypeError) as e:
        raise ParseError("brak listy ofert na stronie wyników") from e

    offers = [offer for item in items if (offer := _parse_item(item))]
    if len(items) > 3 and not offers:
        raise ParseError("nie udało się odczytać żadnej oferty; Otodom mógł zmienić format")

    applied = props.get("filteringQueryParams") or {}

    def normalized(value: Any) -> Any:
        return sorted(map(str, value)) if isinstance(value, list) else str(value)

    ignored = [k for k, v in (requested or {}).items() if normalized(applied.get(k)) != normalized(v)]
    return SearchResult(
        offers=offers,
        total_items=total_items,
        total_pages=total_pages,
        skipped=len(items) - len(offers),
        ignored_filters=ignored,
    )


def parse_details(html: str) -> OfferDetails:
    ad = _page_props(html).get("ad")
    if not ad:
        raise ParseError("brak danych oferty")
    coordinates = (ad.get("location") or {}).get("coordinates") or {}
    text = re.sub(r"<(?:br|/p|/li)[^>]*>", "\n", ad.get("description") or "")
    text = re.sub(r"<[^>]+>", "", text)
    try:
        return OfferDetails(
            description=text.strip() or None,
            latitude=coordinates.get("latitude"),
            longitude=coordinates.get("longitude"),
            market=ad.get("market"),
            modified_at=ad.get("modifiedAt"),
            attributes=ad.get("attributes") or {},
        )
    except ValidationError as e:
        raise ParseError("nieoczekiwany format szczegółów oferty") from e
