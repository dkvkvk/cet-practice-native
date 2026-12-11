// Question prompts, conversation rendering and streaming lifecycle.
(function (root) {
  "use strict";

  function create({ state, allPapers, tools, assistant, experience, escapeHtml, showToast, saveState, navigate, renderPage }) {
    let assistantRequest = null;
    let pendingAssistant = null;

    function questionAiButtons(uid) {
      return `<button class="btn-quiet" data-ai-question="${uid}" data-ai-mode="options">AI 析错</button>
        <button class="btn-quiet" data-ai-question="${uid}" data-ai-mode="sentence">拆长难句</button>`;
    }

    function bindQuestionAI(root, questions, source, chosen) {
      const byUid = new Map(questions.map((question) => [question.uid, question]));
      let selected = "";
      root.querySelectorAll("[data-ai-question]").forEach((button) => {
        button.onpointerdown = () => {
          const selection = window.getSelection();
          selected = root.contains(selection?.anchorNode) && root.contains(selection?.focusNode)
            ? selection.toString().trim().slice(0, 1500) : "";
        };
        button.onclick = (event) => {
          const question = byUid.get(button.dataset.aiQuestion);
          const paper = source || allPapers().find((entry) => entry.paper_key === question.paper_key);
          if (!paper) return;
          const previous = state.webRecords.attempts.reduce((latest, row) =>
            row.uid === question.uid && (!latest || row.submitted_at >= latest.submitted_at) ? row : latest, null);
          const part = paper.sections?.find((entry) => entry.id === question.section_id);
          const passage = part?.type === "listening" ? paper.transcript || "" :
            part ? part.passages.map(([start, end]) => paper.passage.slice(start, end)).join("\n\n") :
            paper.passage || paper.transcript || "";
          const index = selected ? passage.indexOf(selected) : -1;
          const sentence = event.detail && index >= 0 ? tools.selectionSentence(passage, index, index + selected.length)
            : event.detail && selected ? selected : "";
          const mode = button.dataset.aiMode;
          openAssistant(mode, paper.paper_key,
            assistant.questionPrompt(mode, { ...paper, passage }, question, chosen ?? previous?.chosen, sentence));
        };
      });
    }

    function openAssistant(mode, key, prompt, options = {}) {
      if (assistantRequest) { showToast("请先停止或完成当前生成。"); return; }
      state.ai.mode = mode;
      state.ai.activeThread = key || "general";
      if (options.title && key) {
        state.ai.threadTitles ||= {};
        state.ai.threadTitles[key] = options.title;
      }
      pendingAssistant = { prompt, ...options };
      navigate("assistant");
      if (options.auto && state.ai.apiKey) document.getElementById("send-ai-btn").click();
      else document.getElementById("ai-prompt-input").focus({ preventScroll: true });
    }

    function renderAssistant(root) {
      const config = state.ai;
      const key = config.activeThread;
      const paper = allPapers().find((entry) => entry.paper_key === key);
      const titles = new Map([["general", "通用对话"], ...allPapers().map((entry) => [entry.paper_key, entry.title])]);
      for (const id of [key, ...Object.keys(config.threads)]) {
        if (!titles.has(id)) titles.set(id, Object.hasOwn(config.threadTitles || {}, id) ? config.threadTitles[id] : id);
      }
      const messages = Object.hasOwn(config.threads, key) ? config.threads[key] : [];
      const running = assistantRequest;
      const pending = pendingAssistant;
      const markup = (message) => message.role === "user" ? escapeHtml(message.content) : assistant.renderMarkdown(message.content);
      root.innerHTML = `
        <div class="page-header">
          <h1 class="page-title">AI 研习助教</h1>
          <div class="row">
            <button id="ai-workshop-back" class="btn-quiet" ${pending?.backToWorkshop ? "" : "hidden"}>返回写作 / 翻译</button>
            <button id="export-thread-btn" class="btn-secondary" ${messages.length ? "" : "disabled"}>导出对话</button>
            <button id="clear-thread-btn" class="btn-quiet" ${running || !messages.length ? "disabled" : ""}>清空当前会话</button>
          </div>
        </div>
        <div class="ai-layout">
          <section class="card assistant-settings">
            <label for="ai-thread">会话</label>
            <select id="ai-thread" class="select-control" ${running ? "disabled" : ""}>
              ${[...titles].map(([id, title]) => `<option value="${escapeHtml(id)}"${id === key ? " selected" : ""}>${escapeHtml(title)}</option>`).join("")}
            </select>
            <label for="ai-mode-select">专项任务</label>
            <select id="ai-mode-select" class="select-control" ${running ? "disabled" : ""}>
              ${Object.entries(assistant.MODES).map(([id, [title]]) =>
                `<option value="${id}"${id === config.mode ? " selected" : ""}>${title}</option>`).join("")}
            </select>
            <details ${config.apiKey ? "" : "open"}>
              <summary>模型接口</summary>
              <div class="assistant-settings">
                <label for="ai-base-url">接口地址</label>
                <input id="ai-base-url" class="input-control" value="${escapeHtml(config.baseUrl)}" />
                <label for="ai-model">模型名</label>
                <input id="ai-model" class="input-control" value="${escapeHtml(config.model)}" />
                <label for="ai-api-key">API Key</label>
                <input id="ai-api-key" aria-label="API Key" type="password" class="input-control" autocomplete="off" />
                <button id="save-ai-cfg" class="btn-secondary" type="button">保存模型配置</button>
              </div>
            </details>
          </section>
          <section class="assistant-conversation">
            <div id="chat-log" class="chat-log" aria-label="当前对话" tabindex="0">
              ${messages.map((message) => `<div class="chat-msg ${message.role === "user" ? "user" : "assistant markdown"}">${markup(message)}</div>`).join("")}
              ${running?.key === key ? `<div id="ai-live-reply" class="chat-msg assistant markdown">${assistant.renderMarkdown(running.text)}</div>` : ""}
            </div>
            <form class="card" id="ai-form">
              <textarea id="ai-prompt-input" aria-label="提问内容" class="textarea-control" placeholder="输入问题、长难句或作文片段…">${escapeHtml(pending?.prompt || "")}</textarea>
              <div class="row space-between assistant-controls">
                <span id="ai-status" role="status">${running ? "正在生成…" : ""}</span>
                <button id="stop-ai-btn" class="btn-secondary" type="button" ${running ? "" : "hidden"}>停止生成</button>
                <button id="send-ai-btn" class="btn-primary" ${running ? "disabled" : ""}>发送提问</button>
              </div>
            </form>
          </section>
        </div>`;
      const find = (id) => root.querySelector("#" + id);
      const input = find("ai-prompt-input");
      find("ai-api-key").value = config.apiKey;
      const log = find("chat-log");
      input.readOnly = Boolean(running);
      log.scrollTop = log.scrollHeight;
      find("ai-workshop-back").onclick = () => navigate("workbench");
      find("ai-thread").onchange = (event) => {
        pendingAssistant = null;
        config.activeThread = event.target.value;
        saveState();
        renderPage();
      };
      find("ai-mode-select").onchange = (event) => {
        config.mode = event.target.value;
        saveState();
      };
      const updateConfig = () => {
        config.baseUrl = find("ai-base-url").value.trim() || config.baseUrl;
        config.model = find("ai-model").value.trim() || config.model;
        config.apiKey = find("ai-api-key").value.trim();
      };
      find("save-ai-cfg").onclick = () => {
        updateConfig();
        saveState();
        showToast("AI 模型配置已保存");
      };
      find("clear-thread-btn").onclick = async (event) => {
        if (assistantRequest || !await experience.ask({ title: "清空会话", message: "清空当前会话的本机记录？", trigger: event.currentTarget })) return;
        config.threads = { ...config.threads, [key]: [] };
        saveState();
        renderPage();
      };
      find("export-thread-btn").onclick = () => tools.download(assistant.threadExport(titles.get(key), messages), "verba-assistant.md");
      find("stop-ai-btn").onclick = () => assistantRequest?.controller.abort();
      find("ai-form").onsubmit = async (event) => {
        event.preventDefault();
        const prompt = input.value.trim();
        if (!prompt || assistantRequest) return;
        updateConfig();
        if (!config.apiKey) {
          showToast("请先填写模型接口的 API Key。");
          find("ai-api-key").focus();
          return;
        }
        const mode = config.mode;
        const context = pendingAssistant;
        pendingAssistant = context?.backToWorkshop ? { backToWorkshop: true } : null;
        const user = { role: "user", content: prompt };
        const history = [...messages, user];
        const saveThread = (entries) => { config.threads = { ...config.threads, [key]: entries.slice(-100) }; };
        saveThread(history);
        const run = { key, text: "", controller: new AbortController() };
        assistantRequest = run;
        saveState();
        renderPage();
        let frame = 0;
        const draw = () => {
          const bubble = document.getElementById("ai-live-reply");
          const chat = document.getElementById("chat-log");
          if (!bubble || !chat) return;
          const follows = chat.scrollHeight - chat.clientHeight - chat.scrollTop < 42;
          bubble.innerHTML = assistant.renderMarkdown(run.text);
          if (follows) chat.scrollTop = chat.scrollHeight;
        };
        try {
          const currentExam = paper?.exam || state.exam;
          await assistant.complete(config, [{ role: "system", content: assistant.systemPrompt(mode, currentExam) },
            ...(context?.feedback && mode === "composition" ? [user] : history.slice(-12))], run.controller.signal, (delta) => {
            run.text += delta;
            if (!frame) frame = requestAnimationFrame(() => { frame = 0; draw(); });
          });
          if (context?.feedback && mode === "composition") context.feedback(run.text);
          saveThread([...history, { role: "assistant", content: run.text }]);
        } catch (error) {
          const status = run.controller.signal.aborted ? "已停止生成" : "请求失败：" + error.message;
          if (run.text) saveThread([...history, { role: "assistant", content: run.text + "\n\n〔" + status + "〕" }]);
          else saveThread(messages);
          if (config.activeThread === key) pendingAssistant = { ...context, prompt };
          showToast(status);
        } finally {
          cancelAnimationFrame(frame);
          assistantRequest = null;
          saveState();
          if (state.page === "assistant") {
            const chat = document.getElementById("chat-log");
            const keep = chat && chat.scrollHeight - chat.clientHeight - chat.scrollTop >= 42 ? chat.scrollTop : null;
            renderPage();
            if (keep !== null) document.getElementById("chat-log").scrollTop = keep;

          }
        }
      };
      input.onkeydown = (event) => {
        if (!event.isComposing && event.keyCode !== 229 && (event.ctrlKey || event.metaKey) && event.key === "Enter") {
          event.preventDefault();
          find("ai-form").requestSubmit();
        }
      };
    }

    return { openAssistant, renderAssistant, questionAiButtons, bindQuestionAI };
  }

  root.VerbaAppAssistant = { create };
})(window);
