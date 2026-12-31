"""Import and aggregate public DVF data for commune-level apartment analysis."""

from __future__ import annotations

import re
import tempfile
import time
import unicodedata
import zipfile
from typing import Any

import pandas as pd
import requests

DVF_DATASET_API = "https://www.data.gouv.fr/api/1/datasets/5c4ae55a634f4117716d5656/"
COMMUNE_INSEE = "38253"
DEPARTMENT_CODE = "38"

COLUMN_ALIASES = {
    "document": "identifiant de document",
    "disposition": "no disposition",
    "date": "date mutation",
    "nature": "nature mutation",
    "value": "valeur fonciere",
    "department": "code departement",
    "commune": "code commune",
    "local_type": "type local",
    "area": "surface reelle bati",
    "rooms": "nombre pieces principales",
}
REQUIRED_FIELDS = tuple(COLUMN_ALIASES)


def _normalize_header(value: Any) -> str:
    text = unicodedata.normalize("NFKD", str(value))
    text = "".join(char for char in text if not unicodedata.combining(char))
    return re.sub(r"\s+", " ", text.strip().casefold())


def get_dvf_resources() -> list[dict[str, str]]:
    """Return the currently available official annual/half-year DVF archives."""
    response = requests.get(DVF_DATASET_API, timeout=30)
    response.raise_for_status()
    payload = response.json()
    resources = []
    for resource in payload.get("resources", []):
        title = str(resource.get("title", ""))
        url = str(resource.get("url", ""))
        if resource.get("type") == "main" and "Valeurs foncières" in title and url.endswith(".zip"):
            resources.append({"id": str(resource["id"]), "title": title, "url": url})
    if not resources:
        raise ValueError("Aucun fichier DVF annuel exploitable n'a été trouvé sur data.gouv.fr.")
    return resources


def _canonical_column_map(columns: list[str]) -> dict[str, str]:
    by_normalized = {_normalize_header(column): column for column in columns}
    mapped = {}
    for field, expected in COLUMN_ALIASES.items():
        source_column = by_normalized.get(expected)
        if source_column is None:
            raise ValueError(f"Colonne DVF obligatoire absente : {expected}.")
        mapped[field] = source_column
    return mapped


def _download_archive(url: str, destination: Any) -> None:
    """Stream an archive to disk and retry interrupted transfers from scratch."""
    last_error: Exception | None = None
    max_attempts = 4

    for attempt in range(max_attempts):
        destination.seek(0)
        destination.truncate(0)
        try:
            with requests.get(url, timeout=(30, 180), stream=True) as response:
                response.raise_for_status()
                expected_length = response.headers.get("Content-Length")
                content_encoding = response.headers.get("Content-Encoding", "identity").casefold()
                bytes_written = 0
                for block in response.iter_content(chunk_size=1024 * 1024):
                    if block:
                        destination.write(block)
                        bytes_written += len(block)

                if expected_length and content_encoding == "identity" and bytes_written != int(expected_length):
                    raise requests.ConnectionError(
                        f"Téléchargement incomplet : {bytes_written} octets reçus sur {expected_length}."
                    )

            destination.flush()
            destination.seek(0)
            return
        except (requests.RequestException, OSError, ValueError) as error:
            last_error = error
            if attempt + 1 < max_attempts:
                time.sleep(min(2**attempt, 8))

    raise RuntimeError(
        f"Téléchargement DVF interrompu après {max_attempts} tentatives. "
        "Vérifiez votre connexion puis relancez l’analyse."
    ) from last_error


