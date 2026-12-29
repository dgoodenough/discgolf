"""Which places a car can get between: the planners' "lands".

Both planners estimate or route drives, and a straight-line estimate happily
drives from Stockholm to Tallinn. So every country is on a land, two places
have a drive between them only on the same one, and the page flies between
the rest (docs/js/tourplan-fly.js). Conservative on purpose: Lithuania to
Poland is a road the planners won't take, and no sea is one they will.

A country not in ISO is a land of its own, under its own name.
"""
from __future__ import annotations

# The PDGA's country names (its API's, and the DGPT calendar's) -> ISO 3166-1.
ISO = {
    "United States": "US", "USA": "US", "Canada": "CA", "Mexico": "MX", "Puerto Rico": "PR", "Bermuda": "BM",
    "Norway": "NO", "Sweden": "SE", "Finland": "FI", "Denmark": "DK", "Iceland": "IS", "Estonia": "EE",
    "Latvia": "LV", "Lithuania": "LT", "Germany": "DE", "Poland": "PL", "Czech Republic": "CZ", "Czechia": "CZ",
    "Slovakia": "SK", "Austria": "AT", "Switzerland": "CH", "France": "FR", "Belgium": "BE", "Netherlands": "NL",
    "Luxembourg": "LU", "Spain": "ES", "Portugal": "PT", "Italy": "IT", "Slovenia": "SI", "Croatia": "HR",
    "Hungary": "HU", "Romania": "RO", "Bulgaria": "BG", "Serbia": "RS", "Bosnia and Herzegovina": "BA",
    "Montenegro": "ME", "North Macedonia": "MK", "Macedonia": "MK", "Albania": "AL", "Greece": "GR",
    "Ukraine": "UA", "Moldova": "MD", "Belarus": "BY", "Russia": "RU", "Russian Federation": "RU",
    "United Kingdom": "GB", "Ireland": "IE", "Turkey": "TR", "Israel": "IL",
    "Australia": "AU", "New Zealand": "NZ", "Japan": "JP", "South Korea": "KR", "Korea, Republic of": "KR",
    "Taiwan": "TW", "China": "CN", "Hong Kong": "HK", "Thailand": "TH", "Malaysia": "MY", "Singapore": "SG",
    "Philippines": "PH", "Indonesia": "ID", "Vietnam": "VN", "Cambodia": "KH", "Mongolia": "MN", "India": "IN",
    "Nepal": "NP", "United Arab Emirates": "AE", "South Africa": "ZA", "Kenya": "KE", "Uganda": "UG",
    "Ethiopia": "ET", "Egypt": "EG", "Morocco": "MA", "Ghana": "GH", "Nigeria": "NG", "Tanzania": "TZ",
    "Colombia": "CO", "Costa Rica": "CR", "Panama": "PA", "Guatemala": "GT", "Nicaragua": "NI",
    "Brazil": "BR", "Argentina": "AR", "Chile": "CL", "Peru": "PE", "Ecuador": "EC", "Uruguay": "UY",
    "Dominican Republic": "DO", "Jamaica": "JM", "Bahamas": "BS", "Greenland": "GL", "Faroe Islands": "FO",
    "Malta": "MT", "Cyprus": "CY",
}
GROUPS = {
    "NA": {"US", "CA", "MX"},
    # the bridges at Malmo and Storebaelt join Scandinavia to the mainland
    "EU": {"NO", "SE", "DK", "DE", "PL", "CZ", "SK", "AT", "CH", "FR", "BE", "NL", "LU", "ES", "PT", "IT", "SI",
           "HR", "HU", "RO", "BG", "RS", "BA", "ME", "MK", "AL", "GR", "UA", "MD"},
    "BALTIC": {"EE", "LV", "LT"},
    "SEASIA": {"TH", "MY", "SG"},
}
LAND = {iso: g for g, members in GROUPS.items() for iso in members}


def land(country: str, region: str = "") -> str:
    """The land a PDGA country is on; Hawaii is its own."""
    iso = ISO.get(country.strip(), country.strip())
    return land_iso(iso, region)


def land_iso(iso: str, region: str = "") -> str:
    if iso == "US" and region.strip().upper() == "HI":
        return "HI"
    return LAND.get(iso, iso)
