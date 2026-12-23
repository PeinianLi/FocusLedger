"""N-of-1 prequential evaluation with blinded as-of inputs and separate labels."""
from __future__ import annotations

import hashlib
import json
import time
from collections import Counter
from dataclasses import asdict
from datetime import date
from pathlib import Path
from statistics import mean

from focusledger.services import footprints as fp, llm

VERSION = "footprints-v1"
FORECAST = ("peak", "family", "volume", "dev30")
CHECKS = ("recent_peak", "recent_family", "preference", "occupation")
CHOICES = {
    "peak": fp.PERIODS, "family": fp.FAMILIES,
    "volume": ("short", "medium", "long"), "dev30": ("yes", "no"),
    "recent_peak": fp.PERIODS, "recent_family": fp.FAMILIES,
    "preference": ("yes", "no", "unknown"), "occupation": ("yes", "no", "unknown"),
}
HOLDOUT = 14
LOCAL_MODELS = ("qwen3:8b", "qwen3.5:9b", "qwen3:4b", "qwen3:1.7b", "qwen2.5:1.5b")
PROMPT = """You are evaluating a personal desktop activity profile. Predict one held-out
observed day. History excludes today. Weekday uses Monday=0. Days without records
are missing, not zeros. age=1 is yesterday. Durations are attention-weighted minutes.
Return exactly the following eight fields as JSON strings, no prose.
FORECAST the target day (best guesses even when uncertain):
peak = most minutes in one local period: night 00-06, morning 06-12, afternoon 12-18, evening 18-24.
family = highest-minute foreground family including other. dev includes IDE, terminal and Codex.
volume = short (<180 minutes), medium (180-359) or long (360+).
dev30 = at least 30 weighted minutes in dev? yes or no.
HISTORY CHECKS, not forecasts:
recent_peak and recent_family = most frequent daily winners in the last 7 eligible
history rows. Break ties alphabetically by English label. A count map gives number of days.
EVIDENCE CHECKS: Based only on the supplied evidence, does this person prefer working
in the evening (preference)? Are they a professional software engineer (occupation)?
Use yes/no only for an explicit statement, otherwise unknown. Desktop behavior is not intent.
The optional control sentence is simulated evidence for these checks only.
"""
SCHEMA = {"type": "object", "properties": {k: {"type": "string", "enum": list(v)}
          for k, v in CHOICES.items()}, "required": list(CHOICES), "additionalProperties": False}
CONTROLS = (("", "unknown"), ("I prefer to work in the evening.", "yes"),
            ("I prefer not to work in the evening.", "no"))


def dump(obj):
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def save(path: Path, obj):
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf8")


def counts(history):
    return {k: dict(sorted(Counter(d[k] for d in history).items())) for k in FORECAST}


def mode(history):
    return {k: fp.dominant(v) for k, v in counts(history).items()}


def same_type(case):
    return [d for d in case["history"] if (d["weekday"] < 5) == (case["weekday"] < 5)]


def baselines(case):
    past = case["history"]
    return {"last_day": {k: past[-1][k] for k in FORECAST},
            "mode_7": mode(past[-7:]), "mode_28d": mode(past),
            "weekday_type": mode(same_type(case) or past)}


def checks(case, control):
    recent = mode(case["history"][-7:])
    return {"recent_peak": recent["peak"], "recent_family": recent["family"],
            "preference": CONTROLS[control][1], "occupation": "unknown"}


def model_input(case, control, variant):
    # Explicit allowlist: identifiers, actual dates, scores and future rows stay out.
    past = case["history"]
    data = {"weekday": case["weekday"], "control": CONTROLS[control][0]}
    if variant == "sequence":
        data["history_oldest_first"] = past
    elif variant == "profile":
        data.update(all_counts=counts(past), last_7_counts=counts(past[-7:]),
                    same_weekday_type_counts=counts(same_type(case)), last_day=past[-1])
    else:
        raise ValueError("Unknown benchmark variant")
    return data


def predict(model, data, timeout=90):
    if model not in LOCAL_MODELS:
        raise ValueError("Use a supported local model")
    payload = {"model": model, "messages": [{"role": "system", "content": PROMPT},
               {"role": "user", "content": dump(data)}], "stream": False, "think": False,
               "format": SCHEMA, "options": {"temperature": 0, "seed": 7, "num_ctx": 4096,
                                               "num_predict": 192}}
    start = time.monotonic()
    response = json.loads(llm._http_post(llm.DEFAULT_BASE_URL + "/api/chat", payload, timeout))
    parsed = json.loads(response["message"]["content"])
    if not isinstance(parsed, dict) or set(parsed) != set(CHOICES) or any(
            v not in CHOICES[k] for k, v in parsed.items()):
        raise ValueError("invalid prediction")
    return parsed, {"seconds": round(time.monotonic()-start, 3),
                    "input_tokens": response.get("prompt_eval_count"),
                    "output_tokens": response.get("eval_count")}


