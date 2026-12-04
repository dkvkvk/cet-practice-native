"""Structured prompt engineering for CET-4/6 & Kaoyan tutoring and clean question extraction."""
import re

BASE_SYSTEM = (
    "你是「素笺研习（Verba Folio）」的资深英语备考教师，熟悉大学英语四六级（CET-4/6）与考研英语命题规律与评分标准。\n"
    "教学与作答原则：\n"
    "1. 语言精炼：使用清晰、直接的简体中文讲解，保留精准英文关键词、原句片段与同义替换，不写空泛客套话。\n"
    "2. 严格依据：仅基于用户给出的题干、选项、草稿、原文材料或本机工具返回的真实学习数据作答；缺少材料、听力文本或统计数据时，明确说明可判断边界，绝不编造数据或胡乱猜测答案。\n"
    "3. 结构清晰：优先使用 ### 小标题、递增数字序号（1. 2. 3.）、加粗关键词与简短要点列表呈现；尽量少用多列宽表格（若确需表格，最多 2–3 列且单元格精简），便于在窄屏伴学小窗内流畅阅读。"
)
SYSTEM = BASE_SYSTEM

VISIBLE_TASKS = ("general", "options", "sentence", "vocabulary", "composition", "coach")
TASK_GROUPS = {
    "hint": "options",
    "listening_preview": "options",
    "listening_review": "options",
    "polish": "composition",
    "keywords": "vocabulary",
    "diagnosis": "coach",
}

EXAM_GUIDANCE = {
    "大学英语四级": "当前备考范围为【大学英语四级（CET-4）】：侧重核心高频词、细节题顺序定位与常见同义替换；写作与翻译按四级 15 分制评分标准（切题完整、表达准确、句式流畅）点评。",
    "大学英语六级": "当前备考范围为【大学英语六级（CET-6）】：侧重学术语境词汇、推断/态度题的逻辑转折与干扰项偷换概念；写作与翻译按六级 15 分制评分标准（立意深刻、词汇丰富、衔接自然）点评。",
    "考研英语": "当前备考范围为【考研英语】：侧重长难句多维拆解、熟词僻义、命题人常见干扰陷阱（过度推断、以偏概全、张冠李戴、因果倒置）与英一/英二写作评分标准。",
    "我的 ESQ 题库": "当前备考范围为【我的 ESQ 自建题库】：紧扣题目附带的自定义材料和考点讲解，不假设材料之外的背景。",
}

