"""Office and LibreOffice documents with the standard library only.

READ   docx/xlsx/pptx (+ macro/template variants), odt/ods/odp (+ templates), rtf and pdf (best effort) -> plain text.
WRITE  spreadsheets (.xlsx, .ods) and documents (.docx, .odt).

Everything that is read is untrusted: zip containers are bounded (zip bombs), XML with DOCTYPE/ENTITY declarations is
refused (entity expansion), and nothing is executed or evaluated. Raises ValueError for things we cannot or will not read.
"""
import datetime
import io
import math
import os
import posixpath
import re
import xml.etree.ElementTree as ET
import zipfile
import zlib
from xml.sax.saxutils import escape, quoteattr

# ================================================================================================= reading
LEGACY_EXT = {".doc", ".xls", ".ppt", ".dot", ".xlt", ".pps", ".pot"}
_OLE2 = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
DOCX_EXT = {".docx", ".docm", ".dotx", ".dotm"}
XLSX_EXT = {".xlsx", ".xlsm", ".xltx", ".xltm"}
PPTX_EXT = {".pptx", ".pptm", ".ppsx", ".ppsm", ".potx", ".potm"}
ODF_EXT = {".odt", ".ods", ".odp", ".ott", ".ots", ".otp"}
DOCUMENT_EXT = DOCX_EXT | XLSX_EXT | PPTX_EXT | ODF_EXT | LEGACY_EXT | {".rtf", ".pdf", ".xlsb"}

_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
_S = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
_R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
_A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
_M = "{http://schemas.openxmlformats.org/officeDocument/2006/math}"
_O = "{urn:oasis:names:tc:opendocument:xmlns:office:1.0}"
_T = "{urn:oasis:names:tc:opendocument:xmlns:text:1.0}"
_TB = "{urn:oasis:names:tc:opendocument:xmlns:table:1.0}"
_D = "{urn:oasis:names:tc:opendocument:xmlns:drawing:1.0}"


def decode_text(data):
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return data.decode("utf-16", "replace")
    if data[:3] == b"\xef\xbb\xbf":
        data = data[3:]
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return data.decode("cp1252", "replace")


def _zip(data):
    z = zipfile.ZipFile(io.BytesIO(data))
    infos = z.infolist()
    if len(infos) > 5000 or sum(i.file_size for i in infos) > 200 * 1024 * 1024:
        raise ValueError("archive too large")  # zip bomb guard
    return z


def _xml(z, name, limit=30 * 1024 * 1024):
    if z.getinfo(name).file_size > limit:
        raise ValueError("xml part too large")
    raw = z.read(name)  # zipfile never yields more than the declared size
    if b"<!DOCTYPE" in raw or b"<!ENTITY" in raw:
        raise ValueError("refusing XML with DTD/entities")  # entity-expansion guard
    return ET.fromstring(raw)


# ---- Word (docx): text with Markdown-like heading/list markers, tables as tab-separated rows, equations linearised
def _omml(e):
    """Linear text for an Office Math (OMML) element: x^(2), (a)/(b), sqrt(...), sums and integrals."""
    t = e.tag

    def sub(tag):
        k = next((c for c in e if c.tag == _M + tag), None)
        return _omml(k) if k is not None else ""

    if t == _M + "t":
        return e.text or ""
    if t == _M + "f":
        return f"({sub('num')})/({sub('den')})"
    if t == _M + "sSup":
        return f"{sub('e')}^({sub('sup')})"
    if t == _M + "sSub":
        return f"{sub('e')}_({sub('sub')})"
    if t == _M + "sSubSup":
        return f"{sub('e')}_({sub('sub')})^({sub('sup')})"
    if t == _M + "rad":
        deg = sub("deg")
        return f"root({deg}, {sub('e')})" if deg else f"sqrt({sub('e')})"
    if t == _M + "nary":
        pr = next((c for c in e if c.tag == _M + "naryPr"), None)
        chr_ = pr.find(_M + "chr") if pr is not None else None
        sym = (chr_.get(_M + "val") if chr_ is not None else None) or "∫"
        return f"{sym}_({sub('sub')})^({sub('sup')}) {sub('e')}"
    if t == _M + "d":
        return "(" + ", ".join(_omml(c) for c in e if c.tag == _M + "e") + ")"
    return "".join(_omml(c) for c in e if not c.tag.endswith("Pr"))


def _docx_para(p):
    out = []

    def rec(el):
        for ch in el:
            t = ch.tag
            if t == _W + "t":
                out.append(ch.text or "")
            elif t == _W + "tab":
                out.append("\t")
            elif t in (_W + "br", _W + "cr"):
                out.append("\n")
            elif t in (_M + "oMath", _M + "oMathPara"):
                out.append(" [equation: " + _omml(ch).strip() + "] ")
            elif t != _W + "pPr":
                rec(ch)

    rec(p)
    return "".join(out)


def _docx_prefix(p):
    ppr = p.find(_W + "pPr")
    if ppr is None:
        return ""
    ps = ppr.find(_W + "pStyle")
    style = (ps.get(_W + "val") if ps is not None else "") or ""
    m = re.match(r"(?i)heading\s*([1-9])", style)
    if m:
        return "#" * int(m.group(1)) + " "
    if style.lower() == "title":
        return "# "
    return "- " if ppr.find(_W + "numPr") is not None else ""


def docx_text(z):
    lines = []

    def walk(el):
        for ch in el:
            if ch.tag == _W + "p":
                text = _docx_para(ch)
                lines.append(_docx_prefix(ch) + text if text.strip() else "")
            elif ch.tag == _W + "tbl":
                for tr in ch.iter(_W + "tr"):
                    lines.append("\t".join(" ".join(_docx_para(p) for p in tc.iter(_W + "p")) for tc in tr.findall(_W + "tc")))
            elif ch.tag in (_W + "sdt", _W + "sdtContent"):
                walk(ch)

    body = _xml(z, "word/document.xml").find(_W + "body")
    walk(body if body is not None else [])
    return "\n".join(lines)


# ---- Excel (xlsx): values as TSV per sheet; dates shown as dates; formulas without a cached value shown as formulas
_BUILTIN_DATE_FMT = set(range(14, 23)) | set(range(27, 37)) | set(range(45, 48)) | set(range(50, 59))


def _col(ref):
    m = re.match(r"([A-Z]+)", ref or "")
    n = 0
    for ch in (m.group(1) if m else "A"):
        n = n * 26 + ord(ch) - 64
    return n - 1


def _is_date_format(code):
    code = re.sub(r'"[^"]*"|\[[^\]]*\]|\\.|_.|\*.', "", code)  # literals, [Red]/[$-409], escapes, padding
    return bool(re.search(r"[ymdhs]", code, re.I))


