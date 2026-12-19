"""Google ecosystem tools for MahanAI models (Gmail, Calendar, Drive, Docs, Sheets,
Slides, Tasks, Contacts, YouTube). Uses the account signed in via /google-ecosystem.

Every state-changing tool asks the user for approval first (unless autonomous mode).
"""

from __future__ import annotations

import base64
import json
import re
from email.message import EmailMessage
from pathlib import Path
from typing import Any, Callable
from urllib.parse import quote

import httpx

from . import colors as C
from . import google_auth

SCOPES = [
    "https://www.googleapis.com/auth/gmail.modify",
    "https://www.googleapis.com/auth/gmail.send",
    "https://www.googleapis.com/auth/calendar",
    "https://www.googleapis.com/auth/drive",
    "https://www.googleapis.com/auth/documents",
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/presentations",
    "https://www.googleapis.com/auth/tasks",
    "https://www.googleapis.com/auth/contacts.readonly",
    "https://www.googleapis.com/auth/youtube.readonly",
]

MAX_OUT = 20000
GMAIL = "https://gmail.googleapis.com/gmail/v1/users/me"
CAL = "https://www.googleapis.com/calendar/v3"
DRIVE = "https://www.googleapis.com/drive/v3"
DRIVE_UP = "https://www.googleapis.com/upload/drive/v3"
DOCS = "https://docs.googleapis.com/v1/documents"
SHEETS = "https://sheets.googleapis.com/v4/spreadsheets"
SLIDES = "https://slides.googleapis.com/v1/presentations"
TASKS = "https://tasks.googleapis.com/tasks/v1"
PEOPLE = "https://people.googleapis.com/v1"
YT = "https://www.googleapis.com/youtube/v3"


class GoogleToolError(Exception):
    pass


def _req(method: str, url: str, *, params=None, json_body=None, content=None, headers=None, raw=False):
    try:
        token = google_auth.get_access_token()
    except google_auth.GoogleAuthError as e:
        raise GoogleToolError(str(e)) from e
    h = {"Authorization": f"Bearer {token}", **(headers or {})}
    try:
        r = httpx.request(method, url, params=params, json=json_body, content=content, headers=h, timeout=60)
    except httpx.HTTPError as e:
        raise GoogleToolError(f"Network error: {e}") from e
    if r.status_code >= 400:
        try:
            err = r.json().get("error", {})
            msg = err.get("message", r.text) if isinstance(err, dict) else str(err)
        except Exception:
            msg = r.text
        if r.status_code == 401:
            raise GoogleToolError("Google credentials rejected/expired. Run /google-ecosystem and sign in again.")
        if r.status_code == 403 and "insufficient" in msg.lower():
            raise GoogleToolError("Missing permission for this Google service. Run /google-ecosystem → Sign in again to grant all scopes.")
        if r.status_code == 403 and "has not been used" in msg.lower():
            raise GoogleToolError(f"That Google API is not enabled in your Cloud project: {msg}")
        raise GoogleToolError(f"Google API error {r.status_code}: {msg[:400]}")
    if raw:
        return r
    return r.json() if r.content else {}


def _approve(summary: str) -> None:
    from . import tools

    if tools.is_autonomous_mode():
        print(f"\n{C.DIM}  [AUTO] Google: {summary}{C.RST}", flush=True)
        return
    print(f"\n{C.WARN}  Google action{C.RST}\n  {summary}")
    print(f"  {C.OK}[A]{C.RST} Allow    {C.ERR}[D]{C.RST} Deny")
    if tools._read_input("  > ").lower() not in ("a", "allow", "y", "yes"):
        raise GoogleToolError("Denied by the user.")


def _clip(obj: Any) -> str:
    s = obj if isinstance(obj, str) else json.dumps(obj, ensure_ascii=False)
    return s if len(s) <= MAX_OUT else s[:MAX_OUT] + f"\n…[truncated {len(s) - MAX_OUT} chars]"


def _hdr(msg: dict, name: str) -> str:
    for h in msg.get("payload", {}).get("headers", []):
        if h["name"].lower() == name.lower():
            return h["value"]
    return ""


def _body_text(payload: dict) -> str:
    def dec(d: str) -> str:
        return base64.urlsafe_b64decode(d + "=" * (-len(d) % 4)).decode("utf-8", "replace")

    if payload.get("mimeType", "").startswith("text/plain") and payload.get("body", {}).get("data"):
        return dec(payload["body"]["data"])
    for p in payload.get("parts", []) or []:
        t = _body_text(p)
        if t:
            return t
    if payload.get("mimeType") == "text/html" and payload.get("body", {}).get("data"):
        return re.sub(r"<[^>]+>", " ", dec(payload["body"]["data"]))
    return ""


