"""
LLM Gateway v2: resilient, real-time AI gateway for BRD / requirements discovery.

Public API is backward compatible with v1 (same classmethods, same return shapes);
everything new is optional (keyword-only args, extra helpers, async wrappers).

What changed vs v1 (short version):
  * One pooled httpx.Client (keep-alive) instead of a new client per request.
  * API key sent in a header (not the URL) and secrets redacted from logs.
  * Real failover logic: per-status handling (429 / 5xx / 4xx), Retry-After, jittered
    backoff, per-model circuit breaker, global deadline, concurrency cap.
  * Failover now works for every provider (v1 only failed over on Google).
  * Native JSON mode where supported + a much stronger JSON repair (balanced scanner,
    truncation healing) + one automatic "repair" round-trip.
  * clarify_user_input: deterministic pre-checks (empty, "idk", vague-only, injection),
    schema normalisation, offline fallback, caching.
  * RFP extraction: chunked map-reduce for long docs, enum/number normalisation.
  * Narratives: validates the "exactly 6 sentences" rule, repairs it, has an offline fallback.
  * classify_ai_domain: v1 only offered 15 of the 32 domains; now validates against all.
  * Bedrock uses the Converse API (model-agnostic), cached client, default credential chain.
  * Async wrappers (agenerate_text, agenerate_json, ...) for FastAPI handlers.

Optional settings read via getattr (all have defaults):
  google_thinking_budget (int, default 0), max_concurrency (int, default 16).
"""
from __future__ import annotations

import asyncio
import concurrent.futures
import difflib
import hashlib
import json
import logging
import random
import re
import threading
import time
import unicodedata
from collections import OrderedDict
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional, Tuple, Union

import httpx

from .ai_config import AISettings, get_settings

logger = logging.getLogger("llm_gateway")

# --------------------------------------------------------------------------- #
# Small utilities
# --------------------------------------------------------------------------- #
_SECRET_RE = re.compile(
    r"(AIza[0-9A-Za-z_\-]{20,}|sk-[A-Za-z0-9_\-]{20,}|(?i:bearer)\s+[A-Za-z0-9._\-]+"
    r"|(?i:api[-_]?key)[\"'=:\s]+[A-Za-z0-9._\-]{12,})"
)


def _redact(value: Any, limit: int = 200) -> str:
    return _SECRET_RE.sub("[REDACTED]", str(value))[:limit]


def _ms(start: float) -> float:
    return round((time.perf_counter() - start) * 1000, 1)


class ProviderError(Exception):
    """Normalised provider failure that drives the retry / failover decisions."""

    def __init__(
        self,
        message: str,
        *,
        status: Optional[int] = None,
        retry_after: Optional[float] = None,
        retryable: bool = False,
        fatal: bool = False,       # stop everything (bad credentials, blocked prompt)
        skip_model: bool = False,  # give up on this model, try the next
        penalize: bool = True,     # count against the circuit breaker
        cooldown: Optional[float] = None,
    ):
        super().__init__(message)
        self.status = status
        self.retry_after = retry_after
        self.retryable = retryable
        self.fatal = fatal
        self.skip_model = skip_model
        self.penalize = penalize
        self.cooldown = cooldown


def _parse_retry_after(resp: httpx.Response) -> Optional[float]:
    h = resp.headers
    try:
        if "retry-after-ms" in h:
            return float(h["retry-after-ms"]) / 1000.0
        if "retry-after" in h:
            return float(h["retry-after"])
    except ValueError:
        pass
    m = re.search(r'"retryDelay"\s*:\s*"(\d+(?:\.\d+)?)s"', resp.text or "")
    return float(m.group(1)) if m else None


def _http_error(resp: httpx.Response) -> ProviderError:
    s = resp.status_code
    msg = f"HTTP {s}: {_redact(resp.text, 300)}"
    if s in (401, 403):
        return ProviderError(msg, status=s, fatal=True)
    if s == 429:
        return ProviderError(msg, status=s, retry_after=_parse_retry_after(resp), skip_model=True)
    if s == 404:
        return ProviderError(msg, status=s, skip_model=True, cooldown=600.0)
    if s in (408, 409, 425) or s >= 500:
        return ProviderError(msg, status=s, retryable=True)
    return ProviderError(msg, status=s)  # 400 & friends: caller decides


