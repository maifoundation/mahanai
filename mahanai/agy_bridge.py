"""Native Antigravity (`agy`) bridge — FastAPI service, OpenAI layer removed.

Run:  python -m mahanai.agy_bridge   (env: AGY_HOST=0.0.0.0, AGY_PORT=3232)
Requires: pip install fastapi uvicorn
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import shutil
import time
from typing import Any, Literal

from fastapi import FastAPI, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

APP_HOST = os.getenv("AGY_HOST", "0.0.0.0")
APP_PORT = int(os.getenv("AGY_PORT", "3232"))

DEFAULT_MODEL = "gemini-helium"
FALLBACK_MODELS = [
    "gemini-4-neon-low", "gemini-4-neon-medium", "gemini-4-neon-high", "gemini-4-neon-xhigh",
    "gemini-4-carbon-low", "gemini-4-carbon-medium", "gemini-4-carbon-high",
    "gemini-helium-low", "gemini-helium-medium", "gemini-helium-high", "gemini-helium-xhigh",
    "gemini-4-hydrogen-low", "gemini-4-hydrogen-medium", "gemini-4-hydrogen-high", "gemini-4-hydrogen-xhigh",
    "gemini-pro-orchestrator-neon", "gemini-pro-orchestrator",
    "claude-opus-5-5-low", "claude-opus-5-5-medium", "claude-opus-5-5-high",
    "claude-sonnet-5-5-low", "claude-sonnet-5-5-medium", "claude-sonnet-5-5-high",
]
EFFORT_ORDER = ["low", "medium", "high", "xhigh", "max"]
ALLOWED_EFFORTS = set(EFFORT_ORDER)
TIER_SUFFIX_RE = re.compile(r"-(low|medium|high|xhigh|max)$", re.IGNORECASE)
ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")

# Desktop-session variables agy may need (e.g. keyring/credential access over SSH).
PASSTHROUGH_ENV = ("SSH_CONNECTION", "XDG_RUNTIME_DIR")

MODELS_TTL_S = 60.0
_models_cache: tuple[float, list[str]] = (0.0, [])

STARTED_AT = time.time()
SESSIONS: dict[str, list[dict[str, str]]] = {}
SESSION_LOCKS: dict[str, asyncio.Lock] = {}
LOCKS_GUARD = asyncio.Lock()

TOOL_PROTOCOL = (
    "Respond ONLY with a single valid JSON object (no markdown fences, no extra text):\n"
    '- For a normal reply: {"type": "message", "content": "..."}\n'
    '- For a tool call:     {"type": "tool_call", "tool": "<name>", "args": { ... }}'
)

app = FastAPI(title="agy-bridge", version="0.3.0")


class ChatRequest(BaseModel):
    session_id: str = "default"
    model: str = DEFAULT_MODEL
    effort: str | None = None
    system_prompt: str = "You are a concise coding agent."
    message: str
    cli_flag: str = Field(default="-p", description="Non-interactive flag for agy")
    timeout_s: int = 60
    max_history_turns: int = 8


class ChatResponse(BaseModel):
    session_id: str
    model: str
    resolved_model: str | None = None
    effort: str = "low"
    type: Literal["message", "tool_call", "raw"]
    content: str | None = None
    tool: str | None = None
    args: dict[str, Any] | None = None


class ToolResultRequest(BaseModel):
    session_id: str = "default"
    tool: str
    result: Any
    model: str = DEFAULT_MODEL
    effort: str | None = None


def normalize_effort(effort: str | None) -> str:
    if not effort:
        return "low"
    val = effort.strip().lower()
    if val not in ALLOWED_EFFORTS:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid reasoning effort {effort!r}. Allowed: {EFFORT_ORDER}",
        )
    return val


def _parse_agy_models(output: str) -> list[str]:
    text = ANSI_RE.sub("", output).strip()
    ids: list[str] = []
    for raw_line in text.splitlines():
        m = re.match(r"^([a-z0-9][a-z0-9._-]*)\s+", raw_line.strip(), re.IGNORECASE)
        if m:
            ids.append(m.group(1))
    return list(dict.fromkeys(ids))


def _agy_env() -> dict[str, str]:
    env = os.environ.copy()
    for k in PASSTHROUGH_ENV:
        if k in os.environ:
            env[k] = os.environ[k]
    return env


async def get_agy_raw_models(force_refresh: bool = False) -> list[str]:
    global _models_cache
    now = time.time()
    cached_at, cached_ids = _models_cache
    if not force_refresh and cached_ids and (now - cached_at) < MODELS_TTL_S:
        return cached_ids

    agy_path = shutil.which("agy")
    if not agy_path:
        return list(FALLBACK_MODELS)

    try:
        proc = await asyncio.create_subprocess_exec(
            agy_path, "models", stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
            env=_agy_env(),
        )
        try:
            stdout_b, _ = await asyncio.wait_for(proc.communicate(), timeout=15)
        except asyncio.TimeoutError:
            proc.kill()
            await proc.communicate()
            raise
        if proc.returncode == 0:
            parsed = _parse_agy_models(stdout_b.decode("utf-8", errors="replace"))
            if parsed:
                _models_cache = (now, parsed)
                return parsed
    except Exception as exc:
        print(f"[agy-bridge] models fetch error: {exc!r}", flush=True)

    return cached_ids or list(FALLBACK_MODELS)


def build_model_variants(raw_models: list[str]) -> tuple[list[str], dict[str, dict[str, str]]]:
    variants: dict[str, dict[str, str]] = {}
    order: list[str] = []
    for slug in raw_models:
        m = TIER_SUFFIX_RE.search(slug)
        base = TIER_SUFFIX_RE.sub("", slug) if m else slug
        tier = m.group(1).lower() if m else "default"
        if base not in variants:
            variants[base] = {}
            order.append(base)
        variants[base][tier] = slug
    return order, variants


async def resolve_model_slug(model_id: str, effort: str | None) -> tuple[str, str, str]:
    eff = normalize_effort(effort)
    raw_models = await get_agy_raw_models()
    _, variants = build_model_variants(raw_models)

    base = TIER_SUFFIX_RE.sub("", model_id)
    tiers = variants.get(base)
    if not tiers:
        return base, model_id, eff

    if eff in tiers:
        return base, tiers[eff], eff

    target_idx = EFFORT_ORDER.index(eff)
    candidates = [(k, v) for k, v in tiers.items() if k != "default"]
    if candidates:
        best_tier, best_slug = min(
            candidates,
            key=lambda kv: (
                abs(EFFORT_ORDER.index(kv[0]) - target_idx) if kv[0] in EFFORT_ORDER else 99,
                EFFORT_ORDER.index(kv[0]) if kv[0] in EFFORT_ORDER else 99,
            ),
        )
        return base, best_slug, best_tier

    return base, tiers.get("default", next(iter(tiers.values()))), "default"


async def get_session_lock(session_id: str) -> asyncio.Lock:
    async with LOCKS_GUARD:
        lock = SESSION_LOCKS.get(session_id)
        if lock is None:
            lock = asyncio.Lock()
            SESSION_LOCKS[session_id] = lock
        return lock


def build_prompt(system_prompt: str, history: list[dict[str, str]], message: str) -> str:
    sections = [f"SYSTEM: {system_prompt}", TOOL_PROTOCOL]
    for turn in history:
        sections.append(f"{turn.get('role', 'user').upper()}: {turn.get('content', '')}")
    sections.append(f"USER: {message}")
    return "\n\n".join(sections)


def parse_envelope(raw: str) -> tuple[Literal["message", "tool_call", "raw"], dict[str, Any]]:
    cleaned = ANSI_RE.sub("", raw).strip()
    if not cleaned:
        return "raw", {"content": ""}
    try:
        data = json.loads(cleaned)
        if isinstance(data, dict):
            kind = data.get("type")
            if kind == "tool_call" and isinstance(data.get("tool"), str):
                args = data.get("args") if isinstance(data.get("args"), dict) else {}
                return "tool_call", {"tool": data["tool"], "args": args}
            if kind == "message":
                return "message", {"content": str(data.get("content", ""))}
    except json.JSONDecodeError:
        pass
    return "raw", {"content": cleaned}


async def run_agy(
    prompt: str,
    model_id: str = DEFAULT_MODEL,
    effort: str | None = None,
    cli_flag: str = "-p",
    timeout_s: int = 60,
):
    agy_path = shutil.which("agy")
    if not agy_path:
        raise HTTPException(status_code=503, detail="agy binary not found in PATH")

    base_model, target_slug, used_effort = await resolve_model_slug(model_id, effort)
    cmd = [agy_path, cli_flag, prompt, "--model", target_slug, "--output-format", "json"]

    if os.getenv("AGY_SKIP_PERMISSIONS", "").lower() in ("1", "true", "yes"):
        cmd.append("--dangerously-skip-permissions")  # opt-in only: auto-approves ALL tool calls

    proc = await asyncio.create_subprocess_exec(
        *cmd, stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE, env=_agy_env()
    )
    try:
        stdout_b, stderr_b = await asyncio.wait_for(proc.communicate(), timeout=timeout_s)
    except asyncio.TimeoutError as exc:
        proc.kill()
        await proc.communicate()
        raise HTTPException(status_code=504, detail="agy timed out") from exc

    if proc.returncode != 0:
        err = stderr_b.decode("utf-8", errors="replace").strip()
        raise HTTPException(status_code=502, detail=f"agy exited with {proc.returncode}: {err}")

    out = stdout_b.decode("utf-8", errors="replace")
    # `--output-format json` wraps the reply: {"status","response","error",...}
    try:
        env = json.loads(out)
        if isinstance(env, dict) and "status" in env:
            if env.get("status") != "SUCCESS":
                raise HTTPException(
                    status_code=502,
                    detail=f"agy ({target_slug}) {env.get('status')}: {env.get('error') or 'no details'}",
                )
            out = str(env.get("response", ""))
    except json.JSONDecodeError:
        pass  # older agy: plain text on stdout
    if not ANSI_RE.sub("", out).strip():
        err = stderr_b.decode("utf-8", errors="replace").strip()
        raise HTTPException(
            status_code=502,
            detail=f"agy ({target_slug}) returned no output."
            + (f" stderr: {err}\n(To allow specific tools, add permissions.allow rules in "
               "~/.gemini/antigravity-cli/settings.json, e.g. command(git). To auto-approve everything "
               "— risky — set AGY_SKIP_PERMISSIONS=1.)" if err else " Check that you are signed in to agy (run `agy` once interactively)."),
        )
    kind, payload = parse_envelope(out)
    return base_model, target_slug, used_effort, kind, payload


def _response(session_id, base_model, target_slug, used_effort, kind, payload) -> ChatResponse:
    return ChatResponse(
        session_id=session_id, model=base_model, resolved_model=target_slug, effort=used_effort,
        type=kind, content=payload.get("content"), tool=payload.get("tool"), args=payload.get("args"),
    )


@app.get("/health")
async def health() -> JSONResponse:
    agy_path = shutil.which("agy")
    raw_models = await get_agy_raw_models()
    models, variants = build_model_variants(raw_models)
    active_locks = sum(1 for lock in SESSION_LOCKS.values() if lock.locked())
    return JSONResponse(
        status_code=200 if agy_path else 503,
        content={
            "status": "ok" if agy_path else "degraded",
            "agy_available": bool(agy_path),
            "uptime_s": round(time.time() - STARTED_AT, 1),
            "sessions": len(SESSIONS),
            "active_locks": active_locks,
            "default_effort": "low",
            "models": models,
            "variants": variants,
        },
    )


def _model_entry(model_id: str, variants: dict[str, dict[str, str]]) -> dict[str, Any]:
    return {
        "id": model_id,
        "object": "model",
        "created": int(STARTED_AT),
        "owned_by": "agy",
        "efforts": sorted(k for k in variants.get(model_id, {}) if k != "default"),
    }


@app.get("/v1/models")
async def list_models(refresh: bool = False) -> dict[str, Any]:
    models, variants = build_model_variants(await get_agy_raw_models(force_refresh=refresh))
    return {"object": "list", "data": [_model_entry(m, variants) for m in models]}


@app.get("/v1/models/{model_id:path}")
async def retrieve_model(model_id: str) -> dict[str, Any]:
    models, variants = build_model_variants(await get_agy_raw_models())
    base = TIER_SUFFIX_RE.sub("", model_id)
    if base not in models:
        raise HTTPException(status_code=404, detail=f"Model {model_id!r} not found")
    return _model_entry(base, variants)


@app.post("/v1/chat", response_model=ChatResponse)
async def chat(req: ChatRequest) -> ChatResponse:
    effort = normalize_effort(req.effort)
    async with await get_session_lock(req.session_id):
        history = SESSIONS.setdefault(req.session_id, [])
        prompt = build_prompt(req.system_prompt, history[-(req.max_history_turns * 2):], req.message)
        base_model, slug, used, kind, payload = await run_agy(
            prompt, model_id=req.model, effort=effort, cli_flag=req.cli_flag, timeout_s=req.timeout_s
        )
        record = payload.get("content") or json.dumps(payload)
        history.extend([{"role": "user", "content": req.message}, {"role": "assistant", "content": record}])
        return _response(req.session_id, base_model, slug, used, kind, payload)


@app.post("/v1/tool-result", response_model=ChatResponse)
async def tool_result(req: ToolResultRequest) -> ChatResponse:
    effort = normalize_effort(req.effort)
    body = req.result if isinstance(req.result, str) else json.dumps(req.result)
    formatted = f"TOOL_RESULT ({req.tool}): {body}"
    async with await get_session_lock(req.session_id):
        history = SESSIONS.setdefault(req.session_id, [])
        prompt = build_prompt("You are a concise coding agent.", history[-16:], formatted)
        base_model, slug, used, kind, payload = await run_agy(prompt, model_id=req.model, effort=effort)
        record = payload.get("content") or json.dumps(payload)
        history.extend([{"role": "user", "content": formatted}, {"role": "assistant", "content": record}])
        return _response(req.session_id, base_model, slug, used, kind, payload)


# ── Embedded use (started lazily by the MahanAI CLI for Gemini models) ─────────

_embedded: dict[str, Any] = {"base": None, "server": None}
_embedded_lock = __import__("threading").Lock()


def _healthy(base: str) -> bool:
    import httpx

    try:
        r = httpx.get(f"{base}/health", timeout=2)
        return r.status_code in (200, 503) and "agy_available" in r.json()
    except Exception:
        return False


def ensure_running() -> str:
    """Start the bridge in-process on 127.0.0.1 (once) and return its base URL.

    Only called when a Gemini model is actually used. Reuses an already-running
    bridge on AGY_PORT; falls back to a free port if that port is taken by
    something else. Raises RuntimeError if `agy` is missing or startup fails.
    """
    import socket
    import threading

    import uvicorn

    with _embedded_lock:
        if _embedded["base"] and _healthy(_embedded["base"]):
            return _embedded["base"]
        if not shutil.which("agy"):
            raise RuntimeError("Antigravity CLI (`agy`) not found in PATH. Install it to use Gemini models.")
        base = f"http://127.0.0.1:{APP_PORT}"
        if _healthy(base):
            _embedded["base"] = base
            return base
        with socket.socket() as sk:
            try:
                sk.bind(("127.0.0.1", APP_PORT))
                port = APP_PORT
            except OSError:
                sk.close()
                with socket.socket() as sk2:
                    sk2.bind(("127.0.0.1", 0))
                    port = sk2.getsockname()[1]
        cfg = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error")
        server = uvicorn.Server(cfg)
        threading.Thread(target=server.run, daemon=True, name="agy-bridge").start()
        base = f"http://127.0.0.1:{port}"
        for _ in range(50):
            if _healthy(base):
                _embedded.update(base=base, server=server)
                return base
            time.sleep(0.1)
        server.should_exit = True
        raise RuntimeError("Antigravity bridge failed to start.")


def chat_sync(message: str, model: str, effort: str | None, session_id: str, timeout_s: int = 300) -> str:
    """Send one turn through the embedded bridge and return display text."""
    import httpx

    base = ensure_running()
    try:
        r = httpx.post(
            f"{base}/v1/chat",
            json={"message": message, "model": model, "effort": effort,
                  "session_id": session_id, "timeout_s": timeout_s},
            timeout=timeout_s + 10,
        )
    except httpx.HTTPError as e:
        raise RuntimeError(f"Antigravity bridge request failed: {e}") from e
    if r.status_code != 200:
        try:
            detail = r.json().get("detail", r.text)
        except Exception:
            detail = r.text
        raise RuntimeError(f"Antigravity error ({r.status_code}): {detail}")
    d = r.json()
    if d["type"] == "tool_call":
        return f"[tool call requested: {d['tool']} {json.dumps(d.get('args') or {})}]"
    return d.get("content") or ""


def main() -> None:
    import uvicorn

    uvicorn.run(app, host=APP_HOST, port=APP_PORT)


if __name__ == "__main__":
    main()
