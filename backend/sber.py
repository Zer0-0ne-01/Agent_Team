"""Direct Sber OAuth and chat. Only sanitized attempt metadata leaves this module."""

import os
import ssl
import time
from functools import lru_cache

import httpx
from gigachat import GigaChat
from gigachat.api.chat import chat_sync
from gigachat.exceptions import ResponseError
from gigachat.models import Chat
from gigachat.settings import AUTH_URL, BASE_URL

from backend.router import Rejection, _retry_after, check_secrets, validate_advice


@lru_cache(maxsize=1)
def clients(credentials, scope, bundle):
    context = ssl.create_default_context()
    if bundle:
        context.load_verify_locations(cafile=bundle)
    auth = GigaChat(
        credentials=credentials,
        scope=scope,
        auth_url=AUTH_URL,
        base_url=BASE_URL,
        ssl_context=context,
        verify_ssl_certs=True,
        max_retries=0,
        timeout=30,
    )
    return auth, httpx.Client(
        base_url=BASE_URL, verify=context, timeout=40, trust_env=False
    )


def request_advice(role, payload, trace, stress, *, retry=True, horizon=None):
    credentials = os.getenv("GIGACHAT_CREDENTIALS", "").strip()
    if not credentials or os.getenv("GIGACHAT_ACCESS_TOKEN"):
        raise ValueError("OAuth credentials required")
    auth, client = clients(
        credentials,
        os.getenv("GIGACHAT_SCOPE", "GIGACHAT_API_PERS"),
        os.getenv("GIGACHAT_CA_BUNDLE_FILE"),
    )
    chat = Chat(
        model=payload["model"],
        messages=payload["messages"],
        max_tokens=payload["max_tokens"],
    )
    for attempt in (1, 2) if retry else (1,):
        event = {
            "role": role,
            "provider": "GigaChat",
            "model": chat.model,
            "attempt": attempt,
            "max_tokens": chat.max_tokens,
            "outcome": "invalid response",
        }
        started = time.monotonic()
        delay = 1
        try:
            # SDK refreshes near expiry. Single-shot SDK transport avoids replay on 401.
            token = auth.get_token().access_token
            result = chat_sync(client, chat=chat, access_token=token)
            event["http"] = 200
            if not result.choices:
                raise Rejection("empty response", "missing_choice", repair=True)
            choice = result.choices[0]
            content = choice.message.content
            if choice.finish_reason != "stop":
                if isinstance(content, str):
                    check_secrets(content, token)
                if choice.finish_reason == "length":
                    raise Rejection("length", "truncated", repair=True)
                if choice.finish_reason == "content_filter":
                    raise Rejection("content filter", "provider_filter")
                raise Rejection("unfinished", "finish_reason")
            advice = validate_advice(content, stress, horizon, token)
            event.update(outcome="validated", json="valid")
            return advice
        except Rejection as error:
            event.update(outcome=error.reason, rule=error.rule)
            if not retry or attempt == 2 or not error.repair:
                break
            # Regenerate from trusted instructions only. Never echo rejected text.
            messages = [dict(m) for m in payload["messages"]]
            messages[0]["content"] += (
                ' Исправь формат ответа. Только JSON {"recommendation":"..."} '
                "с одной короткой русской фразой без чисел, разметки и иностранных слов."
            )
            chat = Chat(model=chat.model, messages=messages, max_tokens=chat.max_tokens)
            continue
        except ResponseError as error:
            code = error.status_code
            event.update(http=code, outcome=f"HTTP {code}")
            if code not in (408, 429) and not 500 <= code < 600:
                break
            delay = _retry_after((error.headers or {}).get("Retry-After")) or 1
            if delay > 10:
                break
        except (httpx.TimeoutException, httpx.ReadError, httpx.WriteError) as error:
            event["outcome"] = type(error).__name__
        except httpx.ConnectError:
            event["outcome"] = "connection or TLS failure"
            break
        finally:
            event["elapsed_ms"] = round((time.monotonic() - started) * 1000)
            if trace is not None:
                trace.append(event)
        if retry and attempt == 1:
            time.sleep(delay)
    raise RuntimeError("GigaChat request failed")