def _mime(a: dict) -> EmailMessage:
    m = EmailMessage()
    m["To"] = a["to"]
    if a.get("cc"):
        m["Cc"] = a["cc"]
    if a.get("bcc"):
        m["Bcc"] = a["bcc"]
    m["Subject"] = a.get("subject", "")
    m.set_content(a.get("body", ""))
    return m


def _raw(m: EmailMessage) -> str:
    return base64.urlsafe_b64encode(m.as_bytes()).decode()


# ── Gmail ──────────────────────────────────────────────────────────────────────
def gmail_search(a):
    q = {"q": a.get("query", ""), "maxResults": min(int(a.get("max_results", 10)), 25)}
    ids = _req("GET", f"{GMAIL}/messages", params=q).get("messages", [])
    out = []
    for i in ids:
        m = _req("GET", f"{GMAIL}/messages/{i['id']}", params={"format": "metadata", "metadataHeaders": ["From", "Subject", "Date"]})
        out.append({"id": i["id"], "from": _hdr(m, "From"), "subject": _hdr(m, "Subject"), "date": _hdr(m, "Date"), "snippet": m.get("snippet", "")})
    return out


def gmail_read(a):
    m = _req("GET", f"{GMAIL}/messages/{a['message_id']}", params={"format": "full"})
    return {"id": m["id"], "from": _hdr(m, "From"), "to": _hdr(m, "To"), "subject": _hdr(m, "Subject"),
            "date": _hdr(m, "Date"), "body": _body_text(m.get("payload", {}))[:12000]}


def gmail_send(a):
    _approve(f"SEND EMAIL as {google_auth.active_email()}\n  To: {a['to']}\n  Subject: {a.get('subject','')}\n  Body: {a.get('body','')[:400]}")
    r = _req("POST", f"{GMAIL}/messages/send", json_body={"raw": _raw(_mime(a))})
    return {"sent": True, "id": r.get("id")}


def gmail_draft(a):
    _approve(f"Create Gmail draft to {a['to']}: {a.get('subject','')}")
    r = _req("POST", f"{GMAIL}/drafts", json_body={"message": {"raw": _raw(_mime(a))}})
    return {"draft_id": r.get("id")}


def gmail_trash(a):
    _approve(f"Move Gmail message {a['message_id']} to trash")
    _req("POST", f"{GMAIL}/messages/{a['message_id']}/trash")
    return {"trashed": True}


# ── Calendar ───────────────────────────────────────────────────────────────────
def calendar_list_events(a):
    p = {"singleEvents": "true", "orderBy": "startTime", "maxResults": min(int(a.get("max_results", 10)), 50)}
    if a.get("time_min"):
        p["timeMin"] = a["time_min"]
    else:
        import datetime as dt
        p["timeMin"] = dt.datetime.now(dt.timezone.utc).isoformat()
    if a.get("time_max"):
        p["timeMax"] = a["time_max"]
    items = _req("GET", f"{CAL}/calendars/{quote(a.get('calendar_id','primary'))}/events", params=p).get("items", [])
    return [{"id": e["id"], "summary": e.get("summary"), "start": e.get("start"), "end": e.get("end"),
             "location": e.get("location"), "attendees": [x.get("email") for x in e.get("attendees", [])]} for e in items]


def calendar_create_event(a):
    tz = a.get("timezone", "UTC")
    ev = {"summary": a["summary"], "description": a.get("description", ""), "location": a.get("location", ""),
          "start": {"dateTime": a["start"], "timeZone": tz}, "end": {"dateTime": a["end"], "timeZone": tz}}
    if a.get("attendees"):
        ev["attendees"] = [{"email": e} for e in a["attendees"]]
    _approve(f"Create calendar event '{a['summary']}' {a['start']} → {a['end']} attendees={a.get('attendees', [])}")
    r = _req("POST", f"{CAL}/calendars/{quote(a.get('calendar_id','primary'))}/events", params={"sendUpdates": "all"}, json_body=ev)
    return {"id": r.get("id"), "link": r.get("htmlLink")}