class _CircuitBreaker:
    """Per (provider, model) breaker so a dead / exhausted model is skipped instantly."""

    def __init__(self, threshold: int = 3, base_cooldown: float = 30.0, max_cooldown: float = 600.0):
        self._state: Dict[str, Tuple[int, float]] = {}
        self._lock = threading.Lock()
        self.threshold, self.base, self.max = threshold, base_cooldown, max_cooldown

    def reopen_at(self, key: str) -> float:
        with self._lock:
            return self._state.get(key, (0, 0.0))[1]

    def allow(self, key: str) -> bool:
        return time.monotonic() >= self.reopen_at(key)

    def success(self, key: str) -> None:
        with self._lock:
            self._state.pop(key, None)

    def failure(self, key: str, cooldown: Optional[float] = None) -> None:
        with self._lock:
            fails = self._state.get(key, (0, 0.0))[0] + 1
            until = 0.0
            if cooldown is not None:
                until = time.monotonic() + min(cooldown, self.max)
            elif fails >= self.threshold:
                until = time.monotonic() + min(self.base * 2 ** (fails - self.threshold), self.max)
            self._state[key] = (fails, until)


class _TTLCache:
    def __init__(self, max_items: int = 512):
        self._d: "OrderedDict[str, Tuple[float, Any]]" = OrderedDict()
        self._lock = threading.Lock()
        self._max = max_items

    def get(self, key: str) -> Any:
        with self._lock:
            item = self._d.get(key)
            if not item:
                return None
            if item[0] < time.monotonic():
                self._d.pop(key, None)
                return None
            self._d.move_to_end(key)
            return item[1]

    def set(self, key: str, value: Any, ttl: float) -> None:
        with self._lock:
            self._d[key] = (time.monotonic() + ttl, value)
            self._d.move_to_end(key)
            while len(self._d) > self._max:
                self._d.popitem(last=False)


@dataclass
class LLMResult:
    text: Optional[str] = None
    ok: bool = False
    provider: str = ""
    model: str = ""
    latency_ms: float = 0.0
    attempts: int = 0
    finish_reason: Optional[str] = None
    error: Optional[str] = None
    cached: bool = False


