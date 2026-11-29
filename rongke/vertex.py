# -*- coding: utf-8 -*-
"""Google Cloud Vertex AI / Gemini 原生 REST 适配器（纯标准库，零第三方依赖）。

为什么需要这层（而不是复用 OpenAI `/chat/completions`）：
  1. Vertex AI 的 OpenAI 兼容端点（`.../endpoints/openapi`）只认 GCP OAuth2
     Access Token，不认 Google Cloud Console 签发的 API Key（`AIza...`）。
  2. 用 Google Cloud API Key 直连 Vertex AI（Express Mode 或项目/区域端点），
     走的是 Gemini 原生 REST 协议（`:generateContent` / `:streamGenerateContent?alt=sse`）
     和 `x-goog-api-key` 请求头。
  3. Gemini 2.5/3/4 思考模型在多轮工具调用时要求原样回传 `thoughtSignature`，
     且 `thought: true` 分片必须与正文隔离进 `reasoning`，不能混进 `content`。
"""
from __future__ import annotations

import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

from .config import Provider


def is_google_gemini_base(base_url: str) -> bool:
    """判断 `base_url` 是否指向 Google Vertex AI / Gemini 原生 REST 端点。

    带 `/endpoints/openapi`（Vertex OpenAI 兼容网关）或 `/openai`（AI Studio
    OpenAI 兼容网关）的 URL 继续走原 OpenAI `/chat/completions` 通路。
    """
    s = str(base_url or "").strip()
    if not s:
        return False
    try:
        u = urllib.parse.urlsplit(s)
    except ValueError:
        return False
    host = (u.hostname or "").lower()
    path = (u.path or "").lower()
    if (host == "aiplatform.googleapis.com"
            or host.endswith("-aiplatform.googleapis.com")
            or host.endswith(".aiplatform.googleapis.com")):
        return "/endpoints/openapi" not in path
    if host == "generativelanguage.googleapis.com":
        return "/openai" not in path
    return False


def _strip_google_prefix(model: str) -> str:
    m = str(model or "").strip()
    if m.startswith("google/"):
        return m[len("google/"):]
    return m


def resolve_generate_url(base_url: str, model: str, stream: bool = False) -> str:
    """把 `base_url` + `model` 组装成 `:generateContent` 或 `:streamGenerateContent?alt=sse`。"""
    s = str(base_url or "").strip()
    u = urllib.parse.urlsplit(s)
    path = (u.path or "").rstrip("/")
    method = "streamGenerateContent" if stream else "generateContent"

    if path.endswith(":generateContent") or path.endswith(":streamGenerateContent"):
        final_path = path.rsplit(":", 1)[0] + f":{method}"
    else:
        raw_m = str(model or "").strip()
        model_id = _strip_google_prefix(raw_m)
        host = (u.hostname or "").lower()
        if raw_m.startswith("publishers/") and "/publishers/" not in path:
            base_part = path or "/v1"
            final_path = f"{base_part}/{raw_m}:{method}"
        elif raw_m.startswith("models/") and not path.endswith("/models"):
            base_part = path or "/v1"
            final_path = f"{base_part}/{raw_m}:{method}"
        elif "aiplatform.googleapis.com" in host:
            if path in ("", "/"):
                final_path = f"/v1/publishers/google/models/{model_id}:{method}"
            elif path in ("/v1", "/v1beta1"):
                final_path = f"{path}/publishers/google/models/{model_id}:{method}"
            elif re.search(r"/publishers/[^/]+$", path):
                final_path = f"{path}/models/{model_id}:{method}"
            elif path.endswith("/models"):
                final_path = f"{path}/{model_id}:{method}"
            elif "/projects/" in path and "/locations/" in path and "/publishers/" not in path:
                final_path = f"{path}/publishers/google/models/{model_id}:{method}"
            else:
                final_path = f"{path}/models/{model_id}:{method}"
        else:
            if path in ("", "/"):
                final_path = f"/v1beta/models/{model_id}:{method}"
            elif path.endswith("/models"):
                final_path = f"{path}/{model_id}:{method}"
            else:
                final_path = f"{path}/models/{model_id}:{method}"

    query = "alt=sse" if stream else ""
    return urllib.parse.urlunsplit((u.scheme, u.netloc, final_path, query, ""))