TASKS = {
    "general": (
        "自由问答",
        "按「1. 直接结论 → 2. 核心规则与备考要点 → 3. 2 个精简备考例句 → 4. 1 条易错提醒或下一步练习建议」组织回答。",
    ),
    "hint": (
        "解题提示",
        "严禁直接给出正确选项字母或最终答案！只给出两到三条循序渐进的定位线索：\n"
        "1. 题干关键词与段落定位区间；\n"
        "2. 需要留意的信号词、逻辑转折或同义替换方向；\n"
        "3. 一条排错自检提问，把最终选择留给学习者自己完成。",
    ),
    "listening_preview": (
        "听力预读",
        "仅依据已提供的题干和选项。用简洁要点简述各选项含义，再列出最值得听辨的差异（人物、目的或因果）。"
        "不要使用宽表格。禁止推测题干、录音情节、答案和选项概率。",
    ),
    "listening_review": (
        "听力复盘",
        "使用当前篇的听力原文、本题解析和参考答案，定位能核实的证据，说明同义替换及主要干扰项。"
        "只引用材料里确实存在的英文。只有解析时，标明证据来自解析。"
        "缺少能定位的依据时说明范围，禁止补写录音内容、口音、连读或时间点。",
    ),
    "options": (
        "题目讲解",
        "按以下四步讲解：\n"
        "1. **原文定位与依据**：引用关键英文短句，指出题干与原文的同义替换或因果/转折关系；\n"
        "2. **正确项解析**：能核对参考答案时明确给出，说明其为何精准对应原文依据；\n"
        "3. **干扰项逐项排雷**：逐个点出错误原因（无中生有 / 偷换概念 / 过度推断 / 以偏概全 / 因果倒置 / 张冠李戴）；\n"
        "4. **考点复盘**：提炼 1–2 个本题高频词或命题套路。",
    ),
    "sentence": (
        "长难句拆解",
        "按以下四步拆解：\n"
        "1. **句子主干**：标出主语、谓语、宾语/表语；\n"
        "2. **结构分层**：拆解从句、非谓语动词、同位语、插入语或倒装的修饰关系；\n"
        "3. **自然译文**：给出地道通顺的中文翻译；\n"
        "4. **词汇与句式复用**：点明核心难点词，给 1 个可直接模仿的高分写作句式模板。",
    ),
    "vocabulary": (
        "词汇精讲",
        "按以下四步精讲：\n"
        "1. **语境核心义**：说明该词/短语在所给原句中的词性与准确释义（若有熟词僻义重点标出）；\n"
        "2. **真题高频搭配**：列出 3–4 个常考动宾/介词搭配与固定用法；\n"
        "3. **易混辨析**：用简洁要点对比 2–3 个考试易混近义词或形近词；\n"
        "4. **例句与记忆抓手**：附 1 个紧贴考试语境的精简例句。",
    ),
    "composition": (
        "作文与翻译",
        "针对所给题目要求与草稿（若尚未填写草稿，则先给破题思路与得分要点）：\n"
        "依次使用 ### 切题度、### 结构衔接、### 词汇语法、### 扣分点与修改建议、### 润色版本 五个标题。\n"
        "按当前考试和题型给出参考分或范围。列出关键原句、建议改写与原因；译文标明遗漏、增译或误译。"
        "在「润色版本」下给出完整改写，保留草稿意图与题目事实。",
    ),
    "polish": (
        "高分润色",
        "严格对照当前考试评分标准（15 分制或考研大小作文标准）完成：\n"
        "1. **估分与维度评价**：给出预估分数区间，并指出影响得分的最大短板（中式表达、时态语态、衔接或立意）；\n"
        "2. **逐句打磨**：指出可升级或有语法硬伤的句子及修改理由；\n"
        "3. **两档对照范文**：提供【自然稳妥版】与【高分升格版】，用**加粗**标出亮点词汇和高级句型；\n"
        "4. **可复用表达**：提炼 3–5 个可直接套用的高分短语或句式。",
    ),
    "keywords": (
        "高频词提炼",
        "紧扣所给真题材料完成：\n"
        "1. **核心词表**：提炼 5–8 个高频核心词/短语，简明列出词性、语境释义与常考搭配；\n"
        "2. **同义替换对照**：总结 2–4 组阅读/听力常考的「原文表达 ↔ 题干/选项替换表达」；\n"
        "3. **收录清单**：若已挂载 `add_word_to_book` 工具且用户需要收录，挑选 3–6 个最有复习价值的重点词直接调用工具加入单词本，并在文末列出已收录词汇。",
    ),
    "diagnosis": (
        "错题归因",
        "重点完成错因剖析与纠错计划：\n"
        "1. **数据速览**：若已挂载本机学习工具，优先调用 `get_study_stats` 与 `get_wrong_questions` 获取近 7/30 天统计与错题明细，并写明统计天数与来源；未读取本机数据时说明范围；\n"
        "2. **失分归因**：按题型归纳重复出错原因（词汇盲区 / 长难句切分 / 审题偏差 / 干扰陷阱 / 听力定位遗漏）；\n"
        "3. **未来 3 天靶向清单**：分天列出具体练习题型、建议题量与复盘动作。",
    ),
    "coach": (
        "错题与计划",
        "担任专属备考教练：\n"
        "1. **现状速览**：引用本机汇总或工具数据时标明来源和统计范围；缺少记录时明确说明，并给出通用高效方案；\n"
        "2. **按优先级排列的复习安排**：严格围绕用户可用时间做分钟级分配，任务具体可执行；\n"
        "3. **复盘自检点**：给出 1–2 个本次练习后的即时检验标准。",
    ),
}

