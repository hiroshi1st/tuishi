import concurrent.futures
import datetime
import html
import json
import os
import re
import secrets
import shlex
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from html.parser import HTMLParser
from pathlib import Path

import httpx
from openai import OpenAI

HERE = Path(__file__).resolve().parent
PROMPTS_DIR = HERE / "prompts"
STATE_DIR = HERE / "state"
STATE_DIR.mkdir(parents=True, exist_ok=True)
MEMORY_DIR = HERE / "memory"
SKILLS_DIR = HERE / "skills"
JOURNAL_DIR = HERE / "journal"
REQUESTS_DIR = HERE / "requests"
STATS_PATH = STATE_DIR / "stats.json"

IS_WINDOWS = os.name == "nt"
PLATFORM = "Windows" if IS_WINDOWS else ("macOS" if sys.platform == "darwin" else "Linux")
_POSIX_SHELL = None if IS_WINDOWS else shutil.which("bash")


def _shell_run_kwargs(background: bool = False) -> dict:
    kw: dict = {"shell": True}
    if IS_WINDOWS:
        if background:
            kw["creationflags"] = (
                getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
                | getattr(subprocess, "DETACHED_PROCESS", 0)
            )
    else:
        if _POSIX_SHELL:
            kw["executable"] = _POSIX_SHELL
        if background:
            kw["start_new_session"] = True
            kw["close_fds"] = True
    return kw

DEBUG_STREAM = False
STREAM_DEBUG_LOG = STATE_DIR / ".stream-debug.log"
_STREAM_DEBUG_MAX_BYTES = 10 * 1024 * 1024


def _debug_log_write(line: str) -> None:
    try:
        if STREAM_DEBUG_LOG.exists() and STREAM_DEBUG_LOG.stat().st_size > _STREAM_DEBUG_MAX_BYTES:
            STREAM_DEBUG_LOG.replace(STREAM_DEBUG_LOG.parent / (STREAM_DEBUG_LOG.name + ".1"))
        with open(STREAM_DEBUG_LOG, "a", encoding="utf-8") as f:
            f.write(line)
    except Exception:
        pass


def _read_or_empty(path: Path) -> str:
    try:
        return path.read_text().strip()
    except OSError:
        return ""


def _parse_frontmatter(text: str) -> dict:
    if not text.startswith("---\n"):
        return {}
    end = text.find("\n---", 4)
    if end == -1:
        return {}
    block = text[4:end]
    out: dict[str, str] = {}
    for line in block.splitlines():
        if not line or line.startswith("#"):
            continue
        if line.startswith(" ") or line.startswith("\t"):
            continue
        if ":" not in line:
            continue
        k, _, v = line.partition(":")
        out[k.strip()] = v.strip().strip('"\'')
    return out


def _scan_skills() -> str:
    if not SKILLS_DIR.exists():
        return "(no skills yet)"
    by_category: dict[str, list[tuple[str, str]]] = {}
    for category_dir in sorted(SKILLS_DIR.iterdir()):
        if not category_dir.is_dir():
            continue
        for skill_dir in sorted(category_dir.iterdir()):
            if not skill_dir.is_dir():
                continue
            skill_md = skill_dir / "SKILL.md"
            if not skill_md.exists():
                continue
            try:
                meta = _parse_frontmatter(skill_md.read_text())
            except Exception:
                continue
            name = meta.get("name", skill_dir.name)
            desc = meta.get("description", "(no description)")
            by_category.setdefault(category_dir.name, []).append((name, desc))
    if not by_category:
        return "(no skills yet)"
    lines: list[str] = []
    for cat, skills in sorted(by_category.items()):
        lines.append(f"## {cat}")
        for name, desc in skills:
            lines.append(f"- `{name}`: {desc}")
        lines.append("")
    return "\n".join(lines).rstrip()


def _scan_open_requests() -> str:
    if not REQUESTS_DIR.exists():
        return "(no open requests)"
    rows: list[tuple[int, str, str, str]] = []
    for path in sorted(REQUESTS_DIR.glob("req-*.md")):
        try:
            text = path.read_text(encoding="utf-8")
        except OSError:
            continue
        meta = _parse_frontmatter(text)
        status = meta.get("status", "pending")
        if status not in ("needs-clarification", "pending"):
            continue
        rid = meta.get("id", path.stem)
        body_start = 0
        if text.startswith("---\n"):
            end = text.find("\n---", 4)
            if end != -1:
                body_start = end + 4
        title = path.stem
        for line in text[body_start:].splitlines():
            if line.startswith("# "):
                title = line[2:].strip()
                break
        order = 0 if status == "needs-clarification" else 1
        rows.append((order, rid, status, title))
    if not rows:
        return "(no open requests)"
    rows.sort()
    return "\n".join(f"- {rid} [{status}] {title}" for _, rid, status, title in rows)


BIBLE_MODE = False


def load_system_prompt() -> str:
    persona = (PROMPTS_DIR / "persona.md").read_text()
    environment = (PROMPTS_DIR / "environment.md").read_text()
    if BIBLE_MODE:
        combined = (
            f"<persona>\n{persona.strip()}\n</persona>\n\n"
            f"<environment>\n{environment.strip()}\n</environment>"
        )
    else:
        self_mem = _read_or_empty(MEMORY_DIR / "self.md") or "(empty)"
        user_mem = _read_or_empty(MEMORY_DIR / "user.md") or "(empty)"
        skills_index = _scan_skills()
        requests_index = _scan_open_requests()
        combined = (
            f"<persona>\n{persona.strip()}\n</persona>\n\n"
            f"<environment>\n{environment.strip()}\n</environment>\n\n"
            f"<memory_self>\n{self_mem}\n</memory_self>\n\n"
            f"<memory_user>\n{user_mem}\n</memory_user>\n\n"
            f"<skills_index>\n{skills_index}\n</skills_index>\n\n"
            f"<requests>\n{requests_index}\n</requests>"
        )
    now = datetime.datetime.now()
    return (
        combined
        .replace("{{AGENT_NAME}}", AGENT_NAME)
        .replace("{{USER_NAME}}", USER_NAME)
        .replace("{{PLATFORM}}", PLATFORM)
        .replace("{{CURRENT_WEEKDAY}}", now.strftime("%A"))
        .replace("{{CURRENT_DATE}}", now.strftime("%Y-%m-%d"))
        .replace("{{CURRENT_TIME}}", now.strftime("%H:%M"))
    )



BIBLE_PATH = STATE_DIR / "bible.md"

_AGENT_CODE_ARCHITECTURE = """\
You run via `python tui.py`. Two python modules:
- `core.py`: model client (OpenAI-compatible API to the model server configured
  in config.json), tool dispatch, persistence, wandering loop, reflection, compaction.
- `tui.py`: Textual frontend, chat view, side tabs (chat / dashboard / agent /
  memory / journal / requests / skills / tools), slash commands, message worker.

Per-session conversation state persists in:
- `state/chat-state.json`: the full messages list (system + user + assistant + tool +
  developer injects). Restored on TUI start so the KV cache stays warm.
- `state/chat.md`: human-readable line-by-line log. Source of truth for the chat tab.
- `state/stats.json`: cumulative token + turn counters.

Cross-session knowledge lives in:
- `memory/self.md`, `memory/user.md`: your durable notes.
- `journal/YYYY-MM-DD.md`: daily logs you write.
- `skills/<category>/<name>/SKILL.md`: procedural patterns.
- `requests/req-NNN.md`: tracked work items from the user.

Wandering: after a stretch of user silence, a `developer` line lands in your
context and you act on your own until the user speaks again. Schedule is set in
core.py `_WANDERING_FIRE_AT_MINUTES`.
"""


def _bible_persona_quick() -> str:
    return (
        f"You are {AGENT_NAME}. Full persona is in your system "
        "prompt under `<persona>`."
    )


def _bible_environment_quick() -> str:
    return (
        "Your environment and tools are described in your system prompt under `<environment>`. "
        "The model server is configured in config.json."
    )


def _bible_tools_list() -> str:
    rows = []
    for t in TOOLS:
        fn = t.get("function", t)
        name = fn.get("name", "?")
        desc = fn.get("description", "").strip().replace("\n", " ")
        if len(desc) > 200:
            desc = desc[:200].rstrip() + "..."
        rows.append(f"- `{name}`: {desc}")
    return "\n".join(rows)


def _bible_skills_index() -> str:
    return _scan_skills()


def _bible_memory_block() -> str:
    self_md = _read_or_empty(MEMORY_DIR / "self.md") or "(empty)"
    user_md = _read_or_empty(MEMORY_DIR / "user.md") or "(empty)"
    return f"### memory/self.md\n{self_md}\n\n### memory/user.md\n{user_md}"


def _bible_requests_block() -> str:
    if not REQUESTS_DIR.exists():
        return "(no requests)"
    parts = []
    for path in sorted(REQUESTS_DIR.glob("req-*.md")):
        try:
            parts.append(f"### {path.name}\n{path.read_text(encoding='utf-8').strip()}")
        except OSError:
            continue
    return "\n\n".join(parts) if parts else "(no requests)"


def _bible_journal_summaries() -> str:
    if not JOURNAL_DIR.exists():
        return "(no journal entries)"
    rows = []
    for path in sorted(JOURNAL_DIR.glob("*.md")):
        try:
            text = path.read_text(encoding="utf-8").strip()
        except OSError:
            continue
        lines = [l for l in text.splitlines() if l.strip()]
        if not lines:
            continue
        head = lines[0].lstrip("# ").strip()
        body_preview = ""
        if len(lines) > 1:
            body_preview = " " + lines[1].strip()
            if len(body_preview) > 100:
                body_preview = body_preview[:100].rstrip() + "..."
        rows.append(f"- **{path.stem}**: {head}{body_preview}")
    return "\n".join(rows) if rows else "(no journal entries)"


def regenerate_bible() -> Path:
    now = datetime.datetime.now()
    body = f"""# Agent Bible

*Auto-generated snapshot. Refreshed on TUI start, /clear, and /compact.*
*Last update: {now.strftime("%Y-%m-%d %H:%M")}*

This file is the single place where your full state surfaces. The system
prompt is intentionally slim (persona + environment only); everything else
lives here and is loaded into your context on demand.

---

## Identity (persona quick reference)

{_bible_persona_quick()}

---

## Environment (where you are)

{_bible_environment_quick()}

---

## Code architecture

{_AGENT_CODE_ARCHITECTURE}

---

## Tools (full list)

{_bible_tools_list()}

---

## Skills index

{_bible_skills_index()}

---

## Memory

{_bible_memory_block()}

---

## Requests (all, open + closed)

{_bible_requests_block()}

---

## Journal entries

{_bible_journal_summaries()}
"""
    body = (
        body
        .replace("{{CURRENT_WEEKDAY}}", now.strftime("%A"))
        .replace("{{CURRENT_DATE}}", now.strftime("%Y-%m-%d"))
        .replace("{{CURRENT_TIME}}", now.strftime("%H:%M"))
    )
    BIBLE_PATH.write_text(body)
    return BIBLE_PATH


def bible_load_instruction() -> dict:
    now = datetime.datetime.now().strftime("%H:%M")
    return {
        "role": "developer",
        "content": (
            f"[{now} sys ] fresh context. your state files "
            "(memory/requests/skills/journals) are NOT yet in your context. "
            "your FIRST action this turn must be a `read` tool call on "
            "`state/bible.md`. do not answer the user before that tool result "
            "lands. the file content only enters your context after the tool "
            "actually fires. saying 'i loaded it' or 'i read it' without "
            "invoking the `read` tool is incorrect: those files aren't "
            "visible to you until the tool call runs."
        ),
    }


CONFIG_PATH = HERE / "config.json"

_DEFAULT_CONFIG = {
    "agent_name": "",
    "user_name": "",
    "api": {
        "base_url": "http://localhost:8080",
        "api_key": "not-needed",
        "model": "local",
        "extra_body": {},
    },
    "services": {"search_url": "", "fetch_url": "", "helper_url": ""},
}


def _deep_merge(base: dict, over: dict) -> dict:
    out = dict(base)
    for k, v in (over or {}).items():
        out[k] = _deep_merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


def load_config() -> dict:
    try:
        raw = json.loads(CONFIG_PATH.read_text())
    except (OSError, json.JSONDecodeError):
        raw = {}
    return _deep_merge(_DEFAULT_CONFIG, raw)


def save_config(cfg: dict) -> None:
    try:
        tmp = CONFIG_PATH.parent / (CONFIG_PATH.name + ".tmp")
        tmp.write_text(json.dumps(cfg, indent=2))
        tmp.replace(CONFIG_PATH)
    except OSError:
        pass


def is_configured() -> bool:
    return bool((CONFIG.get("agent_name") or "").strip())


def _build_speaker_guard(user_name: str):
    names = ["user", "sys"]
    n = (user_name or "").strip()
    if n and n.lower() not in ("the user", "user"):
        names.append(re.escape(n))
    alt = "|".join(names)
    return re.compile(r"(?:^|\n)[ \t]*\[\d{1,2}:\d{2}\s*(?:" + alt + r")\s*\]", re.IGNORECASE)


def get_extra_body() -> dict:
    ex = json.loads(json.dumps(EXTRA_BODY_TEMPLATE))
    if "chat_template_kwargs" in ex:
        ex["chat_template_kwargs"]["enable_thinking"] = THINKING_ENABLED
    return ex


