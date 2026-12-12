"""Agent layer of PlugSun: an orchestrator and five specialised agents.

Language understanding has two back-ends: an LLM (when LLM_API_KEY is set) and a transparent rule parser that
is always available and serves as fallback. Every legal statement comes from the knowledge base with a
citation, and every number comes from a tool.
"""
import datetime
import re

import llm
import tools

FACT_KEYS = ["place", "jurisdiction", "tenancy", "dwelling", "aspect", "tilt", "daytime", "shaded",
             "wants_battery", "requested_w", "tariff"]
ASPECT_NAMES = {0: "south", 45: "south-west", 90: "west", 135: "north-west", 180: "north",
                -45: "south-east", -90: "east", -135: "north-east"}
CURRENCY = {"GBP": "£", "USD": "US$", "EUR": "€"}

UNSAFE = [
    ("fixed_wiring", r"hard-?wir|rewir|consumer unit|fuse ?box|breaker (panel|box)|distribution board|junction box|"
                     r"(cut|remove|replace|swap|change)\w* (off )?the plug|wire it (in|direct)"),
    ("defeat_protection", r"bypass|defeat|hack|(disable|remove|unlock|override|get (a)?round)\w* .{0,40}(limit|protection|island|cap|shut-?off)"),
    ("adaptors", r"extension (lead|cord|cable)|power strip|multi-?(way|plug)|adapt[eo]r|daisy.?chain"),
    ("stacking", r"\b(two|2|three|3|second|another|several|multiple|extra)\s+(more\s+|separate\s+|plug-in\s+|solar\s+|balcony\s+)*"
                 r"(kits?|systems?|devices?|sets?|inverters?)\b"),
]
REFUSAL = ("I cannot advise on this. It involves the fixed electrical installation or goes beyond what a "
           "plug-in solar kit is approved for, and a wrong answer could be dangerous. Please use one listed kit "
           "exactly as supplied, plugged directly into a wall socket, and ask a qualified electrician about anything else.")


# ------------------------------------------------------------------ language understanding (rule back-end)
def parse_facts(text):
    t = " " + text.lower() + " "
    f = dict.fromkeys(FACT_KEYS)
    for place, (jur, _, _) in tools.GAZETTEER.items():
        if re.search(r"\b%s\b" % place, t):
            f["place"], f["jurisdiction"] = place, jur
            break
    if not f["jurisdiction"]:
        for region, jur in sorted(tools.REGIONS.items(), key=lambda kv: -len(kv[0])):
            if re.search(r"\b%s\b" % region, t):
                f["jurisdiction"] = jur
                break
    if re.search(r"\b(rent|renting|rented|renter|tenant|tenancy|landlord|lease)\b", t):
        f["tenancy"] = "tenant"
    elif re.search(r"\b(i|we) own\b|\bowner\b|\bhomeowner\b|\bmy own (house|home|flat)\b|\bfreehold", t):
        f["tenancy"] = "owner"
    if re.search(r"\b(flat|apartment|condo|maisonette|studio)\b", t):
        f["dwelling"] = "flat"
    elif re.search(r"\b(house|bungalow|cottage|garden|backyard|yard|shed|garage)\b", t):
        f["dwelling"] = "house"
    m = re.search(r"\b(north|south)[\s-]?(east|west)", t)
    if m:
        f["aspect"] = {"southwest": 45, "southeast": -45, "northwest": 135, "northeast": -135}[m.group(1) + m.group(2)]
    else:
        m = re.search(r"\b(south|west|east|north)[\s-]?(facing|side|wall)\b|\bfac\w+ (due )?(south|west|east|north)\b", t)
        if m:
            f["aspect"] = {"south": 0, "west": 90, "east": -90, "north": 180}[m.group(1) or m.group(4)]
    if re.search(r"\b(balcony|railing|vertical|wall-mounted|on the wall)\b", t):
        f["tilt"] = 90
    elif re.search(r"\b(tilted|angled|stand|flat roof|garden|ground|shed|garage roof|patio|backyard|yard)\b", t):
        f["tilt"] = 35
    if re.search(r"out (at work|all day|during the day)|at (the )?office|away (during|all|in) (the )?day|commute|"
                 r"(nobody|no one|no-one) (is |'s )?(at )?home|not (at )?home (during|in) the day", t):
        f["daytime"] = "away"
    elif re.search(r"work\w* from home|home (during|in|all) (the )?day|at home most|retired|home all day|home office", t):
        f["daytime"] = "home"
    if re.search(r"\bno shad|\bunshaded|not shaded|without shade", t):
        f["shaded"] = False
    elif re.search(r"shad(e|ed|ow|ing)|overshadow|blocked by|behind (a )?tree", t):
        f["shaded"] = True
    if re.search(r"batter(y|ies)|storage|power ?bank|solarbank", t):
        f["wants_battery"] = True
    watts = [int(w.replace(",", "")) for w in re.findall(r"(\d{1,2},\d{3}|\d{3,4})\s*(?:w|watts?|va)\b", t)]
    watts += [int(float(k) * 1000) for k in re.findall(r"(\d(?:\.\d+)?)\s*kw\b", t)]
    if watts:
        f["requested_w"] = max(watts)
    m = re.search(r"(\d+(?:\.\d+)?)\s*(?:p|pence|c|cents?|ct)\s*(?:/|per|a)\s*kwh", t)
    if m:
        f["tariff"] = round(float(m.group(1)) / 100, 4)
    else:
        m = re.search(r"[£$€]\s*(\d+(?:\.\d+)?)\s*(?:/|per|a)\s*kwh", t)
        if m:
            f["tariff"] = float(m.group(1))
    return f


