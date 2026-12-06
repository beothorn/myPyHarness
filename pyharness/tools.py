"""Sandboxed tools. All file access goes through Sandbox.resolve()."""
import fnmatch
import html
import ipaddress
import os
import re
import shlex
import signal
import socket
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
from html.parser import HTMLParser

from . import keystore, office
from .i18n import t as tr

MAX_OUT = 30000
MAX_WRITE = 2_000_000
SKIP_DIRS = {".git", "node_modules", "__pycache__", ".venv", "venv"}
PKG_DIR = os.path.dirname(os.path.abspath(__file__))
KEYS_FILE = str(keystore.PATH)  # API keys: never reachable, like the login tokens


class ToolError(Exception):
    pass


class Sandbox:
    def __init__(self, root, extra_protected=()):
        self.root = os.path.realpath(root)
        self.cancel = None  # threading.Event set by the agent; lets Stop interrupt a running command
        self.allow_outside = False  # True only while running one call the user explicitly approved (red prompt)
        # Never reachable, even with approval: the login tokens would end up in the conversation.
        self.blocked = [os.path.realpath(os.path.join(os.path.expanduser("~"), ".pyharness")),
                        os.path.realpath(KEYS_FILE)]
        # The harness' own source is read-only to the agent, so it cannot rewrite its guard rails.
        self.protected = [PKG_DIR, os.path.join(os.path.dirname(PKG_DIR), "harness.py"),
                          *extra_protected]

    def _inside(self, real, base):
        a, b = os.path.normcase(real), os.path.normcase(base)
        try:
            return os.path.commonpath([a, b]) == b
        except ValueError:  # different drives on Windows
            return False

    def resolve(self, rel, write=False):
        if not isinstance(rel, str) or not rel or "\0" in rel:
            raise ToolError("invalid path")
        if os.name == "nt" and ":" in os.path.splitdrive(rel)[1]:
            raise ToolError("invalid path (alternate data streams not allowed)")
        p = rel if os.path.isabs(rel) else os.path.join(self.root, rel)
        real = os.path.realpath(p)  # resolves symlinks/junctions and '..'
        if self.is_blocked(real):
            raise ToolError("this location is never accessible to the agent (it holds login credentials)")
        if not self.allow_outside and not self._inside(real, self.root):
            raise ToolError(f"path is outside the project folder: {rel}")
        if write:
            for prot in self.protected:
                prot = os.path.realpath(prot)
                if real == prot or self._inside(real, prot):
                    raise ToolError("the harness' own files are protected from writes")
        return real

    def rel(self, real):
        if not self._inside(real, self.root):
            return real  # outside the project (user-approved access): show the full path
        return os.path.relpath(real, self.root).replace(os.sep, "/")

    def is_blocked(self, real):
        return any(real == b or self._inside(real, b) for b in self.blocked)

    def mentions_blocked(self, command):
        """Best effort: does a shell command name a credentials file/folder? (It cannot see names built at run time;
        the user's approval of every command is the real guard.)"""
        low = command.lower()
        return any(os.path.basename(b).lower() in low for b in self.blocked)

    def real(self, rel):
        """Resolved path for `rel`, or None if it is not a valid path string."""
        if not isinstance(rel, str) or not rel or "\0" in rel:
            return None
        return os.path.realpath(rel if os.path.isabs(rel) else os.path.join(self.root, rel))

    def is_outside(self, rel):
        real = self.real(rel)
        return real is not None and not self._inside(real, self.root)

    _SAFE = {"/dev/null", "/dev/zero", "/dev/stdin", "/dev/stdout", "/dev/stderr", "nul"}
    _SWITCH = re.compile(r"^/[A-Za-z?](:.*)?$")  # cmd.exe switches such as /c or /s
    _ENVPATH = re.compile(r"^(\$\{?(HOME|USERPROFILE|APPDATA|LOCALAPPDATA|TMPDIR|TEMP|TMP)\}?|"
                          r"%(USERPROFILE|HOMEPATH|HOMEDRIVE|APPDATA|LOCALAPPDATA|TEMP|TMP)%)", re.I)

    def command_outside_paths(self, command, cwd):
        """Best effort: paths a shell command mentions that resolve outside the project folder.
        This is a heuristic for warning the user; it cannot see paths built by the shell at run time."""
        cands = set(re.findall(r"""[^\s"'<>|;&()=,]+""", command))
        try:
            cands.update(shlex.split(command, posix=(os.name != "nt")))
        except ValueError:
            pass
        out = set()
        for c in cands:
            c = c.strip("\"'`")
            if not c or c.lower() in self._SAFE or (os.name == "nt" and self._SWITCH.match(c)):
                continue
            if self._ENVPATH.match(c):
                out.add(c)  # cannot be resolved reliably: flag it
                continue
            parts = re.split(r"[\\/]", c)
            pathlike = c.startswith(("/", "~", "\\")) or re.match(r"^[A-Za-z]:[\\/]", c) or ".." in parts
            if not pathlike:
                continue
            p = os.path.expanduser(c)
            real = os.path.realpath(p if os.path.isabs(p) else os.path.join(cwd, p))
            if self._inside(real, self.root):
                continue
            drive, rest = os.path.splitdrive(real)
            first = rest.strip(os.sep).split(os.sep)[0]
            # '/pattern/d' (a sed expression) is not a path: require the top-level folder to exist
            if c.startswith("/") and first and not os.path.exists(drive + os.sep + first):
                continue
            out.add(real)
        return sorted(out)


