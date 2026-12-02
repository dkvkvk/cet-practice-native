"""PydanticAI-powered study agent with explicit read/write tools and live execution events."""
from dataclasses import dataclass, field
import json
import re
import time
from typing import Any, Callable

import httpx
from openai import APIConnectionError, APIStatusError, APITimeoutError, AsyncOpenAI
from pydantic_ai import Agent, RunContext, UsageLimits
from pydantic_ai.exceptions import (
    ContentFilterError,
    IncompleteToolCall,
    ModelContextWindowExceededError,
    ModelEmptyResponseError,
    ModelHTTPError,
    OutputTokenLimitExceeded,
    UnexpectedModelBehavior,
    UsageLimitExceeded,
)
from pydantic_ai.messages import (
    FunctionToolCallEvent,
    FunctionToolResultEvent,
    ModelRequest,
    ModelResponse,
    PartDeltaEvent,
    PartStartEvent,
    TextPart,
    TextPartDelta,
    ToolCallPart,
    UserPromptPart,
)
from pydantic_ai.models.openai import OpenAIChatModel
from pydantic_ai.providers.openai import OpenAIProvider

from runtime import Cancelled

MAX_REPLY = 30000

TOOL_LABELS = {
    "get_word_stats": "词卡进度",
    "get_due_words": "到期词卡",
    "get_study_stats": "近期作答",
    "get_wrong_questions": "错题明细",
    "search_vocabulary": "单词本检索",
    "add_word_to_book": "加入单词本",
}


class ServiceError(RuntimeError):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


def response_error(status):
    reason = {
        401: "请检查 API Key。",
        403: "请确认账号有权使用这个模型。",
        404: "请检查接口地址和模型名称。",
        429: "服务限流或额度不足，请稍后重试。",
        400: "请核对模型设置。如果服务不支持流式回复，可在配置中关闭流式。",
        422: "该模型不接受当前请求格式。可以关闭流式后重试。",
    }.get(status, "请检查模型服务状态后重试。")
    return ServiceError(status, f"模型服务返回 HTTP {status}。{reason}")


@dataclass
class StudyDeps:
    snapshot: dict[str, Any] = field(default_factory=dict)
    allow_write: bool = False
    pending_words: list[dict[str, Any]] = field(default_factory=list)
    used_tools: list[str] = field(default_factory=list)
    on_tool_event: Callable[[dict[str, Any]], None] | None = None


def _build_history(messages: list[dict[str, str]]) -> list[ModelRequest | ModelResponse]:
    history: list[ModelRequest | ModelResponse] = []
    for item in messages:
        role = item.get("role")
        content = item.get("content") or ""
        if role == "user":
            history.append(ModelRequest(parts=[UserPromptPart(content=content)]))
        elif role == "assistant":
            history.append(ModelResponse(parts=[TextPart(content=content)]))
    return history


def _record_tool(deps: StudyDeps, name: str) -> str:
    label = TOOL_LABELS.get(name, name)
    if label not in deps.used_tools:
        deps.used_tools.append(label)
    return label


def get_word_stats(ctx: RunContext[StudyDeps]) -> dict[str, Any]:
    """读取本机词卡统计（总数、到期数、已掌握与学习中数量）。"""
    return ctx.deps.snapshot.get("word_stats") or {"词卡总数": 0, "当前到期": 0}


def get_due_words(ctx: RunContext[StudyDeps], limit: int = 10) -> list[dict[str, Any]]:
    """读取当前到期需要复习的单词列表及原题例句。"""
    cap = min(max(1, limit), 20)
    return list((ctx.deps.snapshot.get("due_words") or [])[:cap])


def get_study_stats(ctx: RunContext[StudyDeps], days: int = 7) -> dict[str, Any]:
    """读取近 7 天或近 30 天各题型的可判分题数、正确数、重复错题与待复盘错题数。"""
    key = "review_stats_30d" if days >= 15 else "review_stats"
    stats = ctx.deps.snapshot.get(key) or ctx.deps.snapshot.get("review_stats")
    return stats or {"说明": "尚未准备真题题库或暂无交卷记录。"}


