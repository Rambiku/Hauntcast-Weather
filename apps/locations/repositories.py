# apps/locations/repositories.py
from __future__ import annotations

from typing import Any

from core.supabase_client import get_client
from core.supabase_repository import SupabaseRepository


class CountryRepository(SupabaseRepository):
    table_name = "countries"

    def find_by_iso_code(self, iso_code: str) -> dict[str, Any] | None:
        """Return the countries row for iso_code, or None if not found.

        Args:
            iso_code: ISO 3166-1 alpha-2 code in uppercase (e.g. "PE").
        """
        response = (
            get_client()
            .table("countries")
            .select("*")
            .eq("iso_code", iso_code)
            .maybe_single()
            .execute()
        )
        # supabase-py returns None (not a response) when no row matches.
        return response.data if response is not None else None


class LocationRepository(SupabaseRepository):
    table_name = "locations"

    def find_by_rounded_coords(
        self, lat: float, lon: float
    ) -> dict[str, Any] | None:
        """Return the locations row whose stored coordinates equal lat and lon.

        The caller passes the centre of its place cell (PLACE_CELL_DEG, see
        apps/locations/cache.py), which is also what ``upsert_location`` stores.

        Joins countries to include iso_code and name without a second query.
        Returns None if no row matches.

        Args:
            lat: latitude of the place-cell centre, from round_coords().
            lon: longitude of the place-cell centre, from round_coords().
        """
        response = (
            get_client()
            .table("locations")
            .select("*, countries(iso_code, name)")
            .eq("latitude", lat)
            .eq("longitude", lon)
            .limit(1)
            .maybe_single()
            .execute()
        )
        # supabase-py returns None (not a response) when no row matches.
        return response.data if response is not None else None

    def upsert_location(
        self,
        country_id: str,
        name: str,
        region: str,
        latitude: float,
        longitude: float,
    ) -> dict[str, Any] | None:
        """Insert or update the location identified by (country_id, name, region).

        Uses the unique_location constraint from schema.sql for conflict resolution.
        Returns the resulting row or None if the result set is empty.

        Args:
            country_id: UUID from the countries table (obtained via find_by_iso_code).
            name:       city name from Nominatim (address.city / town / village).
            region:     region name from Nominatim (address.state / region / county).
            latitude:   place-cell centre latitude/longitude (PLACE_CELL_DEG).
            longitude:  place-cell centre latitude/longitude (PLACE_CELL_DEG).
        """
        result = (
            get_client()
            .table("locations")
            .upsert(
                {
                    "country_id": country_id,
                    "name": name,
                    "region": region,
                    "latitude": latitude,
                    "longitude": longitude,
                },
                on_conflict="country_id,name,region",
            )
            .select("*")
            .execute()
        )
        return result.data[0] if result.data else None
