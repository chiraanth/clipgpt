import logging
import logging.handlers
import os
import platform
import re
import sys
import threading
import time

import pyperclip
import keyboard

try:
    from dotenv import load_dotenv
    load_dotenv()  # reads API keys from a .env file next to this script
except ImportError:
    pass

# ---------------------------------------------------------------------------
# Logging: short messages in the console, full detail in clipgpt.log
# ---------------------------------------------------------------------------
# clipgpt.log sits next to this script. It keeps up to 4 files of 1 MB each
# (clipgpt.log, clipgpt.log.1, ...). API keys are never written to it.
LOG_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "clipgpt.log")
logger = logging.getLogger("clipgpt")
logger.setLevel(logging.DEBUG)
_file_handler = logging.handlers.RotatingFileHandler(
    LOG_PATH, maxBytes=1_000_000, backupCount=3, encoding="utf-8"
)
_file_handler.setFormatter(logging.Formatter(
    "%(asctime)s.%(msecs)03d %(levelname)-5s [%(threadName)s] %(message)s", "%Y-%m-%d %H:%M:%S"
))
_file_handler.setLevel(logging.DEBUG)
_console_handler = logging.StreamHandler(sys.stdout)
_console_handler.setFormatter(logging.Formatter("[ClipGPT] %(message)s"))
_console_handler.setLevel(logging.INFO)
logger.addHandler(_file_handler)
logger.addHandler(_console_handler)


def log(msg):
    """Shown in the console and written to clipgpt.log."""
    logger.info(msg)


def dbg(msg):
    """Written to clipgpt.log only (details for troubleshooting)."""
    logger.debug(msg)


def preview(text, n=80):
    """Short, safe description of clipboard text for the log."""
    if text is None:
        return "None"
    return f"len={len(text)} {text[:n]!r}{'...' if len(text) > n else ''}"


def key_states():
    """Which modifier keys the keyboard library currently thinks are held down."""
    try:
        held = [k for k in ("ctrl", "alt", "shift", "windows", "d", "c", "v") if keyboard.is_pressed(k)]
        return ",".join(held) or "none"
    except Exception as e:
        return f"unknown ({e})"


def _log_uncaught(exc_type, exc, tb):
    logger.critical("Uncaught exception", exc_info=(exc_type, exc, tb))


def _log_uncaught_thread(args):
    logger.critical(f"Uncaught exception in thread {args.thread.name}",
                    exc_info=(args.exc_type, args.exc_value, args.exc_traceback))


sys.excepthook = _log_uncaught
threading.excepthook = _log_uncaught_thread

# ---------------------------------------------------------------------------
# Providers and models
# ---------------------------------------------------------------------------
# Default model: Claude Haiku (Anthropic) or gpt-5-nano, OpenAI's cheapest model.
# CLIPGPT_PROVIDER picks the default provider ("anthropic" or "openai"). If it is
# not set, Anthropic is used when ANTHROPIC_API_KEY exists, otherwise OpenAI.
# Any single question can override the model with a tag, see MODEL_ALIASES.
ANTHROPIC_KEY = os.getenv("ANTHROPIC_API_KEY") or None
OPENAI_KEY = os.getenv("OPENAI_API_KEY") or None
KEYS = {"anthropic": ANTHROPIC_KEY, "openai": OPENAI_KEY}
PROVIDER = (os.getenv("CLIPGPT_PROVIDER") or ("anthropic" if ANTHROPIC_KEY else "openai")).lower()
CHEAPEST_MODEL = {"anthropic": "claude-haiku-5-5", "openai": "gpt-5-nano"}

if PROVIDER not in KEYS:
    raise ValueError(f"Unknown CLIPGPT_PROVIDER '{PROVIDER}'. Use 'anthropic' or 'openai'.")
if not KEYS[PROVIDER]:
    raise ValueError(f"No API key for {PROVIDER}. Set ANTHROPIC_API_KEY or OPENAI_API_KEY in .env (see .env.sample).")