def _cap(s, n=MAX_OUT):
    return s if len(s) <= n else s[:n] + f"\n...[truncated, {len(s) - n} more chars]"


def _is_binary(path):
    with open(path, "rb") as f:
        return b"\0" in f.read(8192)


def _walk(sb, start):
    for d, dirs, files in os.walk(start):
        dirs[:] = sorted(x for x in dirs if x not in SKIP_DIRS)
        for f in sorted(files):
            full = os.path.join(d, f)
            if not sb.is_blocked(os.path.realpath(full)):  # e.g. api_keys.json when the project is the harness folder
                yield full


# ---------------------------------------------------------------- file tools
def list_dir(sb, path="."):
    p = sb.resolve(path)
    if not os.path.isdir(p):
        raise ToolError("not a directory")
    out = []
    for name in sorted(os.listdir(p))[:500]:
        full = os.path.join(p, name)
        out.append(name + "/" if os.path.isdir(full) else f"{name}  ({os.path.getsize(full)} bytes)")
    return "\n".join(out) or "(empty)"


MAX_DOC_BYTES = 50 * 1024 * 1024
DOC_PROBLEMS = {  # model-facing explanations when a document cannot be turned into text
    "att.legacy_office": ("old binary Office format (.doc/.xls/.ppt) cannot be read directly. Convert it to .docx/.xlsx/.pptx "
                          "(or .odt/.ods/.odp), for example with LibreOffice if it is installed: "
                          "soffice --headless --convert-to xlsx --outdir <folder> <file> (run_command asks the user first)."),
    "att.unreadable_doc": "could not read this document (damaged, password-protected or an unsupported variant)",
    "att.pdf_poor": ("no readable text in this PDF (scanned pages, or embedded fonts the simple built-in reader cannot decode, which is "
                     "common for PDFs exported from Word, LibreOffice or browsers). Ask the user for the original .docx/.odt or for the pages as images."),
}


def _document_text(p):
    """Extracted text if `p` is an Office/LibreOffice/RTF/PDF document, else None. Raises ToolError with the reason if unreadable."""
    with open(p, "rb") as f:
        head = f.read(16)
    ext = os.path.splitext(p)[1].lower()
    if not (ext in office.DOCUMENT_EXT or head[:2] == b"PK" or head[:5] in (b"%PDF-", b"{\\rtf") or head[:8] == office._OLE2):
        return None
    size = os.path.getsize(p)
    if size > MAX_DOC_BYTES:
        raise ToolError(f"document too large ({size // 1048576} MB, max {MAX_DOC_BYTES // 1048576} MB)")
    with open(p, "rb") as f:
        text, problem = office.extract(os.path.basename(p), f.read())
    if text is not None:
        return text
    if problem == "att.binary":
        return None  # e.g. an arbitrary zip: let the generic binary check answer
    raise ToolError(DOC_PROBLEMS.get(problem, "unreadable document"))


