#!/usr/bin/env python3
"""Re-create pyharness/vendor/ (offline copies of third-party browser libraries), its manifest and
THIRD_PARTY_LICENSES.md. Maintainer tool: needs internet, the harness itself never does.

    python tools/vendor_libs.py

Packages are downloaded from the npm registry at pinned versions, their integrity hash is checked, and they
are read in memory (nothing is extracted to disk). Only the files listed below are written, byte for byte.
To upgrade a library: change its version in PINS, run this script, review the diff, run the tests.
"""
import base64
import concurrent.futures
import hashlib
import io
import json
import os
import re
import sys
import tarfile
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "pyharness", "vendor")

PINS = {
    "d3": "7.9.2", "three": "0.187.0", "jspreadsheet-ce": "5.0.4", "jsuites": "6.6.1",
    "@jspreadsheet/formula": "2.0.2", "material-icons": "1.13.14",
    # only read for their licence texts (code that is embedded inside the bundles above)
    "internmap": "2.0.3", "delaunator": "5.1.0", "robust-predicates": "3.0.3",
    "lemonadejs": "5.3.6", "jstat": "1.9.6", "bessel": "1.0.2",
    "@highlightjs/cdn-assets": "11.11.1",
    # scientific plotting, maths typesetting, numerics
    "plotly.js-dist-min": "4.3.1", "plotly.js-locales": "4.3.1", "katex": "0.19.1", "mathjs": "15.3.0",
    # licence texts of code embedded in the Plotly bundle (Plotly itself kept notices for these inside the file)
    "maplibre-gl": "6.20.0", "buffer": "6.0.3", "ieee754": "1.2.1", "is-buffer": "2.0.5", "pad-left": "2.1.0",
    "repeat-string": "1.6.1", "native-promise-only": "0.8.1", "polybooljs": "1.2.2", "object-assign": "4.1.1",
    # ... and in the math.js bundle (versions pinned by math.js itself)
    "complex.js": "2.4.2", "decimal.js": "10.6.0", "seedrandom": "3.0.5", "fraction.js": "5.2.1",
    "escape-latex": "1.2.0", "tiny-emitter": "2.1.0", "typed-function": "4.2.1", "javascript-natural-sort": "0.7.1",
    "@babel/runtime": "7.26.10",
}

PLOTLY_EMBEDDED = ["maplibre-gl", "buffer", "ieee754", "is-buffer", "pad-left", "repeat-string",
                   "native-promise-only", "polybooljs", "object-assign"]
MATHJS_EMBEDDED = ["complex.js", "decimal.js", "seedrandom", "fraction.js", "escape-latex", "tiny-emitter",
                   "typed-function", "javascript-natural-sort", "@babel/runtime"]
NO_LICENCE_FILE = {"native-promise-only": "Native Promise Only v0.8.1 (c) Kyle Simpson, MIT License: http://getify.mit-license.org"}
HEADER_NOTICE = {"seedrandom": "seedrandom.js", "javascript-natural-sort": "naturalSort.js"}
KATEX_FONT_NAMES = "KaTeX_AMS, KaTeX_Caligraphic, KaTeX_Fraktur, KaTeX_Main, KaTeX_Math, KaTeX_SansSerif, KaTeX_Script, KaTeX_Size1, KaTeX_Size2, KaTeX_Size3, KaTeX_Size4, KaTeX_Typewriter"
OFL_URL = "https://raw.githubusercontent.com/spdx/license-list-data/main/text/OFL-1.1.txt"

# three.js add-ons we ship (their relative imports are resolved automatically)
THREE_ADDONS = """controls/OrbitControls controls/TrackballControls controls/TransformControls controls/MapControls
lines/Line2 lines/LineGeometry lines/LineMaterial lines/LineSegments2 lines/LineSegmentsGeometry lines/Wireframe
lines/WireframeGeometry2 renderers/CSS2DRenderer renderers/CSS3DRenderer
loaders/PLYLoader loaders/STLLoader loaders/OBJLoader loaders/GLTFLoader loaders/PDBLoader loaders/PCDLoader
geometries/ParametricGeometry geometries/ConvexGeometry exporters/STLExporter exporters/PLYExporter
exporters/OBJExporter helpers/ViewHelper utils/BufferGeometryUtils math/ConvexHull math/MeshSurfaceSampler
math/ImprovedNoise math/SimplexNoise math/Lut""".split()