def _date_styles(z, names):
    """Indexes of cell formats (cellXfs) that display a date/time."""
    if "xl/styles.xml" not in names:
        return set()
    root = _xml(z, "xl/styles.xml")
    custom = {int(n.get("numFmtId")): n.get("formatCode", "") for n in root.iter(_S + "numFmt") if (n.get("numFmtId") or "").isdigit()}
    xfs = root.find(_S + "cellXfs")
    out = set()
    for i, xf in enumerate(xfs.findall(_S + "xf") if xfs is not None else []):
        fid = int(xf.get("numFmtId") or 0)
        if fid in _BUILTIN_DATE_FMT or (fid in custom and _is_date_format(custom[fid])):
            out.add(i)
    return out


def _excel_date(v, epoch1904):
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    if not (-1 < f < 2958466):
        return None
    base = datetime.datetime(1904, 1, 1) if epoch1904 else datetime.datetime(1899, 12, 30)
    dt = base + datetime.timedelta(seconds=round(f * 86400))
    if 0 <= f < 1:
        return dt.strftime("%H:%M:%S")
    return dt.strftime("%Y-%m-%d") if abs(f - round(f)) < 1e-9 else dt.strftime("%Y-%m-%d %H:%M:%S")


def xlsx_text(z, max_rows=1000, max_cols=200):
    names = set(z.namelist())
    shared = []
    if "xl/sharedStrings.xml" in names:
        shared = ["".join(x.text or "" for x in si.iter(_S + "t")) for si in _xml(z, "xl/sharedStrings.xml").iter(_S + "si")]
    dates = _date_styles(z, names)
    wb = _xml(z, "xl/workbook.xml")
    pr = wb.find(_S + "workbookPr")
    epoch1904 = pr is not None and pr.get("date1904") in ("1", "true")
    rels = {r.get("Id"): r.get("Target") for r in _xml(z, "xl/_rels/workbook.xml.rels")}
    out = []
    for sh in wb.iter(_S + "sheet"):
        target = rels.get(sh.get(_R + "id"), "")
        path = posixpath.normpath(target.lstrip("/") if target.startswith("/") else "xl/" + target)
        if path not in names:
            continue
        rows = []
        for row in _xml(z, path).iter(_S + "row"):
            vals = {}
            for c in row.findall(_S + "c"):
                col, typ, v, f = _col(c.get("r")), c.get("t"), c.find(_S + "v"), c.find(_S + "f")
                if col >= max_cols:
                    continue
                if typ == "inlineStr":
                    val = "".join(x.text or "" for x in c.iter(_S + "t"))
                elif v is None or v.text is None:
                    if f is not None and f.text:
                        val = "=" + f.text  # written by a tool that stored no cached result
                    else:
                        continue
                elif typ == "s":
                    i = int(v.text or 0)
                    val = shared[i] if 0 <= i < len(shared) else ""
                elif typ == "b":
                    val = "TRUE" if v.text == "1" else "FALSE"
                elif typ in (None, "n") and int(c.get("s") or 0) in dates:
                    val = _excel_date(v.text, epoch1904) or v.text
                else:  # numbers (full precision as stored), "str"/"e" results, ISO "d" dates
                    val = v.text or ""
                vals[col] = val
            if vals:
                rows.append("\t".join(vals.get(i, "") for i in range(max(vals) + 1)))
            if len(rows) >= max_rows:
                rows.append(f"[... more rows not shown (first {max_rows} only)]")
                break
        out.append(f"## Sheet: {sh.get('name')}\n" + "\n".join(rows))
    return "\n\n".join(out)


# ---- PowerPoint (pptx)
def pptx_text(z):
    slides = sorted((n for n in z.namelist() if re.match(r"ppt/slides/slide\d+\.xml$", n)),
                    key=lambda n: int(re.search(r"(\d+)\.xml$", n).group(1)))
    out = []
    for i, n in enumerate(slides, 1):
        paras = ["".join(x.text or "" for x in p.iter(_A + "t")) for p in _xml(z, n).iter(_A + "p")]
        out.append(f"## Slide {i}\n" + "\n".join(p for p in paras if p.strip()))
    return "\n\n".join(out)


# ---- LibreOffice / OpenDocument
def _ptext(p):
    parts = []

    def rec(e):
        if e.text:
            parts.append(e.text)
        for ch in e:
            if ch.tag == _T + "s":
                parts.append(" " * int(ch.get(_T + "c", "1")))
            elif ch.tag == _T + "tab":
                parts.append("\t")
            elif ch.tag == _T + "line-break":
                parts.append("\n")
            else:
                rec(ch)
            if ch.tail:
                parts.append(ch.tail)

    rec(p)
    return "".join(parts)


def _ods_value(c):
    vt = c.get(_O + "value-type")
    if vt in ("float", "percentage", "currency"):
        return c.get(_O + "value") or ""  # full precision, not the rounded text shown on screen
    if vt == "date":
        return c.get(_O + "date-value") or ""
    if vt == "time":
        return c.get(_O + "time-value") or ""
    if vt == "boolean":
        return "TRUE" if c.get(_O + "boolean-value") == "true" else "FALSE"
    text = "\n".join(_ptext(p) for p in c.findall(_T + "p"))
    f = c.get(_TB + "formula")
    if not text and f:  # written by a tool that stored no cached result: show the formula instead
        return ods_formula_to_excel(f)
    return text


_ODF_REF = re.compile(r"\[(?:\$?(?:'([^']+)'|([\w.]+)))?\.(\$?[A-Z]{1,3}\$?\d+)(?::\.?(\$?[A-Z]{1,3}\$?\d+))?\]")


def ods_formula_to_excel(f):
    """OpenFormula ('of:=SUM([.A1:.B2];[$Sheet2.C1])') -> Excel-style text ('=SUM(A1:B2,Sheet2!C1)'), for display only."""
    f = f[3:] if f.startswith("of:") else f
    parts = re.split(r'("(?:[^"]|"")*")', f)
    for i in range(0, len(parts), 2):
        def ref(m):
            quoted, plain, a, b = m.groups()
            sheet = quoted or plain
            if sheet and (quoted or not re.fullmatch(r"\w+", sheet)):
                sheet = f"'{sheet}'"
            return (f"{sheet}!" if sheet else "") + a + (f":{b}" if b else "")
        parts[i] = _ODF_REF.sub(ref, parts[i]).replace(";", ",")
    return "".join(parts)


def ods_text(z, max_rows=1000, max_cols=200):
    root = _xml(z, "content.xml")
    out = []
    for tbl in root.iter(_TB + "table"):
        rows = []
        for row in tbl.iter(_TB + "table-row"):
            cells = []
            for c in row:
                if c.tag not in (_TB + "table-cell", _TB + "covered-table-cell"):
                    continue
                rep = int(c.get(_TB + "number-columns-repeated", "1") or 1)
                cells.extend([_ods_value(c)] * min(rep, max(0, max_cols - len(cells))))
            while cells and cells[-1] == "":
                cells.pop()
            if cells:
                line = "\t".join(cells)
                rows.extend([line] * min(int(row.get(_TB + "number-rows-repeated", "1") or 1), 100))
            if len(rows) >= max_rows:
                rows.append(f"[... more rows not shown (first {max_rows} only)]")
                break
        out.append(f"## Sheet: {tbl.get(_TB + 'name')}\n" + "\n".join(rows))
    return "\n\n".join(out)


