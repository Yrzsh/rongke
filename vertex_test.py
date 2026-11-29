# -*- coding: utf-8 -*-
"""Google Cloud Vertex AI / Gemini 原生 REST 接入回归测试。"""
from __future__ import annotations

import io
import json
import os
import sys
import tempfile
import urllib.error
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from rongke.config import Config, Provider  # noqa: E402
from rongke.llm import ContextOverflow, LLM, LLMError  # noqa: E402
from rongke.vertex import (  # noqa: E402
    aggregate_vertex_sse,
    is_google_gemini_base,
    resolve_generate_url,
    thinking_config_for,
)
from rongke.web.server import Manager  # noqa: E402

FAILS: list[str] = []
N = 0


def check(name: str, cond: bool, detail: str = "") -> None:
    global N
    N += 1
    if cond:
        print(f"[PASS] {name}")
    else:
        FAILS.append(f"{name}: {detail}")
        print(f"[FAIL] {name} :: {detail}")


# 1. Endpoint detection
check("detect.vertex-express",
      is_google_gemini_base("https://aiplatform.googleapis.com/v1/publishers/google") is True)
check("detect.vertex-short",
      is_google_gemini_base("https://aiplatform.googleapis.com/v1") is True)
check("detect.vertex-regional",
      is_google_gemini_base("https://us-central1-aiplatform.googleapis.com/v1/projects/p1/locations/us-central1/publishers/google") is True)
check("detect.aistudio-native",
      is_google_gemini_base("https://generativelanguage.googleapis.com/v1beta") is True)
check("detect.vertex-openapi-excluded",
      is_google_gemini_base("https://aiplatform.googleapis.com/v1/projects/p1/locations/global/endpoints/openapi") is False)
check("detect.aistudio-openai-excluded",
      is_google_gemini_base("https://generativelanguage.googleapis.com/v1beta/openai") is False)
check("detect.openai-excluded",
      is_google_gemini_base("https://api.openai.com/v1") is False)

# 2. URL resolution
check("url.express-nonstream",
      resolve_generate_url("https://aiplatform.googleapis.com/v1/publishers/google", "gemini-2.5-flash", False)
      == "https://aiplatform.googleapis.com/v1/publishers/google/models/gemini-2.5-flash:generateContent")
check("url.express-stream-prefix-strip",
      resolve_generate_url("https://aiplatform.googleapis.com/v1", "google/gemini-2.5-flash", True)
      == "https://aiplatform.googleapis.com/v1/publishers/google/models/gemini-2.5-flash:streamGenerateContent?alt=sse")
check("url.project-location-adds-publisher",
      resolve_generate_url("https://us-central1-aiplatform.googleapis.com/v1/projects/my-p/locations/us-central1", "gemini-2.5-pro", False)
      == "https://us-central1-aiplatform.googleapis.com/v1/projects/my-p/locations/us-central1/publishers/google/models/gemini-2.5-pro:generateContent")
check("url.explicit-generateContent-switches-to-stream",
      resolve_generate_url("https://aiplatform.googleapis.com/v1/publishers/google/models/gemini-2.5-flash:generateContent?key=old", "gemini-2.5-flash", True)
      == "https://aiplatform.googleapis.com/v1/publishers/google/models/gemini-2.5-flash:streamGenerateContent?alt=sse")

# 3. thinkingConfig mapping
check("thinking.2.5-uses-budget",
      thinking_config_for("gemini-2.5-flash", "medium", True) == {"thinkingBudget": 8192, "includeThoughts": True})
check("thinking.3-uses-level",
      thinking_config_for("gemini-3-pro-preview", "high", True) == {"thinkingLevel": "HIGH", "includeThoughts": True})
check("thinking.2.0-omitted",
      thinking_config_for("gemini-2.0-flash", "medium", True) is None)
check("thinking.disabled-omitted",
      thinking_config_for("gemini-2.5-flash", "medium", False) is None)


class _FakeResp:
    def __init__(self, raw: bytes, ctype: str = "application/json"):
        self.headers = {"Content-Type": ctype}
        self._raw = raw

    def read(self):
        return self._raw

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


# 4. Multi-turn function calling + thoughtSignature preservation + thought isolation
calls: list[dict] = []