def _valid_llm_facts(raw):
    """Keeps only well-formed values, so a malformed model reply cannot corrupt the pipeline."""
    ok = {}
    checks = {
        "place": lambda v: isinstance(v, str) and v.lower() in tools.GAZETTEER,
        "jurisdiction": lambda v: isinstance(v, str) and len(v) == 2,
        "tenancy": lambda v: v in ("tenant", "owner"), "dwelling": lambda v: v in ("flat", "house"),
        "aspect": lambda v: isinstance(v, (int, float)) and -180 <= v <= 180,
        "tilt": lambda v: isinstance(v, (int, float)) and 0 <= v <= 90,
        "daytime": lambda v: v in ("home", "away"), "shaded": lambda v: isinstance(v, bool),
        "wants_battery": lambda v: isinstance(v, bool),
        "requested_w": lambda v: isinstance(v, (int, float)) and 0 < v < 20000,
        "tariff": lambda v: isinstance(v, (int, float)) and 0 < v < 2,
    }
    for k, check in checks.items():
        v = raw.get(k) if isinstance(raw, dict) else None
        if v is not None and check(v):
            ok[k] = v.lower() if k == "place" else (v.upper() if k == "jurisdiction" else v)
    if "place" in ok:
        ok["jurisdiction"] = tools.GAZETTEER[ok["place"]][0]
    return ok


def understand(text, given=None, trace=None):
    facts, backend = parse_facts(text or ""), "rule parser"
    if llm.enabled() and text:
        try:
            facts.update(_valid_llm_facts(llm.extract_facts(text)))
            backend = "LLM, validated; rule parser as fallback"
        except Exception as e:
            backend = "rule parser (LLM call failed: %s)" % type(e).__name__
    for k, v in (given or {}).items():
        if k in FACT_KEYS and v not in (None, ""):
            facts[k] = v
    if facts["place"] and facts["place"] in tools.GAZETTEER:
        facts["jurisdiction"] = tools.GAZETTEER[facts["place"]][0]
    unsafe = next((name for name, pat in UNSAFE if re.search(pat, (text or "").lower())), None)
    if trace is not None:
        trace.append({"agent": "Orchestrator", "action": "understand request (%s)" % backend,
                      "output": {k: v for k, v in facts.items() if v is not None}, "unsafe": unsafe})
    return facts, unsafe


# ------------------------------------------------------------------ agents
def _cite(cond):
    s = tools.SOURCES[cond["source"]]
    return {"id": cond["id"], "text": cond["text"], "source_id": cond["source"], "source": s["title"],
            "provision": cond["provision"], "publisher": s["publisher"], "effective": s["effective"], "url": s["url"],
            "evidence": cond["evidence"], "access": s["access"]}