def auth_headers(api_key: str) -> dict[str, str]:
    """根据凭据形态选择鉴权头：OAuth2 Token 用 Bearer，API Key 用 x-goog-api-key。"""
    k = str(api_key or "").strip()
    if k.startswith("ya29."):
        return {"Authorization": f"Bearer {k}"}
    return {"x-goog-api-key": k}


def _clean_json_schema(obj: Any, *, is_root: bool = False) -> Any:
    if isinstance(obj, list):
        return [_clean_json_schema(x) for x in obj]
    if not isinstance(obj, dict):
        return obj
    out: dict[str, Any] = {}
    for k, v in obj.items():
        if k in ("$schema", "$id"):
            continue
        out[k] = _clean_json_schema(v)
    if is_root:
        if "type" not in out:
            out["type"] = "object"
        if out.get("type") == "object" and "properties" not in out:
            out["properties"] = {}
    return out


def to_gemini_tools(tools: list[dict] | None) -> list[dict] | None:
    """把 OpenAI tools schema 列表转成 Gemini `functionDeclarations`。"""
    if not tools:
        return None
    decls: list[dict] = []
    for t in tools:
        if not isinstance(t, dict):
            continue
        fn = t.get("function") if t.get("type") == "function" else t
        if not isinstance(fn, dict) or not fn.get("name"):
            continue
        params = _clean_json_schema(
            fn.get("parameters") or {"type": "object", "properties": {}, "required": []},
            is_root=True,
        )
        decls.append({
            "name": str(fn["name"]),
            "description": str(fn.get("description") or fn["name"]),
            "parametersJsonSchema": params,
        })
    return [{"functionDeclarations": decls}] if decls else None


def _text_from_content(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for item in content:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict) and item.get("type") == "text":
                parts.append(str(item.get("text") or ""))
        return "\n".join(p for p in parts if p)
    return "" if content is None else str(content)


def _extract_thought_signature(tc: dict) -> str:
    sig = str(tc.get("thought_signature") or "").strip()
    if sig:
        return sig
    extra = tc.get("extra_content")
    if isinstance(extra, dict):
        g = extra.get("google")
        if isinstance(g, dict):
            return str(g.get("thought_signature") or "").strip()
    return ""


def _parse_tool_args(raw_args: Any) -> dict:
    if isinstance(raw_args, dict):
        return raw_args
    s = str(raw_args or "").strip()
    if not s:
        return {}
    try:
        parsed = json.loads(s)
        return parsed if isinstance(parsed, dict) else {"value": parsed}
    except Exception:
        return {"_raw": s}


def to_gemini_messages(messages: list[dict]) -> tuple[dict | None, list[dict]]:
    """把 OpenAI messages 转成 `(systemInstruction, contents)`，并合并相邻同角色轮次。"""
    sys_parts: list[dict] = []
    contents: list[dict] = []
    tcid_to_name: dict[str, str] = {}

    def _append_turn(role: str, parts: list[dict]) -> None:
        if not parts:
            return
        if contents and contents[-1]["role"] == role:
            contents[-1]["parts"].extend(parts)
        else:
            contents.append({"role": role, "parts": list(parts)})

    for m in messages:
        if not isinstance(m, dict):
            continue
        role = str(m.get("role") or "").strip().lower()
        if role in ("system", "developer"):
            txt = _text_from_content(m.get("content"))
            if txt:
                sys_parts.append({"text": txt})
            continue

        if role == "user":
            txt = _text_from_content(m.get("content"))
            _append_turn("user", [{"text": txt}])
            continue

        if role == "assistant":
            parts: list[dict] = []
            txt = _text_from_content(m.get("content"))
            if txt:
                parts.append({"text": txt})
            for tc in (m.get("tool_calls") or []):
                if not isinstance(tc, dict):
                    continue
                fn = tc.get("function") or {}
                name = str(fn.get("name") or "").strip()
                if not name:
                    continue
                tcid = str(tc.get("id") or "").strip()
                if tcid:
                    tcid_to_name[tcid] = name
                part: dict[str, Any] = {
                    "functionCall": {
                        "name": name,
                        "args": _parse_tool_args(fn.get("arguments")),
                    }
                }
                sig = _extract_thought_signature(tc)
                if sig:
                    part["thoughtSignature"] = sig
                parts.append(part)
            _append_turn("model", parts)
            continue

        if role == "tool":
            tcid = str(m.get("tool_call_id") or "").strip()
            name = tcid_to_name.get(tcid) or str(m.get("name") or "tool").strip() or "tool"
            obs = _text_from_content(m.get("content"))
            _append_turn("user", [{
                "functionResponse": {
                    "name": name,
                    "response": {"result": obs},
                }
            }])

    sys_inst = {"parts": sys_parts} if sys_parts else None
    return sys_inst, contents