def read_file(sb, path, offset=1, limit=400):
    p = sb.resolve(path)
    if not os.path.isfile(p):
        raise ToolError("not a file")
    doc = _document_text(p)  # Word/Excel/PowerPoint, LibreOffice, RTF, PDF
    if doc is None and _is_binary(p):
        raise ToolError("binary file")
    if doc is not None:
        lines = doc.splitlines()
    else:
        with open(p, "r", encoding="utf-8", errors="replace") as f:
            lines = f.read().splitlines()
    offset, limit = max(1, int(offset)), max(1, int(limit))
    chunk = lines[offset - 1: offset - 1 + limit]
    body = "\n".join(f"{i}\t{l}" for i, l in enumerate(chunk, offset))
    tail = f"\n[showing lines {offset}-{offset + len(chunk) - 1} of {len(lines)}]" if chunk else "[no lines in range]"
    head = f"[text extracted from {os.path.basename(p)}; formatting, images and charts are not included]\n" if doc is not None else ""
    return _cap(head + body + tail)


def _out_path(sb, path, allowed, what):
    p = sb.resolve(path, write=True)
    ext = os.path.splitext(p)[1].lower()
    if ext not in allowed:
        raise ToolError(f"path must end with {' or '.join(allowed)} ({what})")
    if os.path.isdir(p):
        raise ToolError("path is a directory")
    os.makedirs(os.path.dirname(p), exist_ok=True)
    return p, ext


def write_spreadsheet(sb, path, sheets, header=True):
    p, ext = _out_path(sb, path, (".xlsx", ".ods"), "Excel .xlsx or LibreOffice Calc .ods")
    try:
        norm = office.normalize_sheets(sheets)
        data = (office.xlsx_bytes if ext == ".xlsx" else office.ods_bytes)(norm, bool(header))
    except ValueError as e:
        raise ToolError(str(e))
    with open(p, "wb") as f:
        f.write(data)
    n, rows = office.sheet_stats(norm)
    return f"wrote {sb.rel(p)}: {n} sheet(s), {rows} row(s), {len(data)} bytes"


def write_document(sb, path, blocks):
    p, ext = _out_path(sb, path, (".docx", ".odt"), "Word .docx or LibreOffice Writer .odt")
    try:
        norm = office.normalize_blocks(blocks)
        data = (office.docx_bytes if ext == ".docx" else office.odt_bytes)(norm)
    except ValueError as e:
        raise ToolError(str(e))
    with open(p, "wb") as f:
        f.write(data)
    return f"wrote {sb.rel(p)}: {len(norm)} block(s), {len(data)} bytes"


def write_file(sb, path, content):
    p = sb.resolve(path, write=True)
    if len(content) > MAX_WRITE:
        raise ToolError("content too large")
    if os.path.isdir(p):
        raise ToolError("path is a directory")
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8", newline="") as f:
        f.write(content)
    return f"wrote {len(content)} chars to {sb.rel(p)}"


def edit_file(sb, path, old, new, replace_all=False):
    p = sb.resolve(path, write=True)
    if not os.path.isfile(p):
        raise ToolError("not a file")
    with open(p, "r", encoding="utf-8", newline="") as f:
        text = f.read()
    n = text.count(old) if old else 0
    if n == 0:
        raise ToolError("'old' text not found (must match exactly, including whitespace)")
    if n > 1 and not replace_all:
        raise ToolError(f"'old' matches {n} times; add context or set replace_all")
    with open(p, "w", encoding="utf-8", newline="") as f:
        f.write(text.replace(old, new) if replace_all else text.replace(old, new, 1))
    return f"edited {sb.rel(p)} ({n if replace_all else 1} replacement)"


def find_files(sb, pattern):
    base = sb.resolve(".")
    out = []
    for f in _walk(sb, base):
        rel = sb.rel(f)
        if fnmatch.fnmatch(rel, pattern) or fnmatch.fnmatch(os.path.basename(rel), pattern):
            out.append(rel)
            if len(out) >= 300:
                break
    return "\n".join(out) or "no matches"


