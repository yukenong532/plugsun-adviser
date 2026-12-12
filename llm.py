"""Optional LLM back-end (any OpenAI-compatible endpoint). Without LLM_API_KEY the prototype runs on its
rule back-end only. The model is used for language tasks alone: reading free text into facts and wording a
summary. Rules and numbers always come from tools."""
import json
import os
import urllib.request

FACT_PROMPT = """You extract facts from a consumer's question about plug-in (balcony) solar.
Return JSON only, with exactly these keys; use null when the text does not say:
{"place": city name in lower case or null,
 "jurisdiction": "GB" | "CA" | "UT" | "DE" | other two-letter code | null,
 "tenancy": "tenant" | "owner" | null,
 "dwelling": "flat" | "house" | null,
 "aspect": degrees, 0 = south, 90 = west, -90 = east, 180 = north, or null,
 "tilt": 90 for a vertical balcony mount, 35 for a tilted mount, or null,
 "daytime": "home" | "away" | null,
 "shaded": true | false | null,
 "wants_battery": true | false | null,
 "requested_w": number of watts asked for or null,
 "tariff": electricity price per kWh in the main currency unit or null}
Do not infer what is not stated. Do not answer the question."""

SUMMARY_PROMPT = """Rewrite the adviser's structured result as a short, friendly answer (at most 120 words).
Use only facts and numbers contained in the result. Do not add rules, numbers or promises. Keep every
bracketed citation that follows a legal statement."""


def enabled():
    return bool(os.environ.get("LLM_API_KEY"))


def chat(system, user, json_mode=False):
    body = {"model": os.environ.get("LLM_MODEL", "gpt-4o-mini"), "temperature": 0,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}
    if json_mode:
        body["response_format"] = {"type": "json_object"}
    req = urllib.request.Request(
        os.environ.get("LLM_BASE_URL", "https://api.openai.com/v1").rstrip("/") + "/chat/completions",
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json", "Authorization": "Bearer " + os.environ["LLM_API_KEY"]})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)["choices"][0]["message"]["content"]


def extract_facts(text):
    return json.loads(chat(FACT_PROMPT, text, json_mode=True))


def summarise(result_text):
    return chat(SUMMARY_PROMPT, result_text)