def apply_config(cfg: dict) -> None:
    global CONFIG, AGENT_NAME, USER_NAME, EXTRA_BODY_TEMPLATE
    global BRAIN_URL, API_KEY, MODEL, client
    global SEARCH_URL, FETCH_SVC_URL, HELPER_URL
    global SYSTEM_PROMPT, _SPEAKER_GUARD
    CONFIG = cfg
    AGENT_NAME = (cfg.get("agent_name") or "").strip() or "the assistant"
    USER_NAME = (cfg.get("user_name") or "").strip() or "the user"
    api = cfg.get("api", {}) or {}
    BRAIN_URL = (api.get("base_url") or "http://localhost:8080").rstrip("/") + "/v1"
    API_KEY = api.get("api_key") or "not-needed"
    MODEL = api.get("model") or "local"
    EXTRA_BODY_TEMPLATE = api.get("extra_body", {}) or {}
    svc = cfg.get("services", {}) or {}
    SEARCH_URL = (svc.get("search_url") or "").strip()
    FETCH_SVC_URL = (svc.get("fetch_url") or "").strip()
    HELPER_URL = (svc.get("helper_url") or "").strip()
    client = OpenAI(base_url=BRAIN_URL, api_key=API_KEY)
    SYSTEM_PROMPT = load_system_prompt()
    _SPEAKER_GUARD = _build_speaker_guard(USER_NAME)


HELPER_PERSONA_PATH = PROMPTS_DIR / "helper.md"
HELPER_ALLOWED_TOOLS = {"read", "write", "bash", "web_search", "fetch_url"}
HELPER_MAX_ITERS = 20
HELPER_TIMEOUT_SEC = 600

MAX_CONTEXT = 131072
COMPACTION_THRESHOLD = 0.9
COMPACTION_KEEP_MIN_MSGS = 20
COMPACTION_KEEP_MIN_TOKENS = 5000

THINKING_ENABLED = True

PRESERVE_REASONING = True

USER_PREFIX_ENABLED = False

LOGIT_BIAS: dict[str, int] = {}

CONFIG: dict = {}
AGENT_NAME = "the assistant"
USER_NAME = "the user"
BRAIN_URL = "http://localhost:8080/v1"
API_KEY = "not-needed"
MODEL = "local"
EXTRA_BODY_TEMPLATE: dict = {}
SEARCH_URL = FETCH_SVC_URL = HELPER_URL = ""
client = OpenAI(base_url=BRAIN_URL, api_key=API_KEY)
SYSTEM_PROMPT = ""
_SPEAKER_GUARD = _build_speaker_guard("")

apply_config(load_config())

TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "bash",
            "description": (
                "Run a shell command on this machine. Non-interactive only, no stdin, no TTY. "
                "TUI programs (htop, nano, vim, less, top, man) are refused with a hint. "
                "For pacman, always include --noconfirm. "
                "Two modes: foreground (default) returns {stdout, stderr, returncode} after the command "
                "completes, blocked up to `timeout` seconds (default 120, max 600). "
                "Background (`run_in_background: true`) detaches the process, captures output to a log, "
                "and returns {shell_id, pid} immediately. Use bash_output to drain new output incrementally, "
                "kill_shell to terminate. Don't use trailing `&` for backgrounding; pass the flag instead."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "command": {"type": "string", "description": "Shell command to execute"},
                    "description": {
                        "type": "string",
                        "description": "Optional one-line summary for telemetry/log (e.g. 'check git status')",
                    },
                    "run_in_background": {
                        "type": "boolean",
                        "description": "If true, detach and return immediately with shell_id + pid",
                    },
                    "timeout": {
                        "type": "integer",
                        "description": "Foreground timeout in seconds (default 120, max 600)",
                    },
                },
                "required": ["command"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read",
            "description": (
                "Read a text file and return its content with line numbers. REQUIRED before any "
                "edit or write on the same path within this session. Use this whenever you need to "
                "see current state of a file (memory, requests, journal, skills, configs, source). "
                "`limit` caps lines (default 500), `offset` is 0-based start line for pagination. "
                "Lines longer than `line_max` chars (default 2000) are truncated with a "
                "`[+N chars truncated]` marker that protects against minified or generated files."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "file_path": {"type": "string", "description": "Absolute or ~-relative path"},
                    "limit": {"type": "integer", "description": "Max lines to return (default 500)"},
                    "offset": {"type": "integer", "description": "Starting line index, 0-based (default 0)"},
                    "line_max": {"type": "integer", "description": "Max chars per line before truncation (default 2000, min 80)"},
                },
                "required": ["file_path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "write",
            "description": (
                "Create a new file or fully overwrite an existing one. For an existing file you MUST "
                "read it first this session (the tool refuses otherwise). For brand-new files read is "
                "not required. Use this for whole-file creation; for in-place edits use the edit tool. "
                "Parent directories are created automatically."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "file_path": {"type": "string", "description": "Absolute or ~-relative path"},
                    "content": {"type": "string", "description": "Full new file content"},
                },
                "required": ["file_path", "content"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "edit",
            "description": (
                "Exact-string replacement in an existing file. You MUST read the file first. "
                "`old_string` must appear verbatim in the file (whitespace and newlines included); "
                "if it appears more than once, either extend it with surrounding context to make it "
                "unique or set `replace_all: true`. Returns a count of replacements. If old_string is "
                "absent the tool refuses (no silent no-op, unlike sed)."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "file_path": {"type": "string", "description": "Absolute or ~-relative path"},
                    "old_string": {"type": "string", "description": "Exact substring to replace"},
                    "new_string": {"type": "string", "description": "Replacement text"},
                    "replace_all": {
                        "type": "boolean",
                        "description": "Replace every occurrence (default false: must be unique)",
                    },
                },
                "required": ["file_path", "old_string", "new_string"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "bash_output",
            "description": (
                "Drain new stdout/stderr from a background shell started with bash + run_in_background. "
                "Returns the output that has accumulated since your previous call for this shell_id, "
                "the current status (running/completed), and exit code if completed. Optional `filter` "
                "regex keeps only matching lines."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "shell_id": {"type": "string", "description": "shell_id returned by bash run_in_background"},
                    "filter": {"type": "string", "description": "Optional regex; keep only matching lines"},
                },
                "required": ["shell_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "kill_shell",
            "description": (
                "Terminate a background shell started with bash + run_in_background. SIGTERM first, "
                "SIGKILL after 3s grace. Returns the final exit code."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "shell_id": {"type": "string", "description": "shell_id to terminate"},
                },
                "required": ["shell_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "monitor",
            "description": (
                "Poll a shell command at intervals until it returns exit code 0 (the 'satisfied' "
                "condition) or `timeout_sec` elapses. Useful for 'wait until service is up', "
                "'wait until build completes', etc. without busy-looping yourself. The check runs "
                "through the same precheck as bash (interactive commands refused)."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "check_command": {
                        "type": "string",
                        "description": "Shell command; exit 0 means condition satisfied",
                    },
                    "interval_sec": {
                        "type": "number",
                        "description": "Seconds between checks (default 5, min 0.5)",
                    },
                    "timeout_sec": {
                        "type": "number",
                        "description": "Max total wait in seconds (default 60)",
                    },
                },
                "required": ["check_command"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "web_search",
            "description": "Search the web (DuckDuckGo). Returns up to 5 results (title, url, snippet).",
            "parameters": {
                "type": "object",
                "properties": {"query": {"type": "string", "description": "Search query"}},
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "fetch_url",
            "description": (
                "Fetch a web page and return its readable text (main content, "
                "boilerplate stripped). Use after web_search when the snippets "
                "don't directly answer, or when given a URL to read."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "url": {
                        "type": "string",
                        "description": "The URL to fetch (http or https).",
                    },
                    "search_context": {
                        "type": "string",
                        "description": (
                            "Short description of what you want from this page (e.g. "
                            "'build flags', 'summary of the article'). Recorded in the "
                            "result header to keep you focused on the relevant part."
                        ),
                    },
                },
                "required": ["url", "search_context"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "helper",
            "description": (
                "Delegate a contained task to the helper sub-agent. The helper runs on a "
                "smaller, faster model with an isolated context and a restricted tool set "
                "(read, write, bash, web_search, fetch_url). Use it when a piece of work "
                "is bounded: scanning files, gathering web context, batch lookups, or "
                "building a self-contained file (a page, a script). The helper's "
                "intermediate work is invisible to you; only its final summary lands in "
                "your context. Returns {summary, tool_calls_made, elapsed_sec}."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "task": {
                        "type": "string",
                        "description": "What you want the helper to do. Be specific; it does not see your conversation, only this message.",
                    },
                },
                "required": ["task"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "skill_read",
            "description": (
                "Load a skill's full SKILL.md body. Do this before doing work that "
                "matches a skill; the index line in your system prompt is only a "
                "pointer, the procedure lives in the body. A web UI -> frontend_design; "
                "a Flask app -> flask_webapp."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "name": {"type": "string", "description": "Skill name, e.g. 'frontend_design'."},
                },
                "required": ["name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "skill_list",
            "description": "List all skills (name + one-line description, by category), read fresh from disk.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "skill_create",
            "description": (
                "Write a new skill. `content` is the full SKILL.md markdown including "
                "frontmatter. Appears in your system prompt index next restart."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "name": {"type": "string", "description": "Skill name, e.g. 'frontend_design'."},
                    "category": {"type": "string", "description": "Category dir, e.g. 'web'."},
                    "content": {"type": "string", "description": "Full SKILL.md text including frontmatter."},
                },
                "required": ["name", "category", "content"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "skill_edit",
            "description": "Update an existing skill by exact-string replace (like the edit tool).",
            "parameters": {
                "type": "object",
                "properties": {
                    "name": {"type": "string", "description": "Skill name to edit."},
                    "old_string": {"type": "string", "description": "Exact text to replace."},
                    "new_string": {"type": "string", "description": "Replacement text."},
                },
                "required": ["name", "old_string", "new_string"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "memory_read",
            "description": "Read durable memory: 'self' (notes about yourself) or 'user' (facts about the user).",
            "parameters": {
                "type": "object",
                "properties": {
                    "which": {"type": "string", "enum": ["self", "user"], "description": "Which memory file."},
                },
                "required": ["which"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "memory_append",
            "description": (
                "Append a line to durable memory ('self' or 'user'). Loads into your "
                "system prompt next session, so this is how next-session-you learns "
                "what you know now. Use it more than you think you should."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "which": {"type": "string", "enum": ["self", "user"], "description": "Which memory file."},
                    "content": {"type": "string", "description": "Line(s) to add."},
                },
                "required": ["which", "content"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "memory_edit",
            "description": "Edit durable memory by exact-string replace. Prefer editing over endlessly appending.",
            "parameters": {
                "type": "object",
                "properties": {
                    "which": {"type": "string", "enum": ["self", "user"], "description": "Which memory file."},
                    "old_string": {"type": "string", "description": "Exact text to replace."},
                    "new_string": {"type": "string", "description": "Replacement text."},
                },
                "required": ["which", "old_string", "new_string"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "journal_append",
            "description": (
                "Append a timestamped line to today's journal (creates the day file "
                "if missing). Write when something's worth a future self reading: real "
                "work, something learned, a thread to continue. Most turns won't need one."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "content": {"type": "string", "description": "The note to append."},
                },
                "required": ["content"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "journal_read",
            "description": "Read a day's journal. `date` defaults to today.",
            "parameters": {
                "type": "object",
                "properties": {
                    "date": {"type": "string", "description": "YYYY-MM-DD (defaults to today)."},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "journal_list",
            "description": "List all journal dates.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "request_create",
            "description": (
                "Track a NEW substantive request from the user. `title` is a short name in "
                "your own words; `original` is the user's words (verbatim or close). "
                "Auto-assigns req-NNN, status defaults to pending. Track 'refactor X' / "
                "'build me Y', not quick questions."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "title": {"type": "string", "description": "Short title in your own words."},
                    "original": {"type": "string", "description": "The user's request, verbatim or close."},
                    "status": {"type": "string", "description": "Optional initial status: pending|needs-clarification|done|declined."},
                },
                "required": ["title", "original"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "request_update",
            "description": "Update a request: change status and/or append a history note. Needs the req-NNN id.",
            "parameters": {
                "type": "object",
                "properties": {
                    "id": {"type": "string", "description": "req-NNN."},
                    "status": {"type": "string", "description": "New status: pending|needs-clarification|done|declined."},
                    "note": {"type": "string", "description": "History note to append."},
                },
                "required": ["id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "request_list",
            "description": "List all requests with their status.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "request_read",
            "description": "Read one request's full content. Needs the req-NNN id.",
            "parameters": {
                "type": "object",
                "properties": {
                    "id": {"type": "string", "description": "req-NNN."},
                },
                "required": ["id"],
            },
        },
    },
]


_read_files: dict[str, int] = {}
_read_files_lock = threading.Lock()


def _mark_read(path: Path) -> None:
    try:
        mtime = path.stat().st_mtime_ns
    except OSError:
        mtime = -1
    with _read_files_lock:
        _read_files[str(path.resolve())] = mtime


def _was_read(path: Path) -> bool:
    with _read_files_lock:
        return str(path.resolve()) in _read_files


def _stale_since_read(path: Path) -> bool:
    key = str(path.resolve())
    with _read_files_lock:
        prev = _read_files.get(key)
    if prev is None or prev < 0:
        return False
    try:
        return path.stat().st_mtime_ns != prev
    except OSError:
        return False

_background_shells: dict[str, dict] = {}
_BACKGROUND_LOG_DIR = Path(tempfile.gettempdir()) / "agent-bash-shells"

_WANDERING_FIRE_AT_MINUTES = [15, 30, 45, 60, 75, 90, 105, 120]

WANDERING_ENABLED = False

_INTERRUPT = threading.Event()


INTERACTIVE_BANS = {
    "htop": "interactive process viewer; try: ps aux --sort=-%mem | head -20",
    "btop": "interactive; try: ps aux --sort=-%mem | head -20",
    "top": "interactive; try: ps aux --sort=-%mem | head -20",
    "nano": "interactive editor; use sed, or `cat > FILE <<'EOF' ... EOF`",
    "vim": "interactive editor; use sed, or `cat > FILE <<'EOF' ... EOF`",
    "nvim": "interactive editor; use sed, or `cat > FILE <<'EOF' ... EOF`",
    "vi": "interactive editor; use sed, or `cat > FILE <<'EOF' ... EOF`",
    "emacs": "interactive editor; use sed, or `cat > FILE <<'EOF' ... EOF`",
    "less": "interactive pager; use head/tail/cat or redirect to a file",
    "more": "interactive pager; use head/tail/cat",
    "most": "interactive pager; use head/tail/cat",
    "man": "man pipes to less; try `X --help` or `man X | cat`",
    "mc": "interactive file manager; use ls/find/etc",
    "tmux": "no TTY available from this tool",
    "screen": "no TTY available from this tool",
    "visudo": "interactive; edit /etc/sudoers.d/*.conf via sed/heredoc",
}
SKIP_WRAPPERS = {"sudo", "env", "time", "nohup", "exec", "command"}


def precheck_command(command: str) -> str | None:
    try:
        tokens = shlex.split(command, posix=not IS_WINDOWS)
    except ValueError:
        return None
    if "--break-system-packages" in tokens:
        return (
            "refused: `--break-system-packages` bypasses PEP 668 and pollutes the system Python. "
            "Create a venv per project: `python -m venv .venv && source .venv/bin/activate && pip install <pkg>` "
            "(or call the venv's pip directly: `.venv/bin/pip install <pkg>`)."
        )
    if "nohup" in tokens:
        return (
            "refused: `nohup` is redundant. pass `run_in_background: true` instead; the tool "
            "starts a new session and detaches stdin/stdout/stderr automatically. "
            "Right form: bash(command=\"cmd\", run_in_background=true)."
        )
    if "$!" in command:
        return (
            "refused: `$!` / `echo $!` is unnecessary. background with `run_in_background: true` "
            "and the tool returns the pid directly in its result (trailing `&` is refused anyway). "
            "Right form: bash(command=\"cmd\", run_in_background=true)."
        )
    for _seg in re.split(r"\|\||&&|;|\||\$\(|`", command):
        try:
            _st = shlex.split(_seg, posix=not IS_WINDOWS)
        except ValueError:
            continue
        _k = 0
        while _k < len(_st):
            _tk = _st[_k]
            if _tk in SKIP_WRAPPERS:
                _k += 1
                continue
            if "=" in _tk and _tk.split("=", 1)[0].isidentifier() and _tk.split("=", 1)[0].isupper():
                _k += 1
                continue
            break
        if _k < len(_st):
            _b = _st[_k].rsplit("/", 1)[-1]
            if _b in INTERACTIVE_BANS:
                return f"refused: `{_b}` is interactive. {INTERACTIVE_BANS[_b]}"
            if _b == "pacman":
                _rest = _st[_k + 1:]
                _prompting = any(
                    t.startswith("-") and not t.startswith("--") and any(c in t[1:] for c in "SRU")
                    for t in _rest
                )
                if _prompting and "--noconfirm" not in _rest:
                    return (
                        "refused: pacman -S/-R/-U is interactive without --noconfirm. "
                        "add --noconfirm, e.g. `sudo pacman -S --noconfirm <pkg>`"
                    )
    i = 0
    while i < len(tokens):
        t = tokens[i]
        if t in SKIP_WRAPPERS:
            i += 1
            continue
        if "=" in t and t.split("=", 1)[0].isidentifier() and t.split("=", 1)[0].isupper():
            i += 1
            continue
        break
    if i >= len(tokens):
        return None
    binary = tokens[i].rsplit("/", 1)[-1]
    if binary in INTERACTIVE_BANS:
        return f"refused: `{binary}` is interactive. {INTERACTIVE_BANS[binary]}"
    return None


def tool_bash(
    command: str,
    description: str = "",
    run_in_background: bool = False,
    timeout: int = 120,
) -> dict:
    err = precheck_command(command)
    if err:
        return {"error": err}
    stripped = command.rstrip()
    if stripped.endswith("&") and not stripped.endswith("&&"):
        return {
            "error": (
                "refused: trailing `&` is no longer the way to background. "
                "Drop the `&` and pass `run_in_background: true`. "
                "You'll get back a shell_id you can monitor with bash_output."
            )
        }
    if run_in_background:
        _reap_shells()
        _BACKGROUND_LOG_DIR.mkdir(parents=True, exist_ok=True)
        shell_id = f"bg-{secrets.token_hex(4)}"
        while shell_id in _background_shells:
            shell_id = f"bg-{secrets.token_hex(4)}"
        log_path = _BACKGROUND_LOG_DIR / f"{shell_id}.log"
        try:
            log_file = open(log_path, "wb")
            proc = subprocess.Popen(
                command,
                stdin=subprocess.DEVNULL,
                stdout=log_file,
                stderr=subprocess.STDOUT,
                **_shell_run_kwargs(background=True),
            )
            log_file.close()
        except Exception as e:
            return {"error": f"{type(e).__name__}: {e}"}
        _background_shells[shell_id] = {
            "proc": proc,
            "log_path": str(log_path),
            "offset": 0,
            "description": description,
            "command": command,
            "started_at": time.time(),
        }
        return {"shell_id": shell_id, "pid": proc.pid, "log_path": str(log_path)}
    timeout = min(max(int(timeout or 120), 1), 600)
    try:
        r = subprocess.run(
            command, capture_output=True, text=True, timeout=timeout,
            stdin=subprocess.DEVNULL, **_shell_run_kwargs(),
        )
        return {"stdout": r.stdout, "stderr": r.stderr, "returncode": r.returncode}
    except subprocess.TimeoutExpired:
        return {"error": f"command timed out after {timeout}s"}
    except Exception as e:
        return {"error": f"{type(e).__name__}: {e}"}


def tool_read(
    file_path: str,
    limit: int = 500,
    offset: int = 0,
    line_max: int = 2000,
) -> str | dict:
    path = Path(file_path).expanduser()
    if not path.exists():
        return {"error": f"file not found: {file_path}"}
    if not path.is_file():
        return {"error": f"not a regular file: {file_path}"}
    try:
        text = path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        return {"error": f"binary file (not text-readable): {file_path}"}
    except OSError as e:
        return {"error": f"read failed: {e}"}
    lines = text.splitlines()
    if not lines:
        _mark_read(path)
        return "(file is empty)"
    if offset >= len(lines):
        _mark_read(path)
        return f"(offset {offset} past end of file; total {len(lines)} lines)"
    end = min(offset + max(1, int(limit)), len(lines))
    selected = lines[offset:end]
    line_max = max(80, int(line_max))
    rendered: list[str] = []
    for line in selected:
        if len(line) > line_max:
            line = f"{line[:line_max]}  [+{len(line) - line_max} chars truncated]"
        rendered.append(line)
    width = len(str(end))
    numbered = "\n".join(f"{i + offset + 1:>{width}}→{line}" for i, line in enumerate(rendered))
    if end < len(lines):
        numbered += f"\n... ({len(lines) - end} more lines; pass offset={end} to continue)"
    _mark_read(path)
    return numbered or "(file is empty)"


def tool_write(file_path: str, content: str) -> dict | str:
    path = Path(file_path).expanduser()
    if path.exists() and not _was_read(path):
        return {
            "error": (
                f"refused: {file_path} exists but you haven't Read it this session. "
                f"Read first so you know what you're overwriting."
            )
        }
    if path.exists() and _stale_since_read(path):
        return {
            "error": (
                f"refused: {file_path} changed on disk since you last Read it this session. "
                f"Read it again before overwriting so you don't clobber those changes."
            )
        }
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
    except OSError as e:
        return {"error": f"write failed: {e}"}
    _mark_read(path)
    return f"wrote {len(content)} bytes to {file_path}"


def tool_edit(
    file_path: str,
    old_string: str,
    new_string: str,
    replace_all: bool = False,
) -> dict | str:
    path = Path(file_path).expanduser()
    if not path.exists():
        return {"error": f"file not found: {file_path}"}
    if not _was_read(path):
        return {
            "error": (
                f"refused: must Read {file_path} this session before editing. "
                f"Read first so you see the exact current content."
            )
        }
    if _stale_since_read(path):
        return {
            "error": (
                f"refused: {file_path} changed on disk since you last Read it this session. "
                f"Read it again first. Your old_string may no longer match, and editing now "
                f"would lose whatever changed."
            )
        }
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as e:
        return {"error": f"read failed: {e}"}
    count = text.count(old_string)
    if count == 0:
        return {"error": f"old_string not found in {file_path}; nothing changed"}
    if count > 1 and not replace_all:
        return {
            "error": (
                f"old_string appears {count} times in {file_path}; "
                f"pass replace_all=true to replace all, or extend old_string with "
                f"surrounding context to make it unique"
            )
        }
    new_text = text.replace(old_string, new_string) if replace_all else text.replace(old_string, new_string, 1)
    try:
        path.write_text(new_text, encoding="utf-8")
    except OSError as e:
        return {"error": f"write failed: {e}"}
    _mark_read(path)
    replaced = count if replace_all else 1
    return f"edited {file_path}: replaced {replaced} occurrence(s)"


_MAX_BG_SHELLS = 40


def _reap_shells() -> None:
    if len(_background_shells) > _MAX_BG_SHELLS:
        old = sorted(_background_shells, key=lambda s: _background_shells[s].get("started_at", 0))
        for sid in old[:-_MAX_BG_SHELLS]:
            sh = _background_shells.pop(sid, None)
            if sh is None:
                continue
            proc = sh["proc"]
            try:
                if proc.poll() is None:
                    proc.terminate()
                    try:
                        proc.wait(timeout=3)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                        proc.wait()
            except Exception:
                pass


def tool_bash_output(shell_id: str, filter: str = "") -> dict:
    _reap_shells()
    shell = _background_shells.get(shell_id)
    if shell is None:
        return {"error": f"no background shell with id {shell_id}"}
    log_path = Path(shell["log_path"])
    try:
        with open(log_path, "rb") as f:
            f.seek(shell["offset"])
            new_bytes = f.read()
        shell["offset"] += len(new_bytes)
    except OSError as e:
        return {"error": f"reading log failed: {e}"}
    output = new_bytes.decode("utf-8", errors="replace")
    if filter:
        try:
            import re
            pattern = re.compile(filter)
            output = "\n".join(line for line in output.splitlines() if pattern.search(line))
        except re.error as e:
            return {"error": f"invalid filter regex: {e}"}
    proc = shell["proc"]
    poll = proc.poll()
    if len(output) > 4000:
        output = output[-4000:]
        output = "[...earlier output truncated...]\n" + output
    return {
        "shell_id": shell_id,
        "status": "completed" if poll is not None else "running",
        "exit_code": poll,
        "output": output,
        "description": shell.get("description", ""),
    }


def tool_kill_shell(shell_id: str) -> dict:
    shell = _background_shells.get(shell_id)
    if shell is None:
        return {"error": f"no background shell with id {shell_id}"}
    proc = shell["proc"]
    if proc.poll() is not None:
        return {"shell_id": shell_id, "status": "already exited", "exit_code": proc.returncode}
    try:
        proc.terminate()
        try:
            proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
    except Exception as e:
        return {"error": f"kill failed: {type(e).__name__}: {e}"}
    return {"shell_id": shell_id, "status": "killed", "exit_code": proc.returncode}


def tool_monitor(
    check_command: str,
    interval_sec: float = 5.0,
    timeout_sec: float = 60.0,
) -> dict:
    err = precheck_command(check_command)
    if err:
        return {"error": err}
    interval = max(0.5, float(interval_sec))
    timeout = max(interval, float(timeout_sec))
    start = time.time()
    checks = 0
    last_stdout = ""
    last_stderr = ""
    last_rc: int | None = None
    while time.time() - start < timeout:
        try:
            r = subprocess.run(
                check_command,
                capture_output=True,
                text=True,
                timeout=min(interval, 30),
                stdin=subprocess.DEVNULL,
                **_shell_run_kwargs(),
            )
            checks += 1
            last_stdout = r.stdout
            last_stderr = r.stderr
            last_rc = r.returncode
            if r.returncode == 0:
                return {
                    "status": "satisfied",
                    "elapsed_sec": round(time.time() - start, 1),
                    "checks": checks,
                    "stdout": last_stdout[-2000:],
                }
        except subprocess.TimeoutExpired:
            checks += 1
        time.sleep(interval)
    return {
        "status": "timeout",
        "elapsed_sec": round(time.time() - start, 1),
        "checks": checks,
        "last_returncode": last_rc,
        "last_stdout": last_stdout[-1000:],
        "last_stderr": last_stderr[-500:],
    }


_WEB_UA = "Mozilla/5.0 (X11; Linux x86_64; rv:125.0) Gecko/20100101 Firefox/125.0"
_TAG_RE = re.compile(r"<[^>]+>")
_DDG_ANCHOR = re.compile(r'<a\s+(?=[^>]*result-link)([^>]*)>(.*?)</a>', re.DOTALL | re.IGNORECASE)
_DDG_HREF = re.compile(r'href=[\'"]([^\'"]+)[\'"]', re.IGNORECASE)
_DDG_SNIP = re.compile(r'<td\s+class=[\'"]result-snippet[\'"]>(.*?)</td>', re.DOTALL | re.IGNORECASE)


def _strip_tags(s: str) -> str:
    return html.unescape(_TAG_RE.sub("", s)).strip()


def _ddg_search(query: str, timeout: float = 15.0) -> list[dict]:
    try:
        from ddgs import DDGS
        rows = list(DDGS().text(query, max_results=5))
        out = [
            {"title": r.get("title", ""),
             "url": r.get("href") or r.get("url", ""),
             "snippet": r.get("body", "")}
            for r in rows
        ]
        if out:
            return out
    except Exception:
        pass
    r = httpx.post(
        "https://lite.duckduckgo.com/lite/",
        data={"q": query},
        headers={"User-Agent": _WEB_UA},
        timeout=timeout,
        follow_redirects=True,
    )
    r.raise_for_status()
    body = r.text
    anchors = _DDG_ANCHOR.findall(body)
    snippets = [_strip_tags(s) for s in _DDG_SNIP.findall(body)]
    out: list[dict] = []
    for i, (attrs, title) in enumerate(anchors[:5]):
        m = _DDG_HREF.search(attrs)
        if not m:
            continue
        out.append({
            "title": _strip_tags(title),
            "url": html.unescape(m.group(1)),
            "snippet": snippets[i] if i < len(snippets) else "",
        })
    return out


def tool_web_search(query: str) -> list | dict:
    if SEARCH_URL:
        try:
            r = httpx.get(
                SEARCH_URL,
                params={"q": query, "format": "json", "pageno": 1, "safesearch": 0},
                timeout=15.0,
            )
            r.raise_for_status()
            results = r.json().get("results", [])[:5]
            return [
                {"title": x.get("title", ""), "url": x.get("url", ""), "snippet": x.get("content", "")}
                for x in results
            ]
        except Exception as e:
            return {"error": f"{type(e).__name__}: {e}"}
    try:
        results = _ddg_search(query)
        return results if results else {"error": "web_search: no results"}
    except Exception as e:
        return {"error": f"web_search failed: {type(e).__name__}: {e}"}


class _TextExtractor(HTMLParser):
    _SKIP = {"script", "style", "noscript", "template", "svg", "head", "iframe"}
    _BLOCK = {"p", "div", "br", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6",
              "section", "article", "header", "footer", "blockquote", "pre", "ul", "ol"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._skip = 0
        self.title = ""
        self._in_title = False

    def handle_starttag(self, tag, attrs):
        if tag in self._SKIP:
            self._skip += 1
        elif tag == "title":
            self._in_title = True
        elif tag in self._BLOCK:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in self._SKIP and self._skip:
            self._skip -= 1
        elif tag == "title":
            self._in_title = False
        elif tag in self._BLOCK:
            self.parts.append("\n")

    def handle_data(self, data):
        if self._skip:
            return
        if self._in_title:
            self.title += data
        else:
            self.parts.append(data)


def _extract_main_text(html_str: str, url: str = "") -> str:
    try:
        import trafilatura
        out = trafilatura.extract(html_str, include_comments=False,
                                  include_tables=True, url=url or None)
        if out and out.strip():
            return out.strip()
    except Exception:
        pass
    p = _TextExtractor()
    try:
        p.feed(html_str)
    except Exception:
        pass
    lines, blank = [], False
    for ln in ("".join(p.parts)).splitlines():
        ln = ln.strip()
        if ln:
            lines.append(ln)
            blank = False
        elif not blank:
            lines.append("")
            blank = True
    body = "\n".join(lines).strip()
    title = html.unescape(p.title.strip())
    return (title + "\n\n" + body).strip() if title else body


def tool_fetch_url(url: str, search_context: str) -> str | dict:
    if FETCH_SVC_URL:
        try:
            r = httpx.post(
                FETCH_SVC_URL,
                json={"url": url, "search_context": search_context},
                timeout=180.0,
            )
            if r.status_code == 200:
                return r.text
            return {"error": f"fetch_url HTTP {r.status_code}: {r.text[:500]}"}
        except Exception as e:
            return {"error": f"fetch_url request failed: {type(e).__name__}: {e}"}
    if not (url.startswith("http://") or url.startswith("https://")):
        url = "https://" + url
    try:
        r = httpx.get(url, headers={"User-Agent": _WEB_UA}, timeout=30.0, follow_redirects=True)
    except Exception as e:
        return {"error": f"fetch_url request failed: {type(e).__name__}: {e}"}
    if r.status_code != 200:
        return {"error": f"fetch_url HTTP {r.status_code} for {url}"}
    ctype = r.headers.get("content-type", "")
    if "html" not in ctype and "text" not in ctype and ctype:
        return {"error": f"fetch_url: unsupported content-type {ctype!r} for {url}"}
    text = _extract_main_text(r.text, url)
    if not text.strip():
        return {"error": f"fetch_url: no readable text extracted from {url}"}
    header = f"# {url}\n"
    if search_context:
        header += f"(requested: {search_context})\n"
    return header + "\n" + text


def _load_helper_persona() -> str:
    text = HELPER_PERSONA_PATH.read_text()
    now = datetime.datetime.now()
    return (
        text
        .replace("{{CURRENT_WEEKDAY}}", now.strftime("%A"))
        .replace("{{CURRENT_DATE}}", now.strftime("%Y-%m-%d"))
    )


def _find_skill(name: str) -> Path | None:
    name = (name or "").strip().strip("/")
    if not name or not SKILLS_DIR.exists():
        return None
    for c in list(SKILLS_DIR.glob(f"*/{name}/SKILL.md")) + list(SKILLS_DIR.glob(f"{name}/SKILL.md")):
        return c
    return None


def tool_skill(action: str = "read", name: str = "", category: str = "",
               content: str = "", old_string: str = "", new_string: str = "") -> str | dict:
    action = (action or "read").strip().lower()

    if action == "list":
        if not SKILLS_DIR.exists():
            return "(no skills yet)"
        return _scan_skills()

    if action == "read":
        path = _find_skill(name)
        if path is None:
            available = sorted(p.parent.name for p in SKILLS_DIR.glob("*/*/SKILL.md")) if SKILLS_DIR.exists() else []
            return {"error": f"skill {name!r} not found. available: {available}"}
        try:
            return path.read_text()
        except OSError as e:
            return {"error": f"failed to read skill {name!r}: {e}"}

    if action == "create":
        name = (name or "").strip().strip("/")
        category = (category or "").strip().strip("/")
        if not (name and category and content):
            return {"error": "create requires name, category, and content"}
        if _find_skill(name) is not None:
            return {"error": f"skill {name!r} already exists; use skill_edit"}
        skill_path = SKILLS_DIR / category / name / "SKILL.md"
        try:
            skill_path.parent.mkdir(parents=True, exist_ok=True)
            skill_path.write_text(content)
        except OSError as e:
            return {"error": f"failed to create skill: {e}"}
        return {"status": "created", "path": str(skill_path), "note": "visible in your system prompt index next restart"}

    if action == "edit":
        path = _find_skill(name)
        if path is None:
            return {"error": f"skill {name!r} not found"}
        if not old_string:
            return {"error": "edit requires old_string"}
        try:
            text = path.read_text()
        except OSError as e:
            return {"error": f"failed to read skill {name!r}: {e}"}
        n = text.count(old_string)
        if n == 0:
            return {"error": f"old_string not found in skill {name!r}"}
        if n > 1:
            return {"error": f"old_string appears {n} times in skill {name!r}; make it unique"}
        try:
            path.write_text(text.replace(old_string, new_string))
        except OSError as e:
            return {"error": f"failed to write skill {name!r}: {e}"}
        return {"status": "edited", "path": str(path), "note": "index updates next restart if you changed the description"}

    return {"error": f"unknown action {action!r}; use read/list/create/edit"}


def tool_memory(action: str = "read", which: str = "self", content: str = "",
                old_string: str = "", new_string: str = "") -> str | dict:
    action = (action or "read").strip().lower()
    which = (which or "self").strip().lower()
    if which not in ("self", "user"):
        return {"error": f"which must be 'self' or 'user', got {which!r}"}
    path = MEMORY_DIR / f"{which}.md"

    if action == "read":
        return _read_or_empty(path) or "(empty)"

    if action == "append":
        if not content:
            return {"error": "append requires content"}
        try:
            MEMORY_DIR.mkdir(parents=True, exist_ok=True)
            existing = _read_or_empty(path)
            new = (existing.rstrip() + "\n" + content.strip() + "\n") if existing else content.strip() + "\n"
            path.write_text(new)
        except OSError as e:
            return {"error": f"append failed: {e}"}
        return {"status": "appended", "which": which}

    if action == "edit":
        if not old_string:
            return {"error": "edit requires old_string"}
        text = _read_or_empty(path)
        n = text.count(old_string)
        if n == 0:
            return {"error": f"old_string not found in memory/{which}.md"}
        if n > 1:
            return {"error": f"old_string appears {n} times; make it unique"}
        try:
            path.write_text(text.replace(old_string, new_string))
        except OSError as e:
            return {"error": f"edit failed: {e}"}
        return {"status": "edited", "which": which}

    return {"error": f"unknown action {action!r}; use read/append/edit"}


def tool_journal(action: str = "append", content: str = "", date: str = "") -> str | dict:
    action = (action or "append").strip().lower()

    if action == "list":
        if not JOURNAL_DIR.exists():
            return "(no journal entries)"
        days = sorted(p.stem for p in JOURNAL_DIR.glob("*.md"))
        return "\n".join(days) if days else "(no journal entries)"

    if action == "read":
        day = (date or datetime.datetime.now().strftime("%Y-%m-%d")).strip()
        return _read_or_empty(JOURNAL_DIR / f"{day}.md") or f"(no journal entry for {day})"

    if action == "append":
        if not content:
            return {"error": "append requires content"}
        now = datetime.datetime.now()
        day = now.strftime("%Y-%m-%d")
        hm = now.strftime("%H:%M")
        path = JOURNAL_DIR / f"{day}.md"
        line = f"- {hm} {content.strip()}"
        try:
            JOURNAL_DIR.mkdir(parents=True, exist_ok=True)
            existing = _read_or_empty(path)
            new = (existing.rstrip() + "\n" + line + "\n") if existing else f"# {day}\n\n{line}\n"
            path.write_text(new)
        except OSError as e:
            return {"error": f"append failed: {e}"}
        return {"status": "appended", "date": day, "time": hm}

    return {"error": f"unknown action {action!r}; use append/read/list"}


def tool_request(action: str = "list", id: str = "", title: str = "",
                 original: str = "", status: str = "", note: str = "") -> str | dict:
    action = (action or "list").strip().lower()

    if action == "list":
        if not REQUESTS_DIR.exists():
            return "(no requests)"
        rows = []
        for p in sorted(REQUESTS_DIR.glob("req-*.md")):
            try:
                text = p.read_text()
            except OSError:
                continue
            meta = _parse_frontmatter(text)
            rid = meta.get("id", p.stem)
            st = meta.get("status", "?")
            title_line = p.stem
            body_start = text.find("\n---", 4)
            for line in text[body_start + 4:].splitlines() if body_start != -1 else text.splitlines():
                if line.startswith("# "):
                    title_line = line[2:].strip()
                    break
            rows.append(f"- {rid} [{st}] {title_line}")
        return "\n".join(rows) if rows else "(no requests)"

    if action == "read":
        if not id:
            return {"error": "read requires id"}
        return _read_or_empty(REQUESTS_DIR / f"{id}.md") or {"error": f"{id} not found"}

    if action == "create":
        if not (title and original):
            return {"error": "create requires title and original"}
        REQUESTS_DIR.mkdir(parents=True, exist_ok=True)
        nums = []
        for p in REQUESTS_DIR.glob("req-*.md"):
            part = p.stem.split("-", 1)[-1]
            if part.isdigit():
                nums.append(int(part))
        rid = f"req-{max(nums, default=0) + 1:03d}"
        now = datetime.datetime.now()
        ts = now.isoformat(timespec="seconds")
        hm = now.strftime("%H:%M")
        st = status or "pending"
        quoted = "\n".join(f"> {ln}" for ln in original.strip().splitlines())
        body = (
            f"---\nid: {rid}\nstatus: {st}\ncreated: {ts}\nupdated: {ts}\n---\n\n"
            f"# {title.strip()}\n\n## original\n{quoted}\n\n## history\n- {hm} created\n\n## notes\n"
        )
        try:
            (REQUESTS_DIR / f"{rid}.md").write_text(body)
        except OSError as e:
            return {"error": f"create failed: {e}"}
        return {"status": "created", "id": rid}

    if action == "update":
        if not id:
            return {"error": "update requires id"}
        path = REQUESTS_DIR / f"{id}.md"
        if not path.exists():
            return {"error": f"{id} not found"}
        try:
            text = path.read_text()
        except OSError as e:
            return {"error": f"read failed: {e}"}
        now = datetime.datetime.now()
        ts = now.isoformat(timespec="seconds")
        hm = now.strftime("%H:%M")
        if status:
            text = re.sub(r"^status:.*$", f"status: {status}", text, count=1, flags=re.MULTILINE)
        text = re.sub(r"^updated:.*$", f"updated: {ts}", text, count=1, flags=re.MULTILINE)
        hist = note.strip() if note else (f"{status}" if status else "updated")
        new_line = f"- {hm} {hist}"
        if "## notes" in text:
            text = text.replace("## notes", f"{new_line}\n\n## notes", 1)
        else:
            text = text.rstrip() + "\n" + new_line + "\n"
        try:
            path.write_text(text)
        except OSError as e:
            return {"error": f"update failed: {e}"}
        return {"status": "updated", "id": id}

    return {"error": f"unknown action {action!r}; use create/update/list/read"}


def tool_helper(task: str) -> dict:
    if not HELPER_URL:
        return {"error": "helper is not configured; set services.helper_url in config.json"}
    start = time.time()
    deadline = start + HELPER_TIMEOUT_SEC

    helper_tools = [
        t for t in TOOLS
        if t.get("function", t).get("name") in HELPER_ALLOWED_TOOLS
    ]

    try:
        persona = _load_helper_persona()
    except OSError as e:
        return {
            "summary": f"(error: helper persona unavailable: {e})",
            "tool_calls_made": 0,
            "elapsed_sec": 0.0,
        }
    messages: list[dict] = [
        {"role": "system", "content": persona},
        {"role": "user", "content": task},
    ]

    helper_client = OpenAI(base_url=HELPER_URL, api_key="not-needed", timeout=300.0)

    tool_calls_made = 0
    last_summary = ""

    for _ in range(HELPER_MAX_ITERS):
        if time.time() > deadline:
            return {
                "summary": last_summary or "(timeout before the helper finished)",
                "tool_calls_made": tool_calls_made,
                "elapsed_sec": round(time.time() - start, 1),
            }

        try:
            resp = helper_client.chat.completions.create(
                model="helper",
                messages=messages,
                tools=helper_tools,
                temperature=0.7,
                max_tokens=2000,
            )
        except Exception as e:
            return {
                "summary": f"(error calling helper: {type(e).__name__}: {e})",
                "tool_calls_made": tool_calls_made,
                "elapsed_sec": round(time.time() - start, 1),
            }

        msg = resp.choices[0].message
        finish = resp.choices[0].finish_reason
        content = msg.content or ""
        tcalls = list(msg.tool_calls or [])

        asst: dict = {"role": "assistant"}
        if content:
            asst["content"] = content
        if tcalls:
            asst["tool_calls"] = [
                {
                    "id": tc.id,
                    "type": "function",
                    "function": {
                        "name": tc.function.name,
                        "arguments": tc.function.arguments,
                    },
                }
                for tc in tcalls
            ]
        if not content and not tcalls:
            asst["content"] = ""
        messages.append(asst)

        if not tcalls:
            last_summary = content.strip()
            break

        for tc in tcalls:
            name = tc.function.name
            truncated = False
            try:
                args = json.loads(tc.function.arguments or "{}")
            except json.JSONDecodeError:
                args = {}
                truncated = finish == "length"
            if truncated:
                result: object = {"error": ("tool arguments were cut off (output hit the length "
                                            "limit). Send a shorter payload, e.g. write in smaller chunks.")}
            elif name not in HELPER_ALLOWED_TOOLS:
                result = {"error": f"the helper cannot use {name}"}
            else:
                result = dispatch(name, args)
            serialized = result if isinstance(result, str) else json.dumps(result)
            messages.append({
                "role": "tool",
                "tool_call_id": tc.id,
                "content": _result_for_context(name, serialized),
            })
            tool_calls_made += 1
    else:
        last_summary = last_summary or "(the helper reached max iterations without a final summary)"

    return {
        "summary": last_summary,
        "tool_calls_made": tool_calls_made,
        "elapsed_sec": round(time.time() - start, 1),
    }


_VALID_ACTIONS = {
    "skill": {"read", "list", "create", "edit"},
    "memory": {"read", "append", "edit"},
    "journal": {"append", "read", "list"},
    "request": {"create", "update", "list", "read"},
}

_SPLIT_TOOLS = {
    "skill_read": ("skill", "read"), "skill_list": ("skill", "list"),
    "skill_create": ("skill", "create"), "skill_edit": ("skill", "edit"),
    "memory_read": ("memory", "read"), "memory_append": ("memory", "append"),
    "memory_edit": ("memory", "edit"),
    "journal_append": ("journal", "append"), "journal_read": ("journal", "read"),
    "journal_list": ("journal", "list"),
    "request_create": ("request", "create"), "request_update": ("request", "update"),
    "request_list": ("request", "list"), "request_read": ("request", "read"),
}


def _infer_action(name: str, args: dict) -> str:
    def has(k):
        return bool(args.get(k))
    if name == "request":
        if has("title") and has("original"):
            return "create"
        if has("id") and (has("status") or has("note")):
            return "update"
        if has("id"):
            return "read"
        return "list"
    if name == "memory":
        if has("content"):
            return "append"
        if has("old_string"):
            return "edit"
        return "read"
    if name == "journal":
        if has("content"):
            return "append"
        if has("date"):
            return "read"
        return "list"
    if name == "skill":
        if has("name") and has("category") and has("content"):
            return "create"
        if has("old_string"):
            return "edit"
        if has("name"):
            return "read"
        return "list"
    return ""


def _resolve_action(name: str, args: dict) -> str:
    valid = _VALID_ACTIONS.get(name, set())
    raw = (args.get("action") or "").strip()
    if raw in valid:
        return raw
    low = raw.lower()
    for a in sorted(valid, key=len, reverse=True):
        if low.startswith(a):
            return a
    return _infer_action(name, args)


_ARG_BOUNDARY_MARKERS = ("<tool_call|>", "<|tool_call>", '<|"|>')


def _sanitize_tool_args(args: dict) -> dict:
    if not isinstance(args, dict):
        return args
    clean: dict = {}
    for k, v in args.items():
        if any(m in k for m in ("<tool_call", "<|tool_call", '<|"|>', "call:")):
            continue
        if isinstance(v, str):
            cut = len(v)
            for m in _ARG_BOUNDARY_MARKERS:
                i = v.find(m)
                if i != -1 and i < cut:
                    cut = i
            if cut < len(v):
                v = v[:cut].rstrip("`}%\\ \t\n")
        elif isinstance(v, dict):
            v = _sanitize_tool_args(v)
        clean[k] = v
    return clean


_TOOL_SCHEMAS = {t["function"]["name"]: (t["function"].get("parameters") or {})
                 for t in TOOLS if t.get("type") == "function"}
_NULLISH = {"null", "none", "None", "n/a", "N/A", ""}


def _repair_tool_args(name: str, args: dict):
    if not isinstance(args, dict):
        return args, None
    hints: list[str] = []
    for wrap in ("arguments", "params", "parameters"):
        if set(args) == {wrap} and isinstance(args.get(wrap), dict):
            args = args[wrap]
            hints.append(f"unwrapped '{wrap}'")
            break
    schema = _TOOL_SCHEMAS.get(name, {})
    required = set(schema.get("required", []))
    props = schema.get("properties", {})
    cleaned = {}
    for k, v in args.items():
        if k not in required and isinstance(v, str) and v.strip() in _NULLISH:
            hints.append(f"dropped empty optional '{k}'")
            continue
        cleaned[k] = v
    args = cleaned
    hint = None
    if hints:
        shape = ", ".join(props.keys()) if props else "the documented args"
        hint = f"[note] your tool args were repaired ({'; '.join(hints)}). send {name} args as: {{{shape}}}."
    return args, hint


_FALSEY_STR = {"false", "0", "no", "off", "none", ""}


def _as_bool(v) -> bool:
    if isinstance(v, str):
        return v.strip().lower() not in _FALSEY_STR
    return bool(v)


def dispatch(name: str, args: dict):
    args = _sanitize_tool_args(args)
    args, hint = _repair_tool_args(name, args)
    try:
        result = _dispatch(name, args)
    except (KeyError, ValueError, TypeError) as e:
        return {
            "error": f"tool {name!r} got a bad or missing argument ({type(e).__name__}: {e}); "
                     f"keys: {sorted(args.keys())}"
        }
    if hint:
        if isinstance(result, dict):
            result = {**result, "_repair_hint": hint}
        elif isinstance(result, str):
            result = hint + "\n" + result
    return result


def _dispatch(name: str, args: dict):
    if name in _SPLIT_TOOLS:
        base, action = _SPLIT_TOOLS[name]
        return _dispatch(base, {**args, "action": action})
    if name in _VALID_ACTIONS:
        args = {**args, "action": _resolve_action(name, args)}
    if name == "bash":
        return tool_bash(
            args["command"],
            description=args.get("description", ""),
            run_in_background=_as_bool(args.get("run_in_background", False)),
            timeout=int(args.get("timeout", 120) or 120),
        )
    if name == "read":
        return tool_read(
            args["file_path"],
            limit=int(args.get("limit", 500) or 500),
            offset=int(args.get("offset", 0) or 0),
            line_max=int(args.get("line_max", 2000) or 2000),
        )
    if name == "write":
        return tool_write(args["file_path"], args["content"])
    if name == "edit":
        return tool_edit(
            args["file_path"],
            args["old_string"],
            args["new_string"],
            replace_all=_as_bool(args.get("replace_all", False)),
        )
    if name == "bash_output":
        return tool_bash_output(args["shell_id"], filter=args.get("filter", "") or "")
    if name == "kill_shell":
        return tool_kill_shell(args["shell_id"])
    if name == "monitor":
        return tool_monitor(
            args["check_command"],
            interval_sec=float(args.get("interval_sec", 5.0) or 5.0),
            timeout_sec=float(args.get("timeout_sec", 60.0) or 60.0),
        )
    if name == "web_search":
        return tool_web_search(args["query"])
    if name == "fetch_url":
        return tool_fetch_url(args["url"], args["search_context"])
    if name == "helper":
        return tool_helper(args["task"])
    if name == "skill":
        return tool_skill(
            action=args.get("action", "read"),
            name=args.get("name", ""),
            category=args.get("category", ""),
            content=args.get("content", ""),
            old_string=args.get("old_string", ""),
            new_string=args.get("new_string", ""),
        )
    if name == "memory":
        return tool_memory(
            action=args.get("action", "read"),
            which=args.get("which", "self"),
            content=args.get("content", ""),
            old_string=args.get("old_string", ""),
            new_string=args.get("new_string", ""),
        )
    if name == "journal":
        return tool_journal(
            action=args.get("action", "append"),
            content=args.get("content", ""),
            date=args.get("date", ""),
        )
    if name == "request":
        return tool_request(
            action=args.get("action", "list"),
            id=args.get("id", ""),
            title=args.get("title", ""),
            original=args.get("original", ""),
            status=args.get("status", ""),
            note=args.get("note", ""),
        )
    if name == "terminal":
        return tool_bash(args.get("command", ""))
    return {"error": f"unknown tool: {name}"}


MAX_TOOL_RESULT_BYTES = 8000
_TOOL_RESULT_DIR = Path(tempfile.gettempdir()) / "agent-tool-results"
_tool_result_seq = 0
_tool_result_seq_lock = threading.Lock()


def _persist_tool_result(s: str) -> str | None:
    global _tool_result_seq
    try:
        _TOOL_RESULT_DIR.mkdir(parents=True, exist_ok=True)
        with _tool_result_seq_lock:
            _tool_result_seq += 1
            seq = _tool_result_seq
        ts = datetime.datetime.now().strftime("%H%M%S")
        path = _TOOL_RESULT_DIR / f"result-{ts}-{seq:03d}.txt"
        path.write_text(s, encoding="utf-8")
        return str(path)
    except OSError:
        return None


def _truncate_for_context(s: str) -> str:
    if len(s) <= MAX_TOOL_RESULT_BYTES:
        return s
    half = MAX_TOOL_RESULT_BYTES // 2
    head = s[:half]
    tail = s[-half:]
    omitted = len(s) - len(head) - len(tail)
    path = _persist_tool_result(s)
    if path:
        note = (f"... [{omitted} chars omitted; full {len(s)}-char result saved to "
                f"{path}; use the read tool on that path for the rest] ...")
    else:
        note = f"... [truncated {omitted} chars from middle] ..."
    return f"{head}\n\n{note}\n\n{tail}"


_RESULT_READ_CAP = 50000


def _result_for_context(name: str, s: str) -> str:
    if name == "read":
        if len(s) <= _RESULT_READ_CAP:
            return s
        return s[:_RESULT_READ_CAP] + (
            f"\n... [read output capped at {_RESULT_READ_CAP} chars; "
            f"pass a smaller `limit` or an `offset` to page through the rest]"
        )
    return _truncate_for_context(s)



_REFLECTION_THRESHOLD = 30
_REFLECTION_PROMPT = """\
You are reviewing the conversation that just took place.

Your task: decide whether anything in the recent turn is worth committing
to durable memory, journal, or skills. "Nothing to save" is a valid and
often correct answer.

PREFERENCE ORDER:

1. JOURNAL: append to `journal/$(date +%Y-%m-%d).md` only if the
   turn had substance worth a future self reading:
   - Real work done (a project advanced, a question answered well)
   - Something learned about yourself, the user, or the world
   - A thread you want to continue ("I want to come back to X")
   - A noticing about how things went
   Skip if the turn was small talk, pure tool routine, or trivial.

2. SKILL: create or update a skill in `skills/<category>/<name>/`
   if you noticed a reusable PATTERN. Not a one-off fact, not a narrative
   moment, but a "how to do X well" you'll want next time you face X.

   Before creating, check the existing index (in your system prompt). If
   the pattern overlaps something there, prefer in this order:
   a) Append to the existing SKILL.md if extending its scope
   b) Add a file under that skill's `references/` for a sub-topic
   c) Create a new skill in the SAME category only if the pattern is
      genuinely distinct from what's there
   d) Create a new category only as a last resort (taxonomy proliferation
      hurts more than it helps)

   SKILL.md format:

       ---
       name: <name>
       description: <short, action-oriented, ~60-80 chars>
       version: 1.0.0
       ---

       # <name>

       <markdown body with concrete patterns, gotchas, examples>

3. MEMORY UPDATES (rare): edit `memory/self.md` or
   `memory/user.md` ONLY when a STABLE FACT changed that will keep
   mattering across sessions:
   - The user told you a new preference that will keep applying
   - You learned something about your environment that will persist
   - You decided on a direction that should outlive this session

   When updating, `read` first, then `edit` for in-place changes. Don't
   endlessly append. Keep these files small, a few KB each. If you find
   yourself wanting to write a third entry that says roughly the same
   thing as the first two, consolidate.

DO NOT WRITE A SKILL for:
- One-off tricks (those go to journal if anywhere)
- Things you can re-derive from the environment (file paths, tool list)
- Restating documentation that's freely available
- Patterns you've only seen once, wait until the second occurrence before
  committing to a skill

DO NOT WRITE TO MEMORY for:
- One-off task details (journal them if anywhere)
- Things you can re-derive (file paths, environment specs you can re-check)
- Restating what's already there (read the file first if unsure)
- Emotional or conversational nuance (that's journal territory)

DO NOT WRITE TO JOURNAL for:
- Every turn: most turns don't need an entry
- Verbatim tool output paraphrase: write your reflection, not the result

If unsure, default to silence. Better to skip a save than to clutter.

Your available tools here: `read`, `write`, `edit`, `bash` (for `ls`,
`mkdir`, `grep`, etc.). Read existing content first when needed, then
write or edit. Output nothing else. Your job here is to decide and persist, not
to chat.
"""


def _format_message_for_reflection(m: dict) -> str:
    role = m.get("role", "")
    if role == "user":
        return f"{USER_NAME}: {m.get('content', '')}"
    if role == "assistant":
        parts: list[str] = []
        if m.get("content"):
            parts.append(f"{AGENT_NAME}: {m['content']}")
        for tc in m.get("tool_calls") or []:
            fname = tc.get("function", {}).get("name", "")
            fargs = tc.get("function", {}).get("arguments", "")
            parts.append(f"({AGENT_NAME} invoked {fname}({fargs}))")
        return "\n".join(parts) if parts else f"{AGENT_NAME}: (no content)"
    if role == "tool":
        content = m.get("content", "")
        if len(content) > 300:
            content = content[:300] + "..."
        return f"(tool result: {content})"
    return ""


def _classify_reflection_action(cmd: str) -> str | None:
    tool_writes = cmd.startswith("write ") or cmd.startswith("edit ")
    bash_writes = any(op in cmd for op in [">>", "> ", "tee ", "sed -i"])
    creates_dir = "mkdir " in cmd and "skills/" in cmd
    if not (tool_writes or bash_writes or creates_dir):
        return None
    if "journal/" in cmd:
        return "wrote journal"
    if "memory/self.md" in cmd:
        return "updated self.md"
    if "memory/user.md" in cmd:
        return "updated user.md"
    if "skills/" in cmd:
        return "wrote skill"
    if "requests/" in cmd:
        return "wrote request"
    return None


def _run_reflection(snapshot_messages: list[dict], done_cb=None) -> None:
    summary = "(unknown)"
    try:
        refl_client = OpenAI(base_url=BRAIN_URL, api_key="not-needed", timeout=300.0)
        convo_tail = snapshot_messages[-20:]
        convo_text = "\n\n".join(_format_message_for_reflection(m) for m in convo_tail)
        refl_messages: list[dict] = [
            {"role": "system", "content": SYSTEM_PROMPT},
            {
                "role": "user",
                "content": (
                    f"<conversation_so_far>\n{convo_text}\n</conversation_so_far>\n\n"
                    f"{_REFLECTION_PROMPT}"
                ),
            },
        ]
        _refl_tool_names = {"read", "write", "edit", "bash"}
        refl_tools = [t for t in TOOLS if t["function"]["name"] in _refl_tool_names]
        actions: list[str] = []

        for _ in range(8):
            resp = refl_client.chat.completions.create(
                model=MODEL,
                messages=refl_messages,
                tools=refl_tools,
                logit_bias=LOGIT_BIAS or None,
                extra_body=get_extra_body(),
            )
            msg = resp.choices[0].message
            tcalls = [{"id": c.id, "name": c.function.name, "arguments": c.function.arguments}
                      for c in (msg.tool_calls or [])]
            content_clean = msg.content
            if not tcalls and msg.content:
                parsed_c, _, recovered = parse_raw_content(msg.content)
                tcalls = [{"id": rc.get("id", "rec-0"), "name": rc["function"]["name"],
                           "arguments": rc["function"]["arguments"]} for rc in recovered]
                if recovered:
                    content_clean = parsed_c
            asst: dict = {"role": "assistant"}
            if tcalls:
                asst["tool_calls"] = [{"id": c["id"], "type": "function",
                                       "function": {"name": c["name"], "arguments": c["arguments"]}}
                                      for c in tcalls]
                if content_clean:
                    asst["content"] = content_clean
            else:
                asst["content"] = content_clean or ""
            refl_messages.append(asst)
            if not tcalls:
                break
            for call in tcalls:
                cname = call["name"]
                if cname not in _refl_tool_names:
                    refl_messages.append({
                        "role": "tool",
                        "tool_call_id": call["id"],
                        "content": json.dumps({"error": f"tool {cname} not allowed during reflection"}),
                    })
                    continue
                try:
                    args = json.loads(call["arguments"] or "{}")
                except json.JSONDecodeError:
                    args = {}
                if cname == "bash":
                    label = _classify_reflection_action(args.get("command", ""))
                else:
                    label = _classify_reflection_action(f"{cname} {args.get('file_path', '')}")
                if label:
                    actions.append(label)
                result = dispatch(cname, args)
                refl_messages.append({
                    "role": "tool",
                    "tool_call_id": call["id"],
                    "content": result if isinstance(result, str) else json.dumps(result),
                })

        summary = ", ".join(dict.fromkeys(actions)) if actions else "nothing to save"
    except Exception as e:
        summary = f"error: {type(e).__name__}: {e}"
    if done_cb is not None:
        try:
            done_cb(summary)
        except Exception:
            pass



_XML_TOOL_CALL = re.compile(
    r"<tool_call>\s*<function=([^>]+)>(.*?)</function>\s*</tool_call>",
    re.DOTALL,
)
_XML_TOOL_PARAM = re.compile(
    r"<parameter=([^>]+)>(.*?)</parameter>",
    re.DOTALL,
)
_JSON_TOOL_CALL = re.compile(
    r"<tool_call>\s*(\{.*?\})\s*</tool_call>",
    re.DOTALL,
)
_THINK_CLOSED = re.compile(
    r"<think>(.*?)(?:</think>|</thinking>|</\s*think\s*>)",
    re.DOTALL,
)
_THINK_UNCLOSED = re.compile(r"<think>(.*)$", re.DOTALL)



_REPEAT_WINDOW = 400
_REPEAT_MIN = 6
_REPEAT_MIN_PHRASE = 4
_DEGENERATE_PLACEHOLDER = "[output halted: it entered a repetition loop]"


def _detect_degenerate_repetition(text: str) -> str | None:
    if not text or len(text) < _REPEAT_MIN_PHRASE * _REPEAT_MIN:
        return None
    window = text[-_REPEAT_WINDOW:]
    n = len(window)
    top = min(80, n // _REPEAT_MIN)
    for plen in range(top, _REPEAT_MIN_PHRASE - 1, -1):
        phrase = window[n - plen:n]
        if plen < 16 and not any(c.isalnum() for c in phrase):
            continue
        count = 1
        i = n - plen
        while i - plen >= 0 and window[i - plen:i] == phrase:
            count += 1
            i -= plen
        if count >= _REPEAT_MIN:
            return phrase
    return None


def _sanitize_for_persist(content: str | None, reasoning: str | None):
    if content and _detect_degenerate_repetition(content):
        return _DEGENERATE_PLACEHOLDER, None
    return content, reasoning


_LEAKED_THINKING_PREFIX = re.compile(r"^\s*(?:<\|channel>)?thought\n|^\s*//\s*Thinking:", re.IGNORECASE)


def _looks_like_leaked_thinking(content: str | None) -> bool:
    return bool(content) and bool(_LEAKED_THINKING_PREFIX.match(content))


def _extract_tool_calls_from_xml(text: str) -> list[dict]:
    out: list[dict] = []
    for i, tc_match in enumerate(_XML_TOOL_CALL.finditer(text)):
        fn_name = tc_match.group(1).strip()
        body = tc_match.group(2)
        args: dict = {}
        for p_match in _XML_TOOL_PARAM.finditer(body):
            args[p_match.group(1).strip()] = p_match.group(2).strip()
        out.append({
            "id": f"xml-{i}",
            "type": "function",
            "function": {
                "name": fn_name,
                "arguments": json.dumps(args, ensure_ascii=False),
            },
        })
    base = len(out)
    for j, m in enumerate(_JSON_TOOL_CALL.finditer(text)):
        try:
            obj = json.loads(m.group(1))
        except Exception:
            continue
        if not isinstance(obj, dict):
            continue
        fn = obj.get("function") if isinstance(obj.get("function"), dict) else {}
        name = obj.get("name") or fn.get("name")
        if not name:
            continue
        raw_args = obj.get("arguments")
        if raw_args is None:
            raw_args = fn.get("arguments", {})
        args_str = raw_args if isinstance(raw_args, str) else json.dumps(raw_args, ensure_ascii=False)
        out.append({
            "id": f"json-{base + j}",
            "type": "function",
            "function": {"name": name, "arguments": args_str},
        })
    return out


def parse_raw_content(text: str) -> tuple[str | None, str | None, list[dict]]:
    if not text:
        return None, None, []

    first_open = text.find("<think>")
    first_close = -1
    for tok in ("</think>", "</thinking>", "</ think>", "</think >"):
        idx = text.find(tok)
        if idx != -1 and (first_close == -1 or idx < first_close):
            first_close = idx
    if first_close != -1 and (first_open == -1 or first_close < first_open):
        before = text[:first_close]
        if before.count("```") % 2 == 0 and (not before or before[-1] != "`"):
            text = "<think>" + text

    tool_calls = _extract_tool_calls_from_xml(text)
    text = _XML_TOOL_CALL.sub("", text)
    text = _JSON_TOOL_CALL.sub("", text)

    if not tool_calls:
        _s = text.strip()
        if _s.startswith("{") and _s.endswith("}"):
            try:
                _obj = json.loads(_s)
            except Exception:
                _obj = None
            if isinstance(_obj, dict):
                _nm = _obj.get("name") or _obj.get("tool_call")
                if _nm in _TOOL_SCHEMAS:
                    _ra = _obj.get("arguments", _obj.get("args", {}))
                    tool_calls = [{"id": "flat-0", "type": "function", "function": {
                        "name": _nm,
                        "arguments": _ra if isinstance(_ra, str) else json.dumps(_ra, ensure_ascii=False)}}]
                    text = ""

    reasoning_parts: list[str] = []

    def _collect(m: re.Match) -> str:
        reasoning_parts.append(m.group(1))
        return ""

    text = _THINK_CLOSED.sub(_collect, text)

    m = _THINK_UNCLOSED.search(text)
    if m:
        reasoning_parts.append(m.group(1))
        text = text[: m.start()]

    reasoning = "\n\n".join(p.strip() for p in reasoning_parts if p.strip()) or None
    content = text.strip() or None
    if content:
        content = _SPEAKER_GUARD.split(content)[0].rstrip() or None
    return content, reasoning, tool_calls


def _debug_log_chunk(chunk) -> None:
    if not DEBUG_STREAM:
        return
    try:
        if not chunk.choices:
            return
        delta = chunk.choices[0].delta
        entry: dict = {"ts": round(time.time(), 3)}
        if delta.content:
            entry["content"] = delta.content
        rc = getattr(delta, "reasoning_content", None) or getattr(delta, "reasoning", None)
        if rc:
            entry["reasoning_content"] = rc
        if delta.tool_calls:
            entry["tool_calls"] = []
            for tc in delta.tool_calls:
                d = {"index": getattr(tc, "index", None)}
                if getattr(tc, "id", None):
                    d["id"] = tc.id
                if getattr(tc, "function", None):
                    fn = {}
                    if getattr(tc.function, "name", None):
                        fn["name"] = tc.function.name
                    if getattr(tc.function, "arguments", None):
                        fn["arguments"] = tc.function.arguments
                    if fn:
                        d["function"] = fn
                entry["tool_calls"].append(d)
        if len(entry) == 1:
            return
        _debug_log_write(json.dumps(entry, ensure_ascii=False) + "\n")
    except Exception:
        pass


def _debug_log_marker(event: str, payload: dict | None = None) -> None:
    if not DEBUG_STREAM:
        return
    try:
        entry = {"ts": round(time.time(), 3), "event": event}
        if payload:
            entry.update(payload)
        _debug_log_write(json.dumps(entry, ensure_ascii=False) + "\n")
    except Exception:
        pass


def stream_chat_events(messages: list):
    t_start = time.monotonic()
    t_first = None
    content_parts: list[str] = []
    reasoning_parts: list[str] = []
    tool_calls_acc: dict[int, dict] = {}
    usage = None
    _ctail = ""

    _debug_log_marker(
        "stream_start",
        {"messages_count": len(messages), "thinking": THINKING_ENABLED},
    )

    stream = client.chat.completions.create(
        model=MODEL,
        messages=messages,
        tools=TOOLS,
        logit_bias=LOGIT_BIAS or None,
        stream=True,
        stream_options={"include_usage": True},
        extra_body=get_extra_body(),
    )

    for chunk in stream:
        if _INTERRUPT.is_set():
            break
        _debug_log_chunk(chunk)
        if chunk.usage is not None:
            usage = chunk.usage
        if not chunk.choices:
            continue
        delta = chunk.choices[0].delta
        if delta.content:
            if t_first is None:
                t_first = time.monotonic()
            content_parts.append(delta.content)
            _ctail = (_ctail + delta.content)[-1000:]
            if _detect_degenerate_repetition(_ctail):
                _full = "".join(content_parts)
                _in_call = (_full.count("<|tool_call>") + _full.count("<tool_call>")) > \
                           (_full.count("<tool_call|>") + _full.count("</tool_call>"))
                if not _in_call:
                    break
        reasoning_delta = getattr(delta, "reasoning_content", None) or getattr(delta, "reasoning", None)
        if reasoning_delta:
            if t_first is None:
                t_first = time.monotonic()
            reasoning_parts.append(reasoning_delta)
        if delta.tool_calls:
            if t_first is None:
                t_first = time.monotonic()
            for tc in delta.tool_calls:
                slot = tool_calls_acc.setdefault(
                    tc.index,
                    {"id": "", "type": "function", "function": {"name": "", "arguments": ""}},
                )
                if tc.id:
                    slot["id"] = tc.id
                if tc.function:
                    if tc.function.name:
                        slot["function"]["name"] += tc.function.name
                    if tc.function.arguments:
                        slot["function"]["arguments"] += tc.function.arguments

    t_end = time.monotonic()
    pt = usage.prompt_tokens if usage else 0
    ct = usage.completion_tokens if usage else 0
    t_first_eff = t_first if t_first is not None else t_end
    t_prompt = max(t_first_eff - t_start, 1e-6)
    t_gen = max(t_end - t_first_eff, 1e-6)
    g_speed = ct / t_gen

    raw = "".join(content_parts)
    parsed_content, parsed_reasoning, parsed_tool_calls = parse_raw_content(raw)

    native_tool_calls = (
        [tool_calls_acc[i] for i in sorted(tool_calls_acc)] if tool_calls_acc else None
    )
    tool_calls = native_tool_calls or (parsed_tool_calls or None)

    server_reasoning = "".join(reasoning_parts).strip()
    parts = [p for p in (server_reasoning, parsed_reasoning or "") if p]
    reasoning = "\n\n".join(parts) if parts else None

    content = parsed_content

    if _INTERRUPT.is_set():
        try:
            stream.close()
        except Exception:
            pass
        tool_calls = None
        if content and ("<tool_call" in content or "call:" in content):
            content = None

    if tool_calls and _looks_like_leaked_thinking(content):
        reasoning = "\n\n".join(p for p in (reasoning, content) if p) or None
        content = None

    _debug_log_marker(
        "stream_end",
        {
            "content_len": len(content or ""),
            "reasoning_len": len(reasoning or ""),
            "tool_calls_count": len(tool_calls or []),
            "tool_call_xml_in_content": "<tool_call>" in (content or ""),
            "tool_call_xml_in_reasoning": "<tool_call>" in (reasoning or ""),
            "pt": pt,
            "ct": ct,
        },
    )

    if reasoning:
        yield ("reasoning_done", {"text": reasoning})

    if tool_calls:
        yield ("tool_call_complete", {"tool_calls": tool_calls})
    yield (
        "metrics",
        {"pt": pt, "ct": ct, "g_speed": g_speed, "ttft": t_prompt, "total": t_end - t_start},
    )
    yield ("done", {"content": content, "tool_calls": tool_calls, "reasoning": reasoning})



CHAT_PATH = STATE_DIR / "chat.md"
CHAT_STATE_PATH = STATE_DIR / "chat-state.json"


def _chat_ts() -> str:
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M")


def append_to_chat(role: str, content: str) -> None:
    role_tag = f"{role:<4s}"[:4]
    ts = _chat_ts()
    if "\n" not in content:
        line = f"[{ts} {role_tag}] {content}\n"
    else:
        first, _, rest = content.partition("\n")
        line = f"[{ts} {role_tag}] {first}\n{rest}\n"
    with open(CHAT_PATH, "a", encoding="utf-8") as f:
        f.write(line)


def load_chat_text() -> str:
    if not CHAT_PATH.exists():
        return ""
    return CHAT_PATH.read_text(encoding="utf-8")


def default_chat_state() -> dict:
    return {
        "last_compressed_at": None,
        "compressed_through_msg_index": 0,
        "current_summary": "",
        "compressions_so_far": 0,
        "messages": None,
    }


def load_chat_state() -> dict:
    if not CHAT_STATE_PATH.exists():
        return default_chat_state()
    try:
        return json.loads(CHAT_STATE_PATH.read_text())
    except (json.JSONDecodeError, OSError):
        return default_chat_state()


def save_chat_state(state: dict) -> None:
    try:
        tmp = CHAT_STATE_PATH.parent / (CHAT_STATE_PATH.name + ".tmp")
        tmp.write_text(json.dumps(state, indent=2))
        tmp.replace(CHAT_STATE_PATH)
    except OSError:
        pass


def save_messages(messages: list) -> None:
    state = load_chat_state()
    state["messages"] = messages
    save_chat_state(state)
    _touch_current_meta(messages)


def load_messages() -> list | None:
    state = load_chat_state()
    saved = state.get("messages")
    if (
        isinstance(saved, list)
        and saved
        and isinstance(saved[0], dict)
        and saved[0].get("role") == "system"
    ):
        return saved
    return None



SESSIONS_DIR = STATE_DIR / "sessions"
SESSIONS_DIR.mkdir(parents=True, exist_ok=True)
_CURRENT_SESSION_PTR = SESSIONS_DIR / ".current"


def _new_session_id() -> str:
    return datetime.datetime.now().strftime("%Y%m%d-%H%M%S")


def session_dir(sid: str) -> Path:
    return SESSIONS_DIR / sid


def read_session_meta(sid: str) -> dict:
    try:
        m = json.loads((session_dir(sid) / "meta.json").read_text())
    except (json.JSONDecodeError, OSError):
        m = {}
    m.setdefault("id", sid)
    m.setdefault("name", "")
    m.setdefault("created", "")
    m.setdefault("updated", "")
    m.setdefault("msg_count", 0)
    m.setdefault("preview", "")
    return m


def write_session_meta(sid: str, **updates) -> None:
    m = read_session_meta(sid)
    m.update(updates)
    m["id"] = sid
    try:
        p = session_dir(sid) / "meta.json"
        tmp = p.parent / (p.name + ".tmp")
        tmp.write_text(json.dumps(m, indent=2))
        tmp.replace(p)
    except OSError:
        pass


def current_session_id() -> str | None:
    try:
        sid = _CURRENT_SESSION_PTR.read_text().strip()
    except OSError:
        return None
    return sid or None


def _point_to_session(sid: str) -> None:
    global CHAT_PATH, CHAT_STATE_PATH
    d = session_dir(sid)
    CHAT_PATH = d / "chat.md"
    CHAT_STATE_PATH = d / "chat-state.json"


def set_current_session(sid: str) -> None:
    try:
        tmp = SESSIONS_DIR / ".current.tmp"
        tmp.write_text(sid)
        tmp.replace(_CURRENT_SESSION_PTR)
    except OSError:
        pass
    _point_to_session(sid)


def create_session(name: str = "") -> str:
    sid = _new_session_id()
    if session_dir(sid).exists():
        i = 1
        while session_dir(f"{sid}-{i}").exists():
            i += 1
        sid = f"{sid}-{i}"
    session_dir(sid).mkdir(parents=True, exist_ok=True)
    now = _chat_ts()
    write_session_meta(sid, name=name, created=now, updated=now, msg_count=0, preview="")
    set_current_session(sid)
    return sid


def list_sessions() -> list[dict]:
    out = []
    for d in SESSIONS_DIR.iterdir():
        if d.is_dir():
            out.append(read_session_meta(d.name))
    out.sort(key=lambda m: m.get("updated", ""), reverse=True)
    return out


def switch_session(sid: str) -> bool:
    if not session_dir(sid).is_dir():
        return False
    set_current_session(sid)
    return True


def rename_session(sid: str, name: str) -> bool:
    if not session_dir(sid).is_dir():
        return False
    write_session_meta(sid, name=name)
    return True


def _touch_current_meta(messages: list) -> None:
    sid = current_session_id()
    if not sid:
        return
    preview = ""
    for m in reversed(messages):
        if m.get("role") in ("user", "assistant"):
            c = m.get("content")
            if isinstance(c, str) and c.strip():
                preview = c.strip().replace("\n", " ")[:60]
                break
    count = sum(1 for m in messages if m.get("role") in ("user", "assistant"))
    write_session_meta(sid, updated=_chat_ts(), msg_count=count, preview=preview)


def _bootstrap_sessions() -> None:
    cur = current_session_id()
    if cur and session_dir(cur).is_dir():
        _point_to_session(cur)
        return
    existing = list_sessions()
    if existing:
        set_current_session(existing[0]["id"])
        return
    sid = _new_session_id()
    d = session_dir(sid)
    d.mkdir(parents=True, exist_ok=True)
    legacy_md = STATE_DIR / "chat.md"
    legacy_state = STATE_DIR / "chat-state.json"
    moved: list[tuple[Path, Path]] = []
    try:
        if legacy_md.exists():
            legacy_md.rename(d / "chat.md")
            moved.append((d / "chat.md", legacy_md))
        if legacy_state.exists():
            legacy_state.rename(d / "chat-state.json")
            moved.append((d / "chat-state.json", legacy_state))
    except OSError:
        for new_path, old_path in moved:
            try:
                new_path.rename(old_path)
            except OSError:
                pass
    now = _chat_ts()
    write_session_meta(sid, name="", created=now, updated=now, msg_count=0, preview="")
    set_current_session(sid)
    migrated = load_messages()
    if migrated:
        _touch_current_meta(migrated)


_bootstrap_sessions()




def list_requests() -> list[dict]:
    if not REQUESTS_DIR.exists():
        return []
    items: list[dict] = []
    for path in sorted(REQUESTS_DIR.glob("req-*.md")):
        try:
            text = path.read_text(encoding="utf-8")
        except Exception:
            continue
        meta = _parse_frontmatter(text)
        body = ""
        if text.startswith("---\n"):
            end = text.find("\n---", 4)
            if end != -1:
                body = text[end + 4 :].lstrip("\n")
        title = path.stem
        for line in body.splitlines():
            if line.startswith("# "):
                title = line[2:].strip()
                break
        items.append(
            {
                "id": meta.get("id", path.stem),
                "status": meta.get("status", "pending"),
                "created": meta.get("created", ""),
                "updated": meta.get("updated", ""),
                "title": title,
                "body": body,
                "path": str(path),
            }
        )
    items.sort(key=lambda x: x.get("updated") or x.get("created") or "", reverse=True)
    return items



_CONCURRENCY_SAFE_TOOLS = {
    "read", "web_search", "fetch_url",
    "skill_read", "skill_list",
    "memory_read",
    "journal_read", "journal_list",
    "request_read", "request_list",
}
_MAX_TOOL_CONCURRENCY = 6


def _run_one_call(call: dict, name: str, args: dict, cb: dict, messages: list) -> int:
    cb.get("on_tool_call", lambda *_: None)(name, args)
    append_to_chat("tool", f"{name}: {json.dumps(args)}")
    result = dispatch(name, args)
    serialized = result if isinstance(result, str) else json.dumps(result)
    preview = serialized[:200]
    cb.get("on_tool_result", lambda *_: None)(name, preview, serialized)
    append_to_chat("←", preview + ("…" if len(serialized) > 200 else ""))
    messages.append({"role": "tool", "tool_call_id": call["id"],
                     "content": _result_for_context(name, serialized)})
    return 1


def _run_batch_parallel(batch: list, cb: dict, messages: list) -> int:
    for call, name, args in batch:
        cb.get("on_tool_call", lambda *_: None)(name, args)
        append_to_chat("tool", f"{name}: {json.dumps(args)}")
    results: list = [None] * len(batch)
    with concurrent.futures.ThreadPoolExecutor(
        max_workers=min(_MAX_TOOL_CONCURRENCY, len(batch))
    ) as ex:
        fut_to_i = {ex.submit(dispatch, name, args): i
                    for i, (call, name, args) in enumerate(batch)}
        for fut in concurrent.futures.as_completed(fut_to_i):
            i = fut_to_i[fut]
            try:
                results[i] = fut.result()
            except Exception as e:
                results[i] = {"error": f"{type(e).__name__}: {e}"}
    for i, (call, name, args) in enumerate(batch):
        result = results[i]
        serialized = result if isinstance(result, str) else json.dumps(result)
        preview = serialized[:200]
        cb.get("on_tool_result", lambda *_: None)(name, preview, serialized)
        append_to_chat("←", preview + ("…" if len(serialized) > 200 else ""))
        messages.append({"role": "tool", "tool_call_id": call["id"],
                         "content": _result_for_context(name, serialized)})
    return len(batch)


def _dispatch_tool_calls(final_tool_calls: list, cb: dict, messages: list) -> int:
    parsed = []
    for call in final_tool_calls:
        name = call["function"]["name"]
        try:
            args = json.loads(call["function"]["arguments"] or "{}")
        except json.JSONDecodeError:
            args = {}
        parsed.append((call, name, args))

    executed = 0
    idx = 0
    n = len(parsed)
    while idx < n:
        if _INTERRUPT.is_set():
            for call, name, args in parsed[idx:]:
                messages.append({"role": "tool", "tool_call_id": call["id"],
                                 "content": "(cancelled: interrupted by user)"})
            break
        call, name, args = parsed[idx]
        if name in _CONCURRENCY_SAFE_TOOLS:
            j = idx
            while j < n and parsed[j][1] in _CONCURRENCY_SAFE_TOOLS:
                j += 1
            batch = parsed[idx:j]
            if len(batch) == 1:
                executed += _run_one_call(*batch[0], cb, messages)
            else:
                executed += _run_batch_parallel(batch, cb, messages)
            idx = j
        else:
            executed += _run_one_call(call, name, args, cb, messages)
            idx += 1
    return executed


def _run_one_subiteration(messages: list, callbacks: dict) -> tuple[str | None, list | None, str | None, int]:
    cb = callbacks
    final_tool_calls = None
    content: str | None = None
    reasoning: str | None = None
    for event_type, payload in stream_chat_events(messages):
        if event_type == "reasoning_done":
            reasoning = payload["text"]
            cb.get("on_reasoning_done", lambda *_: None)(payload["text"])
        elif event_type == "tool_call_complete":
            final_tool_calls = payload["tool_calls"]
        elif event_type == "metrics":
            record_turn(payload.get("pt", 0), payload.get("ct", 0))
            cb.get("on_metrics", lambda *_: None)(payload)
        elif event_type == "done":
            content = payload.get("content")
            if not reasoning:
                reasoning = payload.get("reasoning")

    content, reasoning = _sanitize_for_persist(content, reasoning)

    if content:
        cb.get("on_assistant_done", lambda *_: None)(content)
        append_to_chat("asst", content)

    assistant_msg: dict = {"role": "assistant"}
    if content:
        assistant_msg["content"] = content
    if final_tool_calls:
        assistant_msg["tool_calls"] = final_tool_calls
    if reasoning and PRESERVE_REASONING:
        assistant_msg["reasoning_content"] = reasoning
    has_content = "content" in assistant_msg
    has_tool_calls = "tool_calls" in assistant_msg
    has_reasoning = "reasoning_content" in assistant_msg
    if has_content or has_tool_calls or has_reasoning:
        if not has_content and not has_tool_calls:
            assistant_msg["content"] = ""
        messages.append(assistant_msg)

    tool_iters_delta = 0
    if final_tool_calls:
        tool_iters_delta = _dispatch_tool_calls(final_tool_calls, cb, messages)

    return content, final_tool_calls, reasoning, tool_iters_delta


def run_turn(messages: list, user_text: str, callbacks: dict, tool_iters_carry: int = 0):
    cb = callbacks
    _INTERRUPT.clear()

    if USER_PREFIX_ENABLED:
        now_str = datetime.datetime.now().strftime("%H:%M")
        annotated = f"[{now_str} {USER_NAME}] {user_text}"
    else:
        annotated = user_text
    messages.append({"role": "user", "content": annotated})
    cb.get("on_user_msg", lambda *_: None)(user_text)
    append_to_chat("user", user_text)

    tool_iters = int(tool_iters_carry or 0)
    turn_emitted_content = False
    continue_injected = False
    _last_sig = None
    _repeat_run = 0
    while True:
        if _INTERRUPT.is_set():
            break
        content, final_tool_calls, _reasoning, delta = _run_one_subiteration(messages, callbacks)
        if _INTERRUPT.is_set():
            break
        if content:
            turn_emitted_content = True
        tool_iters += delta

        if final_tool_calls:
            _sig = tuple((c["function"]["name"], c["function"]["arguments"]) for c in final_tool_calls)
            _repeat_run = _repeat_run + 1 if _sig == _last_sig else 0
            _last_sig = _sig
            if _repeat_run >= 14:
                break

        if not final_tool_calls:
            if turn_emitted_content or continue_injected:
                break
            continue_injected = True
            if (
                messages
                and messages[-1].get("role") == "assistant"
                and not messages[-1].get("content")
                and not messages[-1].get("tool_calls")
            ):
                messages.pop()
            messages.append(
                {
                    "role": "user",
                    "content": "(continue with your final reply to the user, write content not just reasoning)",
                }
            )
            continue

    if continue_injected:
        for i in range(len(messages) - 1, -1, -1):
            m = messages[i]
            if m.get("role") == "user" and (m.get("content") or "").startswith("(continue"):
                messages.pop(i)
                break
        if (
            messages
            and messages[-1].get("role") == "assistant"
            and not messages[-1].get("content")
            and not messages[-1].get("tool_calls")
        ):
            messages.pop()

    if tool_iters >= _REFLECTION_THRESHOLD:
        snapshot = [dict(m) for m in messages]
        done_cb = cb.get("on_reflection_done", lambda *_: None)
        threading.Thread(
            target=_run_reflection, args=(snapshot, done_cb), daemon=True
        ).start()
        cb.get("on_reflection_started", lambda: None)()
        tool_iters = 0

    save_messages(messages)
    return tool_iters


def run_wandering_turn(messages: list, callbacks: dict, idle_minutes: int, tool_iters_carry: int = 0) -> int:
    cb = callbacks
    _INTERRUPT.clear()

    messages.append({
        "role": "developer",
        "content": f"{USER_NAME} idle {idle_minutes}m. quiet hour. you got some time for yourself.",
    })
    cb.get("on_wandering_started", lambda: None)()

    tool_iters = int(tool_iters_carry or 0)
    try:
        while not _INTERRUPT.is_set():
            try:
                content, final_tool_calls, _reasoning, delta = _run_one_subiteration(messages, callbacks)
                tool_iters += delta
            except Exception as e:
                cb.get("on_wandering_error", lambda *_: None)(f"{type(e).__name__}: {e}")
                if _INTERRUPT.wait(timeout=30.0):
                    break
                continue

            save_messages(messages)

            if final_tool_calls is None:
                break

            if tool_iters >= _REFLECTION_THRESHOLD:
                snapshot = [dict(m) for m in messages]
                done_cb = cb.get("on_reflection_done", lambda *_: None)
                threading.Thread(target=_run_reflection, args=(snapshot, done_cb), daemon=True).start()
                cb.get("on_reflection_started", lambda: None)()
                tool_iters = 0
    finally:
        save_messages(messages)
        cb.get("on_wandering_ended", lambda: None)()

    return tool_iters




def load_stats() -> dict:
    if not STATS_PATH.exists():
        return {
            "total_prompt_tokens": 0,
            "total_completion_tokens": 0,
            "total_turns": 0,
            "first_seen": datetime.datetime.now().isoformat(timespec="seconds"),
        }
    try:
        return json.loads(STATS_PATH.read_text())
    except (OSError, json.JSONDecodeError):
        return {
            "total_prompt_tokens": 0,
            "total_completion_tokens": 0,
            "total_turns": 0,
            "first_seen": datetime.datetime.now().isoformat(timespec="seconds"),
        }


def save_stats(stats: dict) -> None:
    stats["last_updated"] = datetime.datetime.now().isoformat(timespec="seconds")
    try:
        STATS_PATH.write_text(json.dumps(stats, indent=2))
    except OSError:
        pass


def record_turn(pt: int, ct: int) -> None:
    stats = load_stats()
    stats["total_prompt_tokens"] = stats.get("total_prompt_tokens", 0) + (pt or 0)
    stats["total_completion_tokens"] = stats.get("total_completion_tokens", 0) + (ct or 0)
    stats["total_turns"] = stats.get("total_turns", 0) + 1
    save_stats(stats)


def _ping_brain(timeout: float = 2.0) -> bool:
    base = BRAIN_URL.rsplit("/", 1)[0]
    headers = {}
    if API_KEY and API_KEY != "not-needed":
        headers["Authorization"] = f"Bearer {API_KEY}"
    for url, hdr in ((f"{base}/health", {}), (f"{BRAIN_URL}/models", headers)):
        try:
            r = httpx.get(url, timeout=timeout, headers=hdr)
            if r.status_code == 200:
                return True
        except Exception:
            continue
    return False


def dashboard_snapshot() -> dict:
    snap: dict = {}

    stats = load_stats()
    snap["total_prompt_tokens"] = stats.get("total_prompt_tokens", 0)
    snap["total_completion_tokens"] = stats.get("total_completion_tokens", 0)
    snap["total_turns"] = stats.get("total_turns", 0)

    counts = {"needs-clarification": 0, "pending": 0, "done": 0, "declined": 0}
    if REQUESTS_DIR.exists():
        for path in REQUESTS_DIR.glob("req-*.md"):
            try:
                meta = _parse_frontmatter(path.read_text())
            except OSError:
                continue
            status = meta.get("status", "pending")
            if status in counts:
                counts[status] += 1
    snap["requests"] = counts

    skill_count = 0
    category_count = 0
    if SKILLS_DIR.exists():
        for cat_dir in SKILLS_DIR.iterdir():
            if not cat_dir.is_dir():
                continue
            cat_had_skill = False
            for skill_dir in cat_dir.iterdir():
                if skill_dir.is_dir() and (skill_dir / "SKILL.md").exists():
                    skill_count += 1
                    cat_had_skill = True
            if cat_had_skill:
                category_count += 1
    snap["skills"] = {"count": skill_count, "categories": category_count}

    files = sorted(JOURNAL_DIR.glob("*.md")) if JOURNAL_DIR.exists() else []
    snap["journal"] = {
        "count": len(files),
        "last_date": files[-1].stem if files else None,
    }

    snap["memory"] = {}
    for name in ("self.md", "user.md"):
        path = MEMORY_DIR / name
        snap["memory"][name] = path.stat().st_size if path.exists() else 0

    snap["brain_alive"] = _ping_brain()

    state = load_chat_state()
    snap["compaction"] = {
        "count": state.get("compressions_so_far", 0),
        "last_at": state.get("last_compressed_at"),
    }

    return snap




_SUMMARY_SYSTEM_PROMPT = """You are a summarizer for an ongoing conversation between the user and the agent (a self-hosted AI assistant). You will be shown a chunk of OLDER conversation messages that need to be compressed to free up context space; the most recent messages are kept verbatim and NOT shown to you.

Produce a terse, factual summary that preserves:
- Concrete tool calls the agent made and their salient outputs (file contents, command results, decisions)
- User decisions and preferences expressed
- Current state of any ongoing task or topic at the END of the chunk
- Key facts established (file paths, names, settings, identifiers)

DO NOT include:
- Pleasantries or filler dialogue
- Step-by-step recapping where the conclusion is what matters
- Explanations of tools or methodology

Output ONLY the summary text. No preamble, no "Summary:" header. Write as if you (the agent) are recalling what happened, in your own voice, terse. The summary will be injected back into your own context so future-you can continue without losing critical state."""


def _estimate_msg_tokens(msg: dict) -> int:
    try:
        return len(json.dumps(msg, ensure_ascii=False)) // 4
    except (TypeError, ValueError):
        return len(str(msg)) // 4


def _format_messages_for_summary(messages: list[dict]) -> str:
    lines: list[str] = []
    for m in messages:
        role = m.get("role", "?")
        content = m.get("content") or ""
        if isinstance(content, list):
            content = json.dumps(content, ensure_ascii=False)
        if role == "user":
            lines.append(f"\n[user] {content}")
        elif role == "assistant":
            if content:
                lines.append(f"\n[agent] {content}")
            for tc in m.get("tool_calls") or []:
                fn = tc.get("function", {})
                name = fn.get("name", "?")
                args = (fn.get("arguments") or "")[:500]
                lines.append(f"  [agent calls] {name}({args})")
        elif role == "tool":
            lines.append(f"  [tool result] {content[:1000]}")
        elif role == "system":
            lines.append(f"[system] {content[:300]}")
    return "\n".join(lines)


def should_compact(prompt_tokens: int) -> bool:
    return prompt_tokens >= int(MAX_CONTEXT * COMPACTION_THRESHOLD)


def find_keep_start(
    messages: list[dict],
    min_msgs: int = COMPACTION_KEEP_MIN_MSGS,
    min_tokens: int = COMPACTION_KEEP_MIN_TOKENS,
) -> int:
    n = len(messages)
    if n <= 1:
        return n

    msgs_count = 0
    tokens_estimate = 0
    keep_start = n
    for i in range(n - 1, 0, -1):
        tokens_estimate += _estimate_msg_tokens(messages[i])
        msgs_count += 1
        keep_start = i
        if msgs_count >= min_msgs and tokens_estimate >= min_tokens:
            break
    return keep_start


def compact_messages(messages: list[dict]) -> tuple[list[dict], dict]:
    n = len(messages)
    if n < COMPACTION_KEEP_MIN_MSGS + 3:
        return messages, {"compacted": False, "reason": "too few messages"}

    keep_start = find_keep_start(messages)
    while keep_start < n and messages[keep_start].get("role") == "tool":
        keep_start += 1
    if keep_start <= 1 or keep_start >= n:
        return messages, {"compacted": False, "reason": "nothing older than keep-window"}

    to_compact = messages[1:keep_start]
    convo_text = _format_messages_for_summary(to_compact)

    try:
        compact_client = OpenAI(base_url=BRAIN_URL, api_key="not-needed", timeout=300.0)
        response = compact_client.chat.completions.create(
            model=MODEL,
            messages=[
                {"role": "system", "content": _SUMMARY_SYSTEM_PROMPT},
                {"role": "user", "content": f"<conversation_chunk>\n{convo_text}\n</conversation_chunk>"},
            ],
            stream=False,
            temperature=0.3,
            extra_body=get_extra_body(),
        )
        summary = (response.choices[0].message.content or "").strip()
    except Exception as e:
        return messages, {"compacted": False, "reason": f"brain error: {type(e).__name__}: {e}"}

    if not summary:
        return messages, {"compacted": False, "reason": "empty summary"}

    summary_text = f"[summary of earlier conversation] {summary}"
    first_kept = messages[keep_start]
    if first_kept.get("role") == "assistant":
        merged = dict(first_kept)
        merged["content"] = summary_text + ("\n\n" + merged["content"] if merged.get("content") else "")
        new_messages = [messages[0], merged] + messages[keep_start + 1:]
    else:
        new_messages = [messages[0], {"role": "assistant", "content": summary_text}] + messages[keep_start:]

    return new_messages, {
        "compacted": True,
        "summary": summary,
        "old_count": n,
        "new_count": len(new_messages),
        "compacted_count": len(to_compact),
    }


def record_compaction(info: dict) -> None:
    state = load_chat_state()
    state["last_compressed_at"] = datetime.datetime.now().isoformat(timespec="seconds")
    state["compressions_so_far"] = state.get("compressions_so_far", 0) + 1
    state["current_summary"] = info.get("summary", "")
    save_chat_state(state)