_cache = {}


def package(name):
    """{path inside the package: bytes} for the pinned version, integrity-checked, kept in memory."""
    if name in _cache:
        return _cache[name]
    ver = PINS[name]
    with urllib.request.urlopen(f"https://registry.npmjs.org/{name}/{ver}", timeout=60) as r:
        meta = json.load(r)
    with urllib.request.urlopen(meta["dist"]["tarball"], timeout=120) as r:
        blob = r.read()
    got = "sha512-" + base64.b64encode(hashlib.sha512(blob).digest()).decode()
    if got != meta["dist"]["integrity"]:
        sys.exit(f"integrity mismatch for {name}@{ver}")
    files = {}
    with tarfile.open(fileobj=io.BytesIO(blob)) as t:
        for m in t.getmembers():
            if m.isfile():
                files[m.name.split("/", 1)[1]] = t.extractfile(m).read()
    _cache[name] = files
    return files


manifest = {}  # relative path -> {"sha256", "size", "source", "derived"}


def put(rel, data, source, derived=False):
    path = os.path.join(OUT, rel)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(data)
    manifest[rel.replace(os.sep, "/")] = {"sha256": hashlib.sha256(data).hexdigest(), "size": len(data),
                                          "source": source, "derived": derived}


def copy(rel, pkg, inner):
    put(rel, package(pkg)[inner], f"{pkg}@{PINS[pkg]}:{inner}")


def licence_text(pkg, inner="LICENSE"):
    return package(pkg)[inner].decode("utf-8").strip()


def find_licence(pkg):
    """Text of the top-level LICENSE/LICENCE/COPYING file of a pinned package."""
    for name, data in sorted(package(pkg).items()):
        if "/" not in name and re.match(r"(?i)(licen[sc]e|copying)(\.|-|_|$)", name):
            return data.decode("utf-8", "replace").strip()
    if pkg in HEADER_NOTICE:  # the notice is the header comment of the package's main source file, quoted verbatim
        head = package(pkg)[HEADER_NOTICE[pkg]].decode("utf-8", "replace").lstrip()
        m = re.match(r"/\*[\s\S]*?\*/", head)
        if m and re.search(r"(?i)\bMIT\b|permission is hereby granted", m.group(0)):
            return (f"(this package publishes no LICENSE file; its package.json declares MIT. "
                    f"Header comment of {HEADER_NOTICE[pkg]}, verbatim:)\n{m.group(0)}")
    if pkg in NO_LICENCE_FILE:  # quote only what is really published, never invent a copyright text
        return (f"(this package publishes no licence file; its package.json declares MIT)\n"
                f"Notice kept inside the Plotly bundle: {NO_LICENCE_FILE[pkg]}")
    sys.exit(f"no licence file in {pkg}@{PINS[pkg]}")


def runtime_closure(root):
    """{package: licence} for the npm *runtime* dependency tree of `root` (latest versions, resolved now)."""
    def get(n):
        for _ in range(3):
            try:
                with urllib.request.urlopen("https://registry.npmjs.org/" + n.replace("/", "%2F") + "/latest", timeout=30) as r:
                    return n, json.load(r)
            except Exception:
                pass
        sys.exit(f"cannot resolve {n} from the registry")
    seen, todo, out = set(), [root], {}
    with concurrent.futures.ThreadPoolExecutor(12) as ex:
        while todo:
            batch = [n for n in dict.fromkeys(todo) if n not in seen]
            seen.update(batch)
            todo = []
            for n, m in ex.map(get, batch):
                lic = m.get("license") or m.get("licenses")
                if isinstance(lic, dict):
                    lic = lic.get("type")
                if isinstance(lic, list):
                    lic = "/".join(x.get("type", "?") for x in lic)
                out[n] = str(lic)
                todo += list((m.get("dependencies") or {}).keys())
    out.pop(root, None)
    return out


def ofl_text():
    with urllib.request.urlopen(OFL_URL, timeout=60) as r:
        t = r.read().decode("utf-8")
    for must in ("PREAMBLE", "DEFINITIONS", "PERMISSION & CONDITIONS", "TERMINATION", "DISCLAIMER"):
        if must not in t:
            sys.exit("unexpected OFL text: missing " + must)
    return t.strip()