def get_wrong_questions(ctx: RunContext[StudyDeps], section: str = "", limit: int = 10) -> list[dict[str, Any]]:
    """读取待复盘错题列表（按错误次数排序），可按题型英文代码或中文名称筛选。"""
    rows = ctx.deps.snapshot.get("wrong_questions") or []
    if section:
        needle = section.strip().casefold()
        rows = [
            r for r in rows
            if needle in r.get("section", "").casefold() or needle in r.get("section_name", "").casefold()
        ]
    return list(rows[: min(max(1, limit), 25)])


def search_vocabulary(ctx: RunContext[StudyDeps], query: str) -> list[dict[str, Any]]:
    """按英文词头或中文释义检索本机单词本，确认某个词是否已收录。"""
    needle = query.strip().casefold()
    if not needle:
        return []
    vocab = ctx.deps.snapshot.get("vocabulary") or []
    return [
        item for item in vocab
        if needle in item.get("term", "").casefold() or needle in item.get("meaning", "").casefold()
    ][:20]


def add_word_to_book(ctx: RunContext[StudyDeps], term: str, meaning: str, sentence: str = "") -> dict[str, Any]:
    """将值得重点复习的英文单词或短语加入用户的本机单词本。"""
    clean_term = term.strip()
    if not 0 < len(clean_term) <= 160 or not re.search(r"[A-Za-z]", clean_term):
        return {"status": "rejected", "reason": "无效的英文单词或短语。"}
    clean_meaning = meaning.strip()[:1000]
    entry: dict[str, Any] = {"term": clean_term, "meaning": clean_meaning}
    clean_sentence = sentence.strip()[:600]
    if clean_sentence:
        entry["contexts"] = [
            {
                "uid": "ai-assistant",
                "paper_key": "ai-assistant",
                "section": "vocabulary",
                "title": "AI 学习助手例句",
                "sentence": clean_sentence,
            }
        ]
    ctx.deps.pending_words.append(entry)
    vocab = ctx.deps.snapshot.setdefault("vocabulary", [])
    if all(item.get("term", "").casefold() != clean_term.casefold() for item in vocab):
        vocab.append({"term": clean_term, "meaning": clean_meaning, "stage": 0})
    return {"status": "added", "term": clean_term, "meaning": clean_meaning}


READ_TOOLS: tuple[Callable[..., Any], ...] = (
    get_word_stats,
    get_due_words,
    get_study_stats,
    get_wrong_questions,
    search_vocabulary,
)


def _select_tools(has_read: bool, allow_write: bool) -> tuple[list[Callable[..., Any]], set[str]]:
    selected: list[Callable[..., Any]] = []
    if has_read:
        selected.extend(READ_TOOLS)
    if allow_write:
        selected.append(add_word_to_book)
    return selected, {fn.__name__ for fn in selected}


def _format_tool_detail(raw_args: Any) -> str:
    if not raw_args:
        return ""
    if isinstance(raw_args, str):
        try:
            raw_args = json.loads(raw_args)
        except ValueError:
            return raw_args[:60]
    if isinstance(raw_args, dict) and raw_args:
        pairs = [f"{k}={v}" for k, v in raw_args.items() if v not in ("", None)]
        return ", ".join(pairs)[:80]
    return ""


