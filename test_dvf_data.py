import tempfile
from unittest.mock import patch

import pandas as pd
import requests

from dvf_data import _download_archive, annual_summary, extract_comparable_sales


def row(document: str, local_type: str, value: str = "120000", area: str = "25") -> dict[str, str]:
    return {
        "document": document,
        "disposition": "1",
        "date": "15/06/2025",
        "nature": "Vente",
        "value": value,
        "department": "38",
        "commune": "253",
        "local_type": local_type,
        "area": area,
        "rooms": "1",
    }


def test_keeps_only_single_apartment_transactions_in_area_range() -> None:
    source = pd.DataFrame([
        row("clean", "Appartement"),
        row("two-apartments", "Appartement"),
        {**row("two-apartments", "Appartement"), "area": "24"},
        row("mixed-apartment", "Appartement"),
        {**row("mixed-apartment", "Dépendance"), "area": "0"},
        row("too-small", "Appartement", area="19"),
    ])

    result = extract_comparable_sales(source, 20, 30)

    assert len(result) == 1
    assert result.iloc[0]["price_m2"] == 4800


def test_annual_summary_is_aggregated() -> None:
    sales = extract_comparable_sales(pd.DataFrame([row("one", "Appartement")]), 20, 30)

    result = annual_summary(sales)

    assert result.loc[0, "Année"] == 2025
    assert result.loc[0, "Ventes"] == 1
    assert result.loc[0, "Prix médian €/m²"] == 4800


def test_download_retries_after_interrupted_response() -> None:
    class FakeResponse:
        headers = {"Content-Length": "8"}

        def __init__(self, interrupted: bool) -> None:
            self.interrupted = interrupted

        def __enter__(self) -> "FakeResponse":
            return self

        def __exit__(self, *_: object) -> None:
            return None

        def raise_for_status(self) -> None:
            return None

        def iter_content(self, chunk_size: int):
            if self.interrupted:
                yield b"partial"
                raise requests.exceptions.ChunkedEncodingError("incomplete response")
            yield b"complete"

    with tempfile.TemporaryFile() as destination:
        with patch("dvf_data.requests.get", side_effect=[FakeResponse(True), FakeResponse(False)]), patch("dvf_data.time.sleep"):
            _download_archive("https://example.test/dvf.zip", destination)
        assert destination.read() == b"complete"
