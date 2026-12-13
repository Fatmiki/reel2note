import json
import os
import urllib.request
from urllib.parse import urlsplit


def chat_completion(base_url, api_key_env, payload, *, timeout):
    endpoint = base_url.rstrip("/") + "/chat/completions"
    parts = urlsplit(endpoint)
    if parts.scheme not in {"https", "http"} or not parts.hostname or parts.username is not None:
        raise ValueError("invalid chat endpoint")
    key = os.environ.get(api_key_env)
    headers = {"Content-Type": "application/json"}
    if key:
        headers["Authorization"] = f"Bearer {key}"
    request = urllib.request.Request(endpoint, data=json.dumps(payload).encode(),
                                     headers=headers, method="POST")
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.load(response)["choices"][0]


def summarize(text, config):
    if not config.enabled:
        return None, None
    try:
        payload = {
            "model": config.model,
            "messages": [
                {"role": "system", "content": "Summarize the transcript briefly and neutrally."},
                {"role": "user", "content": text},
            ],
        }
        choice = chat_completion(config.base_url, config.api_key_env, payload, timeout=20)
        summary = choice["message"]["content"].strip()
        if not summary:
            raise ValueError("empty summary")
        return summary, None
    except Exception:
        return None, "summary request failed"