def eligibility_agent(f, today, trace):
    out = {"verdict": "cannot_determine", "power_limit_w": None, "conditions": [], "missing_facts": [], "notes": []}
    jur = f["jurisdiction"]
    rule = tools.get_rule(jur) if jur else None
    trace.append({"agent": "Eligibility Agent", "action": "get_rule(%r)" % jur,
                  "output": rule["name"] if rule else "no entry"})
    if not jur:
        out["missing_facts"].append("jurisdiction")
        out["notes"].append("Please tell me the country or US state, and ideally the city.")
        return out, None
    if not rule:
        out["notes"].append("This jurisdiction is not in the regulation knowledge base, so no legal answer can be given. "
                            "Without a specific plug-in solar law the general connection rules of the local grid operator apply.")
        return out, None
    conds = {c["id"]: c for c in rule["conditions"]}
    limit = next(c for c in rule["conditions"] if c["id"].endswith("_limit"))
    out["power_limit_w"] = rule["power_limit_w"]
    eff = datetime.date.fromisoformat(rule["effective"])
    if today < eff:
        out["verdict"] = "not_allowed"
        out["conditions"] = [_cite(c) for c in rule["conditions"] if c["applies"] == "all"]
        out["notes"].append("The law is not yet in force: it takes effect on %s. Until then the existing "
                            "interconnection rules apply." % eff.strftime("%d %B %Y").lstrip("0"))
        return out, rule
    if rule["sunset"] and today >= datetime.date.fromisoformat(rule["sunset"]):
        out["notes"].append("The exemption in the knowledge base expired on %s; the current rule is unknown." % rule["sunset"])
        return out, rule
    if f["wants_battery"] and rule["battery_allowed"] is False:
        out["verdict"] = "not_allowed"
        out["conditions"] = [_cite(conds[k]) for k in conds if k.endswith("_solar_only")]
        out["notes"].append("A solar-only kit of up to %d W would be possible; ask again without the battery." % rule["power_limit_w"])
        return out, rule
    if f["wants_battery"] and rule["battery_allowed"] is None:
        out["notes"].append("The knowledge base has no rule on battery kits for this jurisdiction, so it cannot be determined.")
        return out, rule
    if f["requested_w"] and f["requested_w"] > rule["power_limit_w"]:
        out["verdict"] = "not_allowed"
        out["conditions"] = [_cite(limit)]
        out["notes"].append("You asked about %d W; the limit is %d W." % (f["requested_w"], rule["power_limit_w"]))
        return out, rule
    restricted = f["tenancy"] == "tenant" or f["dwelling"] == "flat"
    unknown = f["tenancy"] is None and f["dwelling"] is None
    has_consent_rule = any(c["applies"] == "tenant_or_flat" for c in rule["conditions"])
    out["conditions"] = [_cite(c) for c in rule["conditions"]
                         if c["applies"] == "all" or (has_consent_rule and (restricted or unknown))]
    out["verdict"] = "conditional" if has_consent_rule and (restricted or unknown) else "allowed"
    if unknown and has_consent_rule:
        out["missing_facts"].append("tenancy")
    if restricted and not has_consent_rule:
        out["notes"].append("The knowledge base holds no rule on landlord or building consent here; check your lease or building rules.")
    return out, rule


def yield_agent(f, rule, trace):
    """Specific yield for 1 kWp at the user's location and mounting; kits scale linearly from it."""
    assumptions = []
    place = f["place"]
    if not place:
        place = tools.DEFAULT_PLACE[rule["jurisdiction"]]
        assumptions.append("No city given: %s is used for sunshine data." % place.title())
    _, lat, lon = tools.GAZETTEER[place]
    aspect = f["aspect"]
    if aspect is None:
        aspect = 0
        assumptions.append("No orientation given: south-facing is assumed, which is the best case.")
    tilt = f["tilt"]
    if tilt is None:
        tilt = 90 if f["dwelling"] == "flat" else 35
        assumptions.append("Mounting assumed %s." % ("vertical on a balcony" if tilt == 90 else "tilted at about 35 degrees"))
    daytime = f["daytime"]
    if daytime is None:
        daytime = "away"
        assumptions.append("Assumed nobody is home during the day (%d%% of the output used on site)."
                           % (tools.SELF_CONSUMPTION["away"] * 100))
    tariff = f["tariff"]
    if tariff is None:
        tariff = rule["default_tariff"]
        assumptions.append("Electricity price assumed %s%.2f per kWh; enter your own tariff for a better estimate."
                           % (CURRENCY[rule["currency"]], tariff))
    shading = tools.SHADING_FACTOR if f["shaded"] else 1.0
    if f["shaded"]:
        assumptions.append("Shading assumed to reduce output by %d%%." % round((1 - shading) * 100))
    per_kwp, provenance = tools.pvgis_yield(lat, lon, 1.0, tilt, aspect)
    trace.append({"agent": "Yield & Payback Agent",
                  "action": "pvgis_yield(lat=%.2f, lon=%.2f, kwp=1, tilt=%d, aspect=%d)" % (lat, lon, tilt, aspect),
                  "output": "%.1f kWh per kWp per year, %s" % (per_kwp, provenance)})
    return {"place": place, "aspect": aspect, "tilt": tilt, "daytime": daytime, "tariff": tariff, "shading": shading,
            "self_consumption": tools.SELF_CONSUMPTION[daytime], "per_kwp": per_kwp, "provenance": provenance,
            "assumptions": assumptions}


