"""Pamięć podręczna szczegółów ofert, żeby nie pobierać tej samej strony drugi raz."""

from pathlib import Path

from pydantic import TypeAdapter, ValidationError

from .models import OfferDetails

_FORMAT = TypeAdapter(dict[int, OfferDetails])


class DetailsCache:
    def __init__(self, path: Path):
        self.path = path
        self._details: dict[int, OfferDetails] = {}
        self._dirty = False
        try:
            self._details = _FORMAT.validate_json(path.read_bytes())
        except (OSError, ValidationError):
            pass  # brak albo uszkodzony plik: zaczynamy od pustej pamięci

    def get(self, offer_id: int) -> OfferDetails | None:
        return self._details.get(offer_id)

    def put(self, offer_id: int, details: OfferDetails) -> None:
        self._details[offer_id] = details
        self._dirty = True

    def save(self) -> None:
        if not self._dirty:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(self.path.suffix + ".tmp")
        tmp.write_bytes(_FORMAT.dump_json(self._details, indent=2))
        tmp.replace(self.path)  # zapis atomowy, przerwanie nie psuje pamięci
        self._dirty = False
