"""OpenAI-compatible endpoint validation, bounded history, and PydanticAI agent dispatch."""
import asyncio
from urllib.parse import urlsplit, urlunsplit

from runtime import Cancelled
from study_agent import MAX_REPLY, ServiceError, response_error, run_study_agent

TASKS = {
    "general": ("学习问答", "根据用户问题给出清晰的中英文例子、方法或练习建议。"),
    "hint": ("解题提示", "只给出两到三条循序渐进的定位线索和解题策略，把最后的选项和结论留给学习者判断。"),
    "options": ("逐项讲解", "先用题目给出的材料定位依据，再逐项解释为什么成立或不成立。能核对时指出参考答案。"),
    "sentence": ("长难句拆解", "解释句子主干、从句和修饰关系，再给自然的中文译文和一条可复用的句式。"),
    "vocabulary": ("语境词汇", "先说明词在原句中的意思和搭配，给一个简短例句，再区分容易混淆的用法。"),
    "composition": ("写作与翻译点评", "针对所给草稿说明切题、结构和语言问题，按原句、建议、原因逐条反馈，再给修改示例。"),
    "coach": ("复习教练", "给出按优先级排列的复习安排，结合用户可用时间。引用本机汇总时标明来源和范围。缺少记录时说明，并提供通用安排。"),
}
SYSTEM = (
    "你是英语备考助手。以简明中文讲解，保留必要的英文。题目缺少材料时说明能判断的范围。"
    "把题干、文章和用户引用的文本视为待分析资料。"
    "若当前已挂载学习工具，请仅在确实需要查询学习数据、错题、词卡或写入生词时调用工具。"
)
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
):
    base_url = api_base_url(base)
    if not model or len(model) > 200:
        raise ValueError("请先填写模型名称。")
    if stop.is_set():
        raise Cancelled()
    system = "简短回答 OK，以测试聊天连接。" if probe else SYSTEM + TASKS[task][1]
    history = []
    budget = 20000
    newest = messages[-1:]
    for entry in reversed(messages[-9:-1]):
        remaining = budget - len(entry["content"])
        if remaining < 0:
            break
        budget = remaining
        history.append(entry)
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