def odf_text(z):
    """Text of an ODT/ODP: headings as '# ', list items as '- ', slides as '## Slide n', tables as TSV."""
    lines, slide = [], [0]

    def walk(el, in_list=False):
        for ch in el:
            if ch.tag == _T + "h":
                lines.append("#" * max(1, min(6, int(ch.get(_T + "outline-level", "1") or 1))) + " " + _ptext(ch))
            elif ch.tag == _T + "p":
                lines.append(("- " if in_list else "") + _ptext(ch))
            elif ch.tag == _T + "list":
                walk(ch, True)
            elif ch.tag == _TB + "table-row":
                cells = [" ".join(_ptext(p) for p in c.iter(_T + "p")) for c in ch
                         if c.tag in (_TB + "table-cell", _TB + "covered-table-cell")]
                if any(c.strip() for c in cells):
                    lines.append("\t".join(cells))
            elif ch.tag == _D + "page":
                slide[0] += 1
                lines.append(f"## Slide {slide[0]}")
                walk(ch)
            else:
                walk(ch, in_list)

    walk(_xml(z, "content.xml"))
    return "\n".join(lines)


# ---- RTF (Word/LibreOffice "Rich Text Format"): a small tokenizer, good enough to recover the text
_RTF_TOKEN = re.compile(rb"\\([a-zA-Z]+)(-?\d+)? ?|\\'([0-9a-fA-F]{2})|\\([^a-zA-Z])|([{}])|([^\\{}]+)")
_RTF_SKIP = {b"fonttbl", b"colortbl", b"stylesheet", b"info", b"pict", b"object", b"fldinst", b"themedata",
             b"colorschememapping", b"datastore", b"latentstyles", b"generator", b"listtable", b"listoverridetable",
             b"rsidtbl", b"xmlnstbl", b"header", b"footer", b"headerl", b"headerr", b"footerl", b"footerr"}
_RTF_CHARS = {b"lquote": "‘", b"rquote": "’", b"ldblquote": "“", b"rdblquote": "”", b"bullet": "•",
              b"endash": "–", b"emdash": "—", b"cell": "\t", b"nestcell": "\t", b"row": "\n", b"nestrow": "\n", b"tab": "\t", b"par": "\n", b"line": "\n", b"sect": "\n", b"page": "\n"}


def rtf_text(data):
    out, stack, skipping, skip_chars = [], [], False, 0
    for m in _RTF_TOKEN.finditer(data[:20 * 1024 * 1024]):
        word, num, hexv, sym, brace, text = m.groups()
        if brace == b"{":
            stack.append(skipping)
        elif brace == b"}":
            skipping = stack.pop() if stack else False
        elif skipping:
            continue
        elif word is not None:
            if word in _RTF_SKIP:
                skipping = True
            elif word in _RTF_CHARS:
                out.append(_RTF_CHARS[word])
            elif word == b"u" and num is not None:
                out.append(chr(int(num) % 65536))
                skip_chars = 1  # the ANSI fallback character that follows
        elif hexv is not None:
            if skip_chars:
                skip_chars = 0
            else:
                out.append(bytes.fromhex(hexv.decode()).decode("cp1252", "replace"))
        elif sym is not None:
            if sym == b"*":
                skipping = True  # ignorable destination
            elif sym in (b"\\", b"{", b"}"):
                out.append(sym.decode())
            elif sym == b"~":
                out.append("\u00a0")
        elif text is not None:
            s = text.replace(b"\r", b"").replace(b"\n", b"").decode("cp1252", "replace")
            if skip_chars and s:
                s, skip_chars = s[skip_chars:], 0
            out.append(s)
    return re.sub(r"\n{3,}", "\n\n", "".join(out)).strip()


# ---- PDF: best effort (text operators in Flate-compressed content streams; no OCR, no custom-font CMaps)
_PDF_OPS = re.compile(rb"(\[(?:\\.|[^\]\\])*\])\s*TJ|((?:\((?:\\.|[^\\()])*\)|<[0-9A-Fa-f\s]*>))\s*(Tj|'|\")|(ET|T\*)|(-?[\d.]+)\s+(-?[\d.]+)\s+(Td|TD)")