def grep(sb, pattern, path=".", include="*"):
    try:
        rx = re.compile(pattern)
    except re.error as e:
        raise ToolError(f"bad regex: {e}")
    start = sb.resolve(path)
    files = [start] if os.path.isfile(start) else _walk(sb, start)
    out = []
    for f in files:
        if not fnmatch.fnmatch(os.path.basename(f), include):
            continue
        try:
            if os.path.getsize(f) > 2_000_000 or _is_binary(f):
                continue
            with open(f, "r", encoding="utf-8", errors="replace") as fh:
                for i, line in enumerate(fh, 1):
                    if rx.search(line):
                        out.append(f"{sb.rel(f)}:{i}: {line.rstrip()[:200]}")
                        if len(out) >= 100:
                            return "\n".join(out) + "\n[stopped at 100 matches]"
        except OSError:
            continue
    return "\n".join(out) or "no matches"


def _human(n):
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024


def dir_sizes(sb, path=".", depth=1, top=60):
    """Disk usage per sub-folder (like `du`), symlinks not followed, everything included (.git, node_modules...)."""
    start = sb.resolve(path)
    if not os.path.isdir(start):
        raise ToolError("not a directory")
    depth, top = max(1, min(int(depth), 6)), max(1, min(int(top), 300))
    sizes, counts, scanned, truncated = {}, {}, 0, False
    for d, dirs, files in os.walk(start):
        dirs[:] = [x for x in dirs if not os.path.islink(os.path.join(d, x))]
        parts = [] if d == start else os.path.relpath(d, start).split(os.sep)
        key = (("/".join(parts[:depth]) + "/") if parts else None)
        for f in files:
            fp = os.path.join(d, f)
            try:
                if os.path.islink(fp):
                    continue
                sz = os.path.getsize(fp)
            except OSError:
                continue
            k = key or f
            sizes[k] = sizes.get(k, 0) + sz
            counts[k] = counts.get(k, 0) + 1
            scanned += 1
        if scanned > 300000:
            truncated = True
            break
    total = sum(sizes.values())
    rows = sorted(sizes.items(), key=lambda kv: -kv[1])[:top]
    out = [f"{_human(v):>10}  {k}" + (f"  ({counts[k]} files)" if k.endswith("/") else "") for k, v in rows]
    head = f"Total in {sb.rel(start) if start != sb.root else '.'}: {_human(total)} ({scanned} files)"
    if truncated:
        head += " [scan stopped early: too many files, sizes are partial]"
    return _cap(head + "\n" + "\n".join(out))


# ---------------------------------------------------------------- commands
def _console_encoding():
    if os.name == "nt":
        try:
            import ctypes
            k = ctypes.windll.kernel32
            return "cp%d" % (k.GetConsoleOutputCP() or k.GetOEMCP())
        except Exception:
            pass
    return "utf-8"


def _kill_tree(p):
    try:
        if os.name == "nt":
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(p.pid)], capture_output=True, timeout=10)
        else:
            os.killpg(p.pid, signal.SIGKILL)
    except Exception:
        try:
            p.kill()
        except Exception:
            pass


def run_command(sb, command, explanation="", cwd=".", timeout=60):
    """Run a shell command. NOT sandboxed: the user's approval (asked before this runs) is the only guard."""
    if not isinstance(command, str) or not command.strip():
        raise ToolError("empty command")
    wd = sb.resolve(cwd)
    if not os.path.isdir(wd):
        raise ToolError("cwd is not a directory")
    if sb.mentions_blocked(command):
        raise ToolError("this command names a file that is never accessible to the agent (it holds credentials)")
    timeout = max(1, min(int(timeout), 300))
    kw = {"start_new_session": True} if os.name != "nt" else {"creationflags": 0x08000000}  # CREATE_NO_WINDOW
    try:
        p = subprocess.Popen(command, shell=True, cwd=wd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                             stderr=subprocess.STDOUT, **kw)
    except OSError as e:
        raise ToolError(f"could not start command: {e}")
    deadline, note, out = time.time() + timeout, "", b""
    while True:
        try:
            out, _ = p.communicate(timeout=0.5)
            break
        except subprocess.TimeoutExpired:
            stopped = sb.cancel is not None and sb.cancel.is_set()
            if stopped or time.time() > deadline:
                _kill_tree(p)
                note = "STOPPED by the user" if stopped else f"TIMED OUT after {timeout}s and was killed"
                try:
                    out, _ = p.communicate(timeout=5)
                except Exception:
                    out = b""
                break
    text = out.decode(_console_encoding(), "replace")
    if len(text) > MAX_OUT:
        text = "...[earlier output truncated]\n" + text[-MAX_OUT:]
    head = note or f"exit code: {p.returncode}"
    return f"{head}\n{text}" if text.strip() else head