# --------------------------------------------------------------------------- #
# Gateway
# --------------------------------------------------------------------------- #
class LLMGateway:
    """
    Production-grade real-time AI gateway & domain-intelligence engine for BRD generation.

    Providers: Google Gemini (model waterfall), Azure OpenAI, AWS Bedrock (Converse API),
    OpenAI-compatible endpoints (OpenAI, vLLM, Ollama, LM Studio, TGI).
    """

    # gemini-1.5-* were retired by Google; keep the list to currently served models.
    GOOGLE_FALLBACK_MODELS = [
        "gemini-flash-lite-latest",
        "gemini-2.5-flash",
        "gemini-2.5-pro",
        "gemini-flash-latest",
    ]

    _TRUNCATED = {"MAX_TOKENS", "length", "max_tokens"}
    _PROVIDER_ALIASES = {
        "google": "google", "gcp": "google", "gemini": "google",
        "azure": "azure", "azure_openai": "azure",
        "aws": "aws", "bedrock": "aws",
        "openai": "openai", "custom": "openai",
    }
    _PRETTY = {
        "google": "Google AI Studio / Gemini", "azure": "Microsoft Azure OpenAI",
        "aws": "AWS Bedrock", "openai": "OpenAI / Custom API",
    }

    # shared state (process-wide)
    _breaker = _CircuitBreaker()
    _cache = _TTLCache()
    _no_extras: set = set()  # (provider, model) pairs that rejected JSON-mode / thinking config
    _http_client: Optional[httpx.Client] = None
    _http_lock = threading.Lock()
    _bedrock_clients: Dict[str, Any] = {}
    _semaphore = threading.BoundedSemaphore(16)

    # ======================================================================= #
    # Transport
    # ======================================================================= #
    @classmethod
    def _http(cls) -> httpx.Client:
        if cls._http_client is None:
            with cls._http_lock:
                if cls._http_client is None:
                    cls._http_client = httpx.Client(
                        limits=httpx.Limits(max_connections=100, max_keepalive_connections=20, keepalive_expiry=30),
                        timeout=httpx.Timeout(30.0, connect=5.0),
                    )
        return cls._http_client

    @classmethod
    def _post(cls, url: str, payload: Dict[str, Any], headers: Dict[str, str], timeout: float) -> Dict[str, Any]:
        try:
            resp = cls._http().post(
                url, json=payload, headers={"Content-Type": "application/json", **headers},
                timeout=httpx.Timeout(timeout, connect=5.0),
            )
        except httpx.TransportError as exc:  # includes timeouts
            raise ProviderError(f"{type(exc).__name__}: {_redact(exc)}", retryable=True) from exc
        if resp.status_code != 200:
            raise _http_error(resp)
        try:
            return resp.json()
        except ValueError as exc:
            raise ProviderError("Provider returned non-JSON body", retryable=True) from exc

    @classmethod
    def _norm_provider(cls, name: Optional[str]) -> Optional[str]:
        return cls._PROVIDER_ALIASES.get((name or "").strip().lower())

    # ======================================================================= #
    # Provider adapters   (each returns (text, finish_reason) or raises ProviderError)
    # ======================================================================= #
    _gcp_creds = None
    _gcp_lock = threading.Lock()

    @classmethod
    def _google_cli_token(cls) -> str:
        """Access token from the Google Cloud CLI sign-in (`gcloud auth application-default login`), refreshed when it expires."""
        try:
            import google.auth
            from google.auth.transport.requests import Request
        except ImportError as exc:
            raise ProviderError("The google-auth package is not installed (pip install google-auth requests).", fatal=True) from exc
        with cls._gcp_lock:
            try:
                if cls._gcp_creds is None:
                    cls._gcp_creds, _ = google.auth.default(scopes=["https://www.googleapis.com/auth/cloud-platform"])
                if not cls._gcp_creds.valid:
                    cls._gcp_creds.refresh(Request())
                return cls._gcp_creds.token
            except Exception as exc:
                cls._gcp_creds = None
                raise ProviderError("Google Cloud CLI sign-in not found or expired. On this machine run: "
                                    f"gcloud auth application-default login  ({_redact(exc, 160)})", fatal=True) from exc

    @classmethod
    def _call_google(cls, cfg, model, prompt, system, max_tokens, temperature, json_mode, use_extras, timeout):
        base = (cfg.google_endpoint or "https://generativelanguage.googleapis.com").rstrip("/")
        url = f"{base}/v1beta/models/{model}:generateContent"
        gen: Dict[str, Any] = {"temperature": temperature, "maxOutputTokens": max_tokens}
        if use_extras:
            if json_mode:
                gen["responseMimeType"] = "application/json"
            # 2.5 Flash models think by default and the thinking counts against maxOutputTokens, which cuts the JSON short
            if "thinking" in model or ("2.5" in model and "flash" in model):
                budget = getattr(cfg, "google_thinking_budget", 0)
                if budget is not None and budget >= 0:
                    gen["thinkingConfig"] = {"thinkingBudget": budget}
        payload: Dict[str, Any] = {"contents": [{"role": "user", "parts": [{"text": prompt}]}], "generationConfig": gen}
        if system:
            payload["systemInstruction"] = {"parts": [{"text": system}]}

        if (cfg.google_api_key or "").strip():
            headers = {"x-goog-api-key": cfg.google_api_key.strip()}
        else:   # no key: Vertex AI with the Google Cloud CLI sign-in on this machine
            project, loc = (getattr(cfg, "google_project", "") or "").strip(), (getattr(cfg, "google_location", "") or "us-central1").strip()
            host = "aiplatform.googleapis.com" if loc == "global" else f"{loc}-aiplatform.googleapis.com"
            url = f"https://{host}/v1/projects/{project}/locations/{loc}/publishers/google/models/{model}:generateContent"
            headers = {"Authorization": f"Bearer {cls._google_cli_token()}"}
        data = cls._post(url, payload, headers, timeout)

        block = (data.get("promptFeedback") or {}).get("blockReason")
        if block:
            raise ProviderError(f"Prompt blocked by provider: {block}", fatal=True)
        cands = data.get("candidates") or []
        if not cands:
            raise ProviderError("Provider returned no candidates", retryable=True)
        c = cands[0]
        finish = c.get("finishReason")
        parts = (c.get("content") or {}).get("parts") or []
        text = "".join(p.get("text", "") for p in parts if isinstance(p, dict) and not p.get("thought"))
        if not text.strip() and finish in ("SAFETY", "RECITATION", "PROHIBITED_CONTENT", "BLOCKLIST", "SPII"):
            raise ProviderError(f"Response blocked: {finish}", skip_model=True, penalize=False)
        return text, finish

    @staticmethod
    def _openai_payload(model, prompt, system, max_tokens, temperature, json_mode, use_extras, include_model):
        msgs = ([{"role": "system", "content": system}] if system else []) + [{"role": "user", "content": prompt}]
        p: Dict[str, Any] = {"messages": msgs}
        if include_model:
            p["model"] = model
        reasoning = model.lower().startswith(("o1", "o3", "o4", "gpt-5"))
        p["max_completion_tokens" if reasoning else "max_tokens"] = max_tokens
        if not reasoning:
            p["temperature"] = temperature
        if json_mode and use_extras:
            p["response_format"] = {"type": "json_object"}
        return p

    @staticmethod
    def _parse_openai(data: Dict[str, Any]) -> Tuple[str, Optional[str]]:
        ch = (data.get("choices") or [{}])[0]
        finish = ch.get("finish_reason")
        text = (ch.get("message") or {}).get("content") or ""
        if finish == "content_filter" and not text.strip():
            raise ProviderError("Response blocked by content filter", skip_model=True, penalize=False)
        return text, finish

    @classmethod
    def _call_azure(cls, cfg, model, prompt, system, max_tokens, temperature, json_mode, use_extras, timeout):
        endpoint = (cfg.azure_endpoint or "").rstrip("/")
        ver = cfg.azure_api_version or "2024-06-01"
        url = f"{endpoint}/openai/deployments/{model}/chat/completions?api-version={ver}"
        payload = cls._openai_payload(model, prompt, system, max_tokens, temperature, json_mode, use_extras, False)
        return cls._parse_openai(cls._post(url, payload, {"api-key": cfg.azure_api_key}, timeout))

    @classmethod
    def _call_openai(cls, cfg, model, prompt, system, max_tokens, temperature, json_mode, use_extras, timeout):
        endpoint = (cfg.openai_endpoint or "https://api.openai.com/v1").rstrip("/")
        payload = cls._openai_payload(model, prompt, system, max_tokens, temperature, json_mode, use_extras, True)
        return cls._parse_openai(
            cls._post(f"{endpoint}/chat/completions", payload, {"Authorization": f"Bearer {cfg.openai_api_key}"}, timeout)
        )

    @classmethod
    def _bedrock_client(cls, cfg):
        import boto3
        from botocore.config import Config

        region = cfg.aws_region or "us-east-1"
        ak, sk = cfg.aws_access_key_id or "", cfg.aws_secret_access_key or ""
        token = getattr(cfg, "aws_session_token", None) or ""
        ck = hashlib.sha256(f"{region}|{ak}|{sk}|{token}".encode()).hexdigest()
        client = cls._bedrock_clients.get(ck)
        if client is None:
            kwargs: Dict[str, Any] = {
                "service_name": "bedrock-runtime", "region_name": region,
                "config": Config(connect_timeout=5, read_timeout=60, retries={"max_attempts": 1}),
            }
            if ak and sk:  # otherwise fall back to the default chain (IAM role, SSO, env vars)
                kwargs.update(aws_access_key_id=ak, aws_secret_access_key=sk)
                if token:
                    kwargs["aws_session_token"] = token
            client = boto3.client(**client_kwargs)
            cls._bedrock_clients[ck] = client
        return client

    @classmethod
    def _call_bedrock(cls, cfg, model, prompt, system, max_tokens, temperature, json_mode, use_extras, timeout):
        try:
            client = cls._bedrock_client(cfg)
            resp = client.converse(
                modelId=model,
                messages=[{"role": "user", "content": [{"text": prompt}]}],
                system=[{"text": system}] if system else [],
                inferenceConfig={"maxTokens": max_tokens, "temperature": temperature},
            )
            blocks = resp["output"]["message"]["content"]
            return "".join(b.get("text", "") for b in blocks), resp.get("stopReason")
        except ProviderError:
            raise
        except Exception as exc:  # botocore is optional at import time
            code = ""
            if hasattr(exc, "response"):
                code = (getattr(exc, "response", {}) or {}).get("Error", {}).get("Code", "")
            name = type(exc).__name__
            if code in ("ThrottlingException", "TooManyRequestsException", "ServiceQuotaExceededException"):
                raise ProviderError(f"{code}: {_redact(exc)}", status=429, skip_model=True) from exc
            if code in ("ModelTimeoutException", "ServiceUnavailableException", "InternalServerException",
                        "ModelNotReadyException") or name in ("ReadTimeoutError", "ConnectTimeoutError", "EndpointConnectionError"):
                raise ProviderError(f"{code or name}: {_redact(exc)}", retryable=True) from exc
            if code in ("AccessDeniedException", "UnrecognizedClientException", "ExpiredTokenException",
                        "InvalidSignatureException", "NoCredentialsError") or name == "NoCredentialsError":
                raise ProviderError(f"{code or name}: {_redact(exc)}", fatal=True) from exc
            if code == "ResourceNotFoundException":
                raise ProviderError(f"{code}: {_redact(exc)}", skip_model=True, cooldown=600.0) from exc
            raise ProviderError(f"{code or name}: {_redact(exc)}") from exc

    @classmethod
    def _invoke(cls, cfg, provider, model, prompt, system, max_tokens, temperature, json_mode, use_extras, timeout):
        fn = {"google": cls._call_google, "azure": cls._call_azure,
              "aws": cls._call_bedrock, "openai": cls._call_openai}[provider]
        return fn(cfg, model, prompt, system, max_tokens, temperature, json_mode, use_extras, timeout)

    @classmethod
    def _candidates(cls, cfg, provider: str) -> List[Tuple[str, str]]:
        """Ordered (breaker_key, model) list. Raises fatal ProviderError on missing credentials."""
        if provider == "google":
            cli = not (cfg.google_api_key or "").strip()
            if cli and not (getattr(cfg, "google_project", "") or "").strip():
                raise ProviderError("Enter a Gemini API key, or a Google Cloud project to use the Google Cloud CLI sign-in.", fatal=True)
            pref = cfg.google_model or "gemini-flash-lite-latest"
            # with the CLI sign-in only the chosen model is tried: the fallback names belong to the API-key service
            models = [pref] if cli else [pref] + [m for m in cls.GOOGLE_FALLBACK_MODELS if m != pref]
        elif provider == "azure":
            if not (cfg.azure_endpoint or "").strip() or not (cfg.azure_api_key or "").strip():
                raise ProviderError("Azure OpenAI Endpoint or API Key is missing.", fatal=True)
            models = [cfg.azure_deployment or "gpt-4o"]
        elif provider == "aws":
            models = [cfg.aws_model_id or "anthropic.claude-3-5-sonnet-20240620-v1:0"]
        else:
            if not (cfg.openai_api_key or "").strip():
                raise ProviderError("OpenAI / Custom API Key is missing.", fatal=True)
            models = [cfg.openai_model or "gpt-4o"]
        return [(f"{provider}:{m}", m) for m in models]

    # ======================================================================= #
    # 1. Connection health check
    # ======================================================================= #
    @classmethod
    def test_connection(cls, settings: Optional[AISettings] = None) -> Dict[str, Any]:
        res = cls._test_connection_impl(settings)
        if "message" not in res and "error" in res:
            res["message"] = res["error"]
        elif "error" not in res and not res.get("success", False):
            res["error"] = res.get("message", "Connection failed")
        return res

    @classmethod
    def _test_connection_impl(cls, settings: Optional[AISettings] = None) -> Dict[str, Any]:
        cfg = settings or get_settings()
        provider = cls._norm_provider(cfg.active_provider)
        if not provider:
            return {"success": False, "provider": cfg.active_provider,
                    "error": f"Unsupported provider: {cfg.active_provider}", "latency_ms": 0}
        pretty = cls._PRETTY[provider]
        try:
            candidates = cls._candidates(cfg, provider)
        except ProviderError as exc:
            return {"success": False, "provider": provider, "error": str(exc), "latency_ms": 0}

        last_error, tried = "", []
        for _key, model in candidates:
            t0 = time.perf_counter()  # per-model latency (v1 measured cumulatively)
            try:
                text, _ = cls._invoke(cfg, provider, model, "Respond with 'AI_ONLINE' to verify live connection.",
                                      None, 64, 0.0, False, True, 12.0)
                lat = _ms(t0)
                return {
                    "success": True, "provider": pretty, "model": model, "latency_ms": lat, "tried": tried,
                    "message": f"Connected to {model} successfully! Latency: {lat}ms. Verified: {(text or 'Connected').strip()}",
                }
            except ProviderError as exc:
                last_error = str(exc)
                tried.append({"model": model, "error": last_error, "latency_ms": _ms(t0)})
                if exc.fatal:
                    break
            except Exception as exc:  # never let a health check raise
                last_error = f"Connection exception: {_redact(exc)}"
                tried.append({"model": model, "error": last_error, "latency_ms": _ms(t0)})
        return {"success": False, "provider": pretty, "model": candidates[0][1], "tried": tried,
                "latency_ms": tried[-1]["latency_ms"] if tried else 0,
                "error": last_error or "All candidate models failed to connect."}

    # ======================================================================= #
    # 2. Core generation with failover
    # ======================================================================= #
    @classmethod
    def generate_text_ex(
        cls,
        prompt: str,
        system_instruction: Optional[str] = None,
        max_tokens: int = 4000,
        temperature: float = 0.2,
        retries: int = 2,
        *,
        json_mode: bool = False,
        timeout: Optional[float] = None,
        deadline: float = 90.0,
        cache_ttl: float = 0.0,
    ) -> LLMResult:
        """Full-fidelity generate: returns LLMResult (never raises)."""
        t_start = time.perf_counter()
        res = LLMResult()
        try:
            cfg = get_settings()
            provider = cls._norm_provider(cfg.active_provider)
            if not provider:
                res.error = f"Unsupported provider: {cfg.active_provider}"
                return res
            res.provider = provider
            candidates = cls._candidates(cfg, provider)
        except ProviderError as exc:
            res.error = str(exc)
            return res
        except Exception as exc:
            res.error = f"Configuration error: {_redact(exc)}"
            return res

        max_tokens = max(16, int(max_tokens))
        # v1 used a flat 20s read timeout, which truncates long (3-4k token) JSON generations.
        per_call = timeout or min(60.0, 15.0 + max_tokens / 150.0)
        attempts_per_model = max(1, retries)

        cache_key = ""
        if cache_ttl > 0:
            cache_key = hashlib.sha256(
                json.dumps([provider, candidates[0][1], system_instruction, prompt, max_tokens, temperature, json_mode]).encode()
            ).hexdigest()
            hit = cls._cache.get(cache_key)
            if hit is not None:
                return LLMResult(text=hit.text, ok=True, provider=hit.provider, model=hit.model,
                                 finish_reason=hit.finish_reason, cached=True, latency_ms=_ms(t_start))

        deadline_at = time.monotonic() + deadline
        # honour configured concurrency cap
        cap = getattr(cfg, "max_concurrency", 16)
        if isinstance(cap, int) and cap != getattr(cls, "_cap", 16) and cap > 0:
            cls._semaphore, cls._cap = threading.BoundedSemaphore(cap), cap
        if not cls._semaphore.acquire(timeout=max(0.1, min(10.0, deadline))):
            res.error = "Gateway saturated: too many concurrent LLM requests."
            return res
        try:
            live = [c for c in candidates if cls._breaker.allow(c[0])]
            if not live:  # everything is cooling down: half-open the one that reopens first
                live = [min(candidates, key=lambda c: cls._breaker.reopen_at(c[0]))]

            last_error = "No attempt made"
            for key, model in live:
                use_extras = (provider, model) not in cls._no_extras
                attempt = 0
                while attempt < attempts_per_model:
                    remaining = deadline_at - time.monotonic()
                    if remaining <= 1.0:
                        res.error = f"Deadline exceeded. Last error: {last_error}"
                        return res
                    res.attempts += 1
                    try:
                        text, finish = cls._invoke(cfg, provider, model, prompt, system_instruction, max_tokens,
                                                   temperature, json_mode, use_extras, min(per_call, remaining))
                        if not (text or "").strip():
                            raise ProviderError(f"Empty response (finish={finish})", skip_model=True, penalize=False)
                    except ProviderError as exc:
                        last_error = f"[{model}] {exc}"
                        if exc.fatal:
                            res.error, res.model = last_error, model
                            return res
                        if exc.status == 400 and use_extras and (json_mode or provider == "google"):
                            # model/endpoint rejected JSON-mode or thinking config: retry plain, remember it
                            cls._no_extras.add((provider, model))
                            use_extras = False
                            logger.info("LLMGateway: %s rejected optional config; retrying without it", model)
                            continue
                        if exc.status == 429:
                            ra = exc.retry_after
                            if ra is not None and ra <= 2.0 and attempt + 1 < attempts_per_model:
                                time.sleep(ra + random.random() * 0.2)
                                attempt += 1
                                continue
                            wait = min(ra if ra is not None else 10.0, 60.0) + random.random()
                            if (key, model) == live[-1] and wait + 5.0 < deadline_at - time.monotonic():
                                # nothing left to fail over to: a rate limit clears by itself, so wait it out
                                logger.info("LLMGateway: %s rate limited; waiting %.0fs", model, wait)
                                time.sleep(wait)
                                continue
                            cls._breaker.failure(key, cooldown=min(ra or 30.0, 300.0))
                            logger.warning("LLMGateway: %s rate limited; failing over", model)
                            break
                        if exc.skip_model:
                            if exc.penalize:
                                cls._breaker.failure(key, cooldown=exc.cooldown)
                            break
                        if exc.retryable:
                            attempt += 1
                            if attempt < attempts_per_model:
                                time.sleep(min(4.0, 0.4 * 2 ** attempt) * (0.5 + random.random()))
                                continue
                            cls._breaker.failure(key)
                            break
                        break  # non-retryable 4xx: next model
                    except Exception as exc:  # defensive: adapter bug / unexpected library error
                        last_error = f"[{model}] {type(exc).__name__}: {_redact(exc)}"
                        logger.exception("LLMGateway unexpected error")
                        break
                    else:
                        cls._breaker.success(key)
                        res.text, res.ok, res.model, res.finish_reason = text, True, model, finish
                        res.latency_ms = _ms(t_start)
                        if cache_key:
                            cls._cache.set(cache_key, res, cache_ttl)
                        return res
            res.error = last_error
            return res
        finally:
            cls._semaphore.release()
            res.latency_ms = res.latency_ms or _ms(t_start)

    @classmethod
    def generate_text(
        cls,
        prompt: str,
        system_instruction: Optional[str] = None,
        max_tokens: int = 4000,
        temperature: float = 0.2,
        retries: int = 2,
    ) -> Optional[str]:
        """Backward-compatible: returns text or None (details are logged)."""
        r = cls.generate_text_ex(prompt, system_instruction, max_tokens, temperature, retries)
        if not r.ok:
            logger.warning("LLMGateway.generate_text failed: %s", r.error)
        return r.text if r.ok else None

    # ======================================================================= #
    # 3. JSON healing
    # ======================================================================= #
    @staticmethod
    def _scan_json(s: str) -> Optional[Tuple[str, Optional[Tuple[bool, str, list, int]]]]:
        """String-aware scan for the first JSON value. Returns (candidate, None) if balanced,
        or (tail, (in_string, closers, comma_cut_points, start)) if truncated."""
        start = next((i for i, ch in enumerate(s) if ch in "{["), -1)
        if start < 0:
            return None
        stack: List[str] = []
        in_str = esc = False
        cuts: List[Tuple[int, str]] = []
        for i in range(start, len(s)):
            c = s[i]
            if in_str:
                if esc:
                    esc = False
                elif c == "\\":
                    esc = True
                elif c == '"':
                    in_str = False
                continue
            if c == '"':
                in_str = True
            elif c in "{[":
                stack.append("}" if c == "{" else "]")
            elif c in "}]":
                if stack and stack[-1] == c:
                    stack.pop()
                    if not stack:
                        return s[start:i + 1], None
            elif c == ",":
                cuts.append((i, "".join(reversed(stack))))
        return s[start:], (in_str, "".join(reversed(stack)), cuts, start)

    @staticmethod
    def _try_loads(candidate: str) -> Any:
        fixes: List[Callable[[str], str]] = [
            lambda t: t,
            lambda t: re.sub(r",\s*([}\]])", r"\1", t),
            lambda t: re.sub(r",\s*([}\]])", r"\1",
                             t.replace("\u201c", '"').replace("\u201d", '"').replace("\u2018", "'").replace("\u2019", "'")),
            lambda t: re.sub(r"\bNone\b", "null", re.sub(r"\bTrue\b", "true", re.sub(r"\bFalse\b", "false",
                             re.sub(r",\s*([}\]])", r"\1", t)))),
        ]
        for fx in fixes:
            try:
                return json.loads(fx(candidate), strict=False)  # strict=False: tolerate raw newlines in strings
            except Exception:
                continue
        return None

    @classmethod
    def _clean_and_repair_json(cls, text: str) -> Optional[Union[Dict[str, Any], List[Any]]]:
        """Parse LLM output: fences, prose around JSON, trailing commas, smart quotes,
        Python literals, raw newlines, and TRUNCATED output (auto-closes open structures)."""
        if not text or not isinstance(text, str):
            return None
        s = text.strip().lstrip("\ufeff")
        fence = re.search(r"```(?:json|JSON)?\s*([\s\S]*?)```", s)
        if fence:
            s = fence.group(1).strip()
        else:
            s = re.sub(r"^```(?:json|JSON)?", "", s).strip()

        direct = cls._try_loads(s)
        if isinstance(direct, (dict, list)):
            return direct

        scanned = cls._scan_json(s)
        if not scanned:
            return None
        tail, trunc = scanned
        if trunc is None:
            out = cls._try_loads(tail)
            return out if isinstance(out, (dict, list)) else None

        in_str, closers, cuts, start = trunc
        attempts = [tail + ('"' if in_str else "") + closers]
        attempts += [s[start:idx] + cl for idx, cl in reversed(cuts[-60:])]
        for cand in attempts:
            out = cls._try_loads(cand)
            if isinstance(out, (dict, list)) and out:
                return out
        return None

    @staticmethod
    def _validate_json(parsed: Optional[Dict[str, Any]], required_keys: Optional[List[str]],
                       validator: Optional[Callable[[Dict[str, Any]], List[str]]]) -> List[str]:
        if not isinstance(parsed, dict):
            return ["output was not a valid JSON object"]
        problems = [f"missing or empty key '{k}'" for k in (required_keys or [])
                    if k not in parsed or parsed[k] in (None, "", [], {})]
        if validator:
            try:
                problems += list(validator(parsed) or [])
            except Exception as exc:
                problems.append(f"validator error: {exc}")
        return problems

    @classmethod
    def generate_json(
        cls,
        prompt: str,
        system_instruction: Optional[str] = None,
        max_tokens: int = 4000,
        *,
        required_keys: Optional[List[str]] = None,
        validator: Optional[Callable[[Dict[str, Any]], List[str]]] = None,
        repair_attempts: int = 1,
        cache_ttl: float = 0.0,
        temperature: float = 0.1,
    ) -> Optional[Dict[str, Any]]:
        """Strict-JSON generation with native JSON mode, tolerant parsing and one auto-repair round."""
        sys_prompt = (
            (system_instruction or "")
            + "\n\nCRITICAL INSTRUCTION: Return ONLY one strictly valid JSON object adhering to the schema. "
              "No markdown, no backticks, no commentary outside the JSON. Never invent facts that are not in the input; "
              "use empty strings/arrays for unknown values."
        ).strip()

        res = cls.generate_text_ex(prompt, sys_prompt, max_tokens, temperature, json_mode=True, cache_ttl=cache_ttl)
        if not res.ok:
            logger.warning("generate_json: provider failure: %s", res.error)
            return None

        def parse(r: LLMResult) -> Optional[Dict[str, Any]]:
            p = cls._clean_and_repair_json(r.text or "")
            if isinstance(p, list) and p and isinstance(p[0], dict):
                return {"items": p}
            return p if isinstance(p, dict) else None

        best = parse(res)
        problems = cls._validate_json(best, required_keys, validator)
        truncated = res.finish_reason in cls._TRUNCATED
        if truncated:
            problems.append("output was truncated (hit the token limit); be more concise")

        for _ in range(max(0, repair_attempts)):
            if not problems:
                break
            repair_prompt = (
                f"Your previous reply had these problems: {'; '.join(problems)}.\n\n"
                f"ORIGINAL TASK:\n{prompt[:12000]}\n\nPREVIOUS REPLY:\n{(res.text or '')[:6000]}\n\n"
                "Return the complete corrected JSON object only."
            )
            res2 = cls.generate_text_ex(repair_prompt, sys_prompt,
                                        min(8192, int(max_tokens * 1.5)) if truncated else max_tokens,
                                        0.0, json_mode=True, cache_ttl=cache_ttl)
            if not res2.ok:
                break
            cand = parse(res2)
            cand_problems = cls._validate_json(cand, required_keys, validator)
            if cand is not None and (best is None or len(cand_problems) <= len(problems)):
                best, problems, res, truncated = cand, cand_problems, res2, res2.finish_reason in cls._TRUNCATED
        return best


__all__ = ["LLMGateway", "LLMResult", "ProviderError"]