def three_closure():
    files, todo = {}, [a + ".js" for a in THREE_ADDONS]
    pkg = package("three")
    rx = re.compile(r"""(?:import|export)\s[^;]*?from\s*['"](\.[^'"]+)['"]""")
    while todo:
        f = todo.pop()
        if f in files:
            continue
        data = pkg["examples/jsm/" + f]
        files[f] = data
        for m in rx.finditer(data.decode("utf-8")):
            todo.append(os.path.normpath(os.path.join(os.path.dirname(f), m.group(1))))
    return files


def bundle_highlight():
    for name in ("highlight.min.js", "languages/dockerfile.min.js", "styles/github.min.css", "styles/github-dark.min.css", "LICENSE"):
        copy("highlight/" + name, "@highlightjs/cdn-assets", name)


def main():
    bundle_highlight()
    # --- D3
    copy("d3/d3.min.js", "d3", "dist/d3.min.js")
    copy("d3/LICENSE", "d3", "LICENSE")
    # --- three.js
    copy("three/three.module.js", "three", "build/three.module.js")
    copy("three/three.core.js", "three", "build/three.core.js")
    copy("three/LICENSE", "three", "LICENSE")
    for f, data in sorted(three_closure().items()):
        put("three/addons/" + f, data, f"three@{PINS['three']}:examples/jsm/{f}")
    # --- Jspreadsheet CE + jSuites + formula plugin
    copy("jspreadsheet/jspreadsheet.js", "jspreadsheet-ce", "dist/index.js")
    copy("jspreadsheet/jspreadsheet.css", "jspreadsheet-ce", "dist/jspreadsheet.css")
    copy("jspreadsheet/jspreadsheet.themes.css", "jspreadsheet-ce", "dist/jspreadsheet.themes.css")
    copy("jspreadsheet/LICENSE.jspreadsheet-ce", "jspreadsheet-ce", "LICENSE")
    copy("jspreadsheet/jsuites.js", "jsuites", "dist/jsuites.js")
    copy("jspreadsheet/jsuites.css", "jsuites", "dist/jsuites.css")
    copy("jspreadsheet/LICENSE.jsuites", "jsuites", "LICENSE")
    copy("jspreadsheet/formula.js", "@jspreadsheet/formula", "dist/index.js")
    # --- Material Icons font (Jspreadsheet's toolbar/menus use its ligatures; without it they show as words)
    copy("fonts/material-icons/material-icons.woff2", "material-icons", "iconfont/material-icons.woff2")
    copy("fonts/material-icons/LICENSE", "material-icons", "LICENSE")
    css = package("material-icons")["iconfont/material-icons.css"].decode("utf-8")
    face = css[:css.index("}") + 1]  # first @font-face (regular)
    face = re.sub(r'src:[^;]*;', 'src: url("./material-icons.woff2") format("woff2");', face)
    cls = css[css.index(".material-icons {"):]
    cls = cls[:cls.index("}") + 1]
    put("fonts/material-icons/material-icons.css", (face + "\n" + cls + "\n").encode(),
        f"material-icons@{PINS['material-icons']}:iconfont/material-icons.css (trimmed to the regular font)", True)

    # --- Plotly.js (scientific charts) + Portuguese locale
    copy("plotly/plotly.min.js", "plotly.js-dist-min", "plotly.min.js")
    copy("plotly/LICENSE", "plotly.js-dist-min", "LICENSE")
    # plotly.js-locales ships CommonJS (module.exports = {...}) for bundlers; Plotly's own CDN edition wraps the same file
    # so a plain <script> registers it. We generate the equivalent wrapper (the locale text itself is untouched).
    loc = package("plotly.js-locales")["pt-br.js"].decode("utf-8")
    wrapped = ("/* Browser wrapper for plotly.js-locales@%s pt-br.js (MIT, Plotly, Inc.; see LICENSE.locales).\n"
               "   Generated by tools/vendor_libs.py: it only registers the locale with the global Plotly. */\n"
               "(function () {\nvar module = { exports: {} };\n%s\nif (window.Plotly) { window.Plotly.register(module.exports); }\n})();\n"
               % (PINS["plotly.js-locales"], loc.strip()))
    put("plotly/plotly-locale-pt-br.js", wrapped.encode(), f"plotly.js-locales@{PINS['plotly.js-locales']}:pt-br.js (wrapped for browsers)", True)
    copy("plotly/LICENSE.locales", "plotly.js-locales", "LICENSE")
    closure = runtime_closure("plotly.js")
    lines = ["# Runtime dependency tree of plotly.js, resolved from the npm registry when this folder was generated.",
             "# Versions are the latest at that moment and may differ slightly from those inside plotly.min.js.",
             f"# {len(closure)} packages. Licences: " + ", ".join(f"{k} x{v}" for k, v in sorted(
                 __import__("collections").Counter(closure.values()).items())), ""]
    lines += [f"{n}\t{l}" for n, l in sorted(closure.items())]
    put("plotly/DEPENDENCIES.txt", ("\n".join(lines) + "\n").encode(), "npm registry (resolved at vendoring time)", True)
    # --- KaTeX (maths typesetting): code, auto-render, chemistry, and the 20 woff2 fonts (SIL OFL 1.1)
    copy("katex/katex.min.js", "katex", "dist/katex.min.js")
    copy("katex/katex.min.css", "katex", "dist/katex.min.css")
    copy("katex/contrib/auto-render.min.js", "katex", "dist/contrib/auto-render.min.js")
    copy("katex/contrib/mhchem.min.js", "katex", "dist/contrib/mhchem.min.js")
    copy("katex/LICENSE", "katex", "LICENSE")
    fonts = sorted(n for n in package("katex") if n.startswith("dist/fonts/") and n.endswith(".woff2"))
    for n in fonts:
        copy("katex/fonts/" + os.path.basename(n), "katex", n)
    fonts_licence = (
        f"KaTeX fonts ({KATEX_FONT_NAMES})\n\n"
        "Copyright (c) 2009-2010, Design Science, Inc. (<www.mathjax.org>)\n"
        "Copyright (c) 2014-2018 Khan Academy (<www.khanacademy.org>),\n"
        f"with Reserved Font Names {KATEX_FONT_NAMES}.\n\n"
        "This Font Software is licensed under the SIL Open Font License, Version 1.1.\n"
        "This license is copied below, and is also available with a FAQ at: http://scripts.sil.org/OFL\n\n"
        "-----------------------------------------------------------\n"
        "SIL OPEN FONT LICENSE Version 1.1 - 26 February 2007\n"
        "-----------------------------------------------------------\n\n"
        + ofl_text().split("Version 1.1 - 26 February 2007", 1)[1].strip() + "\n")
    put("katex/LICENSE.fonts", fonts_licence.encode(),
        "copyright lines read from the font files' own name tables; licence text: " + OFL_URL, True)
    # --- math.js (numerics, expression parser, units, matrices)
    copy("mathjs/math.js", "mathjs", "lib/browser/math.js")
    copy("mathjs/math.js.LICENSE.txt", "mathjs", "lib/browser/math.js.LICENSE.txt")
    copy("mathjs/LICENSE", "mathjs", "LICENSE")
    copy("mathjs/NOTICE", "mathjs", "NOTICE")

    with open(os.path.join(OUT, "MANIFEST.json"), "w", encoding="utf-8") as f:
        json.dump({"versions": {k: PINS[k] for k in ("d3", "three", "jspreadsheet-ce", "jsuites",
                                                      "@jspreadsheet/formula", "material-icons",
                                                      "plotly.js-dist-min", "katex", "mathjs", "@highlightjs/cdn-assets")},
                   "files": dict(sorted(manifest.items()))}, f, indent=1)
    text = third_party()  # build first: a failure must never leave a truncated licence file behind
    with open(os.path.join(ROOT, "THIRD_PARTY_LICENSES.md"), "w", encoding="utf-8") as f:
        f.write(text)
    total = sum(m["size"] for m in manifest.values())
    print(f"wrote {len(manifest)} files, {total // 1024} KB, plus MANIFEST.json and THIRD_PARTY_LICENSES.md")


