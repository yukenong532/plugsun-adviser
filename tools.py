"""Tool layer of PlugSun: ordinary deterministic code. Agents never compute or recall rules themselves."""
import json
import math
import os
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))


def _load(name):
    with open(os.path.join(HERE, "kb", name)) as f:
        return json.load(f)


_KB = _load("regulations.json")
SOURCES = _KB["sources"]
VERIFIED_ON = _KB["verified_on"]
RULES = {r["jurisdiction"]: r for r in _KB["rules"]}
_CAT = _load("catalogue.json")
KITS, REGISTER = _CAT["kits"], _CAT["register"]

# place -> (jurisdiction, latitude, longitude); jurisdictions without a rule entry are deliberately included
GAZETTEER = {
    "london": ("GB", 51.51, -0.13), "manchester": ("GB", 53.48, -2.24), "birmingham": ("GB", 52.49, -1.89),
    "bristol": ("GB", 51.45, -2.59), "leeds": ("GB", 53.80, -1.55), "cardiff": ("GB", 51.48, -3.18),
    "edinburgh": ("GB", 55.95, -3.19), "glasgow": ("GB", 55.86, -4.25),
    "los angeles": ("CA", 34.05, -118.24), "san francisco": ("CA", 37.77, -122.42), "san diego": ("CA", 32.72, -117.16),
    "sacramento": ("CA", 38.58, -121.49), "san jose": ("CA", 37.34, -121.89),
    "salt lake city": ("UT", 40.76, -111.89),
    "berlin": ("DE", 52.52, 13.40), "munich": ("DE", 48.14, 11.58), "hamburg": ("DE", 53.55, 9.99),
    "belfast": ("NI", 54.60, -5.93), "houston": ("TX", 29.76, -95.37), "austin": ("TX", 30.27, -97.74),
    "paris": ("FR", 48.86, 2.35), "stockholm": ("SE", 59.33, 18.07),
}
REGIONS = {
    "england": "GB", "scotland": "GB", "wales": "GB", "great britain": "GB", "britain": "GB", "uk": "GB",
    "united kingdom": "GB", "california": "CA", "utah": "UT", "germany": "DE", "northern ireland": "NI",
    "texas": "TX", "france": "FR", "sweden": "SE",
}
DEFAULT_PLACE = {"GB": "london", "CA": "los angeles", "UT": "salt lake city", "DE": "berlin"}

SELF_CONSUMPTION = {"home": 0.58, "away": 0.40}   # share of output used on site; planning assumptions
SHADING_FACTOR = 0.80
KIT_LIFE_YEARS = 15


def get_rule(jurisdiction):
    """Retrieval from the regulation knowledge base; None when the jurisdiction is not covered."""
    return RULES.get(jurisdiction)


def pvgis_live(lat, lon, kwp, tilt, aspect, timeout=20):
    q = urllib.parse.urlencode({"lat": lat, "lon": lon, "peakpower": kwp, "loss": 14, "angle": tilt,
                                "aspect": aspect, "outputformat": "json"})
    with urllib.request.urlopen("https://re.jrc.ec.europa.eu/api/v5_3/PVcalc?" + q, timeout=timeout) as r:
        return json.load(r)["outputs"]["totals"]["fixed"]["E_y"]


def _cache():
    try:
        return _load("pvgis_cache.json")
    except FileNotFoundError:
        return None


def pvgis_cached(lat, lon, kwp, tilt, aspect):
    """Nearest cached city, nearest cached tilt and aspect."""
    c = _cache()
    if not c:
        raise RuntimeError("no PVGIS cache; run fetch_pvgis_cache.py once while online")
    city = min(c["cities"].values(), key=lambda v: (v["lat"] - lat) ** 2 + (math.cos(math.radians(lat)) * (v["lon"] - lon)) ** 2)
    keys = [tuple(int(x) for x in k.split("|")) for k in city["yield"]]
    t, a = min(keys, key=lambda k: (abs(k[0] - tilt), min(abs(k[1] - aspect), 360 - abs(k[1] - aspect))))
    return city["yield"]["%d|%d" % (t, a)] * kwp, c["fetched"]


def pvgis_yield(lat, lon, kwp, tilt, aspect):
    """Annual generation in kWh and its provenance. Live PVGIS unless PLUGSUN_OFFLINE=1 or the call fails."""
    if os.environ.get("PLUGSUN_OFFLINE") != "1":
        try:
            return round(pvgis_live(lat, lon, kwp, tilt, aspect, timeout=8), 1), "PVGIS (live query)"
        except Exception:
            pass
    kwh, fetched = pvgis_cached(lat, lon, kwp, tilt, aspect)
    return round(kwh, 1), "PVGIS (cached %s, nearest city and orientation)" % fetched


def payback(price, yield_kwh, self_consumption, tariff, shading=1.0):
    used = yield_kwh * shading * self_consumption
    saving = used * tariff
    return {"used_kwh": round(used, 1), "annual_saving": round(saving, 2),
            "payback_years": round(price / saving, 1) if saving > 0 else None,
            "lifetime_net": round(saving * KIT_LIFE_YEARS - price, 2)}


def search_catalogue(jurisdiction):
    return [k for k in KITS if jurisdiction in k["jurisdictions"]]


def check_register(sku, jurisdiction):
    return sku in REGISTER.get(jurisdiction, [])


def draft_landlord_letter(place, kit_name, limit_w, citation):
    return ("Dear Landlord,\n\nI would like your permission to place a plug-in solar kit (%s) on the balcony of my home in %s. "
            "The kit connects to an ordinary socket, feeds in no more than %d W, needs no change to the fixed wiring "
            "and can be removed without trace when I move out. Plug-in solar devices of this kind are permitted under "
            "%s. I will use a kit listed as compliant, fix it securely and notify the network operator as required.\n\n"
            "I would be grateful for your written consent.\n\nYours faithfully,\n[Name]"
            % (kit_name, place.title(), limit_w, citation))