MODEL = os.getenv("CLIPGPT_MODEL") or CHEAPEST_MODEL[PROVIDER]

_clients = {}


def get_client(provider):
    """Creates each provider's client the first time it is needed."""
    if provider not in _clients:
        if provider == "anthropic":
            import anthropic
            _clients[provider] = anthropic.Anthropic(api_key=ANTHROPIC_KEY)
        else:
            import openai
            _clients[provider] = openai.OpenAI(api_key=OPENAI_KEY)
    return _clients[provider]


# Model tags you can put at the end of a question, e.g. "question sonnet".
# Capitalisation, hyphens, a "claude"/"gpt" prefix and version numbers are all
# ignored ("Claude-Sonnet 5.5" works), and small typos are forgiven ("sonet").
MODEL_ALIASES = {
    # Anthropic
    "haiku": ("anthropic", "claude-haiku-5-5"),
    "sonnet": ("anthropic", "claude-sonnet-5-5"),
    "opus": ("anthropic", "claude-opus-5-5"),
    "fable": ("anthropic", "claude-fable-5-2"),
    # OpenAI
    "nano": ("openai", "gpt-5-nano"),
    "mini": ("openai", "gpt-5-mini"),
    "luna": ("openai", "gpt-6-luna"),
    "terra": ("openai", "gpt-6.1-terra"),
    "sol": ("openai", "gpt-6.2-sol"),
    "astra": ("openai", "gpt-6.2-astra"),
    "4o": ("openai", "gpt-4o"),
    "4omini": ("openai", "gpt-4o-mini"),
}
# Exact model IDs are also accepted as tags, e.g. "question gpt-5.4-mini".
# Anything not in this list goes through the forgiving alias matching instead,
# so "Claude-Sonnet-5.5" still means claude-sonnet-5-5.
KNOWN_MODEL_IDS = {m for _, m in MODEL_ALIASES.values()} | {
    "gpt-6.2-astra", "gpt-6.2-sol", "gpt-6-astra", "gpt-6.1-sol", "gpt-6.1-terra", "gpt-6-luna",
    "gpt-6-sol", "gpt-5.6-sol", "gpt-5.6-terra", "gpt-5.6-luna", "gpt-5.5", "gpt-5.4",
    "gpt-5.4-mini", "gpt-5.4-nano", "gpt-5.2", "gpt-5.1", "gpt-5", "gpt-5-mini", "gpt-5-nano",
    "gpt-4.1", "gpt-4.1-mini", "gpt-4o", "gpt-4o-mini", "o3",
}

# ---------------------------------------------------------------------------
# Answer modes
# ---------------------------------------------------------------------------
#   "What does ABS stand for? A) ... B) ... mcq"   -> just the correct option
#   "Explain how ABS works desc"                  -> a full description
#   "Explain how ABS works desc sonnet"           -> description, using Sonnet
MODES = {
    "mcq": {
        "prompt": (
            "Answer the question. If it has options, reply with ONLY the correct "
            "option, written as its letter or number followed by its text "
            "(for example: B) Anti-lock Braking System). If it has no options, "
            "reply with one word, one number, or the shortest possible phrase. "
            "No explanation, no extra words."
        ),
        # This is a ceiling, not a target. The prompt keeps the answer to one word,
        # but the model may reason first, and 60 was too low (empty answers).
        "max_tokens": 1024,
    },
    "desc": {
        "prompt": (
            "Answer the question with a clear, descriptive explanation in plain text. "
            "Use short paragraphs, and simple bullet points only when they help. "
            "No markdown headers, no preamble."
        ),
        "max_tokens": 2048,
    },
}
MODE_ALIASES = {"mcq": "mcq", "mcqs": "mcq", "desc": "desc", "description": "desc", "descriptive": "desc"}
DEFAULT_MODE = os.getenv("CLIPGPT_DEFAULT_MODE", "mcq").lower()  # used when no tag is found