async def _execute_agent(
    agent: Agent[StudyDeps, str],
    allowed_tools: set[str],
    prompt: str,
    history: list[ModelRequest | ModelResponse],
    deps: StudyDeps,
    stream: bool,
    emit: Callable[[str], None],
    stop,
) -> str:
    fragments: list[str] = []
    pending: list[str] = []
    count = 0
    flushed = time.monotonic()

    def push_text(chunk: str):
        nonlocal count, flushed
        if not chunk or count >= MAX_REPLY:
            return
        piece = chunk[: MAX_REPLY - count]
        fragments.append(piece)
        pending.append(piece)
        count += len(piece)
        now = time.monotonic()
        first = count == len(piece)
        if pending and (first or now - flushed >= 0.04 or count >= MAX_REPLY):
            emit("".join(pending))
            pending.clear()
            flushed = now

    async with agent.iter(
        prompt,
        deps=deps,
        message_history=history or None,
        usage_limits=UsageLimits(request_limit=6, tool_calls_limit=12),
    ) as agent_run:
        async for node in agent_run:
            if stop.is_set():
                raise Cancelled()

            if stream and Agent.is_model_request_node(node):
                async with node.stream(agent_run.ctx) as request_stream:
                    async for event in request_stream:
                        if stop.is_set():
                            raise Cancelled()
                        if isinstance(event, PartStartEvent) and isinstance(event.part, TextPart):
                            push_text(event.part.content)
                        elif isinstance(event, PartDeltaEvent) and isinstance(event.delta, TextPartDelta):
                            push_text(event.delta.content_delta)

            elif Agent.is_call_tools_node(node):
                for part in getattr(getattr(node, "model_response", None), "parts", ()):
                    if isinstance(part, ToolCallPart) and part.tool_name not in allowed_tools:
                        raise RuntimeError("模型请求了无法读取的学习数据，请重试。")
                async with node.stream(agent_run.ctx) as handle_stream:
                    async for event in handle_stream:
                        if stop.is_set():
                            raise Cancelled()
                        if isinstance(event, FunctionToolCallEvent):
                            name = event.part.tool_name
                            if name not in allowed_tools:
                                raise RuntimeError("模型请求了无法读取的学习数据，请重试。")
                            label = _record_tool(deps, name)
                            if deps.on_tool_event:
                                deps.on_tool_event(
                                    {
                                        "stage": "call",
                                        "tool": name,
                                        "label": label,
                                        "detail": _format_tool_detail(event.part.args),
                                    }
                                )
                        elif isinstance(event, FunctionToolResultEvent):
                            result_part = getattr(event, "part", None) or getattr(event, "result", None)
                            name = getattr(result_part, "tool_name", "") or ""
                            label = TOOL_LABELS.get(name, name)
                            if deps.on_tool_event:
                                deps.on_tool_event({"stage": "result", "tool": name, "label": label, "detail": ""})

    if pending:
        emit("".join(pending))

    output = ""
    if agent_run.result is not None and isinstance(agent_run.result.output, str):
        output = agent_run.result.output
    streamed = "".join(fragments).strip()
    out_clean = output.strip()
    if not streamed:
        text = out_clean[:MAX_REPLY]
    elif out_clean and len(streamed) < MAX_REPLY and out_clean not in streamed:
        text = f"{streamed}\n\n{out_clean}"[:MAX_REPLY]
    else:
        text = streamed[:MAX_REPLY]
    if not text:
        raise RuntimeError("模型没有返回可显示的文字。")
    return text


def _compact_fallback_summary(snapshot: dict[str, Any]) -> tuple[str, str]:
    summary: dict[str, Any] = {}
    used: list[str] = []
    if snapshot.get("review_stats"):
        summary["近期作答"] = snapshot["review_stats"]
        used.append("近期作答")
    if snapshot.get("word_stats"):
        summary["词卡进度"] = snapshot["word_stats"]
        used.append("词卡进度")
    return json.dumps(summary, ensure_ascii=False), "、".join(used)