def _num(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return 0.0


def _pdf_string(tok):
    if tok.startswith(b"<"):
        try:
            b = bytes.fromhex(re.sub(rb"\s", b"", tok[1:-1]).decode())
        except ValueError:
            return ""
    else:
        body, out, i = tok[1:-1], bytearray(), 0
        esc = {ord("n"): 10, ord("r"): 13, ord("t"): 9, ord("b"): 8, ord("f"): 12}
        while i < len(body):
            c = body[i]
            if c == 92 and i + 1 < len(body):
                n = body[i + 1]
                if 48 <= n <= 55:
                    j = i + 1
                    while j < len(body) and j < i + 4 and 48 <= body[j] <= 55:
                        j += 1
                    out.append(int(body[i + 1:j], 8) & 255)
                    i = j
                    continue
                out.append(esc.get(n, n))
                i += 2
                continue
            out.append(c)
            i += 1
        b = bytes(out)
    if b[:2] == b"\xfe\xff":
        return b[2:].decode("utf-16-be", "replace")
    return b.decode("cp1252", "replace")


def _pdf_content_text(stream):
    out = []
    for m in _PDF_OPS.finditer(stream):
        if m.group(1):  # TJ array
            s = []
            for part in re.finditer(rb"(\((?:\\.|[^\\()])*\)|<[0-9A-Fa-f\s]*>)|(-?[\d.]+)", m.group(1)):
                if part.group(1):
                    s.append(_pdf_string(part.group(1)))
                elif part.group(2) and _num(part.group(2)) < -200:
                    s.append(" ")
            out.append("".join(s))
        elif m.group(2):  # Tj ' "
            out.append(_pdf_string(m.group(2)))
            if m.group(3) in (b"'", b'"'):
                out.append("\n")
        elif m.group(4):  # ET, T*
            out.append("\n")
        elif m.group(7) and _num(m.group(6)) != 0:  # Td/TD with a vertical move
            out.append("\n")
    return "".join(out)


def pdf_text(data):
    """Text of a PDF, or None when nothing readable was found (scanned pages, custom-font encodings, encryption)."""
    if b"/Encrypt" in data[:4096] or b"/Encrypt" in data[-4096:]:
        return None
    pages = []
    for m in re.finditer(rb"(?<!end)stream\r?\n", data):
        end = data.find(b"endstream", m.end())
        if end < 0:
            continue
        raw = data[m.end():end]
        head = data[max(0, data.rfind(b"obj", 0, m.start())):m.start()]
        if b"/FlateDecode" in head:
            try:
                raw = zlib.decompressobj().decompress(raw, 20 * 1024 * 1024)
            except zlib.error:
                continue
        if b"BT" in raw and b"ET" in raw:
            txt = _pdf_content_text(raw)
            if txt.strip():
                pages.append(txt)
    text = "\n\n".join(pages)
    letters = sum(c.isalpha() for c in text)
    if len(text.strip()) < 20 or letters < 0.5 * max(1, len(re.sub(r"\s", "", text))):
        return None  # empty or garbled
    return re.sub(r"\n{3,}", "\n\n", text).strip()


# ---- format detection + one entry point
def office_kind(name, data):
    """'docx'|'xlsx'|'pptx'|'ods'|'odt'|'odp'|'rtf'|'pdf'|'legacy'|'xlsb'|'corrupt' or None (not an office/pdf file).
    Decided by the content first (a renamed or extension-less file still works), then by the extension."""
    ext = os.path.splitext(name)[1].lower()
    if data[:8] == _OLE2:
        return "legacy"
    if data[:5] == b"%PDF-":
        return "pdf"
    if data[:5] == b"{\\rtf":
        return "rtf"
    if data[:2] == b"PK":
        try:
            names = set(_zip(data).namelist())
            if "mimetype" in names:
                mt = _zip(data).read("mimetype")[:100].decode("ascii", "replace")
                for k, kind in (("spreadsheet", "ods"), ("presentation", "odp"), ("text", "odt")):
                    if mt.endswith(k) or mt.endswith(k + "-template"):
                        return kind
            if "word/document.xml" in names:
                return "docx"
            if "xl/workbook.xml" in names:
                return "xlsx"
            if "xl/workbook.bin" in names:
                return "xlsb"
            if "ppt/presentation.xml" in names:
                return "pptx"
        except (zipfile.BadZipFile, ValueError, KeyError):
            pass
    for exts, kind in ((DOCX_EXT, "docx"), (XLSX_EXT, "xlsx"), (PPTX_EXT, "pptx")):
        if ext in exts:
            return kind
    if ext in ODF_EXT:
        return {".ods": "ods", ".ots": "ods", ".odp": "odp", ".otp": "odp"}.get(ext, "odt")
    if ext in LEGACY_EXT:
        return "legacy"
    if ext == ".xlsb":
        return "xlsb"
    return None


def extract(name, data):
    """-> (text or None, problem key or None). A problem key means: not readable by us."""
    kind = office_kind(name, data)
    try:
        if kind == "legacy":
            return None, "att.legacy_office"
        if kind == "xlsb":
            return None, "att.unreadable_doc"
        if kind == "pdf":
            text = pdf_text(data)
            return (text, None) if text is not None else (None, "att.pdf_poor")
        if kind == "rtf":
            return rtf_text(data), None
        if kind in ("docx", "xlsx", "pptx", "ods", "odt", "odp"):
            z = _zip(data)
            fn = {"docx": docx_text, "xlsx": xlsx_text, "pptx": pptx_text, "ods": ods_text}.get(kind, odf_text)
            return fn(z), None
    except (zipfile.BadZipFile, KeyError, ValueError, ET.ParseError, RecursionError):
        return None, "att.unreadable_doc"
    if b"\0" in data[:8192] and data[:2] not in (b"\xff\xfe", b"\xfe\xff"):
        return None, "att.binary"
    return decode_text(data), None


# ================================================================================================= writing
MAX_SHEETS, MAX_ROWS, MAX_COLS, MAX_CELLS, MAX_BLOCKS = 50, 1_048_576, 16_384, 1_000_000, 5000
_ILLEGAL_XML = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]")
XML_HEAD = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'


def _t(s):
    return escape(_ILLEGAL_XML.sub("", str(s)))


def _letters(n):  # 0 -> A
    s = ""
    n += 1
    while n:
        n, r = divmod(n - 1, 26)
        s = chr(65 + r) + s
    return s


def _numtxt(v):
    if isinstance(v, int):
        return str(v)
    r = repr(float(v))
    return r[:-2] if r.endswith(".0") and abs(v) < 1e15 else r


