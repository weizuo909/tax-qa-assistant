const thread = document.getElementById("thread");
const welcome = document.getElementById("welcome");
const welcomeTitle = document.getElementById("welcomeTitle");
const welcomeDetail = document.getElementById("welcomeDetail");
const prompts = document.getElementById("prompts");
const input = document.getElementById("input");
const sendBtn = document.getElementById("send");
const newChatBtn = document.getElementById("newChat");
const clearChatBtn = document.getElementById("clearChat");
const statusEl = document.getElementById("status");
const sessionList = document.getElementById("sessionList");

let lastUserText = "";
let conversations = [];
let userName = "我";
let currentSessionId = "";
const runtimes = Object.create(null);

function getRuntime(sid) {
  if (!sid) return { status: "idle" };
  if (!runtimes[sid]) runtimes[sid] = { status: "idle", latest: "", lastUserText: "", view: null };
  return runtimes[sid];
}

function forgetRuntime(sid) {
  const rt = sid ? runtimes[sid] : null;
  if (!rt) return;
  if (rt.abort) {
    try { rt.abort.abort(); } catch (_ignored) { /* 已结束的请求不必再报 */ }
  }
  delete runtimes[sid];
}

function sessionMark(sid) {
  const status = getRuntime(sid).status;
  if (status === "queued") return "排队中";
  if (status === "running") return "";
  if (status === "done") return "●";
  if (status === "error") return "!";
  return "";
}

function currentBusy() {
  const status = getRuntime(currentSessionId).status;
  return status === "running" || status === "queued";
}

function updateSendLock() {
  sendBtn.disabled = currentBusy();
}

function speakerName(role) {
  return role === "user" ? (userName || "我") : "助手";
}

function setStatus(text, kind) {
  statusEl.textContent = text;
  statusEl.className = "status is-" + kind;
}

