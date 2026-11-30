(function (root) {
  function cloneView(view) {
    return Array.isArray(view) ? view.map((item) => Object.assign({}, item)) : [];
  }

  function roleOf(item) {
    return item && item.role === "assistant" ? "bot" : (item && item.role) || "";
  }

  function textOf(item) {
    return String((item && (item.content || item.text)) || "").trim();
  }

  function isPlaceholder(text) {
    const t = String(text || "").trim();
    return !t || t === "正在作答…" || t === "正在作答";
  }

  function lastIndexOfRole(view, role) {
    for (let i = view.length - 1; i >= 0; i -= 1) {
      if (roleOf(view[i]) === role) return i;
    }
    return -1;
  }

  function collapseView(view) {
    const out = [];
    (view || []).forEach((item) => {
      const role = roleOf(item);
      const text = textOf(item);
      if (role === "bot" && isPlaceholder(text) && item.pending) return;
      if (role === "bot" && isPlaceholder(text) && !item.pending) return;
      const prev = out[out.length - 1];
      if (prev && roleOf(prev) === "user" && role === "user" && textOf(prev) === text) return;
      out.push(Object.assign({}, item, { role: role === "assistant" ? "bot" : role }));
    });
    return out;
  }

  function mergeLiveView(view, lastUserText, latest, stamp, status) {
    const out = collapseView(cloneView(view));
    const userText = String(lastUserText || "").trim();
    if (userText) {
      const lastUserIdx = lastIndexOfRole(out, "user");
      if (lastUserIdx < 0 || textOf(out[lastUserIdx]) !== userText) {
        const last = out[out.length - 1];
        const userItem = { role: "user", content: userText, time: stamp || "", pending: false };
        if (last && roleOf(last) === "bot" && (last.pending || isPlaceholder(textOf(last)))) {
          out.splice(out.length - 1, 0, userItem);
        } else {
          out.push(userItem);
        }
      }
    }
    if (status === "running" || status === "queued" || latest) {
      const botItem = {
        role: "bot",
        content: latest || "",
        time: stamp || "",
        pending: status === "running" || status === "queued",
      };
      const last = out[out.length - 1];
      if (last && roleOf(last) === "bot") {
        out[out.length - 1] = Object.assign({}, last, botItem);
      } else {
        out.push(botItem);
      }
    }
    const cleaned = collapseView(out);
    if ((status === "running" || status === "queued") && roleOf(cleaned[cleaned.length - 1]) !== "bot") {
      cleaned.push({
        role: "bot",
        content: latest || "",
        time: stamp || "",
        pending: true,
      });
    }
    return cleaned;
  }

  function shouldApplyOpen(seq, openSeq, currentId, requestedId, status, hasLiveView) {
    if (seq !== openSeq) return false;
    if (currentId !== requestedId) return false;
    if ((status === "running" || status === "queued") && hasLiveView) return false;
    return true;
  }

  function sessionMarkKind(status) {
    if (status === "queued") return "queue";
    if (status === "running") return "run";
    if (status === "done") return "done";
    if (status === "error") return "err";
    return "";
  }

  function normalizeViewMessages(messages) {
    return (messages || []).map((item) => ({
      role: item.role === "assistant" ? "bot" : item.role,
      content: item.content || item.text || "",
      time: item.time || item.createdAt || "",
      pending: !!item.pending,
    }));
  }

  const api = {
    mergeLiveView,
    shouldApplyOpen,
    sessionMarkKind,
    normalizeViewMessages,
    isPlaceholder,
    collapseView,
  };
  root.SessionRuntime = api;
  if (typeof module !== "undefined" && module.exports) module.exports = api;
})(typeof window !== "undefined" ? window : globalThis);
