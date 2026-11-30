# -*- coding: utf-8 -*-
"""税务知识问答助手。内嵌窗口直连问答服务，不打开外部浏览器。"""

from __future__ import annotations

import base64
import html as html_lib
import json
import os
import re
import socket
import sys
import threading
import time
import uuid
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, unquote, urlparse
from urllib.request import ProxyHandler, Request, build_opener

from license_core import (
    LICENSE_NAME,
    MACHINE_DIR,
    decode_license,
    encode_license,
    license_is_valid,
    license_paths,
    machine_code,
    machine_macs,
    write_license_file,
)

if getattr(sys, "frozen", False):
    WEB_DIR = Path(getattr(sys, "_MEIPASS")) / "web"
    DATA_DIR = MACHINE_DIR
else:
    WEB_DIR = Path(__file__).resolve().parent / "web"
    DATA_DIR = Path(__file__).resolve().parent.parent / "data"

STATE_PATH = DATA_DIR / "state.json"
IDENTITY_PATH = MACHINE_DIR / "profile.json"
AVATAR_PATH = MACHINE_DIR / "avatar.png"

HOST = "127.0.0.1"
PORT = 18765
DOMAIN = "https://ai.taxhu.com"
INTEGRATE_ID = "cit-87e5bfe209a84713b100"
CHATBOT_ID = "cb-0e9a925a4044460ea0b2"
MODEL_ID = "cmi-1a94b18af8f4422e9b2a"
UA = "TaxDesk/1.0"
APP_NAME = "税务知识问答助手"

OUTPUT_HINT = "请输出标准的md格式内容。"

WELCOME = "税务知识问答助手"
WELCOME_DETAIL = "面向税务实务的问答窗口。\n直接提问即可，不必登录任何网站。"
QUESTIONS = [
    "写一份研发费用加计扣除政策培训提纲？",
    "取暖费个人所得税政策",
    "私车公用的税务处理指南？",
    "劳务报酬个人所得税如何计算？",
]

_lock = threading.Lock()
_auth_lock = threading.Lock()
_stream_lock = threading.Lock()
_chat_gate = threading.Lock()
_active_streams = 0
_last_beat = time.time()
_source_cache: list[dict] = []
_unlocked = False
_DIRECT_OPENER = build_opener(ProxyHandler({}))


def _stream_begin() -> None:
    global _active_streams
    with _stream_lock:
        _active_streams += 1


def _stream_end() -> None:
    global _active_streams
    with _stream_lock:
        _active_streams = max(0, _active_streams - 1)


def streams_active() -> bool:
    with _stream_lock:
        return _active_streams > 0


def log(msg: str) -> None:
    print(msg, flush=True)


_DISCLAIMER_TAIL = re.compile(
    r"(?:\r?\n)+\s*\*?温馨提示：以上内容由税乎网AI助手生成，具体处理请以税务机关口径为准。"
    r"更多税务稽查案例和实务解读敬请访问税乎网www\.taxhu\.com\*?\s*$",
    re.I,
)
_THINK_BLOCK = re.compile(r"(?is)<details\b[^>]*>.*?</details>")
_THINK_PRE = re.compile(r'(?is)<pre\b[^>]*class=["\']?think["\']?[^>]*>.*?</pre>')
_MD_LINK = re.compile(r"\[([^\]]*)\]\(\s*https?://[^)]+\)", re.I)
_HTML_A = re.compile(r"(?is)<a\b[^>]*>(.*?)</a>")
_BARE_URL = re.compile(
    r"https?://(?:[^\s<>\[\]()\"'，。；、]|[ \t\r\n](?=[A-Za-z0-9?&=._/#%~+-]))+",
    re.I,
)
_WWW_URL = re.compile(
    r"(?<![:/\w])www\.(?:[^\s<>\[\]()\"'，。；、]|[ \t\r\n](?=[A-Za-z0-9?&=._/#%~+-]))+",
    re.I,
)
_EMPTY_PARENS = re.compile(r"[ \t]*[（(]\s*[）)]")
_DEV_BY = re.compile(
    r"由\s*(?:税\s*乎\s*网|天道网|天道模型平台)\s*(?:[（(][^）)]*[）)])?\s*(?:开发|研发)?的?"
)
_SITE_WITH_PAREN = re.compile(r"(?:税\s*乎\s*网|天道网)\s*[（(][^）)]*[）)]")
_SITE = re.compile(r"税\s*乎\s*网|天道网")
_BRAND = re.compile(r"税\s*乎")
_OUTPUT_HINT_TAIL = re.compile(
    r"(?:(?:\r?\n)+\s*|[ \t]+)(?:"
    r"请输出标准的md格式内容。?|"
    r"这是一个全新的独立对话，请只根据当前问题作答，不要提及或继续此前任何话题。?"
    r")\s*$"
)
_LIST_LINE = re.compile(r"^(?:[-*•]|（?\d+[）).、])\s+")
_TERMINAL_CHAT_STATUS = {
    "success",
    "succeeded",
    "finished",
    "complete",
    "completed",
    "end",
    "done",
    "failed",
    "fail",
    "error",
    "cancelled",
    "canceled",
    "stopped",
    "timeout",
    "aborted",
    "closed",
    "close",
}
_ACTIVE_CHAT_STATUS = {
    "",
    "running",
    "pending",
    "thinking",
    "reasoning",
    "generating",
    "streaming",
    "inprogress",
    "in_progress",
    "start",
    "started",
    "processing",
    "created",
    "waiting",
    "queue",
    "queued",
    "delta",
    "message",
    "content",
    "update",
}


def is_terminal_chat_status(status) -> bool:
    if status is None:
        return False
    text = str(status).strip().lower().replace("-", "_").replace(" ", "")
    if text in _ACTIVE_CHAT_STATUS:
        return False
    return text in _TERMINAL_CHAT_STATUS


def with_output_hint(text: str) -> str:
    cleaned = strip_output_hint(str(text or "")).rstrip()
    if not cleaned:
        return cleaned
    return cleaned + "\n\n" + OUTPUT_HINT


def strip_output_hint(text: str) -> str:
    cleaned = str(text or "")
    for _ in range(4):
        nxt = _OUTPUT_HINT_TAIL.sub("", cleaned).rstrip()
        if nxt == cleaned:
            break
        cleaned = nxt
    return cleaned


def tidy_punctuation(text: str) -> str:
    cleaned = str(text or "")
    cleaned = _EMPTY_PARENS.sub("", cleaned)
    cleaned = re.sub(r"[（(]\s*([，,。.、；;])", r"\1", cleaned)
    cleaned = re.sub(r"([，,。.、；;])\s*[）)]", r"\1", cleaned)
    cleaned = re.sub(r"(网)\s*[（(]\s*(?=[，,。.、；;]|$)", r"\1", cleaned)
    cleaned = re.sub(r"[（(]\s*$", "", cleaned, flags=re.M)
    cleaned = re.sub(r"^\s*[）)]", "", cleaned, flags=re.M)
    cleaned = re.sub(r"[ \t]{2,}", " ", cleaned)
    cleaned = re.sub(r" +([，。；、,.])", r"\1", cleaned)
    return cleaned