def _fake_vertex_turns(req, timeout=0):
    body = json.loads(req.data.decode("utf-8"))
    hdrs = {k.lower(): v for k, v in req.header_items()}
    calls.append({"url": req.full_url, "headers": hdrs, "body": body})
    if len(calls) == 1:
        resp = {
            "modelVersion": "gemini-2.5-flash-001",
            "candidates": [{
                "index": 0,
                "finishReason": "STOP",
                "content": {
                    "role": "model",
                    "parts": [
                        {"text": "先查一下文献库。", "thought": True},
                        {
                            "functionCall": {"name": "kb_search", "args": {"query": "CRISPR"}},
                            "thoughtSignature": "SIG_ABC_123",
                        },
                    ],
                },
            }],
            "usageMetadata": {
                "promptTokenCount": 120,
                "cachedContentTokenCount": 40,
                "candidatesTokenCount": 18,
                "thoughtsTokenCount": 10,
            },
        }
        return _FakeResp(json.dumps(resp).encode("utf-8"))
    resp2 = {
        "modelVersion": "gemini-2.5-flash-001",
        "candidates": [{
            "index": 0,
            "finishReason": "STOP",
            "content": {
                "role": "model",
                "parts": [{"text": "已查到 3 篇文献。"}],
            },
        }],
        "usageMetadata": {"promptTokenCount": 200, "candidatesTokenCount": 12},
    }
    return _FakeResp(json.dumps(resp2).encode("utf-8"))


tools = [{
    "type": "function",
    "function": {
        "name": "kb_search",
        "description": "Search knowledge base",
        "parameters": {
            "$schema": "https://json-schema.org/draft/2020-12/schema",
            "type": "object",
            "properties": {"query": {"type": "string"}},
            "required": ["query"],
            "additionalProperties": False,
        },
    },
}]

with mock.patch.dict(os.environ, {"GOOGLE_CLOUD_API_KEY": "AIzaTestKey123"}), \
     mock.patch("urllib.request.urlopen", side_effect=_fake_vertex_turns):
    p = Provider(
        name="vertex",
        base_url="https://aiplatform.googleapis.com/v1/publishers/google",
        model="gemini-2.5-flash",
        api_key_env="GOOGLE_CLOUD_API_KEY",
        reasoning_effort="medium",
        send_reasoning_effort=True,
        max_tokens=8192,
        stream_required=False,
    )
    llm = LLM(p)
    msgs = [
        {"role": "system", "content": "你是科研助手"},
        {"role": "user", "content": "查一下 CRISPR"},
    ]
    meta1: dict = {}
    msg1, u1, r1 = llm.chat(msgs, tools=tools, meta=meta1)

    check("chat1.uses-x-goog-api-key",
          calls[0]["headers"].get("x-goog-api-key") == "AIzaTestKey123"
          and "authorization" not in calls[0]["headers"],
          repr(calls[0]["headers"]))
    check("chat1.systemInstruction-extracted",
          calls[0]["body"].get("systemInstruction") == {"parts": [{"text": "你是科研助手"}]}
          and all(c["role"] != "system" for c in calls[0]["body"]["contents"]))
    fdecl = calls[0]["body"]["tools"][0]["functionDeclarations"][0]
    check("chat1.tool-uses-parametersJsonSchema-without-$schema",
          "$schema" not in fdecl["parametersJsonSchema"]
          and fdecl["parametersJsonSchema"].get("additionalProperties") is False,
          repr(fdecl))
    check("chat1.thought-isolated-from-content",
          r1 == "先查一下文献库。" and msg1.get("content") is None,
          f"r1={r1!r} msg1={msg1!r}")
    check("chat1.usage-mapped",
          u1.input_tokens == 120 and u1.cache_read == 40
          and u1.output_tokens == 18 and u1.reasoning_tokens == 10,
          repr(u1))
    check("chat1.meta-populated",
          meta1.get("finish_reason") == "tool_calls"
          and meta1.get("response_model") == "gemini-2.5-flash-001",
          repr(meta1))

    msgs.append(msg1)
    msgs.append({"role": "tool", "tool_call_id": msg1["tool_calls"][0]["id"], "content": "3 hits"})
    msgs.append({"role": "user", "content": "总结结果"})
    msg2, u2, _ = llm.chat(msgs, tools=tools)

    sent_c2 = calls[1]["body"]["contents"]
    check("chat2.thoughtSignature-echoed",
          sent_c2[1]["role"] == "model"
          and sent_c2[1]["parts"][0].get("thoughtSignature") == "SIG_ABC_123",
          repr(sent_c2[1]))
    check("chat2.adjacent-user-turns-merged",
          len(sent_c2) == 3 and sent_c2[2]["role"] == "user"
          and len(sent_c2[2]["parts"]) == 2
          and "functionResponse" in sent_c2[2]["parts"][0]
          and sent_c2[2]["parts"][1] == {"text": "总结结果"},
          repr(sent_c2))
    check("chat2.final-answer", msg2.get("content") == "已查到 3 篇文献。", repr(msg2))

