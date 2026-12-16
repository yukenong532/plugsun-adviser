# PlugSun adviser prototype

Multi-agent adviser for plug-in solar kits. Python 3.9+, standard library only.

## Run

```
python3 app.py                 # http://127.0.0.1:8765, live PVGIS sunshine data
PLUGSUN_OFFLINE=1 python3 app.py   # cached sunshine data, no internet needed
```

Optional LLM back-end (any OpenAI-compatible endpoint): set `LLM_API_KEY`, and if needed `LLM_BASE_URL` and
`LLM_MODEL`. Without a key the rule parser is used. The LLM back-end was tested on 2026-12-16 with one local
model (Qwen2.5-7B-Instruct through llama.cpp's OpenAI-compatible server); see `tests/run_llm_eval.py`.

## Test

```
python3 tests/run_tests.py          # 28 scripted cases, writes tests/test_results.json
python3 tests/run_tests.py --live   # also compares the offline yield fallback with live PVGIS
LLM_API_KEY=... python3 tests/run_llm_eval.py   # live model: fact extraction and no-tools baseline, writes tests/llm_eval_results.json
```

## Render deployment

This directory includes `render.yaml`. Push it to a GitHub repository, then create a Render blueprint instance from
that repository. Render supplies `PORT` automatically and the service uses cached PVGIS data through
`PLUGSUN_OFFLINE=1`.

## Files

- `agents.py`: orchestrator, Eligibility, Yield & Payback, Kit, Paperwork and Regulation Watch agents
- `tools.py`: knowledge-base retrieval, PVGIS query, payback calculation, catalogue and register checks, letter template
- `llm.py`: optional LLM calls for fact extraction and summary wording
- `kb/regulations.json`: rules for Great Britain, California, Utah and Germany. Each condition names the official
  provision it rests on and was compared with the official text on 2026-12-12. Sources with `"access": "index"`
  refused automated download and were read from the official page's text in a search index; re-read them in a browser
- `kb/catalogue.json`: demonstration products and compliance register (invented data)
- `kb/pvgis_cache.json`: 160 PVGIS values for ten cities; refresh with `python3 fetch_pvgis_cache.py`
- `static/index.html`: browser interface