def replace_brand(text: str) -> str:
    cleaned = _DEV_BY.sub("由天道模型平台研发", str(text or ""))
    cleaned = _SITE_WITH_PAREN.sub("天道模型平台", cleaned)
    cleaned = _SITE.sub("天道模型平台", cleaned)
    cleaned = _BRAND.sub("天道", cleaned)
    return tidy_punctuation(cleaned)


def html_to_text(text: str) -> str:
    cleaned = re.sub(r"(?is)</(p|div|h[1-6]|li|blockquote|tr)>", "\n", str(text or ""))
    cleaned = re.sub(r"(?is)<br\s*/?>", "\n", cleaned)
    cleaned = re.sub(r"(?is)<li[^>]*>", "• ", cleaned)
    cleaned = re.sub(r"(?is)<[^>]+>", "", cleaned)
    return html_lib.unescape(cleaned)


def collapse_export_lines(text: str) -> list[str]:
    cleaned = html_to_text(text)
    cleaned = cleaned.replace("\r\n", "\n").replace("\r", "\n")
    cleaned = re.sub(r"[ \t]+\n", "\n", cleaned)
    cleaned = re.sub(r"\n{2,}", "\n", cleaned)
    lines = []
    for raw in cleaned.split("\n"):
        line = raw.strip()
        if not line or re.fullmatch(r"[-*_—]{3,}", line):
            continue
        line = re.sub(r"^>\s?", "", line)
        line = re.sub(r"^#{1,6}\s+", "", line)
        if _LIST_LINE.match(line):
            line = re.sub(r"^[-*+]\s+", "• ", line)
        lines.append(line)
    return lines


def strip_think_blocks(text: str) -> str:
    text = _THINK_BLOCK.sub("", str(text or ""))
    return _THINK_PRE.sub("", text)