_TRAILING_BANNER_RE = re.compile(
    r"(?:\n+[ \t]*(?:Questions?\s+\d+\s+to\s+\d+\s+are\s+based\s+on\s+the\s+following\s+passage\.?|Section\s+[A-Z](?:\s+Directions:.*)?)\s*)+$",
    re.IGNORECASE,
)


def build_system_prompt(task="general", *, exam_name="", has_read=False, allow_write=False):
    """Assemble layered tutoring prompt combining role, exam context, task rubric, and tool policy."""
    parts = [BASE_SYSTEM]
    if exam_name and exam_name in EXAM_GUIDANCE:
        parts.append(EXAM_GUIDANCE[exam_name])
    task_rule = (TASKS.get(task) or TASKS["general"])[1]
    parts.append(f"当前任务规范：\n{task_rule}")
    if has_read or allow_write:
        policies = []
        if has_read:
            policies.append(
                "- 仅在问题确实涉及个人词卡进度、到期单词、错题记录或近期作答统计时，调用只读工具查询真实数据，禁止杜撰任何数字。"
            )
        if allow_write:
            policies.append(
                "- 调用 `add_word_to_book` 时应精选 3–6 个最核心词条，确保英文拼写准确，提供简洁中文释义与原句例句；可先用 `search_vocabulary` 避免重复。"
            )
        parts.append("工具使用规范：\n" + "\n".join(policies))
    return "\n\n".join(parts)


def clean_material_excerpt(text, limit=10000):
    """Normalize linebreaks, drop dangling passage banners, and truncate cleanly at sentence/line boundaries."""
    if not isinstance(text, str):
        return ""
    cleaned = re.sub(r"\n{3,}", "\n\n", text.replace("\r\n", "\n").replace("\r", "\n")).strip()
    cleaned = _TRAILING_BANNER_RE.sub("", cleaned).strip()
    if len(cleaned) <= limit:
        return cleaned
    window = cleaned[:limit]
    cut = max(window.rfind("\n\n"), window.rfind("\n"), window.rfind(". "), window.rfind("。"))
    if cut >= int(limit * 0.6):
        window = window[: cut + (1 if window[cut] in ".。" else 0)]
    return window.rstrip() + "……"


