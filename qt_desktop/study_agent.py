"""A bounded tool-using coach over an approved, read-only study snapshot."""
import json

from assistant_client import MAX_REPLY, ServiceError, content_text
from runtime import Cancelled


TOOLS = {
    "review_stats": ("近期作答", "读取当前考试近 7 天各题型的可判分题数、正确数和待复盘错题数。"),
    "word_stats": ("词卡进度", "读取本机词卡总数和当前到期数量。"),
}


async def coach_reply(request, body, snapshot, report, stop):
    available = {name: TOOLS[name] for name in snapshot if name in TOOLS}
    if not available:
        return await request(body)

    def describe(names):
        if stop.is_set():
            raise Cancelled()
        if report:
            report("、".join(available[name][0] for name in names))

    async def with_summary(names):
        describe(names)
        facts = json.dumps({available[name][0]: snapshot[name] for name in names}, ensure_ascii=False)
        messages = [*body["messages"], {"role": "user", "content": f"我允许用于这次复习建议的本机汇总：\n{facts}"}]
        return await request({**body, "messages": messages})

    tools = [{"type": "function", "function": {"name": name, "description": description,
              "parameters": {"type": "object", "properties": {}, "additionalProperties": False}}}
             for name, (_, description) in available.items()]
    try:
        selection = await request({**body, "stream": False, "tools": tools}, True)
    except ServiceError as error:
        if error.status not in (400, 422, 501):
            raise
        return await with_summary(available)

    calls = selection.get("tool_calls")
    if not calls:
        text = content_text(selection.get("content")).strip()[:MAX_REPLY]
        if not text:
            raise RuntimeError("复习教练没有收到可显示的回复。")
        return text
    if not isinstance(calls, list) or len(calls) > len(available):
        raise RuntimeError("模型请求的学习工具超出允许范围。")

    checked = []
    results = []
    used = set()
    ids = set()
    for call in calls:
        try:
            name, call_id = call["function"]["name"], call["id"]
            arguments = json.loads(call["function"]["arguments"])
            if (call["type"] != "function" or not isinstance(name, str) or name not in available or name in used
                    or not isinstance(call_id, str) or not 0 < len(call_id) <= 160 or call_id in ids or arguments != {}):
                raise ValueError()
        except (KeyError, TypeError, ValueError) as error:
            raise RuntimeError("模型请求了无法读取的学习数据，请重试。") from error
        checked.append({"id": call_id, "type": "function", "function": {"name": name, "arguments": "{}"}})
        results.append({"role": "tool", "tool_call_id": call_id,
                        "content": json.dumps(snapshot[name], ensure_ascii=False)})
        used.add(name)
        ids.add(call_id)

    assistant = {"role": "assistant", "content": content_text(selection.get("content")) or None, "tool_calls": checked}
    messages = [*body["messages"], assistant, *results]
    names = [item["function"]["name"] for item in checked]
    describe(names)
    try:
        return await request({**body, "messages": messages, "tools": tools, "tool_choice": "none"})
    except ServiceError as error:
        if error.status not in (400, 422, 501):
            raise
        return await with_summary(names)