def calendar_delete_event(a):
    _approve(f"Delete calendar event {a['event_id']}")
    _req("DELETE", f"{CAL}/calendars/{quote(a.get('calendar_id','primary'))}/events/{a['event_id']}")
    return {"deleted": True}


# ── Drive ──────────────────────────────────────────────────────────────────────
def drive_search(a):
    q = a.get("query", "")
    if q and "=" not in q and " contains " not in q:  # plain text → name/fulltext search
        q = f"fullText contains '{q.replace(chr(39), chr(92) + chr(39))}'"
    p = {"q": q or None, "pageSize": min(int(a.get("max_results", 15)), 50), "fields": "files(id,name,mimeType,modifiedTime,webViewLink,size)"}
    return _req("GET", f"{DRIVE}/files", params={k: v for k, v in p.items() if v}).get("files", [])


_EXPORT = {"application/vnd.google-apps.document": "text/plain", "application/vnd.google-apps.spreadsheet": "text/csv",
           "application/vnd.google-apps.presentation": "text/plain"}


def drive_read(a):
    meta = _req("GET", f"{DRIVE}/files/{a['file_id']}", params={"fields": "id,name,mimeType,size"})
    mt = meta["mimeType"]
    if mt in _EXPORT:
        r = _req("GET", f"{DRIVE}/files/{a['file_id']}/export", params={"mimeType": _EXPORT[mt]}, raw=True)
    else:
        if int(meta.get("size", 0) or 0) > 5_000_000:
            raise GoogleToolError("File larger than 5 MB; not reading.")
        r = _req("GET", f"{DRIVE}/files/{a['file_id']}", params={"alt": "media"}, raw=True)
    return {"name": meta["name"], "mimeType": mt, "content": r.text[:15000]}


def drive_upload(a):
    _approve(f"Upload '{a['name']}' to Google Drive ({len(a.get('content',''))} chars)")
    meta = {"name": a["name"], **({"parents": [a["folder_id"]]} if a.get("folder_id") else {})}
    mime = a.get("mime_type", "text/plain")
    b = "mahanai-boundary"
    body = (f"--{b}\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n{json.dumps(meta)}\r\n"
            f"--{b}\r\nContent-Type: {mime}\r\n\r\n{a.get('content','')}\r\n--{b}--").encode()
    r = _req("POST", f"{DRIVE_UP}/files", params={"uploadType": "multipart", "fields": "id,name,webViewLink"},
             content=body, headers={"Content-Type": f"multipart/related; boundary={b}"})
    return r


def drive_create_folder(a):
    _approve(f"Create Drive folder '{a['name']}'")
    return _req("POST", f"{DRIVE}/files", params={"fields": "id,name,webViewLink"},
                json_body={"name": a["name"], "mimeType": "application/vnd.google-apps.folder"})


def drive_trash(a):
    _approve(f"Move Drive file {a['file_id']} to trash")
    _req("PATCH", f"{DRIVE}/files/{a['file_id']}", json_body={"trashed": True})
    return {"trashed": True}


# ── Docs ───────────────────────────────────────────────────────────────────────
def docs_read(a):
    d = _req("GET", f"{DOCS}/{a['document_id']}")
    text = "".join(el.get("textRun", {}).get("content", "")
                   for c in d.get("body", {}).get("content", []) for el in c.get("paragraph", {}).get("elements", []))
    return {"title": d.get("title"), "text": text[:15000]}


def docs_create(a):
    _approve(f"Create Google Doc '{a['title']}'")
    d = _req("POST", DOCS, json_body={"title": a["title"]})
    if a.get("content"):
        _req("POST", f"{DOCS}/{d['documentId']}:batchUpdate",
             json_body={"requests": [{"insertText": {"location": {"index": 1}, "text": a["content"]}}]})
    return {"document_id": d["documentId"], "url": f"https://docs.google.com/document/d/{d['documentId']}/edit"}


def docs_append(a):
    _approve(f"Append text to Google Doc {a['document_id']}")
    d = _req("GET", f"{DOCS}/{a['document_id']}")
    end = d["body"]["content"][-1]["endIndex"] - 1
    _req("POST", f"{DOCS}/{a['document_id']}:batchUpdate",
         json_body={"requests": [{"insertText": {"location": {"index": end}, "text": a["text"]}}]})
    return {"appended": True}


# ── Sheets ─────────────────────────────────────────────────────────────────────
def sheets_read(a):
    return _req("GET", f"{SHEETS}/{a['spreadsheet_id']}/values/{quote(a['range'])}")