def _zip_bytes(entries):
    """Zip with fixed timestamps (reproducible); the ODF 'mimetype' entry is stored, as the standard requires."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in entries:
            info = zipfile.ZipInfo(name, date_time=(2020, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_STORED if name == "mimetype" else zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            z.writestr(info, data.encode("utf-8") if isinstance(data, str) else data)
    return buf.getvalue()


# ---- spreadsheets
def _cell(v):
    if v is None or (isinstance(v, str) and v == ""):
        return ("e", None)
    if isinstance(v, bool):
        return ("b", v)
    if isinstance(v, (int, float)):
        if isinstance(v, float) and (math.isnan(v) or math.isinf(v)):
            return ("s", "NaN" if math.isnan(v) else ("Infinity" if v > 0 else "-Infinity"))
        return ("n", v)
    s = str(v)
    if len(s) > 1 and s[0] == "=":
        return ("f", s[1:])  # formula, Excel syntax
    return ("s", s)


def _sheet_name(raw, used):
    n = re.sub(r"[\[\]:*?/\\]", " ", str(raw or "")).strip().strip("'").strip()[:31].strip() or "Sheet"
    base, i = n, 1
    while n.lower() in used:
        i += 1
        suffix = f" ({i})"
        n = base[:31 - len(suffix)] + suffix
    used.add(n.lower())
    return n


def normalize_sheets(sheets):
    """[{name, rows}] -> [(name, [[(kind, value)]])]; kinds n(umber) s(tring) b(oolean) f(ormula) e(mpty). Raises ValueError."""
    if not isinstance(sheets, list) or not sheets:
        raise ValueError("sheets must be a non-empty list of {name, rows}")
    if len(sheets) > MAX_SHEETS:
        raise ValueError(f"at most {MAX_SHEETS} sheets")
    out, used, cells = [], set(), 0
    for i, sh in enumerate(sheets):
        if not isinstance(sh, dict) or not isinstance(sh.get("rows"), list):
            raise ValueError(f"sheet {i + 1}: expected {{name, rows}} where rows is a list of rows (each a list of cells)")
        rows = sh["rows"]
        if len(rows) > MAX_ROWS:
            raise ValueError(f"sheet {i + 1}: more than {MAX_ROWS} rows")
        norm = []
        for r, row in enumerate(rows):
            if not isinstance(row, (list, tuple)):
                raise ValueError(f"sheet {i + 1}, row {r + 1}: a row must be a list of cells")
            if len(row) > MAX_COLS:
                raise ValueError(f"sheet {i + 1}, row {r + 1}: more than {MAX_COLS} columns")
            cells += len(row)
            if cells > MAX_CELLS:
                raise ValueError(f"too many cells (max {MAX_CELLS})")
            norm.append([_cell(v) for v in row])
        out.append((_sheet_name(sh.get("name") or f"Sheet{i + 1}", used), norm))
    return out


def sheet_stats(norm):
    return len(norm), sum(len(rows) for _, rows in norm)


def _col_widths(rows):
    widths = []
    for row in rows[:200]:
        for c, (k, v) in enumerate(row):
            n = len(_numtxt(v)) if k == "n" else (len(v) if k in ("s", "f") else 5 if k == "b" else 0)
            if c >= len(widths):
                widths.append(0)
            widths[c] = max(widths[c], n)
    return [min(60, max(8, w + 2)) for w in widths]


def xlsx_bytes(norm, header=True):
    ns = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
    rel = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    ct = ["<Default Extension=\"rels\" ContentType=\"application/vnd.openxmlformats-package.relationships+xml\"/>",
          "<Default Extension=\"xml\" ContentType=\"application/xml\"/>",
          "<Override PartName=\"/xl/workbook.xml\" ContentType=\"application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml\"/>",
          "<Override PartName=\"/xl/styles.xml\" ContentType=\"application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml\"/>"]
    entries, sheets_xml, rels_xml = [], [], []
    for i, (name, rows) in enumerate(norm, 1):
        ct.append(f'<Override PartName="/xl/worksheets/sheet{i}.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>')
        sheets_xml.append(f'<sheet name={quoteattr(name)} sheetId="{i}" r:id="rId{i}"/>')
        rels_xml.append(f'<Relationship Id="rId{i}" Type="{rel}/worksheet" Target="worksheets/sheet{i}.xml"/>')
        ncols = max((len(r) for r in rows), default=0)
        data = []
        for r, row in enumerate(rows):
            style = ' s="1"' if header and r == 0 else ""
            cs = []
            for c, (k, v) in enumerate(row):
                ref = f"{_letters(c)}{r + 1}"
                if k == "n":
                    cs.append(f'<c r="{ref}"{style}><v>{_numtxt(v)}</v></c>')
                elif k == "s":
                    cs.append(f'<c r="{ref}"{style} t="inlineStr"><is><t xml:space="preserve">{_t(v)}</t></is></c>')
                elif k == "b":
                    cs.append(f'<c r="{ref}"{style} t="b"><v>{1 if v else 0}</v></c>')
                elif k == "f":
                    cs.append(f'<c r="{ref}"{style}><f>{_t(v)}</f></c>')
            data.append(f'<row r="{r + 1}">{"".join(cs)}</row>')
        cols = "".join(f'<col min="{c + 1}" max="{c + 1}" width="{w}" customWidth="1"/>' for c, w in enumerate(_col_widths(rows)))
        pane = ('<pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/><selection pane="bottomLeft"/>'
                if header and len(rows) > 1 else "")
        dim = f"A1:{_letters(max(ncols, 1) - 1)}{max(len(rows), 1)}"
        entries.append((f"xl/worksheets/sheet{i}.xml", XML_HEAD + f'<worksheet xmlns="{ns}" xmlns:r="{rel}"><dimension ref="{dim}"/>'
                        f'<sheetViews><sheetView workbookViewId="0">{pane}</sheetView></sheetViews><sheetFormatPr defaultRowHeight="15"/>'
                        f'{"<cols>" + cols + "</cols>" if cols else ""}<sheetData>{"".join(data)}</sheetData></worksheet>'))
    n = len(norm)
    rels_xml.append(f'<Relationship Id="rId{n + 1}" Type="{rel}/styles" Target="styles.xml"/>')
    head = [("[Content_Types].xml", XML_HEAD + '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">' + "".join(ct) + "</Types>"),
            ("_rels/.rels", XML_HEAD + f'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="{rel}/officeDocument" Target="xl/workbook.xml"/></Relationships>'),
            ("xl/workbook.xml", XML_HEAD + f'<workbook xmlns="{ns}" xmlns:r="{rel}"><bookViews><workbookView/></bookViews><sheets>{"".join(sheets_xml)}</sheets><calcPr calcId="191029" fullCalcOnLoad="1"/></workbook>'),
            ("xl/_rels/workbook.xml.rels", XML_HEAD + f'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">{"".join(rels_xml)}</Relationships>'),
            ("xl/styles.xml", XML_HEAD + f'<styleSheet xmlns="{ns}"><fonts count="2"><font><sz val="11"/><name val="Calibri"/></font><font><b/><sz val="11"/><name val="Calibri"/></font></fonts>'
             '<fills count="2"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill></fills>'
             '<borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders>'
             '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
             '<cellXfs count="2"><xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/><xf numFmtId="0" fontId="1" fillId="0" borderId="0" xfId="0" applyFont="1"/></cellXfs>'
             '<cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles></styleSheet>')]
    return _zip_bytes(head + entries)


_ODF_NS = ('xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" xmlns:style="urn:oasis:names:tc:opendocument:xmlns:style:1.0" '
           'xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0" xmlns:table="urn:oasis:names:tc:opendocument:xmlns:table:1.0" '
           'xmlns:fo="urn:oasis:names:tc:opendocument:xmlns:xsl-fo-compatible:1.0" xmlns:svg="urn:oasis:names:tc:opendocument:xmlns:svg-compatible:1.0" '
           'xmlns:meta="urn:oasis:names:tc:opendocument:xmlns:meta:1.0" xmlns:dc="http://purl.org/dc/elements/1.1/" '
           'xmlns:of="urn:oasis:names:tc:opendocument:xmlns:of:1.2"')  # 'of' is needed: LibreOffice resolves the formula prefix through it
_REF = re.compile(r"(?<![\w.$'!])((?:'[^']+'|[A-Za-z_][\w.]*)!)?(\$?[A-Z]{1,3}\$?\d+)(?::(\$?[A-Z]{1,3}\$?\d+))?(?![\w(])")


def ods_formula(f):
    """Excel-style formula (without '=') -> OpenFormula: refs in [.A1:.B2], ';' argument separators."""
    parts = re.split(r'("(?:[^"]|"")*")', f)  # even parts are outside string literals
    for i in range(0, len(parts), 2):
        def ref(m):
            sheet, a, b = m.groups()
            sh = ""
            if sheet:
                nm = sheet[:-1].strip("'")
                sh = "$" + (f"'{nm}'" if re.search(r"[^\w]", nm) else nm)
            return f"[{sh}.{a}" + (f":.{b}" if b else "") + "]"
        parts[i] = _REF.sub(ref, parts[i]).replace(",", ";")
    return "of:=" + "".join(parts)


def _odf_inline(s):
    """Escaped ODF inline text: tabs, line breaks, and runs of spaces (ODF collapses plain runs and leading spaces)."""
    def spaces(seg):  # a run at the start of a segment (paragraph, after a tab or a line break) is all <text:s/>
        return re.sub(r" +", lambda m: (f'<text:s text:c="{len(m.group())}"/>' if m.start() == 0
                                        else " " + (f'<text:s text:c="{len(m.group()) - 1}"/>' if len(m.group()) > 1 else "")), seg)
    out = []
    for li, line in enumerate(_ILLEGAL_XML.sub("", str(s)).split("\n")):
        if li:
            out.append("<text:line-break/>")
        for ti, seg in enumerate(line.split("\t")):
            if ti:
                out.append("<text:tab/>")
            out.append(spaces(escape(seg)))
    return "".join(out)


def _ods_text_xml(s, tag="text:p"):
    return "".join(f"<{tag}>{_odf_inline(l)}</{tag}>" for l in _ILLEGAL_XML.sub("", str(s)).split("\n"))


def ods_bytes(norm, header=True):
    widths, tables = {}, []
    for name, rows in norm:
        cw = _col_widths(rows)
        cols = ""
        for w in cw:
            widths.setdefault(w, f"co{len(widths) + 1}")
            cols += f'<table:table-column table:style-name="{widths[w]}"/>'
        trs = []
        for r, row in enumerate(rows):
            tcs = []
            for k, v in row:
                st = ' table:style-name="hd"' if header and r == 0 else ""
                if k == "n":
                    tcs.append(f'<table:table-cell{st} office:value-type="float" office:value="{_numtxt(v)}"><text:p>{_numtxt(v)}</text:p></table:table-cell>')
                elif k == "s":
                    tcs.append(f'<table:table-cell{st} office:value-type="string">{_ods_text_xml(v)}</table:table-cell>')
                elif k == "b":
                    tcs.append(f'<table:table-cell{st} office:value-type="boolean" office:boolean-value="{"true" if v else "false"}"><text:p>{"TRUE" if v else "FALSE"}</text:p></table:table-cell>')
                elif k == "f":
                    tcs.append(f'<table:table-cell{st} table:formula={quoteattr(ods_formula(v))}/>')
                else:
                    tcs.append("<table:table-cell/>")
            trs.append(f'<table:table-row>{"".join(tcs)}</table:table-row>')
        tables.append(f'<table:table table:name={quoteattr(name)}>{cols}{"".join(trs)}</table:table>')
    colstyles = "".join(f'<style:style style:name="{n}" style:family="table-column"><style:table-column-properties style:column-width="{w * 0.19:.2f}cm"/></style:style>'
                        for w, n in widths.items())
    content = (XML_HEAD + f'<office:document-content {_ODF_NS} office:version="1.2"><office:automatic-styles>{colstyles}'
               '<style:style style:name="hd" style:family="table-cell"><style:text-properties fo:font-weight="bold"/></style:style>'
               f'</office:automatic-styles><office:body><office:spreadsheet>{"".join(tables)}</office:spreadsheet></office:body></office:document-content>')
    return _odf_zip("application/vnd.oasis.opendocument.spreadsheet", content)


def _odf_zip(mime, content, styles=None):
    styles = styles or (XML_HEAD + f'<office:document-styles {_ODF_NS} office:version="1.2"/>')
    manifest = (XML_HEAD + '<manifest:manifest xmlns:manifest="urn:oasis:names:tc:opendocument:xmlns:manifest:1.0" manifest:version="1.2">'
                f'<manifest:file-entry manifest:full-path="/" manifest:media-type="{mime}"/>'
                '<manifest:file-entry manifest:full-path="content.xml" manifest:media-type="text/xml"/>'
                '<manifest:file-entry manifest:full-path="styles.xml" manifest:media-type="text/xml"/></manifest:manifest>')
    return _zip_bytes([("mimetype", mime), ("META-INF/manifest.xml", manifest), ("content.xml", content), ("styles.xml", styles)])


# ---- documents
def _cell_text(v):
    if v is None:
        return ""
    if isinstance(v, bool):
        return "TRUE" if v else "FALSE"
    if isinstance(v, (int, float)):
        return _numtxt(v) if not (isinstance(v, float) and (math.isnan(v) or math.isinf(v))) else str(v)
    return str(v)


def normalize_blocks(blocks):
    """[{type, ...}] -> normalised blocks. Types: title, heading(level 1-3), paragraph, bullets, numbered, table, code, page_break."""
    if not isinstance(blocks, list) or not blocks:
        raise ValueError("blocks must be a non-empty list")
    if len(blocks) > MAX_BLOCKS:
        raise ValueError(f"at most {MAX_BLOCKS} blocks")
    out, cells = [], 0
    for i, b in enumerate(blocks, 1):
        if isinstance(b, str):
            b = {"type": "paragraph", "text": b}
        if not isinstance(b, dict):
            raise ValueError(f"block {i}: expected an object like {{type, text}}")
        t = b.get("type", "paragraph")
        if t in ("title", "heading", "paragraph", "code"):
            if not isinstance(b.get("text", ""), (str, int, float)):
                raise ValueError(f"block {i} ({t}): text must be a string")
            blk = {"type": t, "text": str(b.get("text", ""))}
            if t == "heading":
                try:
                    blk["level"] = max(1, min(3, int(b.get("level", 1))))
                except (TypeError, ValueError):
                    raise ValueError(f"block {i}: heading level must be 1, 2 or 3")
        elif t in ("bullets", "numbered"):
            if not isinstance(b.get("items"), list):
                raise ValueError(f"block {i} ({t}): items must be a list of strings")
            blk = {"type": t, "items": [_cell_text(x) for x in b["items"]]}
        elif t == "table":
            rows = b.get("rows")
            if not isinstance(rows, list) or not rows or not all(isinstance(r, (list, tuple)) for r in rows):
                raise ValueError(f"block {i} (table): rows must be a non-empty list of rows (each a list of cells)")
            cells += sum(len(r) for r in rows)
            if cells > 100_000:
                raise ValueError("tables are too large")
            blk = {"type": "table", "rows": [[_cell_text(c) for c in r] for r in rows], "header": bool(b.get("header", True))}
        elif t == "page_break":
            blk = {"type": t}
        else:
            raise ValueError(f"block {i}: unknown type {t!r} (use title, heading, paragraph, bullets, numbered, table, code, page_break)")
        out.append(blk)
    return out


def _w_run(text, bold=False):
    parts = []
    for i, line in enumerate(str(text).split("\n")):
        if i:
            parts.append("<w:br/>")
        for j, seg in enumerate(line.split("\t")):
            if j:
                parts.append("<w:tab/>")
            if seg:
                parts.append(f'<w:t xml:space="preserve">{_t(seg)}</w:t>')
    return f'<w:r>{"<w:rPr><w:b/></w:rPr>" if bold else ""}{"".join(parts)}</w:r>'


def _w_para(text, style=None, num=None, bold=False):
    ppr = ""
    if style or num:
        ppr = "<w:pPr>" + (f'<w:pStyle w:val="{style}"/>' if style else "") + (
            f'<w:numPr><w:ilvl w:val="0"/><w:numId w:val="{num}"/></w:numPr>' if num else "") + "</w:pPr>"
    return f"<w:p>{ppr}{_w_run(text, bold)}</w:p>"


def docx_bytes(blocks):
    W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    body, nums = [], []
    for b in blocks:
        t = b["type"]
        if t == "title":
            body.append(_w_para(b["text"], "Title"))
        elif t == "heading":
            body.append(_w_para(b["text"], f"Heading{b['level']}"))
        elif t == "paragraph":
            body.append(_w_para(b["text"]))
        elif t == "code":
            body.extend(_w_para(line or " ", "Code") for line in b["text"].split("\n"))
        elif t == "bullets":
            body.extend(_w_para(x, "ListParagraph", 1) for x in b["items"])
        elif t == "numbered":
            nid = 2 + len(nums)
            nums.append(nid)
            body.extend(_w_para(x, "ListParagraph", nid) for x in b["items"])
        elif t == "page_break":
            body.append('<w:p><w:r><w:br w:type="page"/></w:r></w:p>')
        elif t == "table":
            ncols = max((len(r) for r in b["rows"]), default=1) or 1
            grid = "".join(f'<w:gridCol w:w="{9026 // ncols}"/>' for _ in range(ncols))
            rows = []
            for r, row in enumerate(b["rows"]):
                head = b["header"] and r == 0
                cells = "".join(
                    "<w:tc><w:tcPr>" + ('<w:shd w:val="clear" w:color="auto" w:fill="E7E6E6"/>' if head else "") + "</w:tcPr>"
                    + _w_para(c, bold=head) + "</w:tc>" for c in (list(row) + [""] * (ncols - len(row))))
                rows.append("<w:tr>" + ("<w:trPr><w:tblHeader/></w:trPr>" if head else "") + cells + "</w:tr>")
            body.append(f'<w:tbl><w:tblPr><w:tblStyle w:val="TableGrid"/><w:tblW w:w="0" w:type="auto"/></w:tblPr><w:tblGrid>{grid}</w:tblGrid>{"".join(rows)}</w:tbl><w:p/>')
    sect = '<w:sectPr><w:pgSz w:w="11906" w:h="16838"/><w:pgMar w:top="1440" w:right="1440" w:bottom="1440" w:left="1440" w:header="708" w:footer="708" w:gutter="0"/></w:sectPr>'
    document = XML_HEAD + f'<w:document xmlns:w="{W}"><w:body>{"".join(body)}{sect}</w:body></w:document>'

    def style(sid, name, ppr="", rpr="", based="Normal", nxt="Normal"):
        return (f'<w:style w:type="paragraph" w:styleId="{sid}"><w:name w:val="{name}"/><w:basedOn w:val="{based}"/><w:next w:val="{nxt}"/><w:qFormat/>'
                f'{"<w:pPr>" + ppr + "</w:pPr>" if ppr else ""}{"<w:rPr>" + rpr + "</w:rPr>" if rpr else ""}</w:style>')
    styles = (XML_HEAD + f'<w:styles xmlns:w="{W}"><w:docDefaults><w:rPrDefault><w:rPr><w:rFonts w:ascii="Calibri" w:hAnsi="Calibri" w:cs="Calibri"/><w:sz w:val="22"/><w:szCs w:val="22"/></w:rPr></w:rPrDefault>'
              '<w:pPrDefault><w:pPr><w:spacing w:after="120" w:line="264" w:lineRule="auto"/></w:pPr></w:pPrDefault></w:docDefaults>'
              '<w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/><w:qFormat/></w:style>'
              + style("Title", "Title", '<w:spacing w:after="240"/>', '<w:b/><w:sz w:val="48"/><w:szCs w:val="48"/>')
              + style("Heading1", "heading 1", '<w:keepNext/><w:spacing w:before="360" w:after="120"/><w:outlineLvl w:val="0"/>', '<w:b/><w:sz w:val="36"/><w:szCs w:val="36"/>')
              + style("Heading2", "heading 2", '<w:keepNext/><w:spacing w:before="240" w:after="80"/><w:outlineLvl w:val="1"/>', '<w:b/><w:sz w:val="30"/><w:szCs w:val="30"/>')
              + style("Heading3", "heading 3", '<w:keepNext/><w:spacing w:before="200" w:after="60"/><w:outlineLvl w:val="2"/>', '<w:b/><w:sz w:val="26"/><w:szCs w:val="26"/>')
              + style("ListParagraph", "List Paragraph", '<w:ind w:left="720"/><w:contextualSpacing/>')
              + style("Code", "Code", '<w:spacing w:after="0" w:line="240" w:lineRule="auto"/><w:shd w:val="clear" w:color="auto" w:fill="F2F2F2"/>',
                      '<w:rFonts w:ascii="Consolas" w:hAnsi="Consolas" w:cs="Consolas"/><w:sz w:val="19"/><w:szCs w:val="19"/>')
              + '<w:style w:type="table" w:default="1" w:styleId="TableNormal"><w:name w:val="Normal Table"/><w:uiPriority w:val="99"/><w:semiHidden/><w:tblPr><w:tblInd w:w="0" w:type="dxa"/>'
                '<w:tblCellMar><w:top w:w="0" w:type="dxa"/><w:left w:w="108" w:type="dxa"/><w:bottom w:w="0" w:type="dxa"/><w:right w:w="108" w:type="dxa"/></w:tblCellMar></w:tblPr></w:style>'
              '<w:style w:type="table" w:styleId="TableGrid"><w:name w:val="Table Grid"/><w:basedOn w:val="TableNormal"/><w:tblPr><w:tblBorders>'
              + "".join(f'<w:{s} w:val="single" w:sz="4" w:space="0" w:color="808080"/>' for s in ("top", "left", "bottom", "right", "insideH", "insideV"))
              + '</w:tblBorders></w:tblPr></w:style></w:styles>')
    numbering = (XML_HEAD + f'<w:numbering xmlns:w="{W}">'
                 '<w:abstractNum w:abstractNumId="0"><w:multiLevelType w:val="hybridMultilevel"/><w:lvl w:ilvl="0"><w:start w:val="1"/><w:numFmt w:val="bullet"/>'
                 '<w:lvlText w:val="•"/><w:lvlJc w:val="left"/><w:pPr><w:ind w:left="720" w:hanging="360"/></w:pPr></w:lvl></w:abstractNum>'
                 '<w:abstractNum w:abstractNumId="1"><w:multiLevelType w:val="hybridMultilevel"/><w:lvl w:ilvl="0"><w:start w:val="1"/><w:numFmt w:val="decimal"/>'
                 '<w:lvlText w:val="%1."/><w:lvlJc w:val="left"/><w:pPr><w:ind w:left="720" w:hanging="360"/></w:pPr></w:lvl></w:abstractNum>'
                 '<w:num w:numId="1"><w:abstractNumId w:val="0"/></w:num>'
                 + "".join(f'<w:num w:numId="{n}"><w:abstractNumId w:val="1"/><w:lvlOverride w:ilvl="0"><w:startOverride w:val="1"/></w:lvlOverride></w:num>' for n in nums)
                 + "</w:numbering>")
    rel = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    return _zip_bytes([
        ("[Content_Types].xml", XML_HEAD + '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
         '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/>'
         '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
         '<Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/>'
         '<Override PartName="/word/numbering.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.numbering+xml"/></Types>'),
        ("_rels/.rels", XML_HEAD + f'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="{rel}/officeDocument" Target="word/document.xml"/></Relationships>'),
        ("word/_rels/document.xml.rels", XML_HEAD + f'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
         f'<Relationship Id="rId1" Type="{rel}/styles" Target="styles.xml"/><Relationship Id="rId2" Type="{rel}/numbering" Target="numbering.xml"/></Relationships>'),
        ("word/document.xml", document), ("word/styles.xml", styles), ("word/numbering.xml", numbering)])


def _odt_para(text, style="Standard"):
    return f'<text:p text:style-name="{style}">{_odf_inline(text)}</text:p>'


def odt_bytes(blocks):
    body, tbl = [], 0
    for b in blocks:
        t = b["type"]
        if t == "title":
            body.append(_odt_para(b["text"], "Title"))
        elif t == "heading":
            body.append(f'<text:h text:style-name="Heading_20_{b["level"]}" text:outline-level="{b["level"]}">{_t(b["text"])}</text:h>')
        elif t == "paragraph":
            body.append(_odt_para(b["text"]))
        elif t == "code":
            body.extend(_odt_para(line, "Code") for line in b["text"].split("\n"))
        elif t in ("bullets", "numbered"):
            items = "".join(f"<text:list-item>{_odt_para(x)}</text:list-item>" for x in b["items"])
            body.append(f'<text:list text:style-name="{"Lb" if t == "bullets" else "Ln"}">{items}</text:list>')
        elif t == "page_break":
            body.append('<text:p text:style-name="Pb"/>')
        elif t == "table":
            tbl += 1
            ncols = max((len(r) for r in b["rows"]), default=1) or 1
            rows = []
            for r, row in enumerate(b["rows"]):
                head = b["header"] and r == 0
                cells = "".join(f'<table:table-cell table:style-name="Tc" office:value-type="string">{_odt_para(c, "Thp" if head else "Standard")}</table:table-cell>'
                                for c in (list(row) + [""] * (ncols - len(row))))
                rows.append(f"<table:table-row>{cells}</table:table-row>")
            first, rest = (rows[0], rows[1:]) if b["header"] else (None, rows)
            body.append(f'<table:table table:name="Table{tbl}" table:style-name="Tbl"><table:table-column table:number-columns-repeated="{ncols}"/>'
                        + (f"<table:table-header-rows>{first}</table:table-header-rows>" if first else "") + "".join(rest) + "</table:table>")
    bullet = ('<text:list-level-style-bullet text:level="1" text:bullet-char="•"><style:list-level-properties text:list-level-position-and-space-mode="label-alignment">'
              '<style:list-level-label-alignment text:label-followed-by="listtab" text:list-tab-stop-position="1.27cm" fo:text-indent="-0.635cm" fo:margin-left="1.27cm"/></style:list-level-properties></text:list-level-style-bullet>')
    number = ('<text:list-level-style-number text:level="1" style:num-suffix="." style:num-format="1"><style:list-level-properties text:list-level-position-and-space-mode="label-alignment">'
              '<style:list-level-label-alignment text:label-followed-by="listtab" text:list-tab-stop-position="1.27cm" fo:text-indent="-0.635cm" fo:margin-left="1.27cm"/></style:list-level-properties></text:list-level-style-number>')
    border = 'fo:border="0.5pt solid #808080" fo:padding="0.1cm"'
    content = (XML_HEAD + f'<office:document-content {_ODF_NS} office:version="1.2"><office:font-face-decls>'
               '<style:font-face style:name="Liberation Mono" svg:font-family="\'Liberation Mono\'" style:font-family-generic="modern" style:font-pitch="fixed"/></office:font-face-decls>'
               '<office:automatic-styles>'
               '<style:style style:name="Pb" style:family="paragraph" style:parent-style-name="Standard"><style:paragraph-properties fo:break-before="page"/></style:style>'
               '<style:style style:name="Code" style:family="paragraph" style:parent-style-name="Standard"><style:paragraph-properties fo:margin-top="0cm" fo:margin-bottom="0cm" fo:background-color="#f2f2f2"/>'
               '<style:text-properties style:font-name="Liberation Mono" fo:font-size="9pt"/></style:style>'
               '<style:style style:name="Thp" style:family="paragraph" style:parent-style-name="Standard"><style:text-properties fo:font-weight="bold"/></style:style>'
               f'<style:style style:name="Tbl" style:family="table"><style:table-properties style:width="17cm" table:align="margins"/></style:style>'
               f'<style:style style:name="Tc" style:family="table-cell"><style:table-cell-properties {border}/></style:style>'
               f'<text:list-style style:name="Lb">{bullet}</text:list-style><text:list-style style:name="Ln">{number}</text:list-style>'
               f'</office:automatic-styles><office:body><office:text>{"".join(body)}</office:text></office:body></office:document-content>')

    def hstyle(n, size):
        return (f'<style:style style:name="Heading_20_{n}" style:display-name="Heading {n}" style:family="paragraph" style:parent-style-name="Standard" style:next-style-name="Standard" style:default-outline-level="{n}">'
                f'<style:paragraph-properties fo:margin-top="0.4cm" fo:margin-bottom="0.15cm" fo:keep-with-next="always"/><style:text-properties fo:font-size="{size}pt" fo:font-weight="bold"/></style:style>')
    styles = (XML_HEAD + f'<office:document-styles {_ODF_NS} office:version="1.2"><office:styles>'
              '<style:style style:name="Standard" style:family="paragraph" style:class="text"><style:paragraph-properties fo:margin-bottom="0.2cm"/><style:text-properties fo:font-size="11pt"/></style:style>'
              '<style:style style:name="Title" style:family="paragraph" style:parent-style-name="Standard" style:class="chapter"><style:paragraph-properties fo:margin-bottom="0.4cm"/><style:text-properties fo:font-size="24pt" fo:font-weight="bold"/></style:style>'
              + hstyle(1, 18) + hstyle(2, 15) + hstyle(3, 13) + "</office:styles></office:document-styles>")
    return _odf_zip("application/vnd.oasis.opendocument.text", content, styles)