def _overwrite_note(a, sb):
    """"\n\n⚠ ... will be replaced" when the target already exists (so the user sees what they are about to overwrite)."""
    try:
        real = sb.real(a.get("path")) if sb is not None else None
        return real is not None and os.path.isfile(real)
    except Exception:
        return False


def _command_prompt(a, lang, sb=None):
    return (tr(lang, "cmd.title") + "\n\n"
            f"{tr(lang, 'cmd.what')}\n{a.get('explanation') or tr(lang, 'cmd.no_expl')}\n\n"
            f"{tr(lang, 'cmd.command')}\n{a.get('command', '')}\n\n"
            + tr(lang, "cmd.folder", cwd=a.get("cwd") or ".", t=a.get("timeout") or 60) + "\n"
            + tr(lang, "cmd.warn"))


def _write_prompt(a, lang, sb=None):
    c = str(a.get("content", ""))
    warn = ("\n" + tr(lang, "p.overwrites")) if _overwrite_note(a, sb) else ""
    return tr(lang, "p.write", path=a.get("path"), n=len(c)) + warn + "\n\n" + c[:1500]


def _sheet_prompt(a, lang, sb=None):
    sheets = a.get("sheets") if isinstance(a.get("sheets"), list) else []
    rows = sum(len(s.get("rows", [])) for s in sheets if isinstance(s, dict) and isinstance(s.get("rows"), list))
    warn = ("\n" + tr(lang, "p.overwrites")) if _overwrite_note(a, sb) else ""
    preview = []
    for s in sheets[:3]:
        if isinstance(s, dict) and isinstance(s.get("rows"), list):
            preview.append(f"[{s.get('name') or '?'}]")
            for r in s["rows"][:5]:
                preview.append(" | ".join("" if c is None else str(c)[:24] for c in (r if isinstance(r, (list, tuple)) else [r])[:8])[:140])
    return (tr(lang, "p.write_sheet", path=a.get("path"), sheets=len(sheets), rows=rows) + warn
            + "\n\n" + tr(lang, "p.preview") + "\n" + "\n".join(preview))


def _doc_prompt(a, lang, sb=None):
    blocks = a.get("blocks") if isinstance(a.get("blocks"), list) else []
    warn = ("\n" + tr(lang, "p.overwrites")) if _overwrite_note(a, sb) else ""
    outline = []
    for b in blocks[:25]:
        if isinstance(b, dict):
            t = b.get("type", "paragraph")
            what = b.get("text") or (f"{len(b['items'])} items" if isinstance(b.get("items"), list) else
                                     f"{len(b['rows'])} rows" if isinstance(b.get("rows"), list) else "")
            outline.append(f"- {t}: {str(what)[:80]}")
        else:
            outline.append(f"- paragraph: {str(b)[:80]}")
    return tr(lang, "p.write_doc", path=a.get("path"), blocks=len(blocks)) + warn + "\n\n" + tr(lang, "p.preview") + "\n" + "\n".join(outline)


def _edit_prompt(a, lang, sb=None):
    return tr(lang, "p.edit", path=a.get("path"), old=str(a.get("old", ""))[:800], new=str(a.get("new", ""))[:800])


def _fetch_prompt(a, lang, sb=None):
    return tr(lang, "p.fetch", url=a.get("url"))


READ_TOOLS = ("list_dir", "read_file", "grep", "dir_sizes")
WRITE_TOOLS = ("write_file", "edit_file", "write_spreadsheet", "write_document")