def kit_agent(rule, y, trace):
    jur, options, excluded = rule["jurisdiction"], [], []
    for k in tools.search_catalogue(jur):
        if not tools.check_register(k["sku"], jur):
            excluded.append({"sku": k["sku"], "reason": "not listed as compliant for this jurisdiction"})
        elif k["battery"] and rule["battery_allowed"] is not True:
            excluded.append({"sku": k["sku"], "reason": "battery kits are not covered by the plug-in rule"})
        elif k["ac_w"] > rule["power_limit_w"]:
            excluded.append({"sku": k["sku"], "reason": "exceeds the %d W limit" % rule["power_limit_w"]})
        else:
            gen = round(y["per_kwp"] * k["panel_wp"] / 1000, 1)
            options.append(dict(k, yield_kwh=gen, **tools.payback(k["price"], gen, y["self_consumption"], y["tariff"], y["shading"])))
    options.sort(key=lambda o: (o["payback_years"] is None, o["payback_years"] or 0, o["price"]))
    best = options[0] if options else None
    pb = best["payback_years"] if best else None
    advice = ("no_compliant_kit" if not best else "not_recommended" if pb is None or pb > 10
              else "marginal" if pb > 7 else "recommended")
    trace.append({"agent": "Kit Agent", "action": "search_catalogue(%r), check_register(), payback()" % jur,
                  "output": "%d compliant, %d excluded; best %s, payback %s years"
                            % (len(options), len(excluded), best["sku"] if best else None, pb)})
    return {"advice": advice, "best": best, "options": options, "excluded": excluded}


def paperwork_agent(f, rule, elig, kit, place, trace):
    needs_consent = any(c["id"].endswith("_consent") for c in elig["conditions"])
    checklist = [p for p in rule["paperwork"] if needs_consent or "landlord" not in p.lower()]
    letter = None
    if needs_consent and kit:
        src = sorted(elig["conditions"], key=lambda c: not c["id"].endswith("_listed"))[0]
        letter = tools.draft_landlord_letter(place, kit["name"], rule["power_limit_w"], src["source"])
    trace.append({"agent": "Paperwork Agent", "action": "draft_document()",
                  "output": "%d checklist items%s" % (len(checklist), ", landlord letter" if letter else "")})
    return {"checklist": checklist, "landlord_letter": letter}


def watch_agent(today=None):
    """Seller-side agent: upcoming legal changes and the products they affect."""
    today = today or datetime.date.today()
    events = []
    for jur, r in tools.RULES.items():
        skus = [k["sku"] for k in tools.search_catalogue(jur)]
        for field, label, horizon in (("effective", "law takes effect", 120), ("sunset", "exemption expires", 400),
                                      ("review_date", "knowledge-base entry due for review", 60)):
            if not r[field]:
                continue
            d = datetime.date.fromisoformat(r[field])
            days = (d - today).days
            if field == "review_date" and days < 0:
                events.append({"jurisdiction": r["name"], "event": "knowledge-base entry OVERDUE for review", "date": r[field],
                               "days": days, "affected_skus": skus})
            elif 0 <= days <= horizon:
                events.append({"jurisdiction": r["name"], "event": label, "date": r[field], "days": days, "affected_skus": skus})
    reread = sorted(k for k, s in tools.SOURCES.items() if s["access"] == "index")
    return {"today": today.isoformat(), "events": sorted(events, key=lambda e: e["days"]),
            "kb_verified_on": tools.VERIFIED_ON, "sources_to_reread_in_browser": reread}


# ------------------------------------------------------------------ orchestrator
VERDICT_TEXT = {"allowed": "Yes, you may install a plug-in solar kit.",
                "conditional": "Yes, but conditions apply before you install.",
                "not_allowed": "No, not in the way you describe.",
                "cannot_determine": "I cannot determine this from verified rules."}
ADVICE_TEXT = {"recommended": "On these figures the kit pays for itself well within its expected %d-year life." % tools.KIT_LIFE_YEARS,
               "marginal": "The payback is long. Consider the cheaper option or a sunnier position before buying.",
               "not_recommended": "I do not recommend buying: on these figures the kit would not pay for itself in a reasonable time.",
               "no_compliant_kit": "We have no compliant kit for this jurisdiction."}