# 5. SSE streaming aggregation
sse_blob = "".join([
    "data: " + json.dumps({"modelVersion": "gemini-2.5-flash", "candidates": [{"content": {"parts": [{"text": "思考1", "thought": True}]}}]}) + "\n\n",
    "data: " + json.dumps({"candidates": [{"content": {"parts": [{"text": "答案A"}]}}]}) + "\n\n",
    "data: " + json.dumps({
        "candidates": [{"content": {"parts": [{"text": "B"}]}, "finishReason": "STOP"}],
        "usageMetadata": {"promptTokenCount": 10, "candidatesTokenCount": 5, "thoughtsTokenCount": 3},
    }) + "\n\n",
]).encode("utf-8")

with mock.patch.dict(os.environ, {"GOOGLE_CLOUD_API_KEY": "AIzaStream"}), \
     mock.patch("urllib.request.urlopen", side_effect=lambda req, timeout=0: _FakeResp(sse_blob, "text/event-stream")):
    ps = Provider(
        name="vertex",
        base_url="https://aiplatform.googleapis.com/v1/publishers/google",
        model="gemini-2.5-flash",
        api_key_env="GOOGLE_CLOUD_API_KEY",
        reasoning_effort="medium",
        send_reasoning_effort=True,
        max_tokens=4096,
        stream_required=True,
    )
    ms, us, rs = LLM(ps).chat([{"role": "user", "content": "hi"}])
    check("sse.aggregates-thought-and-text",
          rs == "思考1" and ms.get("content") == "答案AB"
          and us.input_tokens == 10 and us.reasoning_tokens == 3,
          f"ms={ms!r} rs={rs!r} us={us!r}")

# 6. Error handling (403 auth, 400 overflow, 400 thinking)
def _err_resp(code: int, body_obj: dict):
    def _fn(req, timeout=0):
        raise urllib.error.HTTPError(
            req.full_url, code, "Err", {}, io.BytesIO(json.dumps(body_obj).encode("utf-8"))
        )
    return _fn


with mock.patch.dict(os.environ, {"GOOGLE_CLOUD_API_KEY": "AIzaBad"}), \
     mock.patch("urllib.request.urlopen", side_effect=_err_resp(403, {"error": {"message": "API key not valid"}})):
    try:
        LLM(p).chat([{"role": "user", "content": "hi"}])
        check("err.403-actionable", False, "no exception")
    except LLMError as e:
        check("err.403-actionable", "Vertex AI" in str(e) and "403" in str(e), str(e))

with mock.patch.dict(os.environ, {"GOOGLE_CLOUD_API_KEY": "AIzaTestKey123"}), \
     mock.patch("urllib.request.urlopen", side_effect=_err_resp(400, {"error": {"message": "The input token count exceeds the maximum number of tokens allowed"}})):
    try:
        LLM(p).chat([{"role": "user", "content": "hi"}])
        check("err.400-overflow-raises-ContextOverflow", False, "no exception")
    except ContextOverflow as e:
        check("err.400-overflow-raises-ContextOverflow", e.code == 400, repr(e))

# 7. Manager settings_save + secret_save integration
with tempfile.TemporaryDirectory() as td:
    td_path = Path(td)
    home = td_path / "home"
    data = td_path / "data"
    home.mkdir()
    data.mkdir()
    with mock.patch.dict(os.environ, {
        "USERPROFILE": str(home), "HOME": str(home), "RONGKE_DATA": str(data),
    }), mock.patch("rongke.web.server.Rongke",
                   return_value=mock.MagicMock(cfg=Config.load(root=data))):
        mgr = Manager()
        res, err = mgr.settings_save({
            "provider.model": "gemini-2.5-flash",
            "provider.base_url": "https://aiplatform.googleapis.com/v1/publishers/google",
            "provider.api_key_env": "GOOGLE_CLOUD_API_KEY",
            "provider.send_reasoning_effort": True,
            "provider.stream_required": False,
        })
        check("server.settings_save-vertex", err == "" and res is not None, f"err={err}")

        verify_resp = {
            "modelVersion": "gemini-2.5-flash",
            "candidates": [{"index": 0, "finishReason": "STOP",
                            "content": {"role": "model", "parts": [{"text": "可用"}]}}],
            "usageMetadata": {"promptTokenCount": 4, "candidatesTokenCount": 2},
        }
        with mock.patch("urllib.request.urlopen",
                        side_effect=lambda req, timeout=0: _FakeResp(json.dumps(verify_resp).encode("utf-8"))):
            sres, serr = mgr.secret_save({"name": "GOOGLE_CLOUD_API_KEY", "value": "AIzaVerifyKey999"})
        check("server.secret_save-vertex-verifies",
              serr == "" and sres is not None and sres.get("verified") is True
              and sres.get("verify_sample") == "可用",
              f"serr={serr} sres={sres}")


if FAILS:
    print(f"\nFAILED {len(FAILS)}/{N}")
    for f in FAILS:
        print(" -", f)
    sys.exit(1)
print(f"\nOK -- {N}/{N} passed")
