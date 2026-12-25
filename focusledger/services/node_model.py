"""Local stateless completions for event extraction. No chat history, tools or memory."""

from __future__ import annotations

import json
import re

from focusledger.services import llm
from focusledger.services.node_extraction import Complete, ExtractionError


def local_completion(config, *, model: str, llama_url: str | None = None,
                     schema: dict | None = None) -> Complete:
    if not config.llm_enabled:
        raise ExtractionError("Local inference is disabled in settings.")
    if not model or "cloud" in model.lower():
        raise ExtractionError("Select an installed local model.")
    url = (llama_url if llama_url is not None else config.llm_base_url).rstrip("/")
    if not re.fullmatch(r"https?://(?:localhost|127\.0\.0\.1|\[::1\])(?::[0-9]{1,5})?", url):
        raise ExtractionError("Only a local model server on loopback is supported.")
    if llama_url is None:
        try:
            tags = json.loads(llm._http_get(url + "/api/tags", timeout=5))
            entry = next((m for m in tags["models"] if m.get("name") in (model, model + ":latest")), None)
            if not entry or entry.get("remote_model") or entry.get("remote_host"):
                raise ExtractionError("Model unavailable locally.")
            info = json.loads(llm._http_post(url + "/api/show", {"model": model}, timeout=10))
            if not isinstance(info, dict) or info.get("remote_model") or info.get("remote_host"):
                raise ExtractionError("Remote model entries are not supported.")
        except ExtractionError:
            raise
        except (llm.LlmUnavailable, ValueError, KeyError, TypeError, AttributeError):
            raise ExtractionError("Cannot verify the installed Ollama model.") from None

    def complete(system: str, prompt: str) -> str:
        messages = [{"role": "system", "content": system}, {"role": "user", "content": prompt}]
        data = dict(model=model, messages=messages, stream=False)
        if llama_url is not None:
            path = "/v1/chat/completions"
            data.update(temperature=0, seed=7, max_tokens=5120, cache_prompt=False,
                        response_format={"type": "json_object"},
                        chat_template_kwargs={"enable_thinking": False, "reasoning_effort": "none"})
        else:
            path = "/api/chat"
            data.update(think=False, format="json", options=dict(temperature=0, seed=7,
                                                                num_ctx=12288, num_predict=5120))
        if schema is not None:
            if llama_url is not None:
                data["response_format"] = {"type": "json_schema",
                                           "json_schema": {"name": "event_output", "strict": True, "schema": schema}}
            else:
                data["format"] = schema
        try:
            result = json.loads(llm._http_post(url + path, data, timeout=360))
            if llama_url is not None:
                answer = result["choices"][0]
                if answer.get("finish_reason") == "length" or result.get("truncated"):
                    raise ExtractionError("Model limit reached. Reduce --batch-size.")
            else:
                answer = result
                if result.get("done_reason") == "length":
                    raise ExtractionError("Model limit reached. Reduce --batch-size.")
            return answer["message"]["content"]
        except ExtractionError:
            raise
        except (llm.LlmUnavailable, ValueError, TypeError, IndexError, KeyError, AttributeError):
            # Model servers can echo record bodies in HTTP errors.
            raise ExtractionError("Local inference failed. Check the server and model.") from None

    return complete