def sheets_write(a):
    _approve(f"Write {len(a['values'])} row(s) to sheet {a['spreadsheet_id']} range {a['range']}")
    return _req("PUT", f"{SHEETS}/{a['spreadsheet_id']}/values/{quote(a['range'])}",
                params={"valueInputOption": "USER_ENTERED"}, json_body={"values": a["values"]})


def sheets_append(a):
    _approve(f"Append {len(a['values'])} row(s) to sheet {a['spreadsheet_id']}")
    return _req("POST", f"{SHEETS}/{a['spreadsheet_id']}/values/{quote(a['range'])}:append",
                params={"valueInputOption": "USER_ENTERED"}, json_body={"values": a["values"]})


def sheets_create(a):
    _approve(f"Create Google Sheet '{a['title']}'")
    r = _req("POST", SHEETS, json_body={"properties": {"title": a["title"]}})
    return {"spreadsheet_id": r["spreadsheetId"], "url": r["spreadsheetUrl"]}


# ── Slides ─────────────────────────────────────────────────────────────────────
def slides_read(a):
    d = _req("GET", f"{SLIDES}/{a['presentation_id']}")
    out = []
    for i, s in enumerate(d.get("slides", []), 1):
        txt = [r.get("textRun", {}).get("content", "") for e in s.get("pageElements", [])
               for r in e.get("shape", {}).get("text", {}).get("textElements", [])]
        out.append({"slide": i, "text": "".join(txt).strip()})
    return {"title": d.get("title"), "slides": out}


def slides_create(a):
    _approve(f"Create Google Slides deck '{a['title']}'")
    d = _req("POST", SLIDES, json_body={"title": a["title"]})
    return {"presentation_id": d["presentationId"], "url": f"https://docs.google.com/presentation/d/{d['presentationId']}/edit"}


# ── Tasks ──────────────────────────────────────────────────────────────────────
def tasks_list(a):
    lid = a.get("tasklist_id", "@default")
    return _req("GET", f"{TASKS}/lists/{lid}/tasks", params={"showCompleted": str(bool(a.get("show_completed"))).lower()}).get("items", [])


def tasks_add(a):
    _approve(f"Add Google Task '{a['title']}'")
    body = {k: v for k, v in {"title": a["title"], "notes": a.get("notes"), "due": a.get("due")}.items() if v}
    return _req("POST", f"{TASKS}/lists/{a.get('tasklist_id','@default')}/tasks", json_body=body)


def tasks_complete(a):
    _approve(f"Mark Google Task {a['task_id']} complete")
    return _req("PATCH", f"{TASKS}/lists/{a.get('tasklist_id','@default')}/tasks/{a['task_id']}", json_body={"status": "completed"})


# ── Contacts / YouTube ─────────────────────────────────────────────────────────
def contacts_search(a):
    r = _req("GET", f"{PEOPLE}/people:searchContacts", params={"query": a["query"], "readMask": "names,emailAddresses,phoneNumbers", "pageSize": 10})
    return [{"name": (p["person"].get("names") or [{}])[0].get("displayName"),
             "emails": [e["value"] for e in p["person"].get("emailAddresses", [])],
             "phones": [x["value"] for x in p["person"].get("phoneNumbers", [])]} for p in r.get("results", [])]


def youtube_search(a):
    r = _req("GET", f"{YT}/search", params={"part": "snippet", "q": a["query"], "maxResults": min(int(a.get("max_results", 5)), 15), "type": a.get("type", "video")})
    return [{"title": i["snippet"]["title"], "channel": i["snippet"]["channelTitle"],
             "url": f"https://youtu.be/{i['id']['videoId']}" if "videoId" in i["id"] else i["id"]} for i in r.get("items", [])]


def google_whoami(a):
    return {"account": google_auth.active_email(), "accounts": list(google_auth.accounts())}


def _t(name, desc, props, required=()):
    return {"type": "function", "function": {"name": name, "description": desc,
            "parameters": {"type": "object", "properties": props, "required": list(required)}}}


_S = {"type": "string"}
_I = {"type": "integer"}
_ROWS = {"type": "array", "items": {"type": "array", "items": {}}, "description": "2D array of cell values"}
_MAIL = {"to": _S, "subject": _S, "body": _S, "cc": _S, "bcc": _S}

HANDLERS: dict[str, Callable[[dict], Any]] = {}
GOOGLE_TOOLS: list[dict[str, Any]] = []