def thinking_config_for(model: str, effort: str, send_effort: bool) -> dict | None:
    """按模型代际映射 `reasoning_effort` → `thinkingConfig`。"""
    if not send_effort or not str(effort or "").strip():
        return None
    eff = str(effort).strip().lower()
    ml = _strip_google_prefix(model).lower()
    if "gemini-1." in ml or ("gemini-2.0" in ml and "thinking" not in ml):
        return None
    if "gemini-2.5" in ml:
        budgets = {"low": 1024, "medium": 8192, "high": 24576}
        return {"thinkingBudget": budgets.get(eff, 8192), "includeThoughts": True}
    levels = {"minimal": "MINIMAL", "low": "LOW", "medium": "MEDIUM", "high": "HIGH"}
    return {"thinkingLevel": levels.get(eff, "MEDIUM"), "includeThoughts": True}


def build_generate_payload(
    messages: list[dict],
    tools: list[dict] | None,
    *,
    model: str,
    temperature: float,
    max_tokens: int,
    reasoning_effort: str,
    send_reasoning_effort: bool,
) -> dict[str, Any]:
    """构建 Vertex AI / Gemini `:generateContent` 请求体。"""
    sys_inst, contents = to_gemini_messages(messages)
    gen_cfg: dict[str, Any] = {
        "temperature": float(temperature),
        "maxOutputTokens": int(max_tokens),
    }
    tcfg = thinking_config_for(model, reasoning_effort, send_reasoning_effort)
    if tcfg is not None:
        gen_cfg["thinkingConfig"] = tcfg

    payload: dict[str, Any] = {
        "contents": contents,
        "generationConfig": gen_cfg,
    }
    if sys_inst is not None:
        payload["systemInstruction"] = sys_inst
    gtools = to_gemini_tools(tools)
    if gtools is not None:
        payload["tools"] = gtools
        payload["toolConfig"] = {"functionCallingConfig": {"mode": "AUTO"}}
    return payload


def aggregate_vertex_sse(raw: bytes) -> dict:
    """把 `:streamGenerateContent?alt=sse` 的 SSE 载荷聚合成与单次响应同形的字典。"""
    text_parts: list[str] = []
    thought_parts: list[str] = []
    fn_parts: list[dict] = []
    finish_reason = ""
    usage_meta: dict = {}
    model_version = ""

    text = raw.decode("utf-8", errors="replace")
    for line in text.splitlines():
        if not line.startswith("data:"):
            continue
        payload = line[5:].strip()
        if not payload or payload == "[DONE]":
            continue
        try:
            obj = json.loads(payload)
        except Exception:
            continue
        if not isinstance(obj, dict):
            continue
        if obj.get("modelVersion"):
            model_version = str(obj["modelVersion"])
        um = obj.get("usageMetadata")
        if isinstance(um, dict) and um:
            usage_meta = um
        cands = obj.get("candidates") or []
        if not cands:
            continue
        ch = cands[0] or {}
        if ch.get("finishReason"):
            finish_reason = str(ch["finishReason"])
        content = ch.get("content") or {}
        for p in (content.get("parts") or []):
            if not isinstance(p, dict):
                continue
            if "text" in p:
                t = str(p.get("text") or "")
                if not t:
                    continue
                if p.get("thought") is True:
                    thought_parts.append(t)
                else:
                    text_parts.append(t)
            elif "functionCall" in p:
                fn_parts.append(p)

    merged_parts: list[dict] = []
    if thought_parts:
        merged_parts.append({"text": "".join(thought_parts), "thought": True})
    if text_parts:
        merged_parts.append({"text": "".join(text_parts)})
    merged_parts.extend(fn_parts)

    return {
        "candidates": [{
            "index": 0,
            "content": {"role": "model", "parts": merged_parts},
            "finishReason": finish_reason,
        }],
        "usageMetadata": usage_meta,
        "modelVersion": model_version,
    }


