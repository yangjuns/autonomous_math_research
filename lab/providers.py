"""Single-turn subset of research_lab's OpenAI-compatible provider and usage format."""

import http.client
import json
import os
from dataclasses import dataclass
from pathlib import Path

from .store import encode

# A credential can only go to its own fixed TLS origin. Local servers get none.
HOSTS = {
    "openai": ("api.openai.com", "/v1", "OPENAI_API_KEY"),
    "gemini": ("generativelanguage.googleapis.com", "/v1beta/openai", "GEMINI_API_KEY"),
}


def unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("duplicate JSON field")
    return obj


def parse(data):
    value = json.loads(data, object_pairs_hook=unique)
    # Reject non-finite numbers and unpaired surrogates before persisting a result.
    encode(value)
    return value


def integer(value, minimum=0, maximum=10**15):
    if type(value) is not int or not minimum <= value <= maximum:
        raise ValueError("integer outside policy range")
    return value


@dataclass(frozen=True)
class Provider:
    provider: str
    model: str
    max_tokens: int
    timeout: int = 120
    port: int = 0
    input_limit: int = 0
    output_limit: int = 0
    input_nusd: int = 0
    output_nusd: int = 0
    cached_nusd: int | None = None

    def __post_init__(self):
        if not isinstance(self.model, str) or not self.model.strip():
            raise ValueError("model required")
        integer(self.timeout, 1, 600)
        integer(self.max_tokens, 1, 1_000_000)
        integer(self.port, 0, 65535)
        if self.provider == "local":
            integer(self.port, 1, 65535)
            if any(
                (
                    self.input_limit,
                    self.output_limit,
                    self.input_nusd,
                    self.output_nusd,
                    self.cached_nusd,
                )
            ):
                raise ValueError("local means unmetered inference on this machine")
            return
        if self.provider not in HOSTS or self.port:
            raise ValueError("unsupported destination")
        integer(self.input_limit, 1, 100_000_000)
        integer(self.output_limit, self.max_tokens, 100_000_000)
        integer(self.input_nusd, 1, 10**9)
        integer(self.output_nusd, 1, 10**9)
        if self.cached_nusd is not None:
            integer(self.cached_nusd, 0, self.input_nusd)

    @property
    def context_limit(self):
        # https://ai.google.dev/gemini-api/docs/thinking#token-limits
        # Carbon shares this limit across input, reasoning and answer tokens.
        if self.provider == "gemini" and self.model == "gemini-4-carbon":
            return 1_048_576
        return self.input_limit + self.output_limit

    @property
    def bound(self):
        # Maximize cost over feasible usage, filling the more expensive side first.
        space = self.context_limit
        total = 0
        for price, limit in sorted(
            [
                (self.input_nusd, self.input_limit),
                (self.output_nusd, self.output_limit),
            ],
            reverse=True,
        ):
            count = min(space, limit)
            total += count * price
            space -= count
        return total

    @property
    def destination(self):
        if self.provider == "local":
            return f"http://127.0.0.1:{self.port}/v1/chat/completions"
        host, base, _ = HOSTS[self.provider]
        return f"https://{host}{base}/chat/completions"

    def credential(self, settings=None):
        if self.provider == "local":
            return None
        env = HOSTS[self.provider][2]
        key = os.environ.get(env)
        if settings is not None:
            key = parse(Path(settings).read_bytes()).get(env.lower())
        if not isinstance(key, str) or not key.strip():
            raise ValueError(f"missing {env}")
        return key.strip()

    def request(self, system, submission):
        payload = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": encode(submission).decode()},
            ],
            "response_format": {"type": "json_object"},
        }
        if self.provider == "openai":
            payload["max_completion_tokens"] = self.max_tokens
            payload["store"] = False
        else:
            payload["max_tokens"] = self.max_tokens
        if self.provider == "local":
            payload["temperature"] = 0
        return payload

    def post(self, payload, key):
        headers = {"Content-Type": "application/json"}
        if self.provider == "local":
            conn = http.client.HTTPConnection(
                "127.0.0.1", self.port, timeout=self.timeout
            )
            base = "/v1"
        else:
            host, base, _ = HOSTS[self.provider]
            conn = http.client.HTTPSConnection(host, timeout=self.timeout)
            headers["Authorization"] = "Bearer " + key
        try:
            # No redirects, proxies, retries, server-side sessions or tool execution.
            conn.request("POST", base + "/chat/completions", encode(payload), headers)
            response = conn.getresponse()
            if response.status != 200:
                raise HTTPStatusError(
                    response.status, response.getheader("Retry-After")
                )
            data = response.read(2**20 + 1)
            if len(data) > 2**20:
                raise ValueError("oversized response")
            result = parse(data)
            if (
                self.provider == "gemini"
                and result.get("model") == "models/" + self.model
            ):
                result["model"] = self.model
            return result
        finally:
            conn.close()

    def usage(self, data):
        usage = data["usage"]
        inp = integer(usage["prompt_tokens"], 1, 100_000_000)
        out = integer(usage["completion_tokens"], 0, 100_000_000)
        cached = integer(
            (usage.get("prompt_tokens_details") or {}).get("cached_tokens", 0), 0, inp
        )
        total = integer(usage["total_tokens"], 1, 200_000_000)
        # Gemini's compatible endpoint may omit thinking tokens from completion_tokens
        # while including them in total_tokens. All non-prompt tokens are billable.
        extra = total - inp - out
        if extra < 0 or (extra and self.provider != "gemini"):
            raise ValueError("inconsistent usage")
        out += extra
        price = self.input_nusd if self.cached_nusd is None else self.cached_nusd
        return {
            "input_tokens": inp,
            "cached_tokens": cached,
            "output_tokens": out,
            "additional_output_tokens": extra,
            "cost_nusd": (inp - cached) * self.input_nusd
            + cached * price
            + out * self.output_nusd,
        }


class HTTPStatusError(OSError):
    def __init__(self, status, retry_after=None):
        super().__init__(f"HTTP {status}")
        self.status = status
        self.retry_seconds = (
            int(retry_after)
            if isinstance(retry_after, str)
            and len(retry_after) <= 6
            and retry_after.isascii()
            and retry_after.isdigit()
            else None
        )
