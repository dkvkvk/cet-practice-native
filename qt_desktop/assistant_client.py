"""OpenAI-compatible endpoint validation, bounded history, and PydanticAI agent dispatch."""
import asyncio
from urllib.parse import urlsplit, urlunsplit

from prompts import SYSTEM, TASKS, build_system_prompt
from runtime import Cancelled
from study_agent import MAX_REPLY, ServiceError, response_error, run_study_agent

MAX_BYTES = 2 * 1024 * 1024


def chat_endpoint(value):
    address = urlsplit(value.strip())
    local = address.hostname in {"localhost", "127.0.0.1", "::1"}
    if (
        not address.hostname
        or address.username
        or address.password
        or address.query
        or address.fragment
        or (address.scheme != "https" and not (address.scheme == "http" and local))
    ):
        raise ValueError("模型服务请使用 HTTPS，或使用本机 Ollama 的 HTTP 地址。")
    if address.port is not None and not 0 < address.port <= 65535:
        raise ValueError("模型服务端口无效。")
    path = address.path.rstrip("/")
    if not path.endswith("/chat/completions"):
        path = (path or "/v1") + "/chat/completions"
    return urlunsplit((address.scheme, address.netloc, path, "", ""))


def api_base_url(value):
    endpoint = chat_endpoint(value)
    return endpoint[: -len("/chat/completions")]


async def interruptible(request, stop):
    task = asyncio.create_task(request)
    try:
        while not task.done():
            if stop.is_set():
                raise Cancelled()
            await asyncio.wait((task,), timeout=0.06)
        if stop.is_set():
            raise Cancelled()
        return task.result()
    finally:
        if not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        elif not task.cancelled():
            task.exception()


def _clip_history_entry(content, limit):
    if len(content) <= limit:
        return content
    note = "\n…（前文过长已节选）"
    keep = max(0, limit - len(note))
    return content[:keep].rstrip() + note


def ask_model(
    base,
    model,
    key,
    messages,
    stop,
    task="general",
    stream=True,
    emit=None,
    probe=False,
    study_tools=None,
    report=None,
    allow_write=False,
    on_tool=None,
    on_words=None,
    exam_name="",
):
    base_url = api_base_url(base)
    if not model or len(model) > 200:
        raise ValueError("请先填写模型名称。")
    if stop.is_set():
        raise Cancelled()
    system = (
        "简短回答 OK，以测试聊天连接。"
        if probe
        else build_system_prompt(
            task,
            exam_name=exam_name,
            has_read=bool(study_tools),
            allow_write=bool(allow_write),
        )
    )
    history = []
    budget = 48000
    newest = messages[-1:]
    for entry in reversed(messages[-13:-1]):
        content = entry["content"]
        if len(content) <= budget:
            budget -= len(content)
            history.append(entry)
        elif budget >= 800:
            history.append({**entry, "content": _clip_history_entry(content, budget)})
            budget = 0
            break
        else:
            break
    if history and history[-1]["role"] == "assistant":
        history.pop()
    outbound = [*reversed(history), *newest]
    request = run_study_agent(
        base_url,
        model,
        key,
        system,
        outbound,
        stop,
        stream=False if probe else stream,
        emit=emit,
        snapshot=None if probe else study_tools,
        allow_write=False if probe else allow_write,
        report=report,
        on_tool=on_tool,
        on_words=on_words,
    )
    return asyncio.run(interruptible(request, stop))