def strip_jump_links(text: str) -> str:
    text = _MD_LINK.sub(r"\1", str(text or ""))
    text = _HTML_A.sub(r"\1", text)
    text = _BARE_URL.sub("", text)
    text = _WWW_URL.sub("", text)
    text = tidy_punctuation(text)
    text = re.sub(r"[ \t]+\n", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text


def clean_visible_text(text: str, *, strip_links: bool = False) -> str:
    if not text:
        return text
    cleaned = _DISCLAIMER_TAIL.sub("", str(text))
    cleaned = strip_output_hint(cleaned)
    cleaned = replace_brand(cleaned)
    if strip_links:
        cleaned = strip_jump_links(cleaned)
    return cleaned.rstrip()


def clean_generated_text(text: str) -> str:
    return clean_visible_text(text, strip_links=True)


def export_markdown_body(text: str, *, strip_links: bool = True) -> str:
    cleaned = strip_think_blocks(str(text or ""))
    cleaned = clean_visible_text(cleaned, strip_links=strip_links)
    if re.search(r"</?(p|div|br|li|h[1-6]|blockquote|ul|ol)\b", cleaned, re.I):
        cleaned = html_to_text(cleaned)
    cleaned = html_lib.unescape(cleaned)
    cleaned = cleaned.replace("\r\n", "\n").replace("\r", "\n")
    cleaned = re.sub(r"^•\s+", "- ", cleaned, flags=re.M)
    cleaned = re.sub(r"[ \t]+\n", "\n", cleaned)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    cleaned = cleaned.strip()
    if re.fullmatch(r"【[^】]+】", cleaned):
        return ""
    return cleaned


def export_text(text: str, *, strip_links: bool = True) -> str:
    cleaned = strip_think_blocks(str(text or ""))
    cleaned = clean_visible_text(cleaned, strip_links=strip_links)
    lines = collapse_export_lines(cleaned)
    cleaned = "\n".join(lines).strip()
    if re.fullmatch(r"【[^】]+】", cleaned):
        return ""
    return cleaned


def format_list_time(value) -> str:
    if value is None:
        return ""
    if isinstance(value, datetime):
        dt = value
    else:
        raw = str(value).strip()
        if not raw:
            return ""
        if "年" in raw and "月" in raw:
            return raw
        raw = raw.replace("Z", "")
        dt = None
        for fmt in (
            "%Y-%m-%d %H:%M:%S",
            "%Y-%m-%d %H:%M",
            "%Y/%m/%d %H:%M:%S",
            "%Y/%m/%d %H:%M",
            "%Y-%m-%dT%H:%M:%S.%f",
            "%Y-%m-%dT%H:%M:%S",
            "%Y-%m-%dT%H:%M",
        ):
            try:
                dt = datetime.strptime(raw[:26], fmt)
                break
            except ValueError:
                continue
        if dt is None:
            try:
                dt = datetime.fromisoformat(raw)
                if dt.tzinfo is not None:
                    dt = dt.replace(tzinfo=None)
            except ValueError:
                return raw
    return f"{dt.year}年{dt.month}月{dt.day}日 {dt.hour:02d}:{dt.minute:02d}"


def load_state() -> dict:
    if STATE_PATH.exists():
        try:
            return json.loads(STATE_PATH.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            return {}
    return {}


def save_state(state: dict) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    STATE_PATH.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")


def now_text() -> str:
    return format_list_time(datetime.now())


def normalize_user_name(value) -> str:
    name = re.sub(r"\s+", " ", str(value or "")).strip()
    if len(name) > 20:
        name = name[:20].strip()
    return name


def load_identity() -> dict:
    for path in (IDENTITY_PATH, MACHINE_DIR / "identity.json", STATE_PATH):
        if not path.exists():
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            continue
        if not isinstance(data, dict):
            continue
        name = normalize_user_name(data.get("userName"))
        if name:
            return {"userName": name}
    return {}


def save_identity(name: str) -> None:
    name = normalize_user_name(name) or "我"
    MACHINE_DIR.mkdir(parents=True, exist_ok=True)
    payload = {}
    if IDENTITY_PATH.exists():
        try:
            raw = json.loads(IDENTITY_PATH.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                payload = raw
        except json.JSONDecodeError:
            payload = {}
    payload["userName"] = name
    IDENTITY_PATH.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    with _lock:
        state = load_state()
        state["userName"] = name
        save_state(state)


def current_user_name() -> str:
    return load_identity().get("userName") or "我"


def save_avatar_from_data_url(data_url: str) -> None:
    raw = str(data_url or "")
    if "," in raw:
        raw = raw.split(",", 1)[1]
    try:
        data = base64.b64decode(raw)
    except Exception as exc:
        raise RuntimeError("头像文件无法识别") from exc
    if len(data) > 4 * 1024 * 1024:
        raise RuntimeError("头像不要超过 4MB")
    MACHINE_DIR.mkdir(parents=True, exist_ok=True)
    try:
        from io import BytesIO
        from PIL import Image
        img = Image.open(BytesIO(data)).convert("RGBA")
        img.thumbnail((256, 256))
        img.save(AVATAR_PATH, format="PNG")
    except Exception:
        AVATAR_PATH.write_bytes(data)


def is_device_authorized() -> bool:
    return license_is_valid()


def conversations_of(state: dict) -> list:
    items = state.get("conversations")
    return items if isinstance(items, list) else []


def public_conversations(state: dict) -> list:
    current = str(state.get("sessionId") or "")
    out = []
    for item in conversations_of(state):
        if not isinstance(item, dict):
            continue
        sid = str(item.get("sessionId") or "")
        out.append(
            {
                "sessionId": sid,
                "title": item.get("title") or "未命名对话",
                "updatedAt": format_list_time(item.get("updatedAt") or ""),
                "current": bool(sid and sid == current),
            }
        )
    return out


def _ensure_conversation(state: dict, session_id: str, title_hint: str = "") -> dict:
    items = conversations_of(state)
    for item in items:
        if isinstance(item, dict) and item.get("sessionId") == session_id:
            return item
    found = {
        "sessionId": session_id,
        "title": (title_hint or "未命名对话").strip()[:28] or "未命名对话",
        "updatedAt": now_text(),
        "messages": [],
    }
    items.insert(0, found)
    state["conversations"] = items
    return found


def begin_user_turn(session_id: str, user_text: str) -> None:
    if not session_id or not str(user_text or "").strip():
        return
    cleaned = clean_visible_text(user_text)
    with _lock:
        state = load_state()
        found = _ensure_conversation(state, session_id, cleaned)
        messages = found.get("messages")
        if not isinstance(messages, list):
            messages = []
        last = messages[-1] if messages else None
        if isinstance(last, dict) and last.get("role") == "user" and last.get("content") == cleaned:
            last["pending"] = True
            found["messages"] = messages
            save_state(state)
            return
        messages.append({"role": "user", "content": cleaned, "time": now_text(), "pending": True})
        found["messages"] = messages
        found["updatedAt"] = now_text()
        if not found.get("title") or found.get("title") == "未命名对话":
            found["title"] = cleaned.strip()[:28] or "未命名对话"
        state["conversations"] = [found] + [item for item in conversations_of(state) if item is not found]
        if session_id == str(state.get("sessionId") or ""):
            state["freshSession"] = False
        save_state(state)


def finish_bot_turn(session_id: str, bot_text: str) -> None:
    if not session_id:
        return
    with _lock:
        state = load_state()
        found = _ensure_conversation(state, session_id)
        messages = found.get("messages")
        if not isinstance(messages, list):
            messages = []
        last = messages[-1] if messages else None
        if isinstance(last, dict) and last.get("role") == "user":
            last.pop("pending", None)
        if bot_text:
            cleaned_bot = clean_generated_text(bot_text)
            if isinstance(last, dict) and last.get("role") == "bot":
                last["content"] = cleaned_bot
                last["time"] = now_text()
            else:
                messages.append({"role": "bot", "content": cleaned_bot, "time": now_text()})
        found["messages"] = messages
        found["updatedAt"] = now_text()
        state["conversations"] = [found] + [item for item in conversations_of(state) if item is not found]
        if session_id == str(state.get("sessionId") or ""):
            state["freshSession"] = False
        save_state(state)


def upsert_conversation(session_id: str, user_text: str, bot_text: str) -> None:
    if not session_id:
        return
    if user_text:
        begin_user_turn(session_id, user_text)
    finish_bot_turn(session_id, bot_text)


def find_conversation(state: dict, session_id: str) -> dict | None:
    for item in conversations_of(state):
        if isinstance(item, dict) and item.get("sessionId") == session_id:
            return item
    return None


def set_current_session(session_id: str) -> None:
    if not session_id:
        return
    adopt_session_id(session_id, None, None)


def next_chat_gen(state: dict) -> int:
    gen = int(state.get("chatGen") or 0) + 1
    state["chatGen"] = gen
    return gen


def begin_fresh_session() -> str:
    sid = "session-" + uuid.uuid4().hex[:20]
    with _lock:
        state = load_state()
        old = str(state.get("sessionId") or "")
        retired = {str(item) for item in (state.get("retiredSessionIds") or []) if item}
        if old:
            retired.add(old)
        state["retiredSessionIds"] = sorted(retired)[-80:]
        state["sessionId"] = sid
        state["freshSession"] = True
        next_chat_gen(state)
        save_state(state)
    return sid


def current_chat_gen() -> int:
    return int(load_state().get("chatGen") or 0)


def adopt_session_id(returned_id: str, gen: int | None, requested_id: str | None) -> None:
    if not returned_id:
        return
    with _lock:
        state = load_state()
        if gen is not None and int(state.get("chatGen") or 0) != gen:
            return
        current = str(state.get("sessionId") or "")
        if returned_id in {current, requested_id or ""}:
            state["sessionId"] = returned_id
            state["freshSession"] = False
            save_state(state)
            return
        retired = {str(item) for item in (state.get("retiredSessionIds") or []) if item}
        known = {str(item.get("sessionId") or "") for item in conversations_of(state) if isinstance(item, dict)}
        if returned_id in retired or (returned_id in known and returned_id != current):
            return
        state["sessionId"] = returned_id
        state["freshSession"] = False
        save_state(state)


def http_open(req, timeout=20):
    """直连目标站，不走系统代理 / HTTP_PROXY / Clash。"""
    return _DIRECT_OPENER.open(req, timeout=timeout)


def http_json(url: str, payload=None, headers=None, timeout=20):
    data = None if payload is None else json.dumps(payload).encode("utf-8")
    merged = {"Content-Type": "application/json", "User-Agent": UA}
    if headers:
        merged.update(headers)
    req = Request(url, data=data, headers=merged, method="POST")
    with http_open(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8", "replace"))


def ensure_auth(force: bool = False) -> tuple[str, str]:
    with _auth_lock:
        with _lock:
            state = load_state()
            ticket = "" if force else str(state.get("ticket") or "")
        if not ticket:
            result = http_json(
                f"{DOMAIN}/webhook/login/init/ticket",
                {"loginType": "chatbot_integrate", "integrateId": INTEGRATE_ID},
            )
            ticket = result.get("data") or ""
            if not ticket:
                raise RuntimeError(result.get("message") or "未能取得问答服务票据")
            with _lock:
                state = load_state()
                state["ticket"] = ticket
                save_state(state)
        token_result = http_json(
            f"{DOMAIN}/webhook/request/token/acquireRequestToken",
            {},
            {"X-Account-Session-Ticket": ticket},
        )
        token = token_result.get("data") or ""
        if not token:
            if force:
                raise RuntimeError(token_result.get("message") or "未能取得问答服务令牌")
            with _lock:
                state = load_state()
                state.pop("ticket", None)
                save_state(state)
            return ensure_auth(force=True)
        return ticket, token


def official_request(path: str, payload=None):
    ticket, token = ensure_auth()
    return http_json(
        f"{DOMAIN}{path}",
        payload,
        {"X-Request-Token": token, "X-Account-Session-Ticket": ticket},
    )


def official_sessions() -> list:
    try:
        result = official_request(f"/webhook/chatbot/integrate/{INTEGRATE_ID}/message")
        data = result.get("data") or []
        if not isinstance(data, list):
            return []
        out = []
        for item in data:
            if not isinstance(item, dict):
                continue
            sid = item.get("sessionId") or item.get("id")
            if not sid:
                continue
            out.append(
                {
                    "sessionId": sid,
                    "title": item.get("title") or "未命名对话",
                    "updatedAt": format_list_time(item.get("gmtModified") or item.get("gmtCreate") or ""),
                }
            )
        return out
    except Exception:
        return []


def overlay_message_times(official: list, local_msgs: list) -> list:
    out = []
    for index, msg in enumerate(official):
        if not isinstance(msg, dict):
            continue
        item = dict(msg)
        if not item.get("time") and index < len(local_msgs):
            loc = local_msgs[index]
            if isinstance(loc, dict) and loc.get("time"):
                item["time"] = loc["time"]
        out.append(item)
    return out


def session_messages(session_id: str, allow_remote: bool | None = None) -> list:
    if not session_id:
        return []
    with _lock:
        state = load_state()
        local = find_conversation(state, session_id)
        if not local:
            return []
        return [item for item in (local.get("messages") or []) if isinstance(item, dict)]


def official_history(session_id: str) -> list:
    if not session_id:
        return []
    try:
        result = official_request(
            f"/webhook/chatbot/integrate/{INTEGRATE_ID}/message",
            {"sessionId": session_id},
        )
        data = result.get("data") or []
        if not isinstance(data, list):
            return []
        messages = []
        for item in data:
            if not isinstance(item, dict):
                continue
            raw = item.get("message")
            msg_time = format_list_time(
                item.get("gmtCreate") or item.get("gmtModified") or item.get("createTime") or item.get("createdAt") or ""
            )
            if isinstance(raw, str) and raw.strip():
                messages.append({"role": "user", "content": strip_output_hint(raw), "time": msg_time})
            elif isinstance(raw, list):
                texts = [part.get("content") for part in raw if isinstance(part, dict) and part.get("type") == "text"]
                joined = "\n".join(text for text in texts if text)
                if joined:
                    messages.append({"role": "user", "content": strip_output_hint(joined), "time": msg_time})
            assistants = item.get("assistant")
            if isinstance(assistants, list) and assistants:
                content = assistants[0].get("content") if isinstance(assistants[0], dict) else ""
                if content:
                    messages.append({"role": "bot", "content": clean_generated_text(content), "time": msg_time})
        return messages
    except Exception:
        return []


def hidden_ids(state: dict) -> set:
    items = state.get("hiddenIds")
    return {str(item) for item in items} if isinstance(items, list) else set()


def merged_sessions() -> list:
    state = load_state()
    hidden = hidden_ids(state)
    local = [item for item in public_conversations(state) if item.get("sessionId") not in hidden]
    current = str(state.get("sessionId") or "")
    for item in local:
        item["current"] = item.get("sessionId") == current
    return local


def touch_beat() -> None:
    global _last_beat
    _last_beat = time.time()


def normalize_references(raw) -> list[dict]:
    if not raw:
        return []
    items = raw
    if isinstance(raw, dict):
        items = raw.get("list") or raw.get("items") or raw.get("documents") or raw.get("refs") or [raw]
    if not isinstance(items, list):
        return []
    out = []
    for item in items:
        if isinstance(item, str):
            out.append({"title": item[:120], "url": "", "snippet": item[:4000]})
            continue
        if not isinstance(item, dict):
            continue
        title = item.get("title") or item.get("name") or item.get("docName") or item.get("documentName") or item.get("source") or "来源"
        url = item.get("url") or item.get("link") or item.get("sourceUrl") or item.get("docUrl") or item.get("href") or ""
        snippet = (
            item.get("snippet")
            or item.get("content")
            or item.get("text")
            or item.get("summary")
            or item.get("excerpt")
            or ""
        )
        out.append({"title": str(title)[:160], "url": str(url), "snippet": str(snippet)[:5000]})
    return out


def remember_sources(items: list[dict]) -> None:
    if not items:
        return
    with _lock:
        existing = {(s.get("url"), s.get("title")) for s in _source_cache}
        for item in items:
            key = (item.get("url"), item.get("title"))
            if key in existing:
                continue
            _source_cache.append(item)
            existing.add(key)
        del _source_cache[:-80]


def lookup_source(url: str, title: str) -> dict | None:
    with _lock:
        for item in reversed(_source_cache):
            if url and item.get("url") and item.get("url") == url:
                return item
        if title:
            for item in reversed(_source_cache):
                if title in (item.get("title") or "") or (item.get("title") or "") in title:
                    return item
    return None


def is_taxhu_host(host: str) -> bool:
    host = (host or "").lower()
    return host == "taxhu.com" or host.endswith(".taxhu.com")


def fetch_public_page(url: str) -> tuple[str, str]:
    req = Request(
        url,
        headers={
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/128.0.0.0 Safari/537.36",
            "Accept": "text/html,application/xhtml+xml",
            "Accept-Language": "zh-CN,zh;q=0.9",
        },
    )
    with http_open(req, timeout=20) as resp:
        raw = resp.read(400000).decode("utf-8", "replace")
    title_m = re_search_title(raw)
    text = strip_html(raw)
    return title_m, text[:6000]


def re_search_title(raw: str) -> str:
    m = re.search(r"<title>(.*?)</title>", raw, re.I | re.S)
    return re.sub(r"\s+", " ", m.group(1)).strip() if m else ""


def strip_html(raw: str) -> str:
    cleaned = re.sub(r"(?is)<script.*?>.*?</script>", " ", raw)
    cleaned = re.sub(r"(?is)<style.*?>.*?</style>", " ", cleaned)
    cleaned = re.sub(r"(?is)<[^>]+>", " ", cleaned)
    cleaned = html_lib.unescape(cleaned)
    return re.sub(r"\s+", " ", cleaned).strip()


def build_source_payload(url: str, title: str) -> dict:
    cached = lookup_source(url, title)
    host = urlparse(url).hostname if url else ""
    if cached and (cached.get("snippet") or cached.get("title")):
        body = cached.get("snippet") or ""
        html = "<p>" + html_lib.escape(body).replace("\n", "</p><p>") + "</p>" if body else "<p>已定位到来源标题，无需登录网站。</p>"
        return {
            "ok": True,
            "title": cached.get("title") or title or "来源",
            "url": cached.get("url") or url,
            "html": html,
            "needLogin": False,
        }
    if url and not is_taxhu_host(host or ""):
        try:
            page_title, text = fetch_public_page(url)
            if text and "请输入用户名" not in text and "m=user&f=login" not in text:
                return {
                    "ok": True,
                    "title": page_title or title or "来源",
                    "url": url,
                    "html": "<p>" + html_lib.escape(text[:5000]) + "</p>",
                    "needLogin": False,
                }
        except Exception as exc:
            log("public source skip: " + str(exc))
    return {
        "ok": True,
        "title": title or "来源说明",
        "url": url,
        "html": "<p>这条来源已在当前对话中给出。如需更多细节，直接继续追问即可，不必打开外部网站登录。</p>",
        "needLogin": False,
    }


def _export_dir() -> Path:
    folder = Path.home() / "Downloads"
    if not folder.is_dir():
        folder = DATA_DIR / "exports"
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def is_unlocked() -> bool:
    if os.environ.get("TAXHU_AI_UNLOCK") == "1":
        return True
    return _unlocked or is_device_authorized()


def _normalize_export_item(item: dict) -> dict | None:
    if not isinstance(item, dict):
        return None
    is_user = item.get("role") in {"user", "我"}
    role = "user" if is_user else "assistant"
    raw = str(item.get("markdown") or item.get("text") or item.get("content") or "")
    text = export_text(raw, strip_links=not is_user)
    if not text:
        return None
    return {
        "role": role,
        "text": text,
        "markdown": export_markdown_body(raw, strip_links=not is_user),
        "time": format_list_time(item.get("time") or item.get("createdAt") or ""),
    }


def gather_current_messages(extra=None) -> list[dict]:
    extra_msgs = []
    for item in extra if isinstance(extra, list) else []:
        normalized = _normalize_export_item(item)
        if normalized:
            extra_msgs.append(normalized)
    if extra_msgs:
        return extra_msgs
    state = load_state()
    current = str(state.get("sessionId") or "")
    conv = find_conversation(state, current) if current else None
    if not conv:
        return []
    out = []
    for item in conv.get("messages") or []:
        normalized = _normalize_export_item(item)
        if normalized:
            out.append(normalized)
    return out


def default_export_path(default_name: str) -> Path:
    desktop = Path.home() / "Desktop"
    folder = desktop if desktop.is_dir() else _export_dir()
    folder.mkdir(parents=True, exist_ok=True)
    dest = folder / default_name
    if not dest.exists():
        return dest
    stem, suffix = dest.stem, dest.suffix
    for index in range(2, 80):
        candidate = folder / f"{stem}-{index}{suffix}"
        if not candidate.exists():
            return candidate
    return folder / f"{stem}-{datetime.now().strftime('%H%M%S')}{suffix}"


def _commdlg_save_path(default_name: str, ext: str) -> tuple[Path | None, int]:
    import ctypes
    from ctypes import wintypes

    class OPENFILENAMEW(ctypes.Structure):
        _fields_ = [
            ("lStructSize", wintypes.DWORD),
            ("hwndOwner", wintypes.HWND),
            ("hInstance", wintypes.HINSTANCE),
            ("lpstrFilter", wintypes.LPCWSTR),
            ("lpstrCustomFilter", wintypes.LPWSTR),
            ("nMaxCustFilter", wintypes.DWORD),
            ("nFilterIndex", wintypes.DWORD),
            ("lpstrFile", wintypes.LPWSTR),
            ("nMaxFile", wintypes.DWORD),
            ("lpstrFileTitle", wintypes.LPWSTR),
            ("nMaxFileTitle", wintypes.DWORD),
            ("lpstrInitialDir", wintypes.LPCWSTR),
            ("lpstrTitle", wintypes.LPCWSTR),
            ("Flags", wintypes.DWORD),
            ("nFileOffset", wintypes.WORD),
            ("nFileExtension", wintypes.WORD),
            ("lpstrDefExt", wintypes.LPCWSTR),
            ("lCustData", wintypes.LPARAM),
            ("lpfnHook", ctypes.c_void_p),
            ("lpTemplateName", wintypes.LPCWSTR),
            ("pvReserved", ctypes.c_void_p),
            ("dwReserved", wintypes.DWORD),
            ("FlagsEx", wintypes.DWORD),
        ]

    OFN_OVERWRITEPROMPT = 0x00000002
    OFN_PATHMUSTEXIST = 0x00000800
    OFN_NOCHANGEDIR = 0x00000008
    OFN_EXPLORER = 0x00080000
    OFN_HIDEREADONLY = 0x00000004

    buf = ctypes.create_unicode_buffer(default_name, 1024)
    if ext == "pdf":
        filter_text = "PDF 文件 (*.pdf)\0*.pdf\0所有文件 (*.*)\0*.*\0"
        title = "选择 PDF 保存位置"
        defext = "pdf"
    elif ext == "md":
        filter_text = "Markdown 文件 (*.md)\0*.md\0所有文件 (*.*)\0*.*\0"
        title = "选择 Markdown 保存位置"
        defext = "md"
    elif ext == "auto":
        filter_text = "Word 文档 (*.docx)\0*.docx\0PDF 文件 (*.pdf)\0*.pdf\0Markdown 文件 (*.md)\0*.md\0"
        title = "选择本轮对话的保存位置"
        defext = "docx"
    else:
        filter_text = "Word 文档 (*.docx)\0*.docx\0所有文件 (*.*)\0*.*\0"
        title = "选择 Word 保存位置"
        defext = "docx"
    filter_buf = ctypes.create_unicode_buffer(filter_text)
    ofn = OPENFILENAMEW()
    ofn.lStructSize = ctypes.sizeof(OPENFILENAMEW)
    ofn.hwndOwner = 0
    ofn.lpstrFilter = ctypes.cast(filter_buf, wintypes.LPCWSTR)
    ofn.lpstrDefExt = defext
    ofn.lpstrTitle = title
    ofn.lpstrFile = ctypes.cast(buf, wintypes.LPWSTR)
    ofn.nMaxFile = 1024
    ofn.lpstrInitialDir = str(Path.home() / "Desktop")
    ofn.Flags = OFN_OVERWRITEPROMPT | OFN_PATHMUSTEXIST | OFN_NOCHANGEDIR | OFN_EXPLORER | OFN_HIDEREADONLY
    ofn.nFilterIndex = 1
    if ctypes.windll.comdlg32.GetSaveFileNameW(ctypes.byref(ofn)):
        chosen = Path(buf.value.strip())
        suffix = chosen.suffix.lower()
        if ext == "auto":
            if suffix not in {".docx", ".pdf", ".md"}:
                chosen = chosen.with_suffix(".docx")
        elif chosen.suffix.lower() != f".{ext}":
            chosen = chosen.with_suffix(f".{ext}")
        return chosen, 0
    return None, int(ctypes.windll.comdlg32.CommDlgExtendedError())


def ask_save_path(default_name: str, ext: str) -> Path | None:
    box: dict = {"path": None, "error": 0}

    def worker() -> None:
        path, error = _commdlg_save_path(default_name, ext)
        box["path"] = path
        box["error"] = error

    thread = threading.Thread(target=worker, daemon=True)
    thread.start()
    thread.join(timeout=300)
    if box.get("path"):
        return box["path"]
    if box.get("error"):
        return default_export_path(default_name)
    return None


def _plain_messages(messages: list) -> list[dict]:
    out = []
    user_label = current_user_name()
    for item in messages:
        if not isinstance(item, dict):
            continue
        is_user = item.get("role") in {"user", "我", user_label}
        kind = "user" if is_user else "assistant"
        name = user_label if is_user else "助手"
        stamp = format_list_time(item.get("time") or item.get("createdAt") or "")
        heading = f"{name}  {stamp}" if stamp else name
        raw = str(item.get("markdown") or item.get("text") or item.get("content") or "")
        text = export_text(raw, strip_links=not is_user)
        if text:
            out.append({"role": heading, "kind": kind, "text": text, "markdown": export_markdown_body(raw, strip_links=not is_user)})
    return out


def export_md(messages: list[dict], dest: Path) -> None:
    items = []
    user_label = current_user_name()
    for item in messages:
        if not isinstance(item, dict):
            continue
        is_user = item.get("role") in {"user", "我", user_label} or item.get("kind") == "user"
        name = user_label if is_user else "助手"
        stamp = format_list_time(item.get("time") or item.get("createdAt") or "")
        heading = f"{name}  {stamp}" if stamp else name
        raw = str(item.get("markdown") or item.get("text") or item.get("content") or "")
        text = export_markdown_body(raw, strip_links=not is_user)
        if text:
            items.append({"role": heading, "text": text})
    if not items:
        raise RuntimeError("当前没有可导出的对话")
    parts = [f"# {APP_NAME}", "", f"> 导出时间：{now_text()}", ""]
    for item in items:
        parts.append(f"## {item['role']}")
        parts.append("")
        parts.append(item["text"].rstrip())
        parts.append("")
    dest.write_text("\n".join(parts).rstrip() + "\n", encoding="utf-8")


def _docx_spacing(paragraph, after=6, before=0, line=18) -> None:
    from docx.shared import Pt

    fmt = paragraph.paragraph_format
    fmt.space_after = Pt(after)
    fmt.space_before = Pt(before)
    fmt.line_spacing = Pt(line)


def export_docx(messages: list[dict], dest: Path) -> None:
    from docx import Document
    from docx.oxml.ns import qn
    from docx.shared import Pt, RGBColor

    doc = Document()
    style = doc.styles["Normal"]
    style.font.name = "Microsoft YaHei"
    style.font.size = Pt(11)
    style.paragraph_format.space_after = Pt(6)
    style.paragraph_format.space_before = Pt(0)
    style.paragraph_format.line_spacing = Pt(18)
    style._element.rPr.rFonts.set(qn("w:eastAsia"), "微软雅黑")
    title = doc.add_heading(APP_NAME, level=0)
    for run in title.runs:
        run.font.name = "Microsoft YaHei"
        run._element.rPr.rFonts.set(qn("w:eastAsia"), "微软雅黑")
    meta = doc.add_paragraph("导出时间：" + now_text())
    _docx_spacing(meta, after=10, before=0)
    for item in messages:
        head = doc.add_paragraph()
        _docx_spacing(head, after=4, before=10)
        run = head.add_run(item["role"])
        run.bold = True
        run.font.color.rgb = RGBColor(0xB4, 0x23, 0x18) if item.get("kind") == "assistant" else RGBColor(0x12, 0x3A, 0x6B)
        for line in collapse_export_lines(item["text"]):
            para = doc.add_paragraph(line)
            after = 2 if _LIST_LINE.match(line) else 6
            _docx_spacing(para, after=after, before=0)
    doc.save(dest)


def export_pdf(messages: list[dict], dest: Path) -> None:
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import cm
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.platypus import Paragraph, SimpleDocTemplate

    font_path = None
    for cand in [
        Path(r"C:\Windows\Fonts\msyh.ttc"),
        Path(r"C:\Windows\Fonts\msyh.ttf"),
        Path(r"C:\Windows\Fonts\simsun.ttc"),
        Path(r"C:\Windows\Fonts\simhei.ttf"),
    ]:
        if cand.is_file():
            font_path = cand
            break
    if font_path is None:
        raise RuntimeError("本机缺少中文字体，无法导出 PDF")
    font_name = "AppCJK"
    try:
        pdfmetrics.registerFont(TTFont(font_name, str(font_path), subfontIndex=0))
    except Exception:
        pdfmetrics.registerFont(TTFont(font_name, str(font_path)))
    title_style = ParagraphStyle("t", fontName=font_name, fontSize=18, leading=26, spaceAfter=10)
    meta_style = ParagraphStyle("m", fontName=font_name, fontSize=10, leading=16, textColor="#5c675e", spaceAfter=14)
    role_style = ParagraphStyle("r", fontName=font_name, fontSize=12, leading=18, textColor="#8d1a12", spaceBefore=10, spaceAfter=4)
    user_role_style = ParagraphStyle("ur", fontName=font_name, fontSize=12, leading=18, textColor="#123A6B", spaceBefore=10, spaceAfter=4)
    body_style = ParagraphStyle("b", fontName=font_name, fontSize=11, leading=18, spaceAfter=6, spaceBefore=0)
    list_style = ParagraphStyle("l", fontName=font_name, fontSize=11, leading=18, spaceAfter=2, spaceBefore=0, leftIndent=12)
    doc = SimpleDocTemplate(str(dest), pagesize=A4, leftMargin=2 * cm, rightMargin=2 * cm, topMargin=2 * cm, bottomMargin=2 * cm)
    story = [Paragraph(APP_NAME, title_style), Paragraph("导出时间：" + now_text(), meta_style)]
    for item in messages:
        heading_style = user_role_style if item.get("kind") == "user" else role_style
        story.append(Paragraph(html_lib.escape(item["role"]), heading_style))
        for line in collapse_export_lines(item["text"]):
            style = list_style if _LIST_LINE.match(line) else body_style
            story.append(Paragraph(html_lib.escape(line), style))
    doc.build(story)


def export_conversation(fmt: str, dest_format_messages: list, dest: Path | None = None) -> Path:
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    if dest is None:
        suffix = ".md" if fmt == "md" else ".pdf" if fmt == "pdf" else ".docx"
        dest = _export_dir() / f"税务问答-{stamp}{suffix}"
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    if fmt == "md":
        export_md(dest_format_messages, dest)
        return dest
    cleaned = _plain_messages(dest_format_messages)
    if not cleaned:
        raise RuntimeError("当前没有可导出的对话")
    if fmt == "pdf":
        export_pdf(cleaned, dest)
        return dest
    export_docx(cleaned, dest)
    return dest


def _is_placeholder_text(text: str) -> bool:
    cleaned = str(text or "").strip()
    return cleaned in {"", "正在作答…", "正在作答", "排队中…", "排队中"}


def build_full_context(session_id: str, current_text: str) -> str:
    user = current_user_name()
    parts = []
    seen_user = ""
    state = load_state()
    conv = find_conversation(state, session_id)
    current = strip_output_hint(current_text).rstrip()
    for item in (conv.get("messages") if conv else None) or []:
        if not isinstance(item, dict):
            continue
        is_user = item.get("role") in {"user", "我"}
        body = export_markdown_body(item.get("content") or item.get("text") or "", strip_links=not is_user)
        if not body or _is_placeholder_text(body):
            continue
        if is_user:
            if body == current or body == seen_user:
                continue
            seen_user = body
        name = user if is_user else "助手"
        stamp = format_list_time(item.get("time") or "")
        head = f"{name}  {stamp}" if stamp else name
        parts.append(head + "：\n" + body)
    if current:
        parts.append(user + "  " + now_text() + "：\n" + current)
    return with_output_hint("\n\n".join(parts))


def chat_stream(text: str, session_id: str = ""):
    session_id = str(session_id or "").strip()
    if not session_id:
        session_id = str(load_state().get("sessionId") or "") or begin_fresh_session()
    ticket, token = ensure_auth()
    payload = {
        "chatbotId": CHATBOT_ID,
        "chatbotModelId": MODEL_ID,
        "sessionId": session_id,
        "messageType": "text",
        "text": {"content": text},
    }
    body = json.dumps(payload).encode("utf-8")
    req = Request(
        f"{DOMAIN}/webhook/chatbot/chat/{INTEGRATE_ID}",
        data=body,
        headers={
            "Content-Type": "application/json",
            "Accept": "text/event-stream",
            "User-Agent": UA,
            "X-Request-Token": token,
            "X-Account-Session-Ticket": ticket,
        },
        method="POST",
    )
    try:
        resp = http_open(req, timeout=180)
    except HTTPError as exc:
        if exc.code in {400, 401, 403}:
            ticket, token = ensure_auth(force=True)
            req = Request(
                f"{DOMAIN}/webhook/chatbot/chat/{INTEGRATE_ID}",
                data=body,
                headers={
                    "Content-Type": "application/json",
                    "Accept": "text/event-stream",
                    "User-Agent": UA,
                    "X-Request-Token": token,
                    "X-Account-Session-Ticket": ticket,
                },
                method="POST",
            )
            resp = http_open(req, timeout=180)
        else:
            raise
    return resp, session_id


class Handler(BaseHTTPRequestHandler):
    server_version = "TaxhuAIDesk/1.0"

    def log_message(self, fmt, *args):
        return

    def _send(self, code: int, body: bytes, content_type: str) -> None:
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        touch_beat()
        path = self.path.split("?", 1)[0]
        query = parse_qs(urlparse(self.path).query)
        if path in {"/", "/index.html"} and not is_unlocked():
            gate = (WEB_DIR / "gate.html").resolve()
            if gate.is_file():
                self._send(200, gate.read_bytes(), "text/html; charset=utf-8")
                return
            self._send(403, "本机未授权".encode("utf-8"), "text/plain; charset=utf-8")
            return
        if path.startswith("/api/") and path not in {"/api/license"} and not is_unlocked():
            self._send(401, json.dumps({"ok": False, "error": "未授权"}, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")
            return
        if path == "/api/license":
            self._send(
                200,
                json.dumps(
                    {"ok": license_is_valid(), "machine": machine_code(), "macs": machine_macs()},
                    ensure_ascii=False,
                ).encode("utf-8"),
                "application/json; charset=utf-8",
            )
            return
        if path == "/api/avatar":
            if AVATAR_PATH.is_file():
                self._send(200, AVATAR_PATH.read_bytes(), "image/png")
            else:
                icon = WEB_DIR / "icon.png"
                self._send(200, icon.read_bytes() if icon.is_file() else b"", "image/png")
            return
        if path == "/api/ping":
            self._send(200, b'{"ok":true}', "application/json")
            return
        if path == "/api/source":
            src_url = unquote((query.get("url") or [""])[0])
            src_title = unquote((query.get("title") or [""])[0])
            payload = build_source_payload(src_url, src_title)
            self._send(200, json.dumps(payload, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")
            return
        if path == "/api/state":
            try:
                state = load_state()
                payload = {
                    "ok": True,
                    "welcome": WELCOME,
                    "welcomeDetail": WELCOME_DETAIL,
                    "questions": QUESTIONS,
                    "sessionId": state.get("sessionId") or "",
                    "conversations": merged_sessions(),
                    "userName": current_user_name(),
                    "avatarUrl": "/api/avatar?t=" + str(int(AVATAR_PATH.stat().st_mtime) if AVATAR_PATH.is_file() else 0),
                }
                self._send(200, json.dumps(payload, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")
            except Exception as exc:
                self._send(502, json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")
            return

        if path == "/api/sessions":
            self._send(200, json.dumps({"ok": True, "conversations": merged_sessions()}, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")
            return

        if path == "/api/history":
            session_id = (query.get("sessionId") or [""])[0]
            messages = session_messages(session_id)
            self._send(
                200,
                json.dumps({"ok": True, "sessionId": session_id, "messages": messages}, ensure_ascii=False).encode("utf-8"),
                "application/json; charset=utf-8",
            )
            return

        rel = self.path.split("?", 1)[0].lstrip("/")
        if rel in {"", "index.html"}:
            rel = "index.html"
        web_root = WEB_DIR.resolve()
        target = (web_root / rel).resolve()
        if web_root not in target.parents and target != web_root / "index.html":
            self._send(403, b"forbidden", "text/plain")
            return
        if not str(target).startswith(str(web_root)):
            self._send(403, b"forbidden", "text/plain")
            return
        if not target.is_file():
            self._send(404, b"not found", "text/plain")
            return
        data = target.read_bytes()
        ctype = {
            ".html": "text/html; charset=utf-8",
            ".css": "text/css; charset=utf-8",
            ".js": "text/javascript; charset=utf-8",
            ".png": "image/png",
            ".svg": "image/svg+xml",
            ".ico": "image/x-icon",
        }.get(target.suffix.lower(), "application/octet-stream")
        self._send(200, data, ctype)

    def do_POST(self):
        touch_beat()
        path = self.path.split("?", 1)[0]
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length else b"{}"
        try:
            payload = json.loads(raw.decode("utf-8") or "{}")
        except json.JSONDecodeError:
            payload = {}

        if not is_unlocked():
            self._send(401, json.dumps({"ok": False, "error": "未授权"}, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")
            return

        if path == "/api/profile":
            name = normalize_user_name(payload.get("userName") or payload.get("name"))
            if not name:
                self._send(400, json.dumps({"ok": False, "error": "请输入姓名"}, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")
                return
            save_identity(name)
            if payload.get("avatar"):
                try:
                    save_avatar_from_data_url(str(payload.get("avatar") or ""))
                except Exception as exc:
                    self._send(400, json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")
                    return
            self._send(
                200,
                json.dumps({"ok": True, "userName": name, "avatarUrl": "/api/avatar?t=" + str(int(time.time()))}, ensure_ascii=False).encode("utf-8"),
                "application/json; charset=utf-8",
            )
            return

        if path == "/api/reset":
            sid = begin_fresh_session()
            self._send(200, json.dumps({"ok": True, "sessionId": sid, "conversations": merged_sessions()}, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")
            return

        if path == "/api/clear":
            with _lock:
                state = load_state()
                current = str(state.get("sessionId") or "")
                state["conversations"] = [
                    item for item in conversations_of(state)
                    if not (isinstance(item, dict) and item.get("sessionId") == current)
                ]
                hidden = hidden_ids(state)
                if current:
                    hidden.add(current)
                state["hiddenIds"] = sorted(hidden)
                save_state(state)
            sid = begin_fresh_session()
            self._send(200, json.dumps({"ok": True, "sessionId": sid, "conversations": merged_sessions()}, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")
            return

        if path == "/api/export":
            fmt = str(payload.get("format") or "docx").lower()
            messages = payload.get("messages") or []
            if payload.get("all"):
                messages = gather_current_messages(messages)
            if not isinstance(messages, list) or not messages:
                self._send(400, json.dumps({"error": "当前没有可导出的对话"}, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")
                return
            dest = None
            raw_path = str(payload.get("savePath") or "").strip()
            if raw_path:
                dest = Path(raw_path)
                if fmt == "auto":
                    suffix = dest.suffix.lower()
                    fmt = "pdf" if suffix == ".pdf" else "md" if suffix == ".md" else "docx"
            elif payload.get("choosePath", True):
                stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
                if payload.get("all"):
                    default_name = f"本轮对话-{stamp}.docx"
                    dialog_ext = "auto"
                elif fmt == "md":
                    default_name = f"税务问答-{stamp}.md"
                    dialog_ext = "md"
                else:
                    default_name = f"税务问答-{stamp}.{('pdf' if fmt == 'pdf' else 'docx')}"
                    dialog_ext = fmt
                dest = ask_save_path(default_name, dialog_ext)
                if dest is not None and (payload.get("all") or fmt == "auto"):
                    suffix = dest.suffix.lower()
                    fmt = "pdf" if suffix == ".pdf" else "md" if suffix == ".md" else "docx"
                if dest is None:
                    self._send(200, json.dumps({"ok": False, "cancelled": True}, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")
                    return
            try:
                path_out = export_conversation(fmt, messages, dest)
            except Exception as exc:
                self._send(500, json.dumps({"error": str(exc)}, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")
                return
            self._send(
                200,
                json.dumps({"ok": True, "path": str(path_out)}, ensure_ascii=False).encode("utf-8"),
                "application/json; charset=utf-8",
            )
            return

        if path == "/api/open":
            session_id = str(payload.get("sessionId") or "")
            with _lock:
                state = load_state()
                state["sessionId"] = session_id
                state["freshSession"] = False
                retired = {str(item) for item in (state.get("retiredSessionIds") or []) if item}
                retired.discard(session_id)
                state["retiredSessionIds"] = sorted(retired)
                save_state(state)
            messages = session_messages(session_id)
            self._send(
                200,
                json.dumps({"ok": True, "sessionId": session_id, "messages": messages, "conversations": merged_sessions()}, ensure_ascii=False).encode("utf-8"),
                "application/json; charset=utf-8",
            )
            return

        if path != "/api/chat":
            self._send(404, b'{"error":"not found"}', "application/json")
            return

        text = str(payload.get("text") or "").strip()
        if not text:
            self._send(400, json.dumps({"error": "请先输入问题"}, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")
            return
        requested_id = str(payload.get("sessionId") or "").strip()
        if not requested_id:
            requested_id = str(load_state().get("sessionId") or "") or begin_fresh_session()
        prompt = build_full_context(requested_id, text)
        begin_user_turn(requested_id, text)

        self.close_connection = True
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Connection", "close")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("X-Accel-Buffering", "no")
        self.end_headers()

        def write_sse(payload: dict) -> None:
            self.wfile.write(("data: " + json.dumps(payload, ensure_ascii=False) + "\n\n").encode("utf-8"))
            self.wfile.flush()

        _stream_begin()
        try:
            write_sse({"status": "start", "content": "", "done": False})
            with _chat_gate:
                try:
                    resp, requested_id = chat_stream(prompt, requested_id)
                except Exception as exc:
                    write_sse({"error": str(exc), "done": True})
                    return

                buf = b""
                latest_session = ""
                latest_content = ""
                sent_done = False
                try:
                    with resp:
                        while True:
                            chunk = resp.read(256)
                            if not chunk:
                                break
                            buf += chunk
                            while b"\n" in buf:
                                line, buf = buf.split(b"\n", 1)
                                text_line = line.decode("utf-8", "replace").strip()
                                if not text_line.startswith("data:"):
                                    continue
                                raw_event = text_line[5:].strip()
                                if not raw_event:
                                    continue
                                try:
                                    event = json.loads(raw_event)
                                except json.JSONDecodeError:
                                    continue
                                if event.get("sessionId"):
                                    latest_session = event["sessionId"]
                                if event.get("content"):
                                    latest_content = clean_generated_text(event.get("content") or latest_content)
                                refs = normalize_references(event.get("references"))
                                if refs:
                                    remember_sources(refs)
                                status = event.get("status")
                                done = is_terminal_chat_status(status)
                                out = {
                                    "content": clean_generated_text(event.get("content") or latest_content),
                                    "status": status,
                                    "sessionId": event.get("sessionId") or latest_session or requested_id,
                                    "references": refs,
                                    "done": done,
                                }
                                write_sse(out)
                                if done:
                                    sent_done = True
                                    break
                            if sent_done:
                                break
                    if not sent_done:
                        write_sse({
                            "content": latest_content,
                            "status": "Finished",
                            "sessionId": latest_session or requested_id,
                            "references": [],
                            "done": True,
                        })
                        sent_done = True
                except Exception as exc:
                    try:
                        write_sse({"error": str(exc), "content": latest_content, "done": True})
                    except Exception:
                        pass
                save_id = requested_id or latest_session
                if save_id:
                    finish_bot_turn(save_id, latest_content)
        finally:
            _stream_end()


def port_open(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.4)
        return sock.connect_ex((HOST, port)) == 0


def open_embedded_window(url: str) -> None:
    import webview

    webview.create_window(
        APP_NAME,
        url,
        width=1220,
        height=820,
        min_size=(880, 600),
        text_select=True,
        confirm_close=False,
    )
    webview.start(gui="edgechromium", debug=False)


def main() -> int:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    url = f"http://{HOST}:{PORT}/"
    already = port_open(PORT)
    httpd = None
    if not already:
        httpd = ThreadingHTTPServer((HOST, PORT), Handler)
        thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        thread.start()
        for _ in range(30):
            if port_open(PORT):
                break
            time.sleep(0.1)
        log(APP_NAME + " 本地窗口已启动")
    else:
        log(APP_NAME + " 已在运行，直接打开窗口")

    if os.environ.get("TAXHU_AI_NO_WINDOW") == "1":
        try:
            while True:
                time.sleep(1)
        except KeyboardInterrupt:
            pass
        if httpd:
            httpd.shutdown()
        return 0

    try:
        open_embedded_window(url)
    except Exception as exc:
        log("无法打开内嵌窗口：" + str(exc))
        if httpd:
            httpd.shutdown()
        return 1
    if httpd:
        httpd.shutdown()
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except URLError as exc:
        log("网络连不上问答服务：" + str(exc.reason if hasattr(exc, "reason") else exc))
        raise SystemExit(1)
    except Exception as exc:
        log("启动失败：" + str(exc))
        raise SystemExit(1)
