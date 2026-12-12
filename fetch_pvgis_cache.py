"""Downloads specific yields (kWh per kWp per year) from the EU Joint Research Centre's PVGIS service
and stores them in kb/pvgis_cache.json, the offline fallback of the yield tool."""
import datetime
import json
import os
import time
from concurrent.futures import ThreadPoolExecutor

import tools

CITIES = ["london", "manchester", "edinburgh", "cardiff", "los angeles", "san francisco", "sacramento",
          "salt lake city", "berlin", "munich"]
ASPECTS = [-135, -90, -45, 0, 45, 90, 135, 180]
TILTS = [35, 90]


def fetch(job):
    city, tilt, aspect = job
    _, lat, lon = tools.GAZETTEER[city]
    for attempt in range(4):
        try:
            return job, round(tools.pvgis_live(lat, lon, 1.0, tilt, aspect, timeout=40), 1)
        except Exception:
            time.sleep(2 + 2 * attempt)
    raise RuntimeError("PVGIS failed for %s" % (job,))


jobs = [(c, t, a) for c in CITIES for t in TILTS for a in ASPECTS]
with ThreadPoolExecutor(8) as pool:
    results = dict(pool.map(fetch, jobs))

cache = {"_note": "Specific yield in kWh per kWp per year, PVGIS PVcalc, system loss 14%. Keys: 'tilt|aspect' "
                  "(aspect 0 = south, 90 = west, -90 = east, 180 = north).",
         "fetched": datetime.date.today().isoformat(), "cities": {}}
for city in CITIES:
    _, lat, lon = tools.GAZETTEER[city]
    cache["cities"][city] = {"lat": lat, "lon": lon,
                             "yield": {"%d|%d" % (t, a): results[(city, t, a)] for t in TILTS for a in ASPECTS}}
    print(city, cache["cities"][city]["yield"]["35|0"], cache["cities"][city]["yield"]["90|90"])

path = os.path.join(tools.HERE, "kb", "pvgis_cache.json")
with open(path, "w") as f:
    json.dump(cache, f, indent=1)
print("saved", path)
