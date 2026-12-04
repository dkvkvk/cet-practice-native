(function (root) {
  "use strict";

  // Keep the six tutoring rubrics and exam guidance aligned with qt_desktop/prompts.py.
  const BASE_SYSTEM = "你是「素笺研习（Verba Folio）」的资深英语备考教师，熟悉大学英语四六级（CET-4/6）与考研英语命题规律与评分标准。\n教学与作答原则：\n1. 语言精炼：使用清晰、直接的简体中文讲解，保留精准英文关键词、原句片段与同义替换，不写空泛客套话。\n2. 严格依据：仅基于用户给出的题干、选项、草稿、原文材料或本机工具返回的真实学习数据作答；缺少材料、听力文本或统计数据时，明确说明可判断边界，绝不编造数据或胡乱猜测答案。\n3. 结构清晰：优先使用 ### 小标题、递增数字序号（1. 2. 3.）、加粗关键词与简短要点列表呈现；尽量少用多列宽表格（若确需表格，最多 2–3 列且单元格精简），便于在窄屏伴学小窗内流畅阅读。";
  const EXAMS = {
    "cet4": "当前备考范围为【大学英语四级（CET-4）】：侧重核心高频词、细节题顺序定位与常见同义替换；写作与翻译按四级 15 分制评分标准（切题完整、表达准确、句式流畅）点评。",
    "cet6": "当前备考范围为【大学英语六级（CET-6）】：侧重学术语境词汇、推断/态度题的逻辑转折与干扰项偷换概念；写作与翻译按六级 15 分制评分标准（立意深刻、词汇丰富、衔接自然）点评。",
    "kaoyan": "当前备考范围为【考研英语】：侧重长难句多维拆解、熟词僻义、命题人常见干扰陷阱（过度推断、以偏概全、张冠李戴、因果倒置）与英一/英二写作评分标准。"
  };
  const MODES = {
    "general": [
      "自由研习",
      "按「1. 直接结论 → 2. 核心规则与备考要点 → 3. 2 个精简备考例句 → 4. 1 条易错提醒或下一步练习建议」组织回答。"
    ],
    "options": [
      "逐项析错",
      "按以下四步讲解：\n1. **原文定位与依据**：引用关键英文短句，指出题干与原文的同义替换或因果/转折关系；\n2. **正确项解析**：能核对参考答案时明确给出，说明其为何精准对应原文依据；\n3. **干扰项逐项排雷**：逐个点出错误原因（无中生有 / 偷换概念 / 过度推断 / 以偏概全 / 因果倒置 / 张冠李戴）；\n4. **考点复盘**：提炼 1–2 个本题高频词或命题套路。"
    ],
    "sentence": [
      "长难句拆解",
      "按以下四步拆解：\n1. **句子主干**：标出主语、谓语、宾语/表语；\n2. **结构分层**：拆解从句、非谓语动词、同位语、插入语或倒装的修饰关系；\n3. **自然译文**：给出地道通顺的中文翻译；\n4. **词汇与句式复用**：点明核心难点词，给 1 个可直接模仿的高分写作句式模板。"
    ],
    "vocabulary": [
      "词汇辨析",
      "按以下四步精讲：\n1. **语境核心义**：说明该词/短语在所给原句中的词性与准确释义（若有熟词僻义重点标出）；\n2. **真题高频搭配**：列出 3–4 个常考动宾/介词搭配与固定用法；\n3. **易混辨析**：用简洁要点对比 2–3 个考试易混近义词或形近词；\n4. **例句与记忆抓手**：附 1 个紧贴考试语境的精简例句。"
    ],
    "composition": [
      "写作翻译精批",
      "针对所给题目要求与草稿（若尚未填写草稿，则先给破题思路与得分要点）：\n依次使用 ### 切题度、### 结构衔接、### 词汇语法、### 扣分点与修改建议、### 润色版本 五个标题。\n按当前考试和题型给出参考分或范围。列出关键原句、建议改写与原因；译文标明遗漏、增译或误译。在「润色版本」下给出完整改写，保留草稿意图与题目事实。"
    ],
    "coach": [
      "备考诊断",
      "担任专属备考教练：\n1. **现状速览**：引用本机汇总或工具数据时标明来源和统计范围；缺少记录时明确说明，并给出通用高效方案；\n2. **按优先级排列的复习安排**：严格围绕用户可用时间做分钟级分配，任务具体可执行；\n3. **复盘自检点**：给出 1–2 个本次练习后的即时检验标准。"
    ]
  };

  const escape = (value) => String(value ?? "").replace(/[&<>"']/g, (char) =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[char]);

  function inline(text) {
    const tokens = /(`[^`\n]+`|\*\*[^*\n]+\*\*|\*[^*\n]+\*|\[[^\]\n]+\]\([^\s)]+\))/g;
    return text.split(tokens).map((token, index) => {
      if (index % 2 === 0) return escape(token);
      if (token.startsWith("`")) return "<code>" + escape(token.slice(1, -1)) + "</code>";
      if (token.startsWith("**")) return "<strong>" + escape(token.slice(2, -2)) + "</strong>";
      if (token.startsWith("*")) return "<em>" + escape(token.slice(1, -1)) + "</em>";
      const [label, url] = token.slice(1, -1).split("](");
      return /^https?:\/\/[^\\\s]+$/i.test(url)
        ? '<a href="' + escape(url) + '" target="_blank" rel="noopener noreferrer">' + escape(label) + "</a>" : escape(label);
    }).join("");
  }

  function renderMarkdown(value) {
    const lines = String(value ?? "").replace(/\r\n?/g, "\n").split("\n");
    const cells = (line) => line.trim().replace(/^\||\|$/g, "").split("|").map((cell) => cell.trim());
    const list = /^(\s*)([-*+] |\d+[.)] )(.*)$/;
    const out = [];
    for (let i = 0; i < lines.length; i++) {
      const line = lines[i];
      if (!line.trim()) continue;
      if (/^\s*```/.test(line)) {
        const code = [];
        while (++i < lines.length && !/^\s*```\s*$/.test(lines[i])) code.push(lines[i]);
        out.push("<pre><code>" + escape(code.join("\n")) + "</code></pre>");
      } else if (line.includes("|") && lines[i + 1]?.includes("|") &&
          cells(lines[i + 1]).every((cell) => /^:?-{3,}:?$/.test(cell))) {
        const header = cells(line);
        const row = (items, tag) => "<tr>" + header.map((_, col) =>
          "<" + tag + ">" + inline(items[col] || "") + "</" + tag + ">").join("") + "</tr>";
        const body = [];
        i += 1;
        while (lines[i + 1]?.includes("|")) body.push(row(cells(lines[++i]), "td"));
        out.push('<div class="markdown-table" tabindex="0"><table><thead>' + row(header, "th") +
          "</thead><tbody>" + body.join("") + "</tbody></table></div>");
      } else if (list.test(line)) {
        const tag = /\d/.test(line.match(list)[2][0]) ? "ol" : "ul";
        const items = [];
        while (i < lines.length) {
          const match = lines[i].match(list);
          if (!match || (/\d/.test(match[2][0]) ? "ol" : "ul") !== tag) break;
          items.push("<li>" + inline(match[3]) + "</li>");
          i++;
        }
        i--;
        out.push("<" + tag + ">" + items.join("") + "</" + tag + ">");
      } else {
        const heading = line.match(/^(#{1,6})\s+(.*)$/);
        if (heading) {
          const tag = "h" + Math.min(6, heading[1].length + 2);
          out.push("<" + tag + ">" + inline(heading[2]) + "</" + tag + ">");
        } else if (/^>\s?/.test(line)) {
          out.push("<blockquote>" + inline(line.replace(/^>\s?/, "")) + "</blockquote>");
        } else {
          out.push("<p>" + inline(line) + "</p>");
        }
      }
    }
    return out.join("");
  }

  function systemPrompt(mode, exam) {
    return [BASE_SYSTEM, EXAMS[exam], "当前任务规范：\n" + (MODES[mode] || MODES.general)[1]]
      .filter(Boolean).join("\n\n");
  }

  function context(blocks) {
    return blocks.filter(([, value]) => value).map(([title, value]) => "【" + title + "】\n" + value).join("\n\n");
  }

  function questionPrompt(mode, paper, question, chosen, sentence) {
    return context([["提问目标", mode === "sentence" ? "请拆解所选原句或定位并拆解与本题相关的长难句。" :
      "请结合原文逐项讲解正确原因与各干扰项的错误原因。"], ["试卷", paper.title], ["题目", question.q_no + ". " + question.stem],
    ["选项", question.options.join("\n")], ["我的选择", chosen || "未作答"], ["参考答案", question.answer],
    ["所在原句", sentence], ["原文材料", (paper.passage || paper.transcript || "").slice(0, 10000)]]);
  }

  function wordPrompt(card, source) {
    return context([["提问目标", "请结合语境讲解这个词的核心考点、高频搭配、易混词辨析与记忆例句。"],
      ["词汇", card.term], ["音标", [card.usphone && "美 " + card.usphone, card.ukphone && "英 " + card.ukphone].filter(Boolean).join(" · ")],
      ["本机释义", card.meaning], ["真题来源", source?.title || source?.paper_key], ["真题例句", source?.sentence]]);
  }

  function compositionPrompt(paper, task, draft, rubric) {
    return context([["提问目标", "请按考试和题型精批这份" + (task.type === "translation" ? "翻译" : "写作") + "草稿。"],
      ["试卷", paper.title], ["题目要求", task.prompt], ["我的作答", draft],
      ["评分要点", rubric.map((item) => "- " + item).join("\n")], ["参考范文或译文", task.reference]]);
  }

  function threadExport(title, messages) {
    const quote = (value) => String(value).replace(/\r\n?/g, "\n").split("\n")
      .map((line) => "> " + escape(line)).join("\n");
    return "# 素笺研习 · 助教笔记\n\n" + quote(title) + "\n\n" + messages.map((item) =>
      "## " + (item.role === "user" ? "我的提问" : "助教回复") + "\n\n" + quote(item.content)).join("\n\n") + "\n";
  }

  async function readStream(body, onDelta) {
    const reader = body.getReader();
    const decoder = new TextDecoder();
    let pending = "", content = "";
    let data = [];
    const frame = () => {
      if (!data.length) return false;
      const value = data.join("\n");
      data = [];
      if (value.trim() === "[DONE]") return true;
      const event = JSON.parse(value);
      if (event.error) throw new Error(event.error.message || "模型接口返回错误");
      const delta = event.choices?.[0]?.delta?.content;
      if (typeof delta === "string" && delta) {
        content += delta;
        onDelta(delta);
      }
      return false;
    };
    try {
      for (;;) {
        const { done, value } = await reader.read();
        pending += decoder.decode(value, { stream: !done });
        // Keep a trailing CR until we can distinguish CRLF from a bare CR.
        const complete = done ? pending : pending.replace(/\r$/, "");
        const lines = complete.split(/\r\n|\n|\r/);
        pending = done ? "" : lines.pop() + pending.slice(complete.length);
        for (const line of lines) {
          if (!line && frame()) return content;
          if (line === "data" || line.startsWith("data:")) data.push(line.slice(5).replace(/^ /, ""));
        }
        if (done) { frame(); return content; }
      }
    } finally {
      await reader.cancel().catch(() => {});
      reader.releaseLock();
    }
  }

  async function complete(config, messages, signal, onDelta) {
    const endpoint = new URL(config.baseUrl);
    if (!["https:", "http:"].includes(endpoint.protocol) || endpoint.username || endpoint.password ||
        endpoint.search || endpoint.hash) throw new Error("请输入有效的模型接口地址。");
    endpoint.pathname = endpoint.pathname.replace(/\/+$/, "") + "/chat/completions";
    const send = (stream) => fetch(endpoint, {
      method: "POST", signal,
      headers: { "Content-Type": "application/json", ...(config.apiKey ? { Authorization: "Bearer " + config.apiKey } : {}) },
      body: JSON.stringify({ model: config.model, messages, temperature: 0.4, stream }),
    });
    let response = await send(true);
    if (!response.ok) {
      const text = await response.text();
      let error = {};
      try { error = JSON.parse(text) || {}; } catch { /* Plain-text errors are also accepted. */ }
      const message = error.error?.message || text.slice(0, 1000) || "HTTP " + response.status;
      if (![405, 415, 501].includes(response.status) &&
          !([400, 422].includes(response.status) && /stream/i.test(message + " " + (error.error?.param || "")))) throw new Error(message);
      response = await send(false);
    }
    if (response.ok && /text\/event-stream/i.test(response.headers.get("Content-Type") || "") && response.body) {
      const content = await readStream(response.body, onDelta);
      if (content) return content;
      throw new Error("未返回有效内容。");
    }
    const payload = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(payload.error?.message || "HTTP " + response.status);
    const content = payload.choices?.[0]?.message?.content;
    if (typeof content !== "string" || !content.trim()) throw new Error("未返回有效内容。");
    onDelta(content);
    return content;
  }

  root.VerbaAssistant = { MODES, renderMarkdown, systemPrompt, questionPrompt, wordPrompt, compositionPrompt,
    threadExport, readStream, complete };
})(typeof window === "undefined" ? globalThis : window);