async def run_study_agent(
    base_url: str,
    model_name: str,
    api_key: str,
    system_prompt: str,
    messages: list[dict[str, str]],
    stop,
    *,
    stream: bool = True,
    emit: Callable[[str], None] | None = None,
    snapshot: dict[str, Any] | None = None,
    allow_write: bool = False,
    report: Callable[[str], None] | None = None,
    on_tool: Callable[[dict[str, Any]], None] | None = None,
    on_words: Callable[[list[dict[str, Any]]], None] | None = None,
) -> str:
    """Execute one user turn through a PydanticAI Agent over an OpenAI-compatible endpoint."""
    if not messages:
        raise ValueError("消息列表不能为空。")
    emit = emit or (lambda _: None)
    history = _build_history(messages[:-1])
    prompt = messages[-1]["content"]
    has_read = bool(snapshot)
    deps = StudyDeps(snapshot=dict(snapshot or {}), allow_write=allow_write, on_tool_event=on_tool)

    def report_used():
        if report and deps.used_tools:
            report("、".join(deps.used_tools))

    async with httpx.AsyncClient(timeout=httpx.Timeout(90, connect=12), follow_redirects=False) as http_client:
        client = AsyncOpenAI(
            base_url=base_url,
            api_key=api_key or "no-key",
            http_client=http_client,
            max_retries=0,
        )
        provider = OpenAIProvider(openai_client=client)
        model = OpenAIChatModel(model_name, provider=provider)
        selected_tools, allowed = _select_tools(has_read=has_read, allow_write=allow_write)
        agent = Agent(
            model=model,
            deps_type=StudyDeps,
            instructions=system_prompt,
            tools=selected_tools,
            output_type=str,
            retries=0,
        )

        try:
            text = await _execute_agent(agent, allowed, prompt, history, deps, stream, emit, stop)
            report_used()
            if deps.pending_words and on_words:
                on_words(deps.pending_words)
            return text
        except (ModelHTTPError, APIStatusError) as error:
            status = getattr(error, "status_code", 400) or 400
            if allowed and not deps.used_tools and status in (400, 422, 501) and snapshot:
                facts_json, fallback_label = _compact_fallback_summary(snapshot)
                fallback_prompt = f"{prompt}\n\n我允许用于这次回复的本机学习汇总：\n{facts_json}"
                fallback_agent = Agent(
                    model=model,
                    deps_type=StudyDeps,
                    instructions=system_prompt,
                    output_type=str,
                    retries=0,
                )
                try:
                    text = await _execute_agent(
                        fallback_agent, set(), fallback_prompt, history, deps, stream, emit, stop
                    )
                except (ModelHTTPError, APIStatusError) as retry_err:
                    raise response_error(getattr(retry_err, "status_code", 400) or 400) from retry_err
                except (APITimeoutError, httpx.TimeoutException) as retry_err:
                    raise RuntimeError("等待模型回复超时，可以保留原问题重试。") from retry_err
                except (APIConnectionError, httpx.RequestError) as retry_err:
                    raise RuntimeError("无法连接模型服务，请检查地址和网络。") from retry_err
                if report and fallback_label:
                    report(fallback_label)
                return text
            raise response_error(status) from error
        except OutputTokenLimitExceeded as error:
            raise RuntimeError("模型输出达到长度上限，已保留已生成内容（若无内容可尝试换用非推理模型或缩短输入）。") from error
        except ModelContextWindowExceededError as error:
            raise RuntimeError("对话上下文超出模型长度限制，可取消勾选「带上近期对话」或新建对话后重试。") from error
        except ContentFilterError as error:
            raise RuntimeError("模型内容安全过滤中断了本次回复，请调整提问后重试。") from error
        except (ModelEmptyResponseError, IncompleteToolCall, UnexpectedModelBehavior) as error:
            raise RuntimeError("模型未返回有效文本内容，可点击「发送」重试或切换关闭流式。") from error
        except UsageLimitExceeded as error:
            raise RuntimeError("本轮工具调用次数已达上限，请缩小问题范围后重试。") from error
        except (APITimeoutError, httpx.TimeoutException) as error:
            raise RuntimeError("等待模型回复超时，可以保留原问题重试。") from error
        except (APIConnectionError, httpx.RequestError) as error:
            raise RuntimeError("无法连接模型服务，请检查地址和网络。") from error
