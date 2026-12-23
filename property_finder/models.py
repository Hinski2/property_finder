"""Kryteria wyszukiwania i dane ofert. Z tych modeli skorzysta też strona internetowa."""

from datetime import datetime
from enum import StrEnum
from typing import Annotated, Any
from urllib.parse import urlencode

from pydantic import BaseModel, Field, model_validator

BASE_URL = "https://www.otodom.pl"

ROOMS = {1: "ONE", 2: "TWO", 3: "THREE", 4: "FOUR", 5: "FIVE", 6: "SIX_OR_MORE"}


class Transaction(StrEnum):
    SALE = "sprzedaz"
    RENT = "wynajem"


class Estate(StrEnum):
    FLAT = "mieszkanie"
    HOUSE = "dom"
    PLOT = "dzialka"
    COMMERCIAL = "lokal"
    HALL = "haleimagazyny"
    GARAGE = "garaz"
    ROOM = "pokoj"


class Market(StrEnum):
    PRIMARY = "PRIMARY"
    SECONDARY = "SECONDARY"


class Sort(StrEnum):
    DEFAULT = "DEFAULT"
    NEWEST = "LATEST"
    PRICE_ASC = "PRICE_ASC"
    PRICE_DESC = "PRICE_DESC"


class SearchCriteria(BaseModel):
    transaction: Transaction = Transaction.SALE
    estate: Estate = Estate.FLAT
    location: str = Field("cala-polska", pattern=r"^[a-z0-9-]+(/[a-z0-9-]+)*$")
    price_min: int | None = Field(None, ge=0)
    price_max: int | None = Field(None, ge=0)
    price_per_m2_min: int | None = Field(None, ge=0)
    price_per_m2_max: int | None = Field(None, ge=0)
    area_min: int | None = Field(None, ge=0)
    area_max: int | None = Field(None, ge=0)
    terrain_area_min: int | None = Field(None, ge=0)
    terrain_area_max: int | None = Field(None, ge=0)
    build_year_min: int | None = Field(None, ge=0)
    build_year_max: int | None = Field(None, ge=0)
    rooms: list[Annotated[int, Field(ge=1, le=6)]] = []  # 6 oznacza "6 lub więcej"
    market: Market | None = None
    private_only: bool = False
    sort: Sort = Sort.DEFAULT

    @model_validator(mode="after")
    def _check(self):
        for name in ("price", "price_per_m2", "area", "terrain_area", "build_year"):
            low, high = getattr(self, f"{name}_min"), getattr(self, f"{name}_max")
            if low is not None and high is not None and low > high:
                raise ValueError(f"{name}_min jest większe niż {name}_max")
        if self.estate is Estate.ROOM and self.transaction is Transaction.SALE:
            raise ValueError("pokoje są dostępne tylko na wynajem")
        return self

    def filters(self) -> dict[str, Any]:
        """Filtry pod nazwami, których używa Otodom."""
        filters = {
            "priceMin": self.price_min,
            "priceMax": self.price_max,
            "pricePerMeterMin": self.price_per_m2_min,
            "pricePerMeterMax": self.price_per_m2_max,
            "areaMin": self.area_min,
            "areaMax": self.area_max,
            "terrainAreaMin": self.terrain_area_min,
            "terrainAreaMax": self.terrain_area_max,
            "buildYearMin": self.build_year_min,
            "buildYearMax": self.build_year_max,
            "roomsNumber": [ROOMS[r] for r in sorted(set(self.rooms))] or None,
            "market": self.market.value if self.market else None,
            "ownerTypeSingleSelect": "PRIVATE" if self.private_only else None,
        }
        return {k: v for k, v in filters.items() if v is not None}

    def url(self, page: int = 1) -> str:
        params: dict[str, Any] = {"limit": 36, "page": page}
        for key, value in self.filters().items():
            params[key] = f"[{','.join(value)}]" if isinstance(value, list) else value
        if self.sort is Sort.NEWEST:
            params |= {"by": "LATEST", "direction": "DESC"}
        elif self.sort is not Sort.DEFAULT:
            params |= {"by": "PRICE", "direction": self.sort.value.removeprefix("PRICE_")}
        path = f"/pl/wyniki/{self.transaction.value}/{self.estate.value}/{self.location}"
        return f"{BASE_URL}{path}?{urlencode(params)}"


class OfferDetails(BaseModel):
    description: str | None = None
    latitude: float | None = None
    longitude: float | None = None
    market: str | None = None
    modified_at: datetime | None = None
    attributes: dict[str, Any] = {}


class Offer(BaseModel):
    id: int
    title: str
    url: str
    estate: str  # INVESTMENT to cała inwestycja dewelopera, zwykle bez ceny i metrażu
    transaction: str | None = None
    price: float | None = None
    currency: str | None = None
    price_per_m2: float | None = None
    rent: float | None = None
    area: float | None = None
    terrain_area: float | None = None
    rooms: str | None = None
    floor: str | None = None
    location: str | None = None
    street: str | None = None
    is_private: bool = False
    agency: str | None = None
    created_at: datetime
    image: str | None = None
    details: OfferDetails | None = None


class SearchResult(BaseModel):
    offers: list[Offer] = []
    total_items: int = 0  # ile ofert znalazł Otodom, nie ile pobraliśmy
    total_pages: int = 0
    skipped: int = 0  # fałszywe lub niepoprawne rekordy
    ignored_filters: list[str] = []  # filtry, których Otodom nie zastosował
    warnings: list[str] = []