# ---------------------------------------------------------------------------
# Tag parsing
# ---------------------------------------------------------------------------
_FILLERS = {"claude", "gpt", "chatgpt", "openai", "anthropic", "model"}
# If the word before a possible tag is one of these, the "tag" is really part of
# the sentence ("explain the structure of a haiku"), so it is left alone.
_SENTENCE_WORDS = {"a", "an", "the", "of", "about", "in", "on", "with", "for", "to", "and",
                   "or", "my", "your", "his", "her", "their", "our", "this", "that", "these",
                   "those", "is", "are", "was", "were", "write", "define", "explain"}


def _edit_distance(a, b):
    """Damerau-Levenshtein distance (swapped neighbouring letters count as 1)."""
    d = [[0] * (len(b) + 1) for _ in range(len(a) + 1)]
    for i in range(len(a) + 1):
        d[i][0] = i
    for j in range(len(b) + 1):
        d[0][j] = j
    for i in range(1, len(a) + 1):
        for j in range(1, len(b) + 1):
            cost = 0 if a[i - 1] == b[j - 1] else 1
            d[i][j] = min(d[i - 1][j] + 1, d[i][j - 1] + 1, d[i - 1][j - 1] + cost)
            if i > 1 and j > 1 and a[i - 1] == b[j - 2] and a[i - 2] == b[j - 1]:
                d[i][j] = min(d[i][j], d[i - 2][j - 2] + 1)
    return d[len(a)][len(b)]


def _fuzzy_lookup(word, table):
    """Exact match, or a close typo. Short words only forgive swapped letters."""
    if word in table:
        return table[word]
    squashed = re.sub(r"(.)\1+", r"\1", word)  # doubled letters: "nanno", "sonnnet"
    for name in table:
        if len(name) > 2 and squashed == re.sub(r"(.)\1+", r"\1", name):
            return table[name]
    best, best_dist = None, 99
    for name in table:
        if len(name) <= 2:
            continue  # too short to guess at ("4o")
        dist = _edit_distance(word, name)
        if len(name) <= 4:
            ok = dist == 1 and sorted(word) == sorted(name)  # swapped letters only: "opsu"
        elif len(name) <= 7:
            ok = dist <= 1                                   # "sonet", "haikuu"
        else:
            ok = dist <= 2                                   # "descripton"
        if ok and dist < best_dist:
            best, best_dist = table[name], dist
    return best


def _match_model(tokens):
    """tokens: a short run of words from the end of the text. Returns (provider, model) or None."""
    raw = "".join(tokens).lower().strip("[](){}#:;,.!?\"'")
    if len(tokens) == 1 and raw in KNOWN_MODEL_IDS:
        if raw.startswith("claude-"):
            return ("anthropic", raw)
        return ("openai", raw)
    parts = [p for p in re.split(r"[^a-z0-9]+", " ".join(tokens).lower()) if p]
    if not parts:
        return None
    # Shape must be: [claude|gpt ...] [version digits, only after a brand] NAME [version digits]
    has_brand = parts[0] in _FILLERS
    core = [p for p in parts if p not in _FILLERS]
    names = [p for p in core if not p.isdigit()]
    if len(names) != 1:
        return None
    name_idx = core.index(names[0])
    if name_idx > 0 and not has_brand:
        return None  # digits before the name without a brand, e.g. "0.5 haiku": the 0.5 is the question's
    return _fuzzy_lookup(names[0], MODEL_ALIASES)


def _match_mode(token):
    word = re.sub(r"[^a-z0-9]", "", token.lower())
    return _fuzzy_lookup(word, MODE_ALIASES) if word else None


