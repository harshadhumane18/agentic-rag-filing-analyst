"""Company names the way an analyst writes them (M12 12.1): "Costco", not
"COSTCO WHOLESALE CORP /NEW". The corpus companies have an explicit name; anything else is
cleaned of registrant suffixes and title-cased."""

import re

NAMES = {
    "AAPL": "Apple",
    "MSFT": "Microsoft",
    "NVDA": "Nvidia",
    "GOOGL": "Alphabet",
    "AMZN": "Amazon",
    "META": "Meta",
    "ORCL": "Oracle",
    "CSCO": "Cisco",
    "JPM": "JPMorgan Chase",
    "BAC": "Bank of America",
    "C": "Citigroup",
    "WFC": "Wells Fargo",
    "GS": "Goldman Sachs",
    "MS": "Morgan Stanley",
    "USB": "U.S. Bancorp",
    "PNC": "PNC",
    "WMT": "Walmart",
    "COST": "Costco",
    "TGT": "Target",
    "HD": "Home Depot",
    "LOW": "Lowe's",
    "TJX": "TJX",
    "DG": "Dollar General",
    "KR": "Kroger",
    "XOM": "ExxonMobil",
    "CVX": "Chevron",
    "COP": "ConocoPhillips",
    "SLB": "SLB",
    "EOG": "EOG Resources",
    "OXY": "Occidental Petroleum",
    "PSX": "Phillips 66",
    "MPC": "Marathon Petroleum",
}
_STATE = re.compile(r"\s*[/\\][A-Z]{2,3}[/\\]?\s*$")  # "/DE/", "\DE\", "/NEW", "/MN"
_SUFFIX = re.compile(
    r"[,\s]+(inc|corp|corporation|co|company|companies|ltd|limited|plc|llc|lp)\.?$", re.I
)


def analyst_name(sec_name: str, ticker: str) -> str:
    if ticker in NAMES:
        return NAMES[ticker]
    name = sec_name.strip()
    for _ in range(3):  # "FOO GROUP, INC. /DE/": state tag, then suffixes
        name = _SUFFIX.sub("", _STATE.sub("", name)).strip(" ,")
    if name.isupper():
        name = " ".join(w.capitalize() for w in name.split())
    return name