def _reg(fn, desc, props, required=()):
    HANDLERS[fn.__name__] = fn
    GOOGLE_TOOLS.append(_t(fn.__name__, desc + " (Google account from /google-ecosystem)", props, required))


_reg(google_whoami, "Show which Google account is signed in", {})
_reg(gmail_search, "Search Gmail (Gmail query syntax, e.g. 'from:bob is:unread')", {"query": _S, "max_results": _I}, ["query"])
_reg(gmail_read, "Read a Gmail message by id", {"message_id": _S}, ["message_id"])
_reg(gmail_send, "Send an email from the user's Gmail (asks user approval)", _MAIL, ["to", "subject", "body"])
_reg(gmail_draft, "Create a Gmail draft", _MAIL, ["to", "subject", "body"])
_reg(gmail_trash, "Trash a Gmail message", {"message_id": _S}, ["message_id"])
_reg(calendar_list_events, "List upcoming Calendar events", {"time_min": _S, "time_max": _S, "max_results": _I, "calendar_id": _S})
_reg(calendar_create_event, "Create a Calendar event (RFC3339 times, invites attendees)",
     {"summary": _S, "start": _S, "end": _S, "timezone": _S, "description": _S, "location": _S,
      "attendees": {"type": "array", "items": _S}, "calendar_id": _S}, ["summary", "start", "end"])
_reg(calendar_delete_event, "Delete a Calendar event", {"event_id": _S, "calendar_id": _S}, ["event_id"])
_reg(drive_search, "Search Google Drive files (plain text or Drive query syntax)", {"query": _S, "max_results": _I})
_reg(drive_read, "Read a Drive file's text (Docs/Sheets/Slides are exported)", {"file_id": _S}, ["file_id"])
_reg(drive_upload, "Upload a text file to Drive", {"name": _S, "content": _S, "mime_type": _S, "folder_id": _S}, ["name", "content"])
_reg(drive_create_folder, "Create a Drive folder", {"name": _S}, ["name"])
_reg(drive_trash, "Trash a Drive file", {"file_id": _S}, ["file_id"])
_reg(docs_read, "Read a Google Doc", {"document_id": _S}, ["document_id"])
_reg(docs_create, "Create a Google Doc", {"title": _S, "content": _S}, ["title"])
_reg(docs_append, "Append text to a Google Doc", {"document_id": _S, "text": _S}, ["document_id", "text"])
_reg(sheets_read, "Read a Google Sheets range (A1 notation)", {"spreadsheet_id": _S, "range": _S}, ["spreadsheet_id", "range"])
_reg(sheets_write, "Write values to a Sheets range", {"spreadsheet_id": _S, "range": _S, "values": _ROWS}, ["spreadsheet_id", "range", "values"])
_reg(sheets_append, "Append rows to a Sheet", {"spreadsheet_id": _S, "range": _S, "values": _ROWS}, ["spreadsheet_id", "range", "values"])
_reg(sheets_create, "Create a Google Sheet", {"title": _S}, ["title"])
_reg(slides_read, "Read text from a Google Slides deck", {"presentation_id": _S}, ["presentation_id"])
_reg(slides_create, "Create a Google Slides deck", {"title": _S}, ["title"])
_reg(tasks_list, "List Google Tasks", {"tasklist_id": _S, "show_completed": {"type": "boolean"}})
_reg(tasks_add, "Add a Google Task (due is RFC3339)", {"title": _S, "notes": _S, "due": _S, "tasklist_id": _S}, ["title"])
_reg(tasks_complete, "Complete a Google Task", {"task_id": _S, "tasklist_id": _S}, ["task_id"])
_reg(contacts_search, "Search the user's Google Contacts", {"query": _S}, ["query"])
_reg(youtube_search, "Search YouTube", {"query": _S, "max_results": _I, "type": _S}, ["query"])

TOOL_NAMES = set(HANDLERS)


def available() -> bool:
    return google_auth.active_email() is not None


def run(name: str, args: dict) -> str:
    if not available():
        return json.dumps({"error": "Not signed in to Google. Ask the user to run /google-ecosystem."})
    try:
        return _clip(HANDLERS[name](args))
    except GoogleToolError as e:
        return json.dumps({"error": str(e)})
    except KeyError as e:
        return json.dumps({"error": f"missing required argument {e}"})
    except Exception as e:
        return json.dumps({"error": f"{type(e).__name__}: {e}"})