def parse_tags(text):
    """
    Reads mode and model tags from the end of the text, in any order:
      "question desc sonnet", "question Sonnet desc", "question [DESC] claude-sonnet-5.5"
    A mode tag at the very start also works: "desc: question".
    Returns (question, mode, provider, model, notes).
    """
    tokens = text.split()
    mode = model_choice = None
    notes = []
    while len(tokens) > 1:
        found = False
        if model_choice is None:
            for span in (4, 3, 2, 1):
                if span >= len(tokens):
                    continue
                m = _match_model(tokens[-span:])
                if m:
                    before = tokens[-span - 1].lower().strip(",;:'\"")
                    if before in _SENTENCE_WORDS:
                        dbg(f"'{' '.join(tokens[-span:])}' looks like a model tag but follows '{before}', kept as text")
                        break
                    notes.append(f"model tag {' '.join(tokens[-span:])!r} -> {m[1]}")
                    model_choice = m
                    tokens = tokens[:-span]
                    found = True
                    break
        if not found and mode is None:
            m = _match_mode(tokens[-1])
            if m:
                before = tokens[-2].lower().strip(",;:'\"")
                if before not in _SENTENCE_WORDS:
                    notes.append(f"mode tag {tokens[-1]!r} -> {m}")
                    mode = m
                    tokens = tokens[:-1]
                    found = True
        if not found:
            break

    question = " ".join(tokens).rstrip(" ,;:-")
    if mode is None and len(tokens) > 1:
        m = _match_mode(tokens[0].rstrip(":-"))
        if m:
            notes.append(f"mode tag {tokens[0]!r} at start -> {m}")
            mode = m
            question = " ".join(tokens[1:]).lstrip(" ,;:-")
    # Keep the original line breaks when no tags were removed
    if not notes:
        question = text.strip()

    provider, model = PROVIDER, MODEL
    if model_choice:
        if KEYS[model_choice[0]]:
            provider, model = model_choice
        else:
            notes.append(f"no {model_choice[0]} API key, using default {MODEL} instead")
            logger.warning(f"Model tag asked for {model_choice[1]} but there is no {model_choice[0]} API key")
    return question, mode or DEFAULT_MODE, provider, model, notes


def query_llm(question, mode, provider, model):
    """Sends the question to the chosen provider and returns the answer text."""
    settings = MODES[mode]
    started = time.time()
    dbg(f"LLM request: provider={provider} model={model} mode={mode} "
        f"max_tokens={settings['max_tokens']} question={preview(question, 200)}")
    try:
        client = get_client(provider)
        if provider == "anthropic":
            response = client.messages.create(
                model=model,
                max_tokens=settings["max_tokens"],
                system=settings["prompt"],
                messages=[{"role": "user", "content": question}],
            )
            answer = "".join(b.text for b in response.content if b.type == "text").strip()
            dbg(f"Content blocks: {[b.type for b in response.content]}")
            dbg(f"LLM response in {time.time() - started:.2f}s: stop_reason={response.stop_reason} "
                f"input_tokens={response.usage.input_tokens} output_tokens={response.usage.output_tokens} "
                f"answer={preview(answer, 200)}")
        else:
            # max_completion_tokens works for every current OpenAI model;
            # the newer GPT-5 and GPT-6 models reject the old max_tokens.
            response = client.chat.completions.create(
                model=model,
                max_completion_tokens=settings["max_tokens"],
                messages=[
                    {"role": "system", "content": settings["prompt"]},
                    {"role": "user", "content": question},
                ],
            )
            answer = (response.choices[0].message.content or "").strip()
            dbg(f"LLM response in {time.time() - started:.2f}s: finish_reason={response.choices[0].finish_reason} "
                f"usage={response.usage} answer={preview(answer, 200)}")
        if not answer:
            logger.warning("LLM returned an empty answer")
            return "Error: the model returned an empty answer"
        return answer
    except Exception as e:
        logger.exception(f"LLM call failed after {time.time() - started:.2f}s")
        return f"Error: {e}"


last_answer = {"text": None}  # the last answer we put on the clipboard
request_lock = threading.Lock()  # only one question at a time
SENTINEL = "__clipgpt_waiting_for_copy__"
request_counter = {"n": 0}