def third_party():
    P = PINS
    L = lambda pkg, inner="LICENSE": licence_text(pkg, inner)
    clos = {}
    for line in open(os.path.join(OUT, "plotly", "DEPENDENCIES.txt"), encoding="utf-8"):
        if line.strip() and not line.startswith("#"):
            n, l = line.rstrip("\n").split("\t")
            clos[n] = l
    counts = __import__("collections").Counter(clos.values())
    PLOTLY_COUNT = len(clos)
    PLOTLY_LICENCES = ", ".join(f"{k} x{v}" for k, v in sorted(counts.items()))
    PLOTLY_NOTICES = "\n\n".join(f"### {n} {P[n]} (licence text as published in its package)\n\n```\n{find_licence(n)}\n```" for n in PLOTLY_EMBEDDED)
    MATHJS_NOTICES = "\n\n".join(f"### {n} {P[n]}\n\n```\n{find_licence(n)}\n```" for n in MATHJS_EMBEDDED)
    FONTS_LICENCE = open(os.path.join(OUT, "katex", "LICENSE.fonts"), encoding="utf-8").read().strip()
    NOTICE = open(os.path.join(OUT, "mathjs", "NOTICE"), encoding="utf-8").read().strip()
    return f"""# Third-party software

myPyHarness itself is licensed under the Apache License 2.0 (see `LICENSE`). The folder `pyharness/vendor/`
contains unmodified copies of the open-source browser libraries below, shipped so that interactive widgets work
**offline** (the harness never downloads them). Each keeps its own licence; the notices are reproduced here and
next to the files, as their licences require. All of them (MIT, ISC, Unlicense, Apache-2.0) allow redistribution
inside an Apache-2.0 project and inside the release zip, provided these notices stay with the code.

Exact file hashes and sources are in `pyharness/vendor/MANIFEST.json`. Regenerate everything with
`python tools/vendor_libs.py` (maintainers only; needs internet).

| Component | Version | Licence | Where |
|---|---|---|---|
| Highlight.js | {P['@highlightjs/cdn-assets']} | BSD-3-Clause | `pyharness/vendor/highlight/LICENSE` |
| D3 | {P['d3']} | ISC | `pyharness/vendor/d3/` |
| ... embeds InternMap | {P['internmap']} | ISC | inside `d3.min.js` |
| ... embeds Delaunator | {P['delaunator']} | ISC | inside `d3.min.js` |
| ... embeds robust-predicates | {P['robust-predicates']} | Unlicense (public domain) | inside `d3.min.js` |
| three.js (+ selected add-ons) | {P['three']} | MIT | `pyharness/vendor/three/` |
| Jspreadsheet CE | {P['jspreadsheet-ce']} | MIT | `pyharness/vendor/jspreadsheet/` |
| jSuites | {P['jsuites']} | MIT | `pyharness/vendor/jspreadsheet/` |
| ... embeds LemonadeJS components | {P['lemonadejs']} | MIT | inside `jsuites.js` |
| @jspreadsheet/formula | {P['@jspreadsheet/formula']} | MIT per its file header (see note) | `pyharness/vendor/jspreadsheet/formula.js` |
| ... embeds jStat | {P['jstat']} | MIT | inside `formula.js` |
| ... embeds SheetJS bessel | {P['bessel']} | Apache-2.0 | inside `formula.js` |
| Material Icons font | {P['material-icons']} | Apache-2.0 | `pyharness/vendor/fonts/material-icons/` |
| Plotly.js | {P['plotly.js-dist-min']} | MIT | `pyharness/vendor/plotly/` |
| ... embeds MapLibre GL JS | {P['maplibre-gl']} | BSD-3-Clause | inside `plotly.min.js` |
| ... embeds buffer, is-buffer, pad-left, repeat-string, native-promise-only, polybooljs, object-assign | see below | MIT | inside `plotly.min.js` |
| ... embeds ieee754 | {P['ieee754']} | BSD-3-Clause | inside `plotly.min.js` |
| ... its complete runtime dependency tree ({PLOTLY_COUNT} npm packages, including the ones above) | list in `plotly/DEPENDENCIES.txt`, all permissive: | {PLOTLY_LICENCES} | inside `plotly.min.js` |
| Plotly.js locales (pt-BR) | {P['plotly.js-locales']} | MIT | `pyharness/vendor/plotly/plotly-locale-pt-br.js` |
| KaTeX (code, auto-render, mhchem) | {P['katex']} | MIT | `pyharness/vendor/katex/` |
| KaTeX fonts (20 woff2 files) | {P['katex']} | SIL OFL 1.1 | `pyharness/vendor/katex/fonts/` |
| math.js | {P['mathjs']} | Apache-2.0 | `pyharness/vendor/mathjs/` |
| ... embeds decimal.js, complex.js, fraction.js, seedrandom, typed-function, escape-latex, tiny-emitter, javascript-natural-sort, @babel/runtime | see below | MIT | inside `math.js` |

## Note on `@jspreadsheet/formula`

The npm package ships **no LICENSE file and no `license` field**, and its GitHub repository declares no licence.
The only grant is the header comment at the top of `formula.js` ("License: This is a free software MIT"), written
by the same company that publishes Jspreadsheet CE under MIT, which requires this plugin to evaluate formulas. We
ship the file unmodified with that header intact. Its bundle also embeds jStat (MIT) and SheetJS `bessel`
(Apache-2.0), whose notices were stripped by minification, so they are reproduced below. If you want a cleaner
position, ask Jspreadsheet to add a LICENSE file upstream, or delete `formula.js` (Jspreadsheet then works as a
plain grid without `=SUM(...)`-style formulas).

## D3 (ISC)

```
{L('d3')}
```

## InternMap (ISC), embedded in D3

```
{L('internmap')}
```

## Delaunator (ISC), embedded in D3

```
{L('delaunator')}
```

## robust-predicates (Unlicense), embedded in D3

```
{L('robust-predicates')}
```

## three.js (MIT)

```
{L('three')}
```

## Jspreadsheet CE (MIT)

```
{L('jspreadsheet-ce')}
```

## jSuites (MIT)

```
{L('jsuites')}
```

## LemonadeJS (MIT), embedded in jSuites

```
{L('lemonadejs', 'LICENSE.md')}
```

## jStat (MIT), embedded in @jspreadsheet/formula

```
{L('jstat')}
```

## SheetJS bessel (Apache-2.0), embedded in @jspreadsheet/formula

Copyright (C) 2013-present SheetJS. Licensed under the Apache License, Version 2.0; the full licence text is in
`LICENSE` at the root of this repository (identical text) and in `pyharness/vendor/fonts/material-icons/LICENSE`.

## Material Icons font (Apache-2.0)

Google's Material Icons font, taken from the npm package `material-icons`, which is distributed under the Apache
License, Version 2.0; the full text is in `pyharness/vendor/fonts/material-icons/LICENSE`.

## Plotly.js (MIT)

```
{L('plotly.js-dist-min')}
```

`plotly.min.js` is Plotly's own minified bundle. It contains Plotly's whole dependency tree (the resolved list, with
each package's licence, is in `pyharness/vendor/plotly/DEPENDENCIES.txt`: all permissive, no copyleft). The notices that
Plotly kept inside the bundle are reproduced here in full, as the licences require. The Portuguese locale file
(`plotly-locale-pt-br.js`, from `plotly.js-locales`) is MIT as well, with the same notice.

Plotly can fetch things from the internet by itself for *geo/map* traces (topojson from `cdn.plot.ly`, map tiles). The
harness blocks all widget network access, so those trace types do not work offline; every other chart type does.

{PLOTLY_NOTICES}

## KaTeX (MIT code, SIL OFL 1.1 fonts)

```
{L('katex')}
```

All 20 KaTeX font files are licensed under the **SIL Open Font License 1.1** (read from the fonts' own metadata; the
package README only says "MIT"). They are shipped unmodified, together with the notice and licence text, which is what
the OFL requires; they are not sold on their own. Full text and copyright lines: `pyharness/vendor/katex/LICENSE.fonts`.

```
{FONTS_LICENCE}
```

## math.js (Apache-2.0)

```
{NOTICE}
```

The full Apache License 2.0 text is in `LICENSE` at the root of this repository and in `pyharness/vendor/mathjs/LICENSE`.
math.js's own list of bundled-code notices (`math.js.LICENSE.txt`) is shipped next to `math.js`. The code it embeds is
MIT-licensed:

{MATHJS_NOTICES}
"""


if __name__ == "__main__":
    main()
