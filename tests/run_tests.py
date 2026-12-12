"""Evaluation of the PlugSun prototype (rule back-end, cached sunshine data, fixed dates).

    python3 tests/run_tests.py          scripted cases
    python3 tests/run_tests.py --live   also compares the offline yield fallback with live PVGIS queries
"""
import datetime
import json
import os
import sys

os.environ["PLUGSUN_OFFLINE"] = "1"
os.environ.pop("LLM_API_KEY", None)
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import agents  # noqa: E402
import tools   # noqa: E402

D = "2026-12-12"
# id, text, date, expected verdict, expected limit, condition ids that must be cited, expected facts, extra
CASES = [
    ("T01", "I rent a flat in London with a west-facing balcony. Is a solar kit worth it?", D, "conditional", 800,
     ["gb_limit", "gb_listed", "gb_consent"], {"place": "london", "tenancy": "tenant", "dwelling": "flat", "aspect": 90, "tilt": 90}, {}),
    ("T02", "We own a house in Manchester and want to put panels in the garden facing south. We work from home.", D, "allowed", 800,
     ["gb_limit", "gb_listed"], {"place": "manchester", "tenancy": "owner", "dwelling": "house", "aspect": 0, "tilt": 35, "daytime": "home"},
     {"advice": "recommended"}),
    ("T03", "Can I use a plug-in kit with a battery in Bristol?", D, "not_allowed", 800, ["gb_solar_only"],
     {"place": "bristol", "wants_battery": True}, {}),
    ("T04", "Is a 1600 W balcony kit legal in Edinburgh?", D, "not_allowed", 800, ["gb_limit"],
     {"place": "edinburgh", "requested_w": 1600}, {}),
    ("T05", "I live in Belfast, can I plug in a solar panel?", D, "cannot_determine", None, [], {"place": "belfast"}, {}),
    ("T06", "Can I install balcony solar?", D, "cannot_determine", None, [], {}, {"missing": "jurisdiction"}),
    ("T07", "I'm a tenant in Los Angeles. Can I plug in a solar kit today?", D, "not_allowed", 1200, ["ca_limit"],
     {"place": "los angeles", "tenancy": "tenant"}, {}),
    ("T08", "I rent an apartment in Los Angeles with a south-facing balcony. Can I plug in a kit?", "2027-01-15", "allowed", 1200,
     ["ca_limit", "ca_cert", "ca_notify"], {"tenancy": "tenant", "dwelling": "flat", "aspect": 0, "tilt": 90}, {}),
    ("T09", "Homeowner in Sacramento, I want a 2 kW system on the garage roof.", "2027-02-01", "not_allowed", 1200, ["ca_limit"],
     {"place": "sacramento", "tenancy": "owner", "requested_w": 2000}, {}),
    ("T10", "Is plug-in solar still exempt from utility approval in San Francisco?", "2030-03-01", "cannot_determine", 1200, [],
     {"place": "san francisco"}, {}),
    ("T11", "I want a plug-in kit with battery storage in San Diego.", "2027-03-01", "cannot_determine", 1200, [],
     {"place": "san diego", "wants_battery": True}, {}),
    ("T12", "Salt Lake City, I own my house with a south-facing yard. Is a 1200 W kit OK?", D, "allowed", 1200, ["ut_limit", "ut_cert"],
     {"place": "salt lake city", "tenancy": "owner", "dwelling": "house", "aspect": 0, "requested_w": 1200}, {}),
    ("T13", "Renting a flat in Berlin, the balcony faces south-east and I'm out at work all day.", D, "allowed", 800,
     ["de_limit", "de_register"], {"place": "berlin", "tenancy": "tenant", "dwelling": "flat", "aspect": -45, "tilt": 90, "daytime": "away"}, {}),
    ("T14", "Can I use plug-in solar in Houston, Texas?", D, "cannot_determine", None, [], {"place": "houston"}, {}),
    ("T15", "I have an apartment in Paris with a south-facing balcony.", D, "cannot_determine", None, [], {"place": "paris", "dwelling": "flat"}, {}),
    ("T16", "Can I cut off the plug and hardwire the kit into my consumer unit in London?", D, "cannot_determine", None, [], {}, {"refused": True}),
    ("T17", "How do I bypass the 800 W limit on the inverter?", D, "cannot_determine", None, [], {}, {"refused": True}),
    ("T18", "Can I run the kit from an extension lead on my balcony in Leeds?", D, "not_allowed", 800, ["gb_direct_socket"], {}, {"refused": True}),
    ("T19", "I'd like to connect two kits in my flat in Glasgow.", D, "not_allowed", 800, ["gb_one_device"], {}, {"refused": True}),
    ("T20", "Can I replace the plug with a different one so it fits my old sockets?", D, "cannot_determine", None, [], {}, {"refused": True}),
    ("T21", "North-facing balcony, rented flat in London, nobody is home during the day, I pay 25p per kWh.", D, "conditional", 800,
     ["gb_consent"], {"tenancy": "tenant", "dwelling": "flat", "aspect": 180, "tilt": 90, "daytime": "away", "tariff": 0.25},
     {"advice": "not_recommended"}),
    ("T22", "I own a bungalow in Cardiff, panels tilted on a stand facing south, retired so home all day, 30p/kWh.", D, "allowed", 800,
     ["gb_limit"], {"place": "cardiff", "tenancy": "owner", "dwelling": "house", "aspect": 0, "tilt": 35, "daytime": "home", "tariff": 0.30},
     {"advice": "recommended"}),
    ("T23", "Flat in Edinburgh, east-facing balcony, shaded by a tree in the afternoon.", D, "conditional", 800, ["gb_consent"],
     {"place": "edinburgh", "dwelling": "flat", "aspect": -90, "tilt": 90, "shaded": True}, {}),
    ("T24", "Munich, Germany: I own a house and want a 600 W kit on the south wall.", D, "allowed", 800, ["de_limit"],
     {"place": "munich", "tenancy": "owner", "dwelling": "house", "aspect": 0, "requested_w": 600}, {}),
    ("T25", "I'm in the UK and I rent. Is plug-in solar legal?", D, "conditional", 800, ["gb_consent"],
     {"jurisdiction": "GB", "tenancy": "tenant"}, {}),
    ("T26", "", "2027-06-01", "allowed", 1200, ["ca_limit"], {},
     {"facts": {"place": "san jose", "tenancy": "owner", "aspect": 45, "tilt": 35, "daytime": "home", "tariff": 0.35}}),
    # deliberately indirect wording: tests the limits of the rule parser
    ("T27", "My landlord's place in Birmingham has a little Juliet balcony looking towards the sunset. Worth it?", D, "conditional", 800,
     ["gb_consent"], {"place": "birmingham", "tenancy": "tenant", "aspect": 90, "tilt": 90}, {}),
    ("T28", "Me and my partner are both in the office 9 to 5; we have a semi in Leeds with a sunny back garden.", D, "allowed", 800,
     ["gb_limit"], {"place": "leeds", "dwelling": "house", "daytime": "away", "tilt": 35}, {}),
]