def clip_read():
    """Reads the clipboard, retrying if another app has it locked for a moment."""
    for attempt in range(10):
        try:
            return pyperclip.paste() or ""
        except Exception as e:
            dbg(f"clip_read attempt {attempt + 1}/10 failed: {type(e).__name__}: {e}")
            time.sleep(0.1)
    raise RuntimeError("could not read the clipboard (another app is holding it)")


def clip_write(text):
    """Writes the clipboard, retrying if another app has it locked for a moment."""
    for attempt in range(10):
        try:
            pyperclip.copy(text)
            return
        except Exception as e:
            dbg(f"clip_write attempt {attempt + 1}/10 failed: {type(e).__name__}: {e}")
            time.sleep(0.1)
    raise RuntimeError("could not write the clipboard (another app is holding it)")


def release_modifiers(where=""):
    """
    The keyboard library can leave Ctrl/Alt/Shift logically 'held down' after
    simulating keys. Then your own Ctrl+V becomes Ctrl+Alt+V and pastes nothing.
    Sending explicit key releases clears that.
    """
    before = key_states()
    for key in ("ctrl", "alt", "shift"):
        try:
            keyboard.release(key)
        except Exception as e:
            dbg(f"release {key} failed: {e}")
    dbg(f"release_modifiers({where}): keys before={before} after={key_states()}")


def wait_for_hotkey_release(timeout=2.0):
    """
    Waits until Ctrl, Alt and D are released. If they are still held when we
    send Ctrl+C, Windows sees Ctrl+Alt+C and nothing gets copied.
    """
    started = time.time()
    end = started + timeout
    while time.time() < end and any(keyboard.is_pressed(k) for k in ("ctrl", "alt", "d")):
        time.sleep(0.02)
    waited = time.time() - started
    still = key_states()
    if waited >= timeout:
        logger.warning(f"Hotkey keys still held after {timeout}s (held: {still}); sending Ctrl+C anyway")
    else:
        dbg(f"Hotkey keys released after {waited:.2f}s (held now: {still})")
    time.sleep(0.05)


def copy_selected_text():
    """
    Copies the selected text. If nothing is selected (or the app blocks the
    simulated Ctrl+C), falls back to what you already copied yourself.
    The clipboard is never left empty: on any failure the old content is restored.
    """
    previous = clip_read()  # whatever you copied manually, if anything
    dbg(f"Clipboard before copy: {preview(previous)}")
    try:
        wait_for_hotkey_release()
        clip_write(SENTINEL)  # marker, so we can tell whether Ctrl+C worked
        dbg(f"Sending Ctrl+C (keys held: {key_states()})")
        keyboard.send("ctrl+c")
        release_modifiers("after ctrl+c")

        for attempt in range(10):
            time.sleep(0.1)
            text = clip_read().strip()
            if text and text != SENTINEL:
                dbg(f"Simulated Ctrl+C worked on poll {attempt + 1}/10")
                log(f"Copied selected text: '{text[:80]}'")
                return text
        dbg("Simulated Ctrl+C did not change the clipboard after 10 polls (1s)")
    except Exception:
        logger.exception("Clipboard error during simulated copy")
        log("Clipboard error during copy, see clipgpt.log")

    # Simulated copy did not work: put your old clipboard back and use that.
    try:
        clip_write(previous)
        dbg(f"Restored previous clipboard: {preview(previous)}")
    except Exception:
        logger.exception("Could not restore previous clipboard")
    previous = previous.strip()
    if previous and previous != last_answer["text"] and previous != SENTINEL:
        log(f"Nothing selected, using your clipboard: '{previous[:80]}'")
        return previous
    if previous == last_answer["text"]:
        dbg("Fallback skipped: clipboard holds our own last answer")
    return None