def _map_finish_reason(raw_reason: str, has_tools: bool) -> str:
    r = str(raw_reason or "").strip().upper()
    if has_tools and r in ("", "STOP"):
        return "tool_calls"
    mapping = {
        "STOP": "stop",
        "MAX_TOKENS": "length",
        "SAFETY": "content_filter",
        "RECITATION": "content_filter",
    }
    return mapping.get(r, r.lower() if r else "")


def parse_generate_response(data: dict) -> tuple[dict, dict[str, int], str, str, str]:
    """解析 `:generateContent` 响应为 `(msg, usage_dict, reasoning, finish_reason, model_version)`。"""
    from .llm import LLMError

    if isinstance(data, dict) and data.get("error") and not data.get("candidates"):
        raise LLMError(f"Vertex AI 返回错误：{json.dumps(data['error'], ensure_ascii=False)[:400]}")

    cands = (data or {}).get("candidates") or []
    if not cands:
        prompt_fb = (data or {}).get("promptFeedback")
        if prompt_fb:
            raise LLMError(f"请求被安全或前置策略拦截：{json.dumps(prompt_fb, ensure_ascii=False)[:400]}")
        raise LLMError(f"Vertex AI 返回缺少 candidates：{json.dumps(data, ensure_ascii=False)[:400]}")

    cand = cands[0] or {}
    parts = ((cand.get("content") or {}).get("parts")) or []

    content_chunks: list[str] = []
    thought_chunks: list[str] = []
    tool_calls: list[dict] = []

    for idx, p in enumerate(parts):
        if not isinstance(p, dict):
            continue
        if "text" in p:
            t = str(p.get("text") or "")
            if p.get("thought") is True:
                if t:
                    thought_chunks.append(t)
            else:
                if t:
                    content_chunks.append(t)
        elif "functionCall" in p:
            fc = p.get("functionCall") or {}
            name = str(fc.get("name") or "").strip()
            args = fc.get("args")
            args_str = json.dumps(args if isinstance(args, dict) else {}, ensure_ascii=False)
            tcid = str(fc.get("id") or f"call_{idx}_{name}")
            tc: dict[str, Any] = {
                "id": tcid,
                "type": "function",
                "function": {"name": name, "arguments": args_str},
            }
            sig = str(p.get("thoughtSignature") or "").strip()
            if sig:
                tc["extra_content"] = {"google": {"thought_signature": sig}}
            tool_calls.append(tc)

    content_str = "".join(content_chunks) if content_chunks else None
    msg: dict[str, Any] = {"role": "assistant"}
    if content_str is not None:
        msg["content"] = content_str
    if tool_calls:
        msg["tool_calls"] = tool_calls

    reasoning = "".join(thought_chunks).strip()
    um = (data or {}).get("usageMetadata") or {}
    usage_dict = {
        "input_tokens": int(um.get("promptTokenCount") or 0),
        "output_tokens": int(um.get("candidatesTokenCount") or 0),
        "reasoning_tokens": int(um.get("thoughtsTokenCount") or 0),
        "cache_read": int(um.get("cachedContentTokenCount") or 0),
        "cache_write": 0,
    }
    finish_reason = _map_finish_reason(str(cand.get("finishReason") or ""), bool(tool_calls))
    model_version = str((data or {}).get("modelVersion") or "")
    return msg, usage_dict, reasoning, finish_reason, model_version


