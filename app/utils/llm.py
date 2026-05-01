import os

import requests

from app.utils.cache import get_cached, set_cache

OLLAMA_GENERATE_URL = "http://localhost:11434/api/generate"
OLLAMA_MODEL = "llama3"
# (connect timeout seconds, read timeout seconds)
OLLAMA_TIMEOUT = (10.0, 300.0)

# Local models struggle with large prompts; keep requests bounded.
LLM_MAX_PROMPT_CHARS = 3000


def truncate_llm_payload(payload: str, instruction_overhead: int) -> str:
    """
    Clamp embedded document / JSON blobs so caller prompts fit within
    ``LLM_MAX_PROMPT_CHARS`` (instructions + payload).

    ``instruction_overhead`` should approximate len(prompt) when payload is empty.
    """
    if not isinstance(payload, str):
        payload = ""
    overhead = max(0, int(instruction_overhead))
    budget = LLM_MAX_PROMPT_CHARS - overhead
    if budget < 1:
        budget = 1
    return payload[:budget]


def clamp_llm_prompt(prompt: str) -> str:
    """Hard cap final prompt length before cache/API."""
    text = prompt if isinstance(prompt, str) else ""
    text = text[:LLM_MAX_PROMPT_CHARS]
    return text


def actual_llm_call(prompt: str) -> str:
    payload = {"model": OLLAMA_MODEL, "prompt": prompt, "stream": False}

    for _ in range(2):
        try:
            resp = requests.post(
                OLLAMA_GENERATE_URL,
                json=payload,
                timeout=OLLAMA_TIMEOUT,
            )
            resp.raise_for_status()
            data = resp.json()
            text = data.get("response")
            if isinstance(text, str):
                return text.strip()
        except requests.Timeout as e:
            print("LLM ERROR: timed out:", e)
        except requests.RequestException as e:
            print("LLM ERROR:", e)
        except (ValueError, TypeError) as e:
            print("LLM ERROR: bad response:", e)

    return ""


def call_llm(prompt: str) -> str:
    text = clamp_llm_prompt(prompt)
    cached = get_cached(text)
    if cached:
        return cached

    response = actual_llm_call(text)

    os.makedirs("output", exist_ok=True)
    set_cache(text, response)
    return response
