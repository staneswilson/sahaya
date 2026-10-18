"""Kerala's 14 districts, with the old English names and Malayalam names people use."""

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

_LOOKUP: dict[str, str] = {}
for _name, _aliases in DISTRICTS.items():
    _LOOKUP[_name.lower()] = _name
    for _alias in _aliases:
        _LOOKUP[_alias.lower()] = _name


def normalise_district(name: str) -> str | None:
    """'Trichur' -> 'Thrissur'; returns None for anything that is not a Kerala district."""
    key = name.strip().lower().removesuffix(" district").strip()
    return _LOOKUP.get(key)
