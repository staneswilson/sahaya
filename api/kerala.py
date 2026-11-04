"""Canonical Kerala districts and taluks for entity extraction in the API.

Kept inside api/ (rather than importing from mcp_servers/) so the API Docker
image remains self-contained. Uses the same aliases as mcp_servers/common/kerala.py.
"""

import re

DISTRICTS: dict[str, list[str]] = {
    "Thiruvananthapuram": ["trivandrum", "tvm", "തിരുവനന്തപുരം"],
    "Kollam": ["quilon", "കൊല്ലം"],
    "Pathanamthitta": ["പത്തനംതിട്ട"],
    "Alappuzha": ["alleppey", "ആലപ്പുഴ"],
    "Kottayam": ["കോട്ടയം"],
    "Idukki": ["ഇടുക്കി"],
    "Ernakulam": ["cochin", "kochi", "എറണാകുളം", "കൊച്ചി"],
    "Thrissur": ["trichur", "തൃശ്ശൂർ", "തൃശൂർ"],
    "Palakkad": ["palghat", "പാലക്കാട്"],
    "Malappuram": ["മലപ്പുറം"],
    "Kozhikode": ["calicut", "കോഴിക്കോട്"],
    "Wayanad": ["wynad", "വയനാട്"],
    "Kannur": ["cannanore", "കണ്ണൂർ"],
    "Kasaragod": ["kasargod", "kasaragode", "കാസർഗോഡ്", "കാസർകോട്"],
}

TALUK_TO_DISTRICT: dict[str, str] = {
    "chirayinkeezhu": "Thiruvananthapuram",
    "nedumangad": "Thiruvananthapuram",
    "neyyattinkara": "Thiruvananthapuram",
    "varkala": "Thiruvananthapuram",
    "kattakada": "Thiruvananthapuram",
    "karunagappally": "Kollam",
    "kottarakkara": "Kollam",
    "kunnathur": "Kollam",
    "pathanapuram": "Kollam",
    "punalur": "Kollam",
    "adoor": "Pathanamthitta",
    "konni": "Pathanamthitta",
    "kozhencherry": "Pathanamthitta",
    "mallappally": "Pathanamthitta",
    "ranni": "Pathanamthitta",
    "thiruvalla": "Pathanamthitta",
    "ambalappuzha": "Alappuzha",
    "chengannur": "Alappuzha",
    "cherthala": "Alappuzha",
    "karthikappally": "Alappuzha",
    "kuttanad": "Alappuzha",
    "mavelikkara": "Alappuzha",
    "changanassery": "Kottayam",
    "kanjirappally": "Kottayam",
    "meenachil": "Kottayam",
    "vaikom": "Kottayam",
    "devikulam": "Idukki",
    "peerumade": "Idukki",
    "thodupuzha": "Idukki",
    "udumbanchola": "Idukki",
    "aluva": "Ernakulam",
    "kanayannur": "Ernakulam",
    "kothamangalam": "Ernakulam",
    "kunnathunad": "Ernakulam",
    "muvattupuzha": "Ernakulam",
    "paravur": "Ernakulam",
    "chalakudy": "Thrissur",
    "chavakkad": "Thrissur",
    "kodungallur": "Thrissur",
    "kunnamkulam": "Thrissur",
    "mukundapuram": "Thrissur",
    "thalapilly": "Thrissur",
    "alathur": "Palakkad",
    "chittur": "Palakkad",
    "mannarkkad": "Palakkad",
    "ottapalam": "Palakkad",
    "pattambi": "Palakkad",
    "attappady": "Palakkad",
    "eranad": "Malappuram",
    "kondotty": "Malappuram",
    "nilambur": "Malappuram",
    "perinthalmanna": "Malappuram",
    "ponnani": "Malappuram",
    "tirur": "Malappuram",
    "tirurangadi": "Malappuram",
    "koyilandy": "Kozhikode",
    "thamarassery": "Kozhikode",
    "vatakara": "Kozhikode",
    "mananthavady": "Wayanad",
    "sulthan bathery": "Wayanad",
    "vythiri": "Wayanad",
    "iritty": "Kannur",
    "payyanur": "Kannur",
    "taliparamba": "Kannur",
    "thalassery": "Kannur",
    "hosdurg": "Kasaragod",
    "manjeshwaram": "Kasaragod",
    "vellarikundu": "Kasaragod",
}

_DISTRICT_LOOKUP: dict[str, str] = {}
for _name, _aliases in DISTRICTS.items():
    _DISTRICT_LOOKUP[_name.lower()] = _name
    for _alias in _aliases:
        _DISTRICT_LOOKUP[_alias.lower()] = _name

# Malayalam case suffixes drop trailing chillu/virama/anusvara (e.g. തൃശ്ശൂർ -> തൃശ്ശൂരിൽ).
_ML_EXTRACTION_STEMS: dict[str, str] = {
    "തിരുവനന്തപുര": "Thiruvananthapuram",
    "കൊല്ല": "Kollam",
    "പത്തനംതിട്ട": "Pathanamthitta",
    "ആലപ്പുഴ": "Alappuzha",
    "കോട്ടയ": "Kottayam",
    "ഇടുക്കി": "Idukki",
    "എറണാകുള": "Ernakulam",
    "കൊച്ചി": "Ernakulam",
    "തൃശ്ശൂര": "Thrissur",
    "തൃശൂര": "Thrissur",
    "പാലക്കാ": "Palakkad",
    "മലപ്പുറ": "Malappuram",
    "കോഴിക്കോ": "Kozhikode",
    "വയനാ": "Wayanad",
    "കണ്ണൂര": "Kannur",
    "കാസർഗോ": "Kasaragod",
    "കാസർകോ": "Kasaragod",
}

_EXTRACTION_LOOKUP: dict[str, str] = {**_DISTRICT_LOOKUP, **_ML_EXTRACTION_STEMS}
_SORTED_DISTRICT_TERMS = sorted(_EXTRACTION_LOOKUP.keys(), key=len, reverse=True)
_SORTED_TALUK_TERMS = sorted(TALUK_TO_DISTRICT.keys(), key=len, reverse=True)


def normalise_district(name: str) -> str | None:
    key = name.strip().lower().removesuffix(" district").strip()
    return _DISTRICT_LOOKUP.get(key)


def extract_location(text: str) -> tuple[str | None, str | None]:
    """Extract (district, taluk) from free text, inferring district from taluk if needed."""
    lowered = text.lower()
    district: str | None = None
    taluk: str | None = None

    for term in _SORTED_DISTRICT_TERMS:
        if re.search(rf"(?<!\w){re.escape(term)}", lowered):
            district = _EXTRACTION_LOOKUP[term]
            break

    for term in _SORTED_TALUK_TERMS:
        if re.search(rf"\b{re.escape(term)}\b", lowered):
            taluk = term.title()
            if district is None:
                district = TALUK_TO_DISTRICT[term]
            break

    return district, taluk