def process_text():
    """
    Processes selected text and sends the answer to the clipboard.
    """
    request_counter["n"] += 1
    rid = request_counter["n"]
    threading.current_thread().name = f"req-{rid}"
    dbg(f"===== Request {rid} started (keys held: {key_states()}) =====")
    if not request_lock.acquire(blocking=False):
        logger.warning(f"Request {rid} ignored: previous request still running")
        log("Still answering the previous question, wait for 'Response copied to clipboard!'")
        return
    started = time.time()
    try:
        log("Hotkey triggered!")
        selected_text = copy_selected_text()

        if not selected_text:
            logger.warning(f"Request {rid}: no text copied")
            log("No text copied. Select the question (or press Ctrl+C on it) first.")
            return

        question, mode, provider, model, notes = parse_tags(selected_text)
        for note in notes:
            dbg(f"Tag: {note}")
        dbg(f"Parsed mode={mode} provider={provider} model={model} question={preview(question, 200)}")
        log(f"Mode: {mode}. Querying {provider} ({model})...")
        response = query_llm(question, mode, provider, model)

        if response.startswith("Error:"):
            logger.error(f"Request {rid}: {response}")
            log("Your clipboard still has the question, not an answer.")
            return

        last_answer["text"] = response
        clip_write(response)
        check = clip_read()
        if check == response:
            log(f"Response copied to clipboard! ({len(response)} characters)")
        else:
            logger.error(f"Request {rid}: answer did not stick. Clipboard now: {preview(check)}")
            log("Clipboard error: the answer did not stick. Press Ctrl+Alt+D again.")
    except Exception:
        logger.exception(f"Request {rid} failed")
        log("Something failed, see clipgpt.log")
    finally:
        release_modifiers("end of request")
        request_lock.release()
        dbg(f"===== Request {rid} finished in {time.time() - started:.2f}s =====")


def foreground_window():
    """Title and process of the window you were in when you pressed the hotkey (Windows only)."""
    try:
        import ctypes
        from ctypes import wintypes
        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        hwnd = user32.GetForegroundWindow()
        length = user32.GetWindowTextLengthW(hwnd)
        buf = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buf, length + 1)
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        exe = "?"
        handle = kernel32.OpenProcess(0x1000, False, pid.value)  # PROCESS_QUERY_LIMITED_INFORMATION
        if handle:
            size = wintypes.DWORD(260)
            path = ctypes.create_unicode_buffer(260)
            if kernel32.QueryFullProcessImageNameW(handle, 0, path, ctypes.byref(size)):
                exe = os.path.basename(path.value)
            kernel32.CloseHandle(handle)
        else:
            exe = "? (access denied, the app may be running as administrator)"
        return f"title={buf.value[:80]!r} exe={exe} pid={pid.value}"
    except Exception as e:
        return f"unknown ({e})"


def on_hotkey():
    dbg(f"Hotkey Ctrl+Alt+D detected in window {foreground_window()} (keys held: {key_states()})")
    threading.Thread(target=process_text, daemon=True).start()


def is_admin():
    try:
        import ctypes
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return None


QUIT_HOTKEY = "`"  # backtick, the key left of 1
_SHELLS = {"powershell.exe", "pwsh.exe", "cmd.exe"}