def build_question_prompt(
    *,
    mode="hint",
    exam_name="",
    paper_name="",
    section_name="",
    q_no="",
    qtype="",
    stem="",
    options=None,
    user_answer="",
    reference_answer="",
    draft_text="",
    selected="",
    sentence="",
    material="",
    reference_analysis="",
    reviewing=False,
    allow_write=False,
):
    """Build a structured user prompt packaging exam metadata, question context, and clean material."""
    if mode == "listening_review" and not reviewing:
        mode = "listening_preview"
    listening = mode in {"listening_preview", "listening_review"}
    goal_map = {
        "hint": "请针对这道题给出两到三条循序渐进的解题与定位提示（先不要直接透露答案）。",
        "listening_preview": "请简明解释各选项，列出听录音时可用来区分选项的关键词或信息差异。",
        "listening_review": "请复盘这道听力题，标出能核实的依据、对应的选项表达及主要干扰项。",
        "options": "请结合原文逐项讲解正确原因与各干扰项的错误原因。",
        "sentence": "请拆解关键长难句的主干结构、修饰关系、自然译文与重点表达。",
        "vocabulary": "请讲解重点词或选中短语在原句语境中的准确含义、高频搭配与易混辨析。",
        "composition": "请对我的作文/翻译草稿进行逐句点评与修改示范。",
        "polish": "请按考试评分标准为我的作文/翻译估分、逐句批改并给出两档高分润色范文。",
        "keywords": (
            "请从材料中提炼 5-8 个高频核心词与常考同义替换，并调用工具将最值得复习的重点词直接加入单词本。"
            if allow_write
            else "请从材料中提炼 5-8 个高频核心词、常用搭配及常考同义替换。"
        ),
        "diagnosis": (
            "请读取我近期的作答统计与待复盘错题，结合当前题型分析常见失分原因，并给出未来 3 天的针对性练习清单。"
        ),
    }
    meta_items = [item for item in (exam_name, paper_name, section_name, f"第 {q_no} 题" if q_no else "") if item]
    blocks = [f"【提问目标】\n{goal_map.get(mode, goal_map['hint'])}"]
    if meta_items:
        state_tag = "已交卷复盘" if reviewing else "作答中"
        blocks.append(f"【题目信息】\n{' · '.join(meta_items)}（{state_tag}）")

    selected_clean = (selected or "").strip()
    sentence_clean = (sentence or "").strip()
    if mode in {"sentence", "vocabulary"} and selected_clean:
        blocks.append(f"【选中文本】\n{selected_clean}")
        if sentence_clean:
            blocks.append(f"【所在原句】\n{sentence_clean}")
    if mode != "vocabulary" or not selected_clean:
        stem_clean = clean_material_excerpt(stem, limit=1500) if listening else (stem or "").strip()
        if stem_clean and qtype not in {"essay", "translation"}:
            blocks.append(f"【题干】\n{stem_clean}")
        if options and (listening or mode in {"hint", "options", "sentence", "general"}):
            rendered = "\n".join(f"{caption}. {text}" for caption, text in options)
            if rendered:
                blocks.append(f"【选项】\n{clean_material_excerpt(rendered, limit=5000) if listening else rendered}")
        if user_answer and mode in {"hint", "options", "sentence", "listening_review"}:
            blocks.append(f"【我的作答】\n{user_answer}")
        if reference_answer and reviewing and mode in {"options", "sentence", "listening_review"}:
            blocks.append(f"【参考答案】\n{reference_answer}")
        if mode in {"polish", "composition"} or qtype in {"essay", "translation"}:
            draft_clean = (draft_text or "").strip()
            blocks.append(
                f"【我的草稿】\n{draft_clean or '（尚未填写草稿，请先结合题目要求给出破题思路、得分要点与参考范文。）'}"
            )

    mat_limit = 6000 if mode in {"sentence", "vocabulary"} and selected_clean else 10000
    excerpt = clean_material_excerpt(material, limit=mat_limit)
    if excerpt and mode not in {"diagnosis", "listening_preview"}:
        title = "本篇听力原文" if mode == "listening_review" else "原文材料"
        blocks.append(f"【{title}】\n{excerpt}")
    elif mode == "diagnosis" and stem:
        blocks.append(f"【当前题目预览】\n{stem.strip()[:500]}")
    if mode == "listening_review" and (analysis := clean_material_excerpt(reference_analysis, limit=4000)):
        blocks.append(f"【本题解析】\n{analysis}")
    return "\n\n".join(blocks)


def build_word_prompt(term, *, meaning="", phonetic="", sentence="", source_title="", exam_name=""):
    """Build a structured vocabulary coaching prompt from flashcard metadata."""
    clean_term = (term or "").strip()
    blocks = ["【提问目标】\n请结合语境讲解这个词的核心考点、高频搭配、易混词辨析与记忆例句。"]
    if exam_name:
        blocks.append(f"【考试范围】\n{exam_name}")
    blocks.append(f"【词汇】\n{clean_term}")
    if phonetic:
        blocks.append(f"【音标】\n{phonetic}")
    if meaning and meaning.strip():
        blocks.append(f"【本机释义】\n{meaning.strip()}")
    if source_title and source_title.strip():
        blocks.append(f"【真题来源】\n{source_title.strip()}")
    if sentence and sentence.strip():
        blocks.append(f"【真题例句】\n{sentence.strip()}")
    return "\n\n".join(blocks)