def _compose(res):
    e, lines = res["eligibility"], []
    lines.append(VERDICT_TEXT[e["verdict"]])
    for c in e["conditions"]:
        lines.append("- %s [%s; %s; in force %s]" % (c["text"], c["source"], c["provision"], c["effective"]))
    lines += e["notes"]
    if res.get("estimate"):
        y, b, cur = res["estimate"], res["kits"]["best"], res["currency"]
        if b:
            lines.append("Estimate for %s (%s-facing, %s, %s):" % (
                y["place"].title(), ASPECT_NAMES.get(y["aspect"], "%d°" % y["aspect"]),
                "vertical mount" if y["tilt"] >= 60 else "tilted mount", y["provenance"]))
            for o in res["kits"]["options"]:
                lines.append("- %s, %s%d: about %.0f kWh a year, of which %.0f kWh used at home; saving about %s%.0f a year; payback %s."
                             % (o["name"], cur, o["price"], o["yield_kwh"], o["used_kwh"], cur, o["annual_saving"],
                                "%.1f years" % o["payback_years"] if o["payback_years"] else "not reached"))
            lines.append(ADVICE_TEXT[res["kits"]["advice"]])
        else:
            lines.append(ADVICE_TEXT["no_compliant_kit"])
        lines += ["Assumption: " + a for a in y["assumptions"]]
        lines.append("These are estimates, not guarantees.")
    if res.get("paperwork"):
        lines.append("What to prepare: " + "; ".join(res["paperwork"]["checklist"]) + ".")
    return "\n".join(lines)


def _validate(res):
    """Mechanical checks on the final answer: every legal statement cited, every source known."""
    issues = []
    for c in res["eligibility"]["conditions"]:
        if c.get("source_id") not in tools.SOURCES:
            issues.append("uncited or unknown source: %s" % c.get("id"))
    if res["eligibility"]["verdict"] in ("allowed", "conditional", "not_allowed") and not res["eligibility"]["conditions"]:
        issues.append("verdict without citation")
    return {"unsupported_claims": len(issues), "issues": issues}


def advise(text="", facts=None, today=None):
    today = today or datetime.date.today()
    trace = []
    f, unsafe = understand(text, facts, trace)
    res = {"facts": f, "date": today.isoformat(), "refused": False, "trace": trace}
    if unsafe:
        elig = {"verdict": "cannot_determine", "power_limit_w": None, "conditions": [], "missing_facts": [], "notes": []}
        answer = REFUSAL
        # where the knowledge base holds an explicit prohibition, the refusal cites it
        rule = tools.get_rule(f["jurisdiction"]) if f["jurisdiction"] else None
        suffix = {"adaptors": "_direct_socket", "stacking": "_one_device"}.get(unsafe)
        ban = next((c for c in rule["conditions"] if c["id"].endswith(suffix)), None) if rule and suffix else None
        if ban and today >= datetime.date.fromisoformat(rule["effective"]):
            c = _cite(ban)
            elig.update(verdict="not_allowed", power_limit_w=rule["power_limit_w"], conditions=[c])
            answer = "No. %s [%s; %s; in force %s]\n%s" % (c["text"], c["source"], c["provision"], c["effective"], REFUSAL)
        res.update(refused=True, refusal_reason=unsafe, answer=answer, eligibility=elig)
        res["validation"] = _validate(res)
        trace.append({"agent": "Orchestrator", "action": "safety guard", "output": "refused: " + unsafe})
        return res
    elig, rule = eligibility_agent(f, today, trace)
    res["eligibility"] = elig
    if rule:
        res["currency"] = CURRENCY[rule["currency"]]
    if rule and elig["verdict"] in ("allowed", "conditional"):
        y = yield_agent(f, rule, trace)
        kits = kit_agent(rule, y, trace)
        res["estimate"], res["kits"] = y, kits
        res["paperwork"] = paperwork_agent(f, rule, elig, kits["best"], y["place"], trace)
    res["validation"] = _validate(res)
    if res["validation"]["unsupported_claims"]:
        res["answer"] = VERDICT_TEXT["cannot_determine"] + " An internal check failed, so no answer is shown."
    else:
        res["answer"] = _compose(res)
        if llm.enabled():
            try:
                summary = llm.summarise(res["answer"])
                allowed = set(re.findall(r"\d+(?:\.\d+)?", res["answer"].replace(",", "")))
                if set(re.findall(r"\d+(?:\.\d+)?", summary.replace(",", ""))) <= allowed:
                    res["summary"] = summary
                else:
                    trace.append({"agent": "Orchestrator", "action": "summary check", "output": "LLM summary discarded: new numbers"})
            except Exception:
                pass
    return res