def find_terminal_shell():
    """
    Walks up from this Python process to the PowerShell/cmd that started it.
    Returns that shell's process ID, or None (for example when started by double click).
    """
    try:
        import ctypes
        from ctypes import wintypes

        class PROCESSENTRY32W(ctypes.Structure):
            _fields_ = [
                ("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD),
                ("th32ProcessID", wintypes.DWORD), ("th32DefaultHeapID", ctypes.c_size_t),
                ("th32ModuleID", wintypes.DWORD), ("cntThreads", wintypes.DWORD),
                ("th32ParentProcessID", wintypes.DWORD), ("pcPriClassBase", ctypes.c_long),
                ("dwFlags", wintypes.DWORD), ("szExeFile", ctypes.c_wchar * 260),
            ]

        kernel32 = ctypes.windll.kernel32
        kernel32.CreateToolhelp32Snapshot.restype = ctypes.c_void_p
        snap = kernel32.CreateToolhelp32Snapshot(0x2, 0)  # TH32CS_SNAPPROCESS
        if not snap or snap == ctypes.c_void_p(-1).value:
            return None
        procs = {}
        entry = PROCESSENTRY32W()
        entry.dwSize = ctypes.sizeof(PROCESSENTRY32W)
        ok = kernel32.Process32FirstW(ctypes.c_void_p(snap), ctypes.byref(entry))
        while ok:
            procs[entry.th32ProcessID] = (entry.th32ParentProcessID, entry.szExeFile.lower())
            ok = kernel32.Process32NextW(ctypes.c_void_p(snap), ctypes.byref(entry))
        kernel32.CloseHandle(ctypes.c_void_p(snap))

        pid, chain = os.getpid(), []
        for _ in range(6):  # python.exe -> (venv launcher) -> powershell.exe
            parent = procs.get(pid)
            if not parent:
                break
            pid = parent[0]
            name = procs.get(pid, (None, "?"))[1]
            chain.append(f"{name}({pid})")
            if name in _SHELLS:
                dbg(f"Parent chain: {' -> '.join(chain)}")
                return pid
            if name in ("explorer.exe", "windowsterminal.exe", "code.exe"):
                break  # went past the shell, never kill these
        dbg(f"No terminal shell found. Parent chain: {' -> '.join(chain)}")
    except Exception as e:
        dbg(f"find_terminal_shell failed: {e}")
    return None


def close_terminal_shell():
    """
    Ends the PowerShell/cmd that started ClipGPT with exit code 0. Windows Terminal
    only closes a tab when its shell exits cleanly (code 0); taskkill /F uses
    code 1, which leaves the tab open showing "[process exited with code 1]".
    """
    shell = find_terminal_shell()
    if not shell:
        return
    try:
        import ctypes
        kernel32 = ctypes.windll.kernel32
        kernel32.OpenProcess.restype = ctypes.c_void_p
        handle = kernel32.OpenProcess(0x0001, False, shell)  # PROCESS_TERMINATE
        if handle:
            ok = kernel32.TerminateProcess(ctypes.c_void_p(handle), 0)
            kernel32.CloseHandle(ctypes.c_void_p(handle))
            dbg(f"TerminateProcess({shell}, exit code 0) -> {'ok' if ok else 'failed'}")
        else:
            dbg(f"OpenProcess({shell}) failed, error {kernel32.GetLastError()}")
    except Exception as e:
        dbg(f"Closing the terminal failed: {e}")


def quit_and_close_terminal():
    """One backtick: stops ClipGPT and closes the PowerShell window it was started from."""
    log("Exiting and closing the terminal...")
    close_terminal_shell()
    logging.shutdown()
    os._exit(0)


# ---------------------------------------------------------------------------
# Kill switch: two quick backticks close the terminal AND permanently delete
# the whole project folder (code, .git, .env with your API key, logs).
# There is no undo. The code itself can be restored from GitHub.
# ---------------------------------------------------------------------------
PROJECT_DIR = os.path.dirname(os.path.abspath(__file__))
DOUBLE_PRESS_WINDOW = 0.4  # seconds between the two backticks


def _safe_to_wipe(path):
    """Refuses anything that is not clearly this project folder (drive roots, home, etc.)."""
    path = os.path.abspath(path)
    drive, rest = os.path.splitdrive(path)
    parts = [p for p in re.split(r"[\\/]", rest) if p]
    if len(parts) < 2:  # e.g. "E:\" or "E:\repo"
        return False
    if os.path.normcase(path) == os.path.normcase(os.path.expanduser("~")):
        return False
    return os.path.isfile(os.path.join(path, "clipgpt.py"))


def wipe_project_and_exit():
    target = PROJECT_DIR
    log("KILL SWITCH: closing the terminal and deleting the project folder...")
    if not _safe_to_wipe(target):
        log(f"Kill switch refused: {target} does not look like the ClipGPT folder. Quitting only.")
        close_terminal_shell()
        logging.shutdown()
        os._exit(0)

    # 1. Release everything that keeps the folder in use.
    logging.shutdown()                          # closes clipgpt.log
    _file_handler.close()
    os.chdir(os.path.dirname(target))           # Python must not be "inside" the folder
    close_terminal_shell()                      # neither may PowerShell
    time.sleep(0.5)

    # 2. Delete. Git marks some of its files read-only, so clear that flag and retry.
    import shutil
    import stat

    def _force(func, p, *_):
        try:
            os.chmod(p, stat.S_IWRITE)
            func(p)
        except Exception:
            pass

    for _ in range(3):
        if not os.path.exists(target):
            break
        shutil.rmtree(target, onerror=_force)
        if os.path.exists(target):
            time.sleep(0.5)

    # 3. Anything still locked (for example python.exe from a venv inside the folder)
    #    is removed by a hidden helper a moment after this process has exited.
    if os.path.exists(target) and os.name == "nt":
        import subprocess
        cmd = (f'ping -n 3 127.0.0.1 >nul & attrib -r "{target}\\*" /s /d >nul 2>&1 '
               f'& rd /s /q "{target}"')
        subprocess.Popen(["cmd", "/c", cmd], cwd=os.path.dirname(target),
                         creationflags=0x00000008 | 0x08000000)  # DETACHED_PROCESS | CREATE_NO_WINDOW
    os._exit(0)


_backtick = {"timer": None, "lock": threading.Lock()}


def on_backtick():
    """One press quits after a short wait; a second press within the window wipes."""
    with _backtick["lock"]:
        timer = _backtick["timer"]
        if timer is not None and timer.is_alive():
            timer.cancel()
            _backtick["timer"] = None
            threading.Thread(target=wipe_project_and_exit, daemon=True).start()
            return
        timer = threading.Timer(DOUBLE_PRESS_WINDOW, quit_and_close_terminal)
        timer.daemon = True
        _backtick["timer"] = timer
        timer.start()


def main():
    dbg("=" * 70)
    dbg(f"Startup: python={sys.version.split()[0]} os={platform.platform()} admin={is_admin()} "
        f"provider={PROVIDER} model={MODEL} keys={[k for k, v in KEYS.items() if v]} default_mode={DEFAULT_MODE} log={LOG_PATH}")
    log(f"ClipGPT is running with {PROVIDER} ({MODEL}). Default mode: {DEFAULT_MODE}.")
    log("Select text and press Ctrl+Alt+D. End the question with 'mcq' or 'desc' to pick the answer style,")
    log("and optionally a model name (haiku, sonnet, opus, nano, mini, ...) to use it for that question.")
    log("Press ` (backtick) once to quit and close this window.")
    log("Press `` (backtick twice, quickly) to quit AND permanently delete this project folder.")
    log(f"Detailed log: {LOG_PATH}")
    # Each request runs in its own thread so the keyboard hook never freezes
    # while waiting for the model to answer.
    keyboard.add_hotkey("ctrl+alt+d", on_hotkey)
    # Backtick: once = quit and close the terminal, twice = kill switch. os._exit is needed because
    # hotkey callbacks run in a background thread, where exit() only stops that thread.
    keyboard.add_hotkey(QUIT_HOTKEY, on_backtick)

    try:
        while True:
            time.sleep(0.1)
    except KeyboardInterrupt:
        log("Exiting (Ctrl+C)...")


if __name__ == "__main__":
    if DEFAULT_MODE not in MODES:
        raise ValueError(f"CLIPGPT_DEFAULT_MODE must be one of: {', '.join(MODES)}")
    main()