def read_commune_archive(url: str, commune_code: str = COMMUNE_INSEE) -> pd.DataFrame:
    """Download one official ZIP and keep the commune's rows, parsing in chunks."""
    normalized_code = str(commune_code).strip()
    if len(normalized_code) == 5 and normalized_code.isdigit():
        department_code, target_commune = normalized_code[:2], normalized_code[2:]
    elif len(normalized_code) == 3 and normalized_code.isdigit():
        department_code, target_commune = DEPARTMENT_CODE, normalized_code
    else:
        raise ValueError("Saisissez un code INSEE de commune métropolitaine à 5 chiffres.")
    with tempfile.TemporaryFile() as downloaded_archive:
        _download_archive(url, downloaded_archive)
        with zipfile.ZipFile(downloaded_archive) as archive:
            members = [name for name in archive.namelist() if name.lower().endswith((".txt", ".csv"))]
            if not members:
                raise ValueError("Le ZIP DVF ne contient aucun fichier texte/CSV.")
            with archive.open(members[0]) as source:
                header = pd.read_csv(source, sep="|", nrows=0, encoding="utf-8-sig")
            source_map = _canonical_column_map(list(header.columns))
            use_columns = list(dict.fromkeys(source_map.values()))
            frames: list[pd.DataFrame] = []
            with archive.open(members[0]) as source:
                chunks = pd.read_csv(
                    source,
                    sep="|",
                    encoding="utf-8-sig",
                    dtype="string",
                    usecols=use_columns,
                    chunksize=150_000,
                    on_bad_lines="skip",
                )
                for chunk in chunks:
                    selected = chunk.rename(columns={column: field for field, column in source_map.items()})
                    department = selected["department"].str.strip().str.zfill(2)
                    commune = selected["commune"].str.strip().str.zfill(3)
                    selected = selected.loc[(department == department_code) & (commune == target_commune)]
                    if not selected.empty:
                        frames.append(selected)
    if not frames:
        return pd.DataFrame(columns=list(REQUIRED_FIELDS))
    return pd.concat(frames, ignore_index=True)


def _number(value: Any) -> float | None:
    if pd.isna(value):
        return None
    text = str(value).strip().replace(" ", "").replace("\u202f", "").replace(",", ".")
    if not text:
        return None
    try:
        return float(text)
    except ValueError:
        return None


def extract_comparable_sales(rows: pd.DataFrame, min_area: float, max_area: float) -> pd.DataFrame:
    """Keep clean single-apartment sales to avoid assigning a mixed-sale price."""
    if rows.empty:
        return pd.DataFrame(columns=["date", "price_eur", "area_m2", "rooms", "price_m2"])

    work = rows.copy()
    work["date_parsed"] = pd.to_datetime(work["date"], dayfirst=True, errors="coerce")
    work["value_num"] = work["value"].map(_number)
    work["area_num"] = work["area"].map(_number)
    work["rooms_num"] = work["rooms"].map(_number)
    work["nature_clean"] = work["nature"].fillna("").str.strip().str.casefold()
    work["type_clean"] = work["local_type"].fillna("").str.strip().str.casefold()
    work["document_key"] = work["document"].fillna("").str.strip()
    work["disposition_key"] = work["disposition"].fillna("").str.strip()
    work["date_key"] = work["date"].fillna("").str.strip()

    sales: list[dict[str, Any]] = []
    for _, group in work.groupby(["document_key", "disposition_key", "date_key"], dropna=False, sort=False):
        property_types = [value for value in group["type_clean"] if value]
        apartment_rows = group.loc[group["type_clean"] == "appartement"]
        nature = group["nature_clean"].dropna()
        if len(apartment_rows) != 1 or len(property_types) != 1 or nature.empty or nature.iloc[0] != "vente":
            continue
        apartment = apartment_rows.iloc[0]
        area = apartment["area_num"]
        price = apartment["value_num"]
        sale_date = apartment["date_parsed"]
        if pd.isna(sale_date) or area is None or price is None or area <= 0 or price <= 0:
            continue
        if not min_area <= area <= max_area:
            continue
        sales.append({
            "date": sale_date,
            "price_eur": price,
            "area_m2": area,
            "rooms": apartment["rooms_num"],
            "price_m2": price / area,
        })
    return pd.DataFrame(sales, columns=["date", "price_eur", "area_m2", "rooms", "price_m2"])


def annual_summary(sales: pd.DataFrame) -> pd.DataFrame:
    """Aggregate comparable sales by year; no transaction-level export is made."""
    if sales.empty:
        return pd.DataFrame(columns=["Année", "Ventes", "Prix médian €/m²", "Prix médian", "Surface médiane (m²)", "P25 €/m²", "P75 €/m²"])
    grouped = sales.assign(Année=sales["date"].dt.year).groupby("Année")[["price_m2", "price_eur", "area_m2"]]
    result = grouped.agg(
        Ventes=("price_m2", "size"),
        **{
            "Prix médian €/m²": ("price_m2", "median"),
            "Prix médian": ("price_eur", "median"),
            "Surface médiane (m²)": ("area_m2", "median"),
            "P25 €/m²": ("price_m2", lambda values: values.quantile(0.25)),
            "P75 €/m²": ("price_m2", lambda values: values.quantile(0.75)),
        },
    ).reset_index()
    return result