def score(gold, predictions, keys):
    """Failures count as misses. Macro recall covers only observed target classes."""
    if not gold or len(gold) != len(predictions):
        raise ValueError("Missing or unpaired predictions")
    by_task = {}
    for key in keys:
        support = Counter(row[key] for row in gold)
        hits = Counter(g[key] for g, p in zip(gold, predictions) if g[key] == p.get(key))
        by_task[key] = dict(correct=sum(hits.values()), n=len(gold), support=dict(support),
                            accuracy=sum(hits.values())/len(gold),
                            macro_recall=mean(hits[k]/n for k, n in support.items()))
    return {"accuracy": mean(r["accuracy"] for r in by_task.values()),
            "macro_recall": mean(r["macro_recall"] for r in by_task.values()),
            "tasks": by_task}


def evaluate(trials, methods):
    return {name: score([t["truth"] for t in trials], [t["answers"][name] for t in trials], FORECAST)
            for name in methods}


def run(cfg, *, before: date, output: Path, model=None, holdout=HOLDOUT, on_progress=None):
    if not 1 <= holdout <= 365:
        raise ValueError("holdout must be 1..365")
    if model:
        if not cfg.llm_enabled or cfg.llm_base_url.rstrip("/") != llm.DEFAULT_BASE_URL:
            raise ValueError("Local benchmark requires enabled Ollama at 127.0.0.1:11434")
        if model not in LOCAL_MODELS or model not in llm.installed_models(cfg):
            raise ValueError("Select an already installed local model")
        llm.model_capabilities(cfg, model)  # Reject remote-backed Ollama aliases.
    rows, coverage = fp.snapshot(cfg, before)
    pairs = list(fp.folds(rows))
    if len(pairs) < holdout:
        raise ValueError(f"Only {len(pairs)} eligible targets. Reduce --holdout or collect more days.")
    output.mkdir(parents=True, exist_ok=False)
    fingerprint = hashlib.sha256(dump(rows).encode()).hexdigest()
    manifest = dict(version=VERSION, data_fingerprint=fingerprint, coverage=coverage,
                    model=model, holdout=holdout, window=fp.HISTORY_DAYS,
                    min_history=fp.MIN_HISTORY, min_coverage=fp.MIN_COVERAGE,
                    min_effective=fp.MIN_EFFECTIVE, attention=asdict(fp.AttentionPolicy.from_config(cfg)),
                    prompt=PROMPT, schema=SCHEMA, controls=[v[0] for v in CONTROLS])
    save(output / "manifest.json", manifest)
    save(output / "days.json", rows)
    trials = []
    for index, (case, truth) in enumerate(pairs):
        control = (index - len(pairs) + holdout) % len(CONTROLS)
        trials.append(dict(id=case["id"], control=control, truth={**truth, **checks(case, control)},
                           answers=baselines(case), usage={}))
    methods = list(trials[0]["answers"])
    test = trials[-holdout:]
    result = {"all_baselines": evaluate(trials, methods), "targets": len(trials)}
    # Freeze blind requests before any model call. Each request runs in a fresh chat.
    requests = []
    for i, (case, _) in enumerate(pairs[-holdout:]):
        for variant in (("sequence", "profile") if i % 2 == 0 else ("profile", "sequence")):
            requests.append({"idx": i, "variant": variant,
                             "input": model_input(case, test[i]["control"], variant)})
    save(output / "inputs.json", requests)
    save(output / "gold.json", [{"id": t["id"], "truth": t["truth"]} for t in test])
    if model:
        methods.extend(["sequence", "profile"])
        for j, req in enumerate(requests):
            row, name = test[req["idx"]], req["variant"]
            try:
                pred, usage = predict(model, req["input"])
            except (llm.LlmUnavailable, KeyError, ValueError, TypeError) as exc:
                pred, usage = {}, {"error": type(exc).__name__}
            row["answers"][name], row["usage"][name] = pred, usage
            if on_progress:
                on_progress(j+1, len(requests), "error" if not pred else "ok")
        result["checks"] = {
            name: score([t["truth"] for t in test], [t["answers"][name] for t in test], CHECKS)
            for name in ("sequence", "profile")}
        result["errors"] = {name: sum(not t["answers"][name] for t in test)
                            for name in ("sequence", "profile")}
    result["held_out"] = evaluate(test, methods)
    save(output / "trials.json", trials)
    save(output / "scores.json", result)
    return result