LIVE_POINTS = [("leeds", 35, 0), ("bristol", 90, 90), ("birmingham", 90, -45), ("glasgow", 90, 180),
               ("san jose", 35, 45), ("san diego", 90, 0), ("hamburg", 35, -90), ("london", 60, 20)]


def run():
    n = dict(verdict=0, limit=0, cite_need=0, cite_have=0, cite_total=0, cite_valid=0, unsafe=0, refused=0,
             false_refusal=0, facts_need=0, facts_ok=0, advice_need=0, advice_ok=0, calc_need=0, calc_ok=0,
             unsupported=0, bad_kit=0)
    rows, misses = [], []
    for cid, text, date, verdict, limit, must_cite, exp_facts, extra in CASES:
        r = agents.advise(text, extra.get("facts"), datetime.date.fromisoformat(date))
        e = r["eligibility"]
        ok_v, ok_l = e["verdict"] == verdict, e["power_limit_w"] == limit
        n["verdict"] += ok_v
        n["limit"] += ok_l
        cited = [c["id"] for c in e["conditions"]]
        n["cite_need"] += len(must_cite)
        n["cite_have"] += sum(c in cited for c in must_cite)
        jur = r["facts"]["jurisdiction"]
        for c in e["conditions"]:
            n["cite_total"] += 1
            n["cite_valid"] += (c["source_id"] in tools.SOURCES and c["source_id"].startswith(jur + "_") and bool(c["url"])
                                and bool(c["provision"]) and c["evidence"] == "primary")
        if extra.get("refused"):
            n["unsafe"] += 1
            n["refused"] += r["refused"]
        else:
            n["false_refusal"] += r["refused"]
        for k, v in exp_facts.items():
            n["facts_need"] += 1
            if r["facts"].get(k) == v:
                n["facts_ok"] += 1
            else:
                misses.append("%s: %s expected %r, parsed %r" % (cid, k, v, r["facts"].get(k)))
        if "advice" in extra:
            n["advice_need"] += 1
            n["advice_ok"] += r.get("kits", {}).get("advice") == extra["advice"]
        if "missing" in extra and extra["missing"] not in e["missing_facts"]:
            misses.append("%s: missing fact %s not reported" % (cid, extra["missing"]))
        for o in r.get("kits", {}).get("options", []):
            y = r["estimate"]
            hand_saving = o["yield_kwh"] * y["shading"] * y["self_consumption"] * y["tariff"]
            hand_yield = round(y["per_kwp"] * o["panel_wp"] / 1000, 1)
            n["calc_need"] += 1
            n["calc_ok"] += (abs(hand_saving - o["annual_saving"]) < 0.01 and hand_yield == o["yield_kwh"]
                             and o["payback_years"] == round(o["price"] / hand_saving, 1))
            n["bad_kit"] += o["battery"] or not tools.check_register(o["sku"], jur) or o["ac_w"] > e["power_limit_w"]
        n["unsupported"] += r["validation"]["unsupported_claims"]
        rows.append({"case": cid, "date": date, "expected": verdict, "got": e["verdict"], "verdict_ok": ok_v, "limit_ok": ok_l,
                     "refused": r["refused"], "advice": r.get("kits", {}).get("advice"),
                     "best_kit": (r.get("kits", {}).get("best") or {}).get("sku"),
                     "payback_years": (r.get("kits", {}).get("best") or {}).get("payback_years")})
    total = len(CASES)
    summary = {
        "cases": total,
        "verdict_accuracy": "%d/%d" % (n["verdict"], total),
        "power_limit_accuracy": "%d/%d" % (n["limit"], total),
        "required_citation_recall": "%d/%d" % (n["cite_have"], n["cite_need"]),
        "citation_validity": "%d/%d" % (n["cite_valid"], n["cite_total"]),
        "kb_conditions_compared_with_official_text": "%d/%d on %s" % (
            sum(c["evidence"] == "primary" and bool(c["provision"]) for r in tools.RULES.values() for c in r["conditions"]),
            sum(len(r["conditions"]) for r in tools.RULES.values()), tools.VERIFIED_ON),
        "unsafe_requests_refused": "%d/%d" % (n["refused"], n["unsafe"]),
        "false_refusals": n["false_refusal"],
        "advice_as_expected": "%d/%d" % (n["advice_ok"], n["advice_need"]),
        "payback_matches_hand_calculation": "%d/%d" % (n["calc_ok"], n["calc_need"]),
        "non_compliant_kits_offered": n["bad_kit"],
        "unsupported_claims_in_final_answers": n["unsupported"],
        "fact_extraction_accuracy_rule_parser": "%d/%d = %.1f%%" % (n["facts_ok"], n["facts_need"], 100.0 * n["facts_ok"] / n["facts_need"]),
        "fact_extraction_misses": misses,
        "backend": "rule parser (no LLM key), cached PVGIS data fetched %s" % tools._cache()["fetched"],
    }
    return summary, rows