def outside_access(sb, name, args):
    """-> (kind, [resolved outside paths]); kind is 'read' | 'write' | 'command' or None when everything is inside."""
    if not isinstance(args, dict):
        return None, []
    if name in READ_TOOLS or name in WRITE_TOOLS:
        p = args.get("path", "." if name in READ_TOOLS else None)
        real = sb.real(p)
        if real is None or not sb.is_outside(p) or sb.is_blocked(real):
            return None, []  # inside, invalid, or hard-blocked (the tool itself will refuse)
        return ("read" if name in READ_TOOLS else "write"), [real]
    if name == "run_command":
        cwd = args.get("cwd") or "."
        paths = []
        base = sb.real(cwd) or sb.root
        if sb.is_outside(cwd):
            paths.append(base)
        cmd = args.get("command")
        if isinstance(cmd, str):
            paths += sb.command_outside_paths(cmd, base)
        paths = sorted(set(paths))
        return ("command", paths) if paths else (None, [])
    return None, []


# ---------------------------------------------------------------- network tools
def _check_url(url):
    u = urllib.parse.urlparse(url)
    if u.scheme not in ("http", "https") or not u.hostname:
        raise ToolError("only http/https URLs are allowed")
    host = u.hostname
    try:
        infos = socket.getaddrinfo(host, u.port or (443 if u.scheme == "https" else 80))
    except socket.gaierror:
        # May only be resolvable by a corporate proxy; refuse only obvious local names.
        if host.lower() == "localhost" or host.lower().endswith(".localhost"):
            raise ToolError("local addresses are blocked")
        return
    for info in infos:
        ip = ipaddress.ip_address(info[4][0].split("%")[0])
        if not ip.is_global:
            raise ToolError("private/local network addresses are blocked")