def vertex_chat(
    provider: Provider,
    messages: list[dict],
    tools: list[dict] | None = None,
    *,
    temperature: float = 0.3,
    timeout: int = 240,
    max_retries: int = 3,
    meta: dict | None = None,
):
    """通过 Google Cloud Vertex AI / Gemini 原生 REST 接口完成一轮对话。"""
    from .llm import ContextOverflow, LLMError, Usage, looks_like_overflow

    if not provider.ready:
        raise LLMError(f"LLM 未就绪：{provider.diagnose()}")

    stream = bool(provider.stream_required)
    url = resolve_generate_url(provider.base_url, provider.model, stream=stream)
    payload = build_generate_payload(
        messages,
        tools,
        model=provider.model,
        temperature=temperature,
        max_tokens=provider.max_tokens,
        reasoning_effort=provider.reasoning_effort,
        send_reasoning_effort=provider.send_reasoning_effort,
    )
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    headers = {
        "Content-Type": "application/json",
        "Accept": "text/event-stream" if stream else "application/json",
        "User-Agent": provider.user_agent or "Rongke/0.0.1 (research agent)",
        **auth_headers(provider.api_key),
    }

    last_err = ""
    t0 = time.time()
    attempts = 0
    data: dict = {}
    for attempt in range(1, max_retries + 1):
        attempts = attempt
        req = urllib.request.Request(url, data=body, headers=headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                ctype = str(resp.headers.get("Content-Type") or "")
                blob = resp.read()
            if "text/event-stream" in ctype.lower():
                data = aggregate_vertex_sse(blob)
            else:
                data = json.loads(blob.decode("utf-8"))
            break
        except urllib.error.HTTPError as e:
            detail = e.read().decode("utf-8", errors="replace")[:600]
            last_err = f"HTTP {e.code}: {detail}"
            if e.code not in (408, 409, 429) and e.code < 500:
                if looks_like_overflow(e.code, detail):
                    raise ContextOverflow(
                        f"上下文溢出 —— HTTP {e.code}: {detail}",
                        body=detail, code=e.code) from e
                if e.code == 402:
                    raise LLMError(
                        "Google Cloud / Gemini API 额度或预付余额不足（HTTP 402）—— "
                        "请前往 https://ai.studio/projects 检查项目账单与预付额度。"
                        f"上游：{detail}"
                    ) from e
                if e.code in (401, 403):
                    raise LLMError(
                        f"Google Cloud Vertex AI 鉴权失败（HTTP {e.code}）—— "
                        "请确认 API Key 有效、已在 Google Cloud 启用 Vertex AI API，"
                        f"且请求端点与区域匹配。上游：{detail}"
                    ) from e
                if (e.code == 400 and provider.send_reasoning_effort
                        and any(k in detail.lower() for k in ("thinking", "thinkingconfig", "thinkinglevel", "thinkingbudget"))):
                    raise LLMError(
                        f"Vertex AI 拒绝了思考配置（HTTP 400：{detail}）—— "
                        "请在「设置」页关掉「发送推理档位」，"
                        "或将 config.json 的 provider.send_reasoning_effort 设为 false"
                    ) from e
                raise LLMError(f"LLM 调用失败 —— {last_err}") from e
        except Exception as e:
            last_err = f"{type(e).__name__}: {e}"
        if attempt < max_retries:
            time.sleep(min(2 ** attempt, 20))
    else:
        raise LLMError(f"LLM 调用失败（重试 {max_retries} 次）—— {last_err}")

    latency_ms = round((time.time() - t0) * 1000, 3)
    msg, udict, reasoning, finish_reason, response_model = parse_generate_response(data)
    usage = Usage(**udict)

    if meta is not None:
        meta["finish_reason"] = finish_reason
        meta["latency_ms"] = latency_ms
        meta["attempts"] = attempts
        meta["request_model"] = provider.model
        meta["response_model"] = response_model or provider.model
        meta["cache_ratio"] = usage.cache_ratio

    return msg, usage, reasoning