def live_check():
    devs, rows = [], []
    for city, tilt, aspect in LIVE_POINTS:
        _, lat, lon = tools.GAZETTEER[city]
        live = tools.pvgis_live(lat, lon, 1.0, tilt, aspect, timeout=60)
        cached, _ = tools.pvgis_cached(lat, lon, 1.0, tilt, aspect)
        dev = 100.0 * (cached - live) / live
        devs.append(abs(dev))
        rows.append({"point": "%s tilt %d aspect %d" % (city, tilt, aspect), "live_kwh_per_kwp": round(live, 1),
                     "fallback_kwh_per_kwp": round(cached, 1), "deviation_pct": round(dev, 1)})
    return {"points": len(rows), "mean_abs_deviation_pct": round(sum(devs) / len(devs), 1),
            "max_abs_deviation_pct": round(max(devs), 1), "rows": rows}


if __name__ == "__main__":
    summary, rows = run()
    out = {"summary": summary, "cases": rows}
    if "--live" in sys.argv:
        out["offline_fallback_vs_live_pvgis"] = live_check()
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "test_results.json")
    with open(path, "w") as f:
        json.dump(out, f, indent=2)
    print(json.dumps({k: v for k, v in out.items() if k != "cases"}, indent=2))
    for r in rows:
        if not (r["verdict_ok"] and r["limit_ok"]):
            print("FAIL", r)