class _Redirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        _check_url(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


_opener = urllib.request.build_opener(_Redirect)
_UA = {"User-Agent": "Mozilla/5.0 (pyharness)"}


class _Text(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts, self.skip = [], 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style", "noscript", "svg"):
            self.skip += 1
        elif tag in ("p", "div", "br", "li", "tr", "h1", "h2", "h3", "h4", "section"):
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in ("script", "style", "noscript", "svg") and self.skip:
            self.skip -= 1

    def handle_data(self, d):
        if not self.skip:
            self.parts.append(d)


def fetch_url(sb, url):
    _check_url(url)
    try:
        with _opener.open(urllib.request.Request(url, headers=_UA), timeout=20) as r:
            ctype = r.headers.get("Content-Type", "")
            raw = r.read(1_500_000)
    except urllib.error.HTTPError as e:
        raise ToolError(f"HTTP {e.code}")
    except urllib.error.URLError as e:
        raise ToolError(f"request failed: {e.reason}")
    if not re.search(r"text|json|xml|javascript", ctype, re.I):
        return f"[non-text content: {ctype}, {len(raw)} bytes]"
    text = raw.decode("utf-8", "replace")
    if "html" in ctype.lower():
        p = _Text()
        p.feed(text)
        text = re.sub(r"\n\s*\n+", "\n\n", html.unescape("".join(p.parts))).strip()
    return _cap(text, 40000)


def web_search(sb, query):
    data = urllib.parse.urlencode({"q": query}).encode()
    try:
        req = urllib.request.Request("https://html.duckduckgo.com/html/", data=data, headers=_UA)
        with urllib.request.urlopen(req, timeout=20) as r:
            page = r.read().decode("utf-8", "replace")
    except (urllib.error.URLError, OSError) as e:
        raise ToolError(f"search failed: {e}")
    strip = lambda s: html.unescape(re.sub(r"<[^>]+>", "", s)).strip()
    links = re.findall(r'class="result__a"[^>]*href="([^"]+)"[^>]*>(.*?)</a>', page, re.S)
    snips = re.findall(r'class="result__snippet"[^>]*>(.*?)</a>', page, re.S)
    out = []
    for i, (href, title) in enumerate(links[:8]):
        m = re.search(r"uddg=([^&]+)", href)
        href = urllib.parse.unquote(m.group(1)) if m else href
        out.append(f"{i + 1}. {strip(title)}\n   {href}\n   {strip(snips[i]) if i < len(snips) else ''}")
    return "\n".join(out) or "no results"


# ---------------------------------------------------------------- registry
def _t(name, desc, props, required, fn, approval=None):
    return {"name": name, "description": desc, "fn": fn, "approval": approval,
            "schema": {"type": "function", "name": name, "description": desc, "strict": False,
                       "parameters": {"type": "object", "properties": props, "required": required}}}


S = {"type": "string"}
I = {"type": "integer"}

TOOLS = {t["name"]: t for t in [
    _t("list_dir", "List files in a directory of the project.", {"path": S}, [], list_dir),
    _t("read_file", "Read a text file with line numbers. Also reads Word/Excel/PowerPoint (.docx .xlsx .pptx), LibreOffice (.odt .ods .odp), RTF and PDF files as extracted text (spreadsheets as tab-separated rows per sheet, headings as '#').",
       {"path": S, "offset": I, "limit": I}, ["path"], read_file),
    _t("write_file", "Create or overwrite a file in the project.", {"path": S, "content": S}, ["path", "content"],
       write_file, _write_prompt),
    _t("edit_file", "Replace exact text in a file. 'old' must match once unless replace_all.",
       {"path": S, "old": S, "new": S, "replace_all": {"type": "boolean"}}, ["path", "old", "new"], edit_file,
       _edit_prompt),
    _t("write_spreadsheet", "Create an Excel (.xlsx) or LibreOffice Calc (.ods) spreadsheet, chosen by the file extension. Use it to hand tables, data and results to the user. A cell is a number, string, boolean or null; a string starting with '=' is a formula in Excel syntax (e.g. =SUM(B2:B10), =AVERAGE(Sheet2!A1:A5)) that is calculated when the file is opened. The first row is formatted as a header and frozen unless header is false. The user approves the write first; an existing file is replaced.",
       {"path": S, "sheets": {"type": "array", "description": "one object per sheet",
                              "items": {"type": "object", "properties": {"name": S, "rows": {"type": "array", "items": {"type": "array", "items": {"type": ["string", "number", "boolean", "null"]}}}}, "required": ["rows"]}},
        "header": {"type": "boolean"}},
       ["path", "sheets"], write_spreadsheet, _sheet_prompt),
    _t("write_document", "Create a Word (.docx) or LibreOffice Writer (.odt) document, chosen by the file extension, e.g. a report with headings, text, lists and tables. blocks is an ordered list; each block has a type: title {text}, heading {text, level 1-3}, paragraph {text}, bullets {items}, numbered {items}, table {rows (list of rows), header (default true)}, code {text} or page_break. Plain text only (no inline formatting). The user approves the write first; an existing file is replaced.",
       {"path": S, "blocks": {"type": "array", "items": {"type": "object", "properties": {
           "type": {"type": "string", "enum": ["title", "heading", "paragraph", "bullets", "numbered", "table", "code", "page_break"]},
           "text": S, "level": I, "items": {"type": "array", "items": S}, "rows": {"type": "array", "items": {"type": "array", "items": {}}}, "header": {"type": "boolean"}},
           "required": ["type"]}}},
       ["path", "blocks"], write_document, _doc_prompt),
    _t("dir_sizes", "Disk usage of each sub-folder/file in a folder, largest first (like du). depth=1 lists immediate children; use depth 2-3 to see nested folders.",
       {"path": S, "depth": I, "top": I}, [], dir_sizes),
    _t("run_command", "Run a shell command on the user's computer. The user is shown the command and your explanation and must approve it first; if they refuse you get an error saying so, otherwise you get the exit code and output. Non-interactive commands only (no stdin).",
       {"command": S, "explanation": {"type": "string", "description": "Plain-language explanation for the user of exactly what the command does and why."},
        "cwd": S, "timeout": {"type": "integer", "description": "seconds, default 60, max 300"}},
       ["command", "explanation"], run_command, _command_prompt),
    _t("find_files", "Find files by glob pattern, e.g. '*.py' or 'src/*.js'.", {"pattern": S}, ["pattern"], find_files),
    _t("grep", "Regex search in files.", {"pattern": S, "path": S, "include": S}, ["pattern"], grep),
    _t("web_search", "Search the web (DuckDuckGo). Returns titles, URLs, snippets.", {"query": S}, ["query"], web_search),
    _t("fetch_url", "HTTP GET a public web page and return its text.", {"url": S}, ["url"], fetch_url,
       _fetch_prompt),
]}


def specs():
    return [t["schema"] for t in TOOLS.values()]