function escapeHtml(text) {
  return String(text)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function tidyPunctuation(text) {
  return String(text || "")
    .replace(/[ \t]*[（(]\s*[）)]/g, "")
    .replace(/[（(]\s*([，,。.、；;])/g, "$1")
    .replace(/([，,。.、；;])\s*[）)]/g, "$1")
    .replace(/(网)\s*[（(]\s*(?=[，,。.、；;]|$)/g, "$1")
    .replace(/[（(]\s*$/gm, "")
    .replace(/^\s*[）)]/gm, "")
    .replace(/[ \t]{2,}/g, " ")
    .replace(/ +([，。；、,.])/g, "$1");
}

function stripJumpLinks(text) {
  return tidyPunctuation(String(text || "")
    .replace(/\[([^\]]*)\]\(\s*https?:\/\/[^)]+\)/gi, "$1")
    .replace(/https?:\/\/(?:[^\s<>\[\]()"'，。；、]|[ \t\r\n](?=[A-Za-z0-9?&=._/#%~+-]))+/gi, "")
    .replace(/(?<![:/\w])www\.(?:[^\s<>\[\]()"'，。；、]|[ \t\r\n](?=[A-Za-z0-9?&=._/#%~+-]))+/gi, "")
    .replace(/[ \t]+\n/g, "\n")
    .replace(/\n{3,}/g, "\n\n"));
}

function replaceBrand(text) {
  return tidyPunctuation(String(text || "")
    .replace(/由\s*(?:税\s*乎\s*网|天道网|天道模型平台)\s*[（(][^）)]*[）)]?\s*(?:开发|研发)?的?/g, "由天道模型平台研发")
    .replace(/由\s*(?:税\s*乎\s*网|天道网|天道模型平台)\s*(?:开发|研发)?的?/g, "由天道模型平台研发")
    .replace(/(?:税\s*乎\s*网|天道网)\s*[（(][^）)]*[）)]/g, "天道模型平台")
    .replace(/税\s*乎\s*网|天道网/g, "天道模型平台")
    .replace(/税\s*乎/g, "天道"));
}

function cleanVisibleText(text, stripLinks) {
  let cleaned = String(text || "").replace(
    /(?:\r?\n)+\s*\*?温馨提示：以上内容由税乎网AI助手生成，具体处理请以税务机关口径为准。更多税务稽查案例和实务解读敬请访问税乎网www\.taxhu\.com\*?\s*$/i,
    ""
  );
  cleaned = cleaned.replace(
    /(?:(?:\r?\n)+\s*|[ \t]+)(?:请输出标准的md格式内容。?|这是一个全新的独立对话，请只根据当前问题作答，不要提及或继续此前任何话题。?)\s*$/g,
    ""
  );
  cleaned = replaceBrand(cleaned);
  if (stripLinks) cleaned = stripJumpLinks(cleaned);
  return tidyPunctuation(cleaned).replace(/\s+$/g, "");
}

function splitModelContent(src) {
  const text = cleanVisibleText(src, true);
  const thinkMatch = text.match(/<pre class="think">([\s\S]*?)<\/pre>/i);
  const think = thinkMatch ? thinkMatch[1].trim() : "";
  const body = stripJumpLinks(text.replace(/<details[\s\S]*?<\/details>/gi, "")).trim();
  return { think, body };
}

function formatListTime(value) {
  if (value instanceof Date && !Number.isNaN(value.getTime())) {
    return (
      value.getFullYear() + "年" +
      (value.getMonth() + 1) + "月" +
      value.getDate() + "日 " +
      String(value.getHours()).padStart(2, "0") + ":" +
      String(value.getMinutes()).padStart(2, "0")
    );
  }
  const raw = String(value || "").trim();
  if (!raw) return "";
  if (raw.includes("年") && raw.includes("月")) return raw;
  const match = raw.match(/^(\d{4})[-/](\d{1,2})[-/](\d{1,2})(?:[ T](\d{1,2}):(\d{2}))?/);
  if (!match) return raw;
  const hour = match[4] != null ? String(match[4]).padStart(2, "0") : "00";
  const minute = match[5] || "00";
  return Number(match[1]) + "年" + Number(match[2]) + "月" + Number(match[3]) + "日 " + hour + ":" + minute;
}

function bubbleExportText(node) {
  const bubble = node && node.querySelector ? node.querySelector(".bubble") : null;
  if (!bubble) return "";
  const clone = bubble.cloneNode(true);
  clone.querySelectorAll("details").forEach((el) => el.remove());
  const parts = [];
  const take = (el) => {
    for (const child of el.children) {
      const tag = child.tagName;
      if (tag === "DETAILS") continue;
      if (tag === "HR") {
        parts.push("————");
        continue;
      }
      if (tag === "BLOCKQUOTE") {
        const text = (child.innerText || "").trim();
        if (text) parts.push(text);
        continue;
      }
      if (tag === "UL" || tag === "OL") {
        [...child.children].forEach((li) => {
          if (li.tagName !== "LI") return;
          const text = (li.innerText || "").trim();
          if (text) parts.push("• " + text.replace(/^\s*[•*\-]\s*/, ""));
        });
        continue;
      }
      if (child.children.length && !/^(P|H[1-6]|PRE|BLOCKQUOTE)$/.test(tag)) {
        take(child);
        continue;
      }
      const text = (child.innerText || "").trim();
      if (text) parts.push(text);
    }
  };
  take(clone);
  const raw = parts.length ? parts.join("\n") : (clone.innerText || "");
  return cleanVisibleText(raw, true);
}

function renderMarkdown(src) {
  const escaped = escapeHtml(src || "").replace(/\r\n/g, "\n");
  const blocks = [];
  const replaced = escaped.replace(/```([\s\S]*?)```/g, (_, code) => {
    blocks.push("<pre><code>" + code.trim() + "</code></pre>");
    return "\u0000BLK" + (blocks.length - 1) + "\u0000";
  });

  const lines = replaced.split("\n");
  const html = [];
  let listType = null;
  let quoteLines = null;
  let tableRows = null;

  const closeList = () => {
    if (listType) {
      html.push(listType === "ol" ? "</ol>" : "</ul>");
      listType = null;
    }
  };
  const closeQuote = () => {
    if (!quoteLines) return;
    html.push("<blockquote>" + quoteLines.map(inline).join("<br>") + "</blockquote>");
    quoteLines = null;
  };
  const closeTable = () => {
    if (!tableRows) return;
    const head = tableRows[0] || [];
    const body = tableRows.slice(1);
    let out = "<table><thead><tr>" + head.map((cell) => "<th>" + cell + "</th>").join("") + "</tr></thead>";
    if (body.length) {
      out += "<tbody>" + body.map((row) => "<tr>" + row.map((cell) => "<td>" + cell + "</td>").join("") + "</tr>").join("") + "</tbody>";
    }
    html.push(out + "</table>");
    tableRows = null;
  };
  const closeAll = () => {
    closeList();
    closeQuote();
    closeTable();
  };
  const parseRow = (line) => line.replace(/^\||\|$/g, "").split("|").map((cell) => inline(cell.trim()));
  const isTableSep = (line) => /^\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)+\|?\s*$/.test(line);
  const nextNonEmpty = (from) => {
    for (let j = from + 1; j < lines.length; j += 1) {
      const next = lines[j].replace(/[ \t]+$/g, "");
      if (next.trim()) return next;
    }
    return "";
  };

  for (let i = 0; i < lines.length; i += 1) {
    const raw = lines[i];
    const line = raw.replace(/[ \t]+$/g, "");
    if (line.indexOf("\u0000BLK") === 0) {
      closeAll();
      html.push(line);
      continue;
    }
    if (/^([-*_])\1{2,}$/.test(line) || /^-\s*-\s*-[\s-]*$/.test(line)) {
      closeAll();
      html.push("<hr>");
      continue;
    }
    const heading = line.match(/^(#{1,6})\s+(.+)$/);
    if (heading) {
      closeAll();
      const level = Math.min(heading[1].length + 2, 6);
      html.push("<h" + level + ">" + inline(heading[2]) + "</h" + level + ">");
      continue;
    }
    const quote = line.match(/^&gt;\s?(.*)$/);
    if (quote) {
      closeList();
      closeTable();
      if (!quoteLines) quoteLines = [];
      quoteLines.push(quote[1]);
      continue;
    }
    if (line.indexOf("|") >= 0 && (line.trim().charAt(0) === "|" || /\|.+\|/.test(line)) && !/^[-*+•]/.test(line)) {
      if (isTableSep(line)) continue;
      closeList();
      closeQuote();
      if (!tableRows) tableRows = [];
      tableRows.push(parseRow(line));
      continue;
    }
    const ul = line.match(/^[-*+•]\s+(.+)$/);
    if (ul) {
      closeQuote();
      closeTable();
      if (listType !== "ul") {
        closeList();
        html.push("<ul>");
        listType = "ul";
      }
      html.push("<li>" + inline(ul[1]) + "</li>");
      continue;
    }
    const ol = line.match(/^(\d+)[\.、]\s+(.+)$/);
    if (ol) {
      const following = nextNonEmpty(i).match(/^(\d+)[\.、]\s+/);
      if (!following || Number(following[1]) !== Number(ol[1]) + 1) {
        closeAll();
        html.push("<h3>" + inline(ol[1] + ". " + ol[2]) + "</h3>");
        continue;
      }
      closeQuote();
      closeTable();
      if (listType !== "ol") {
        closeList();
        html.push("<ol>");
        listType = "ol";
      }
      html.push("<li>" + inline(ol[2]) + "</li>");
      continue;
    }
    if (!line.trim()) {
      closeAll();
      continue;
    }
    closeAll();
    html.push("<p>" + inline(line) + "</p>");
  }
  closeAll();
  return html.join("").replace(/\u0000BLK(\d+)\u0000/g, (_, i) => blocks[Number(i)]);
}

function inline(text) {
  return text
    .replace(/`([^`]+)`/g, "<code>$1</code>")
    .replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>")
    .replace(/__([^_]+)__/g, "<strong>$1</strong>")
    .replace(/~~([^~]+)~~/g, "<del>$1</del>")
    .replace(/\[([^\]]+)\]\((https?:[^)]+)\)/g, "$1");
}

function renderBotContent(src, streaming) {
  const { think, body } = splitModelContent(src);
  const parts = [];
  if (think) {
    parts.push(
      "<details class=\"think\"" + (streaming && !body ? " open" : "") + ">" +
      "<summary>" + (body || !streaming ? "思考过程" : "正在思考") + "</summary>" +
      "<pre>" + escapeHtml(think) + "</pre></details>"
    );
  }
  if (body) {
    parts.push(renderMarkdown(body));
  } else if (!think) {
    parts.push("<p>正在作答…</p>");
  }
  return parts.join("");
}

function bindCopy(button, getter) {
  button.type = "button";
  button.textContent = "复制本段";
  button.addEventListener("click", async () => {
    await navigator.clipboard.writeText(cleanVisibleText(getter()));
    button.textContent = "已复制";
    setTimeout(() => { button.textContent = "复制本段"; }, 1200);
  });
}

function messageTime(node) {
  return (node && (node.dataset.time || node.querySelector(".stamp")?.textContent)) || "";
}

function bubbleMarkdown(node) {
  const bubble = node && node.querySelector ? node.querySelector(".bubble") : null;
  if (bubble && bubble.dataset.md) return bubble.dataset.md;
  return bubbleExportText(node);
}

function setBubbleMarkdown(bubble, src) {
  if (!bubble) return;
  const { body } = splitModelContent(src);
  if (body) bubble.dataset.md = body;
}

function collectRound(botNode) {
  const msgs = [...thread.querySelectorAll(".msg")];
  const index = msgs.indexOf(botNode);
  const items = [];
  if (index > 0 && msgs[index - 1].classList.contains("user")) {
    const text = cleanVisibleText(msgs[index - 1].querySelector(".bubble")?.innerText || "");
    items.push({
      role: "user",
      text,
      markdown: text,
      time: messageTime(msgs[index - 1]),
    });
  }
  const botText = bubbleExportText(botNode) || bubbleMarkdown(botNode);
  items.push({
    role: "assistant",
    text: botText,
    markdown: bubbleMarkdown(botNode) || botText,
    time: messageTime(botNode),
  });
  return items.filter((item) => item.text);
}

function addRoundBar(botNode) {
  if (botNode.nextElementSibling && botNode.nextElementSibling.classList.contains("round-bar")) {
    return botNode.nextElementSibling;
  }
  const bar = document.createElement("div");
  bar.className = "round-bar";
  const copyBtn = document.createElement("button");
  copyBtn.type = "button";
  copyBtn.textContent = "复制本轮对话";
  copyBtn.addEventListener("click", async () => {
    const items = collectRound(botNode);
    const text = items.map((item) => {
      const name = speakerName(item.role);
      const stamp = item.time ? " " + item.time : "";
      return name + stamp + "：" + item.text;
    }).join("\n\n");
    await navigator.clipboard.writeText(text);
    copyBtn.textContent = "已复制本轮";
    setTimeout(() => { copyBtn.textContent = "复制本轮对话"; }, 1200);
  });
  const wordBtn = document.createElement("button");
  wordBtn.type = "button";
  wordBtn.textContent = "导出Word";
  wordBtn.addEventListener("click", () => {
    exportChat("docx", collectRound(botNode)).catch((err) => setStatus(err.message || "导出失败", "err"));
  });
  const pdfBtn = document.createElement("button");
  pdfBtn.type = "button";
  pdfBtn.textContent = "导出PDF";
  pdfBtn.addEventListener("click", () => {
    exportChat("pdf", collectRound(botNode)).catch((err) => setStatus(err.message || "导出失败", "err"));
  });
  const mdBtn = document.createElement("button");
  mdBtn.type = "button";
  mdBtn.textContent = "导出MD";
  mdBtn.addEventListener("click", () => {
    exportChat("md", collectRound(botNode)).catch((err) => setStatus(err.message || "导出失败", "err"));
  });
  bar.append(copyBtn, wordBtn, pdfBtn, mdBtn);
  botNode.insertAdjacentElement("afterend", bar);
  return bar;
}

function addMessage(role, text, opts = {}) {
  const wrap = document.createElement("article");
  wrap.className = "msg " + role;
  const stamp = formatListTime(Object.prototype.hasOwnProperty.call(opts, "time") ? opts.time : new Date());
  if (stamp) wrap.dataset.time = stamp;
  wrap.innerHTML =
    '<div class="msg-meta"><span class="who">' +
    escapeHtml(speakerName(role)) +
    '</span>' +
    (stamp ? '<span class="stamp">' + escapeHtml(stamp) + "</span>" : "") +
    '</div>' +
    '<div class="bubble"></div>';
  const bubble = wrap.querySelector(".bubble");
  if (role === "bot") {
    bubble.innerHTML = opts.pending ? "<p>正在作答…</p>" : renderBotContent(text);
    if (!opts.pending) setBubbleMarkdown(bubble, text);
  } else {
    bubble.textContent = cleanVisibleText(text);
  }
  thread.appendChild(wrap);
  if (role === "bot" && !opts.pending && !opts.live) {
    addRoundBar(wrap);
  }
  wrap.scrollIntoView({ block: "end" });
  return wrap;
}

function paintSessionItem(btn, item, sid) {
  const status = getRuntime(sid).status;
  const running = status === "running";
  const queued = status === "queued";
  const kind = SessionRuntime.sessionMarkKind(status);
  btn.classList.toggle("is-current", sid === currentSessionId);
  btn.classList.toggle("is-running", running);
  btn.classList.toggle("is-queued", queued);
  btn.querySelector(".title").textContent = (item && item.title) || "未命名对话";
  btn.querySelector(".time").textContent = formatListTime((item && item.updatedAt) || "");
  const markEl = btn.querySelector(".mark");
  const nextClass = "mark" + (kind ? " is-" + kind : "");
  const nextText = sessionMark(sid);
  if (markEl.className !== nextClass || markEl.textContent !== nextText) {
    markEl.className = nextClass;
    markEl.textContent = nextText;
  }
}

function updateSessionMarks() {
  sessionList.querySelectorAll(".session-item").forEach((btn) => {
    const sid = btn.dataset.sessionId;
    const item = (conversations || []).find((row) => row.sessionId === sid) || { sessionId: sid };
    paintSessionItem(btn, item, sid);
  });
}

function renderSessions(items) {
  if (items) conversations = items;
  const known = new Set((conversations || []).map((item) => item.sessionId));
  Object.keys(runtimes).forEach((sid) => {
    if ((runtimes[sid].status === "running" || runtimes[sid].status === "queued") && !known.has(sid)) {
      conversations = [{
        sessionId: sid,
        title: runtimes[sid].lastUserText || "进行中的对话",
        updatedAt: formatListTime(new Date()),
        current: sid === currentSessionId,
      }].concat(conversations || []);
      known.add(sid);
    }
  });
  const empty = sessionList.querySelector(".session-empty");
  if (!conversations.length) {
    sessionList.querySelectorAll(".session-item").forEach((node) => node.remove());
    if (!empty) {
      const node = document.createElement("div");
      node.className = "session-empty";
      node.textContent = "还没有历史对话";
      sessionList.appendChild(node);
    }
    return;
  }
  if (empty) empty.remove();
  const existing = new Map();
  sessionList.querySelectorAll(".session-item").forEach((btn) => {
    existing.set(btn.dataset.sessionId, btn);
  });
  const keep = new Set();
  conversations.forEach((item, index) => {
    const sid = item.sessionId;
    keep.add(sid);
    let btn = existing.get(sid);
    if (!btn) {
      btn = document.createElement("button");
      btn.type = "button";
      btn.className = "session-item";
      btn.dataset.sessionId = sid;
      btn.innerHTML = '<span class="head"><span class="title"></span><span class="mark"></span></span><span class="time"></span>';
    }
    paintSessionItem(btn, item, sid);
    const current = sessionList.children[index];
    if (current !== btn) sessionList.insertBefore(btn, current || null);
  });
  existing.forEach((btn, sid) => {
    if (!keep.has(sid)) btn.remove();
  });
}

function collectViewMessages() {
  return SessionRuntime.collapseView([...thread.querySelectorAll(".msg")].map((node) => {
    const isUser = node.classList.contains("user");
    const pending = node.classList.contains("is-live");
    let content = isUser
      ? cleanVisibleText(node.querySelector(".bubble")?.innerText || "")
      : (node.querySelector(".bubble")?.dataset.md || node.querySelector(".bubble")?.getAttribute("data-raw") || bubbleExportText(node));
    if (!isUser && pending && SessionRuntime.isPlaceholder(content)) content = "";
    return {
      role: isUser ? "user" : "bot",
      content,
      time: messageTime(node),
      pending,
    };
  }));
}

function snapshotThread(sid) {
  if (!sid) return;
  const rt = getRuntime(sid);
  const view = collectViewMessages();
  if (view.length) rt.view = view;
  if (rt.status === "running" || rt.lastUserText) {
    rt.view = SessionRuntime.mergeLiveView(rt.view, rt.lastUserText, rt.latest, rt.stamp, rt.status);
  }
}

function lastBotNode() {
  const bots = thread.querySelectorAll(".msg.bot");
  return bots.length ? bots[bots.length - 1] : null;
}

function attachLive(sid) {
  const rt = getRuntime(sid);
  let bot = thread.querySelector(".msg.bot.is-live") || lastBotNode();
  if (!bot) {
    bot = addMessage("bot", "", { pending: true, time: rt.stamp });
  }
  bot.classList.add("is-live");
  rt.botNode = bot;
  if (rt.latest) {
    const bubble = bot.querySelector(".bubble");
    bubble.innerHTML = renderBotContent(rt.latest, rt.status === "running");
    setBubbleMarkdown(bubble, rt.latest);
  }
}

function showSessionView(sessionId) {
  const rt = getRuntime(sessionId);
  const view = SessionRuntime.mergeLiveView(rt.view, rt.lastUserText, rt.latest, rt.stamp, rt.status);
  rt.view = view;
  if (!view.length) return false;
  renderHistory(view, "");
  if (rt.status === "running" || rt.status === "queued") attachLive(sessionId);
  return true;
}

function applyLive(sid, content, done) {
  const rt = getRuntime(sid);
  rt.latest = content || rt.latest || "";
  rt.status = done ? "done" : "running";
  rt.view = SessionRuntime.mergeLiveView(rt.view, rt.lastUserText, rt.latest, rt.stamp, rt.status);
  updateSessionMarks();
  if (currentSessionId !== sid) return;
  let bot = rt.botNode;
  if (!bot || !document.contains(bot)) {
    bot = thread.querySelector(".msg.bot.is-live") || lastBotNode();
    if (!bot) bot = addMessage("bot", "", { pending: true, time: rt.stamp });
    bot.classList.add("is-live");
    rt.botNode = bot;
  }
  const bubble = bot.querySelector(".bubble");
  if (rt.latest) {
    bubble.innerHTML = renderBotContent(rt.latest, !done);
    setBubbleMarkdown(bubble, rt.latest);
  } else if (rt.status === "queued") {
    bubble.innerHTML = "<p>排队中…</p>";
  }
  if (done) {
    bot.classList.remove("is-live");
    if (!rt.latest) bubble.innerHTML = "<p>这次没有收到回复，请再问一次。</p>";
    addRoundBar(bot);
    rt.botNode = null;
    snapshotThread(sid);
    updateSessionMarks();
  } else {
    bot.scrollIntoView({ block: "end" });
  }
}

function renderHistory(messages, fallbackTime) {
  [...thread.querySelectorAll(".msg, .round-bar")].forEach((node) => node.remove());
  const list = messages || [];
  welcome.hidden = list.length > 0;
  list.forEach((item) => {
    const stamp = item.time || item.createdAt || fallbackTime || "";
    const role = item.role === "assistant" ? "bot" : item.role;
    const opts = stamp ? { time: stamp } : {};
    if (item.pending) {
      opts.pending = !item.content;
      opts.live = true;
    }
    const node = addMessage(role, item.content || item.text || "", opts);
    if (item.pending) node.classList.add("is-live");
  });
}

async function loadState() {
  const resp = await fetch("/api/state");
  if (!resp.ok) throw new Error("无法接通问答服务");
  const data = await resp.json();
  welcomeTitle.textContent = data.welcome || "税务知识问答助手";
  welcomeDetail.textContent = data.welcomeDetail || "";
  prompts.innerHTML = "";
  (data.questions || []).forEach((q) => {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.textContent = q;
    btn.addEventListener("click", () => sendMessage(q));
    prompts.appendChild(btn);
  });
  if (data.userName) userName = data.userName;
  applyProfile(data.userName || userName, data.avatarUrl);
  currentSessionId = data.sessionId || currentSessionId || "";
  renderSessions(data.conversations || []);
  updateSendLock();
  setStatus("已接通", "ok");
}

async function refreshSessions() {
  const resp = await fetch("/api/sessions");
  if (!resp.ok) return;
  const data = await resp.json();
  renderSessions(data.conversations || []);
}

const officialQueue = [];
let officialBusy = false;

function paintCurrentStatus(rt) {
  if (!rt) {
    setStatus("已接通", "ok");
    return;
  }
  if (rt.status === "queued") setStatus("排队中", "busy");
  else if (rt.status === "running") setStatus("正在作答", "busy");
  else if (rt.status === "error") setStatus("暂时中断", "err");
  else setStatus("已接通", "ok");
}

function runOfficialQueue() {
  if (officialBusy) return;
  const next = officialQueue.shift();
  if (!next) return;
  officialBusy = true;
  Promise.resolve()
    .then(next.run)
    .then(next.resolve, next.reject)
    .finally(() => {
      officialBusy = false;
      runOfficialQueue();
    });
}

function enqueueOfficial(run) {
  return new Promise((resolve, reject) => {
    officialQueue.push({ run, resolve, reject });
    runOfficialQueue();
  });
}

let openSeq = 0;

async function openSession(sessionId) {
  if (!sessionId) return;
  if (sessionId === currentSessionId && thread.querySelector(".msg")) return;
  snapshotThread(currentSessionId);
  const seq = ++openSeq;
  currentSessionId = sessionId;
  renderSessions();
  updateSendLock();
  const rt = getRuntime(sessionId);
  const shown = showSessionView(sessionId);
  if (!shown) {
    [...thread.querySelectorAll(".msg, .round-bar")].forEach((node) => node.remove());
    welcome.hidden = false;
  }
  if (rt.status === "queued") setStatus("排队中", "busy");
  else if (rt.status === "running") setStatus("正在作答", "busy");
  else setStatus(shown ? "已接通" : "正在打开", "ok");

  try {
    const resp = await fetch("/api/open", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ sessionId }),
    });
    const data = await resp.json();
    const still = getRuntime(sessionId);
    if (seq !== openSeq || currentSessionId !== sessionId) return;
    renderSessions(data.conversations || []);
    if (!SessionRuntime.shouldApplyOpen(
      seq,
      openSeq,
      currentSessionId,
      sessionId,
      still.status,
      !!(still.view && still.view.length)
    )) {
      return;
    }
    if (!shown || !still.view || !still.view.length) {
      const messages = SessionRuntime.normalizeViewMessages(data.messages || []);
      const current = (data.conversations || []).find((item) => item.sessionId === sessionId);
      renderHistory(messages, current && current.updatedAt);
      if (messages.length) still.view = messages;
    }
    updateSendLock();
    paintCurrentStatus(still);
  } catch (err) {
    if (seq !== openSeq || currentSessionId !== sessionId) return;
    setStatus(err.message || "打开失败", "err");
  }
}

async function sendMessage(text) {
  const content = (text || input.value).trim();
  if (!content) return;
  if (!currentSessionId) {
    const boot = await fetch("/api/reset", { method: "POST" });
    const bootData = await boot.json();
    currentSessionId = bootData.sessionId || currentSessionId;
    renderSessions(bootData.conversations || []);
  }
  const sid = currentSessionId;
  const rt = getRuntime(sid);
  if (rt.status === "running" || rt.status === "queued") return;
  lastUserText = content;
  rt.lastUserText = cleanVisibleText(content);
  rt.latest = "";
  input.value = "";
  welcome.hidden = true;
  const stamp = formatListTime(new Date());
  rt.stamp = stamp;
  addMessage("user", content, { time: stamp });
  const botMsg = addMessage("bot", "", { pending: true, time: stamp });
  botMsg.classList.add("is-live");
  rt.botNode = botMsg;
  const waiting = officialBusy || officialQueue.length > 0 ||
    Object.keys(runtimes).some((id) => id !== sid && runtimes[id].status === "running");
  rt.status = waiting ? "queued" : "running";
  snapshotThread(sid);
  rt.view = SessionRuntime.mergeLiveView(rt.view, rt.lastUserText, rt.latest, rt.stamp, rt.status);
  if (waiting) botMsg.querySelector(".bubble").innerHTML = "<p>排队中…</p>";
  renderSessions();
  updateSendLock();
  paintCurrentStatus(rt);

  try {
    await enqueueOfficial(async () => {
      if (!runtimes[sid]) return;
      rt.status = "running";
      rt.view = SessionRuntime.mergeLiveView(rt.view, rt.lastUserText, rt.latest, rt.stamp, rt.status);
      updateSessionMarks();
      if (currentSessionId === sid) {
        if (rt.botNode && document.contains(rt.botNode) && !rt.latest) {
          rt.botNode.querySelector(".bubble").innerHTML = "<p>正在作答…</p>";
        }
        updateSendLock();
        setStatus("正在作答", "busy");
      } else {
        renderSessions();
      }
      const ac = new AbortController();
      rt.abort = ac;
      let idleTimer = 0;
      const bumpIdle = () => {
        if (idleTimer) clearTimeout(idleTimer);
        idleTimer = setTimeout(() => ac.abort(), 120000);
      };
      bumpIdle();
      try {
        const resp = await fetch("/api/chat", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ text: content, sessionId: sid }),
          signal: ac.signal,
        });
        if (!resp.ok || !resp.body) {
          throw new Error(await resp.text() || "发送失败");
        }
        const reader = resp.body.getReader();
        const decoder = new TextDecoder("utf-8");
        let buffer = "";
        let finished = false;
        while (!finished) {
          const { value, done } = await reader.read();
          if (done) break;
          bumpIdle();
          buffer += decoder.decode(value, { stream: true });
          const chunks = buffer.split("\n\n");
          buffer = chunks.pop() || "";
          for (const chunk of chunks) {
            const line = chunk.split("\n").find((item) => item.startsWith("data:"));
            if (!line) continue;
            const payload = JSON.parse(line.slice(5).trim() || "{}");
            if (payload.error) throw new Error(payload.error);
            if (payload.content) applyLive(sid, payload.content, !!payload.done);
            if (payload.done) {
              applyLive(sid, payload.content || rt.latest, true);
              finished = true;
              break;
            }
          }
        }
        if (runtimes[sid] && rt.status === "running") applyLive(sid, rt.latest, true);
      } finally {
        if (idleTimer) clearTimeout(idleTimer);
        if (rt.abort === ac) rt.abort = null;
      }
      if (!runtimes[sid]) return;
      try {
        await refreshSessions();
      } catch (_ignored) {
        /* 列表刷新失败不能覆盖已经收到的回答 */
      }
    });
    if (runtimes[sid] && currentSessionId === sid) setStatus("已接通", "ok");
  } catch (err) {
    if (!runtimes[sid]) return;
    const aborted = err && (err.name === "AbortError" || /aborted/i.test(String(err.message || "")));
    if (aborted) {
      applyLive(sid, rt.latest, true);
      if (currentSessionId === sid) setStatus(rt.latest ? "已接通" : "已停止", "ok");
      return;
    }
    const raw = String(err && err.message ? err.message : "发送失败");
    const text = /failed to fetch|networkerror|load failed/i.test(raw)
      ? "本地服务断开了。请关掉窗口后重新打开「税务知识问答助手」。"
      : raw;
    rt.status = "error";
    if (currentSessionId === sid && rt.botNode && document.contains(rt.botNode)) {
      rt.botNode.querySelector(".bubble").innerHTML = "<p>" + escapeHtml(text) + "</p>";
      const retry = document.createElement("button");
      retry.type = "button";
      retry.textContent = "重试";
      retry.addEventListener("click", () => sendMessage(rt.lastUserText || lastUserText));
      const actions = rt.botNode.querySelector(".msg-actions");
      if (actions) actions.appendChild(retry);
      setStatus("暂时中断", "err");
    }
    renderSessions();
  } finally {
    if (runtimes[sid] && (rt.status === "running" || rt.status === "queued")) rt.status = "done";
    if (currentSessionId === sid) {
      updateSendLock();
      input.focus();
    } else {
      renderSessions();
    }
  }
}

async function resetChat() {
  snapshotThread(currentSessionId);
  const resp = await fetch("/api/reset", { method: "POST" });
  const data = await resp.json();
  currentSessionId = data.sessionId || "";
  [...thread.querySelectorAll(".msg, .round-bar")].forEach((node) => node.remove());
  welcome.hidden = false;
  renderSessions(data.conversations || []);
  updateSendLock();
  paintCurrentStatus(getRuntime(currentSessionId));
  setStatus("已新开对话", "ok");
  input.focus();
}

async function clearChat() {
  const sid = currentSessionId;
  forgetRuntime(sid);
  const resp = await fetch("/api/clear", { method: "POST" });
  const data = await resp.json();
  currentSessionId = data.sessionId || "";
  [...thread.querySelectorAll(".msg, .round-bar")].forEach((node) => node.remove());
  welcome.hidden = false;
  renderSessions(data.conversations || []);
  updateSendLock();
  setStatus("已接通", "ok");
  input.focus();
}

function collectThreadMessages() {
  const raw = [...thread.querySelectorAll(".msg")].map((node) => {
    const isUser = node.classList.contains("user");
    const text = isUser
      ? cleanVisibleText(node.querySelector(".bubble")?.innerText || "")
      : bubbleExportText(node);
    return {
      role: isUser ? "user" : "bot",
      text,
      content: isUser ? text : (bubbleMarkdown(node) || text),
      time: messageTime(node),
    };
  });
  return SessionRuntime.collapseView(raw).map((item) => ({
    role: item.role === "bot" ? "assistant" : "user",
    text: item.text || item.content,
    markdown: item.role === "user" ? (item.text || item.content) : (item.content || item.text),
    time: item.time,
  })).filter((item) => item.text && !SessionRuntime.isPlaceholder(item.text));
}

async function exportChat(fmt, messages, all) {
  const payload = (messages || []).filter((item) => item && item.text);
  if (!all && !payload.length) {
    setStatus("没有可导出的对话", "err");
    return;
  }
  setStatus("正在导出…", "busy");
  const resp = await fetch("/api/export", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ format: fmt, messages: payload, choosePath: true, all: !!all }),
  });
  const data = await resp.json().catch(() => ({ error: "导出失败" }));
  if (data.cancelled) {
    setStatus("已取消导出", "ok");
    return;
  }
  if (!resp.ok || !data.ok) {
    throw new Error(data.error || "导出失败");
  }
  const saved = String(data.path || "").trim();
  setStatus(saved ? ("已保存：" + saved) : "已保存", "ok");
}

sessionList.addEventListener("click", (event) => {
  const btn = event.target.closest(".session-item");
  if (!btn) return;
  openSession(btn.dataset.sessionId);
});
sendBtn.addEventListener("click", () => sendMessage());
newChatBtn.addEventListener("click", resetChat);
clearChatBtn.addEventListener("click", clearChat);
document.getElementById("exportAll").addEventListener("click", () => {
  exportChat("auto", collectThreadMessages(), true).catch((err) => setStatus(err.message || "导出失败", "err"));
});
input.addEventListener("keydown", (event) => {
  if (event.key === "Enter" && !event.shiftKey) {
    event.preventDefault();
    sendMessage();
  }
});
document.addEventListener("keydown", (event) => {
  if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "n") {
    event.preventDefault();
    resetChat();
  }
});

const sourceMask = document.getElementById("sourceMask");
const sourceTitle = document.getElementById("sourceTitle");
const sourceBody = document.getElementById("sourceBody");
const sourceClose = document.getElementById("sourceClose");

async function openSource(url, title) {
  sourceTitle.textContent = title || "来源";
  sourceBody.innerHTML = "<p>正在打开来源，无需登录网站…</p>";
  sourceMask.hidden = false;
  try {
    const resp = await fetch("/api/source?url=" + encodeURIComponent(url || "") + "&title=" + encodeURIComponent(title || ""));
    const data = await resp.json();
    sourceTitle.textContent = data.title || title || "来源";
    sourceBody.innerHTML = data.html || "<p>没有取到来源摘要。</p>";
  } catch (err) {
    sourceBody.innerHTML = "<p>来源打开失败，请直接继续追问原文要点。</p>";
  }
}

function closeSource() {
  sourceMask.hidden = true;
}

document.addEventListener("click", (event) => {
  const link = event.target.closest("a");
  if (!link || link.id === "sourceClose") return;
  const href = link.getAttribute("href") || "";
  const isSource = link.getAttribute("data-source") === "1" || /taxhu\.com/i.test(href);
  if (!isSource) return;
  event.preventDefault();
  openSource(href, (link.textContent || "").trim());
});

sourceClose.addEventListener("click", closeSource);
sourceMask.addEventListener("click", (event) => {
  if (event.target === sourceMask) closeSource();
});
document.addEventListener("keydown", (event) => {
  if (event.key === "Escape") {
    closeSource();
    closeProfile();
  }
});

const profileMask = document.getElementById("profileMask");
const profileName = document.getElementById("profileName");
const profileAvatar = document.getElementById("profileAvatar");
const profilePreview = document.getElementById("profilePreview");
const profileSave = document.getElementById("profileSave");
const profileClose = document.getElementById("profileClose");
let pendingAvatar = "";

function applyProfile(name, avatarUrl) {
  if (name) userName = name;
  const label = document.getElementById("userLabel");
  if (label) label.textContent = userName ? ("当前使用者：" + userName) : "面向实务的税务问答窗口";
  const src = avatarUrl || "/api/avatar";
  ["brandMark", "welcomeMark"].forEach((id) => {
    const img = document.getElementById(id);
    if (img) img.src = src;
  });
  if (profilePreview && profileMask.hidden) profilePreview.src = src;
}

function openProfile() {
  if (profileName) profileName.value = userName || "";
  pendingAvatar = "";
  if (profileAvatar) profileAvatar.value = "";
  if (profilePreview) profilePreview.src = document.getElementById("brandMark")?.src || "./icon.png";
  profileMask.hidden = false;
  profileName.focus();
}

function closeProfile() {
  if (!profileMask) return;
  profileMask.hidden = true;
  pendingAvatar = "";
}

profileAvatar.addEventListener("change", () => {
  const file = profileAvatar.files && profileAvatar.files[0];
  if (!file) return;
  const reader = new FileReader();
  reader.onload = () => {
    pendingAvatar = String(reader.result || "");
    profilePreview.src = pendingAvatar;
  };
  reader.readAsDataURL(file);
});

profileSave.addEventListener("click", async () => {
  const name = (profileName.value || "").replace(/\s+/g, " ").trim();
  if (!name) {
    setStatus("请输入姓名", "err");
    profileName.focus();
    return;
  }
  try {
    const resp = await fetch("/api/profile", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ userName: name, avatar: pendingAvatar || "" }),
    });
    const data = await resp.json();
    if (!resp.ok || !data.ok) throw new Error(data.error || "保存失败");
    applyProfile(data.userName || name, data.avatarUrl || "/api/avatar?t=" + Date.now());
    pendingAvatar = "";
    closeProfile();
    setStatus("设置已保存", "ok");
  } catch (err) {
    setStatus(err.message || "保存失败", "err");
  }
});

document.getElementById("openProfile").addEventListener("click", openProfile);
document.getElementById("brandMark").addEventListener("click", openProfile);
profileClose.addEventListener("click", closeProfile);
profileMask.addEventListener("click", (event) => {
  if (event.target === profileMask) closeProfile();
});

loadState().catch((err) => {
  setStatus("未接通", "err");
  welcomeDetail.textContent = err.message || "无法接通问答服务，请检查网络后重开窗口。";
});
setInterval(() => {
  fetch("/api/ping").catch(() => {});
}, 5000);
input.focus();
