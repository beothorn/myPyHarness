# myPyHarness

**Version 1.4.1** · [Download v1.4.1](https://github.com/beothorn/myPyHarness/releases/download/v1.4.1/myPyHarness.zip) · [Download the latest version here](https://github.com/beothorn/myPyHarness/releases/latest/download/myPyHarness.zip) (a zip of the whole repository)

**A simple AI agent harness you can just drop into a folder and use.**
Pure Python standard library: nothing to install, no `pip`, no executables.

🇧🇷 Português: [README.pt.md](README.pt.md)

![myPyHarness showing a spreadsheet, a 3D surface plot with a parameter slider, and equations rendered with KaTeX](Screenshot.png)

## Why

Some computers don't let you install software or run executables, yet they still let you run Python. Most agent tools (CLIs, desktop apps, Node/Electron stacks) are off the table there.

myPyHarness is the opposite: a handful of Python files you copy next to your project and start with `python harness.py`. It signs in with your own **ChatGPT account** (the same login the Codex CLI uses), or, if you prefer, with an **OpenAI API key**.

## Features

- **Drop and use.** Copy the folder, run one command. Only Python 3.8+ is needed.
- **Sign in with ChatGPT.** One click in the browser; tokens live in your home folder, never in your project.
- **Works inside a folder you choose.** Anything outside it needs your explicit approval, every time, in a red dialog.
- **Browser UI or terminal.** A small local web page (default) or a plain `--cli` chat.
- **Pick the model and reasoning level** from the list your account can actually use, and press **Status** to see how much of your plan limits you have used.
- **Rich answers.** The model answers in HTML and may build interactive widgets: styled blocks, buttons, SVG charts, JavaScript. They run in an isolated sandbox: the widget code cannot reach the app, your files or the network.
- **Scientific visualization, offline.** Plotly.js (scientific charts, 3D), D3, three.js (3D with add-ons), KaTeX (equations and chemistry), math.js (numerics, units, matrices, a formula parser) and Jspreadsheet CE (an editable spreadsheet with formulas) ship inside the folder, so widgets use them with no internet. See [Bundled libraries](#bundled-libraries-offline).
- **Parametric by default.** The model is told to build visualizations with adjustable parameters (sliders, inputs, selects, a field for a formula) whenever that makes sense, so you can tweak the inputs and watch the results change.
- **Excel and LibreOffice files.** The agent can read Word, Excel, PowerPoint, LibreOffice and RTF files (attached or in the project folder) and create `.xlsx`/`.ods` spreadsheets (formulas included) and `.docx`/`.odt` reports. See [Office and LibreOffice files](#office-and-libreoffice-files).
- **Attach images and documents.** Click the paperclip, drop files on the chat or paste an image. Images are sent as vision input; text, code, CSV, JSON, DOCX, XLSX, PPTX, ODF and (best effort) PDF are read as text. You decide, file by file, whether a copy is also saved in the project folder.
- **A useful toolbox.** List, read, search, write and edit files; folder sizes; web search and page fetching; shell commands.
- **You stay in control.** Every write, edit, URL fetch and shell command asks first; there is no "auto-approve" switch. Commands show the command itself, a plain-language explanation and the folder. The agent is told what you decided. Reading, changing or running something **outside the working folder** is shown in red with a warning on top ("The agent wants to read content, make sure it is not sensitive content").
- **Sessions are saved** after every reply and can be resumed later from the start page.
- **`AGENTS.md` onboarding.** In a folder without one, the agent offers to interview you about the project and write it. If one exists, a new empty chat tells the model to read it first.
- **English, Brazilian Portuguese and German.** Choose the language on the start screen or in the chat header. The choice is remembered and sets the default for replies. You can also ask for a different reply language in chat.
- **Live activity.** Expand **Thinking...** above the message box to see model requests, tool calls, results and approval waits. After the turn, reopen **Activity** to review it.
- **Code snippets.** Highlight.js colors code offline, including Dockerfile, Bash, Python, JavaScript, Java, Rust and C.
- **Full-width chat** with a "Thinking..." indicator while the agent works.
- **Clean or full view.** A **Show commands** toggle in the header (on by default) switches between the full view, to review exactly what was executed, and a clean view with only the messages exchanged. Permission dialogs that are waiting for you always stay visible. The choice is remembered in your browser.

## Quick start

1. Copy `harness.py` and the `pyharness/` folder to your machine.
2. Open a terminal in the directory where you want your sessions saved and run:

   ```
   python harness.py
   ```

   (On Windows, `py harness.py` also works.) Your browser opens the app.
3. On the start page, pick the language (English / Português (BR) / Deutsch), then:
   1. **Connect with**: choose *ChatGPT account (Codex)* and press **Login**, or choose *OpenAI API key*, paste the key and press **Save key** (see "Using an API key").
   2. **Choose directory**: pick the project folder the agent may work in.
   3. **Start**: enabled once both are done.
4. Chat. Use the header to change model/level, **Status** for usage, **New chat** for a fresh chat, **Configuration** to go back to the start page.

Previous conversations appear under "Previous sessions" on the start page. They are stored as JSON in `myPyHarnessSessions/`, inside the directory you launched from.

## Options

| Option | What it does |
|---|---|
| `--dir PATH` | Pre-select the project folder (in `--cli`, defaults to the current directory) |
| `--cli` | Terminal chat instead of the web UI |
| `--model NAME` | Initial model (default: the first one your account offers; or env `HARNESS_MODEL`) |
| `--effort low\|medium\|high` | Initial reasoning level |
| `--lang en\|pt_br\|de` | Language (the web UI remembers the last choice; default `en`) |
| `--port N` / `--no-browser` | Web UI port / don't open the browser |
| `--provider codex\|openai_api` | ChatGPT account (default) or OpenAI API key (the web UI remembers the last choice) |
| `--login` / `--logout` | Only sign in (or save the API key) / forget the credentials of the chosen provider |

## Using an API key

Instead of a ChatGPT account you can use an OpenAI API key (billed per token on your API account). Pick *OpenAI API key* on the start page, paste the key and press **Save key**: it is checked against the server first, then written to `api_keys.json` next to `harness.py` (owner-only; excluded from git and from the release zip). **Remove key** deletes it. In the terminal, `python harness.py --cli --provider openai_api` asks for the key without echoing it. The `OPENAI_API_KEY` environment variable is used when no key is saved. The **Status** button shows no usage limits for a key, since there are none to report.

Back ends are plug-ins: each one is a small class in `pyharness/providers/` (sign-in, model list, request format). Adding another vendor or a local model server means adding one file and one line in `providers/__init__.py`.

## Bundled libraries (offline)

The model is told these exist and how to load them, so a prompt like "plot this data" or "show a 3D surface" works without any network:

| Library | Version | Good for |
|---|---|---|
| [D3](https://d3js.org) | 7.9.2 | charts, maps, networks, any custom 2D visualization |
| [three.js](https://threejs.org) | r187 | 3D scenes, surfaces, point clouds, molecules (add-ons: orbit/trackball controls, thick lines, STL/PLY/OBJ/GLTF/PDB/PCD loaders, parametric surfaces, convex hulls, colormaps, exporters) |
| [Jspreadsheet CE](https://jspreadsheet.com/) | 5.0.4 | editable spreadsheet grid with formulas, toolbar and dark mode |
| [Plotly.js](https://plotly.com/javascript/) | 4.3.1 | scientific charts: scatter/line/bar, histograms, box/violin, heatmaps, contours, surfaces, 3D scatter, subplots, error bars, animations (+ pt-BR locale) |
| [KaTeX](https://katex.org) | 0.19.1 | typeset equations, plus chemistry with mhchem (`\ce{H2O}`) |
| [math.js](https://mathjs.org) | 15.3.0 | expression parser, units, matrices, complex numbers, statistics, derivatives, symbolic simplification |

They live in `pyharness/vendor/` as unmodified copies (about 10 MB) and are served only to widgets, never fetched from the internet. Their licences (ISC, MIT, Apache-2.0, plus the SIL Open Font License for the KaTeX fonts) allow shipping them in this repository and in the release zip; the required notices are in [THIRD_PARTY_LICENSES.md](THIRD_PARTY_LICENSES.md) and next to the files. One caveat is documented there: Jspreadsheet's formula plugin ships without a LICENSE file (only a "MIT" header), and you can delete `pyharness/vendor/jspreadsheet/formula.js` if you prefer. Plotly's geo and map charts need online map data and tiles, so they do not work offline; every other chart type does. File downloads are blocked inside widgets, so Plotly's download/share toolbar buttons are left out. Widgets can also load other libraries from cdnjs and jsDelivr when the machine has internet. Maintainers refresh the copies with `python tools/vendor_libs.py`.

## Attachments

- **How:** the paperclip next to the message box, drag and drop onto the chat, or paste an image (Ctrl+V). Up to 8 files per message, 10 MB each, 25 MB in total.
- **Images** (PNG, JPEG, GIF, WebP) are sent to the model as images. Images larger than 2000 px are shrunk in your browser first. Only the 6 most recent images stay in the conversation context.
- **Documents** are converted to text on your machine: plain text and code, CSV/JSON/XML/HTML, Word (DOCX), Excel (XLSX), PowerPoint (PPTX), LibreOffice (ODT/ODS/ODP), RTF, and PDF with a best-effort reader (see below for what each format gives you and its limits). Long documents are cut (60,000 characters each, 150,000 per message) and you are told when that happens. Other file types are not readable by the model; they can still be saved.
- **Saving:** each file has a "Save a copy in the project folder" checkbox (your last choice is remembered). Copies go to `attachments/` inside the project folder, never overwrite anything, and get a sanitised file name. Unsaved files exist only in the conversation.
- **Privacy:** attached content is sent to the model provider like any message, and unsaved attachments stay in the saved session file, so sessions with images can be large.

## Office and LibreOffice files

**Reading** works the same for attachments and for files already in the project folder (the agent's `read_file` understands them):

| Format | What the model gets |
|---|---|
| Word `.docx` (also `.docm`, `.dotx`) and LibreOffice Writer `.odt` | text with `#` headings and `- ` list items, tables as tab-separated rows, equations linearised (`E=mc^(2)`); tracked deletions are left out |
| Excel `.xlsx` (also `.xlsm`, `.xltx`) and LibreOffice Calc `.ods` | every sheet as tab-separated rows (first 1,000 rows, 200 columns); dates as real dates; full numeric precision (not the rounded display); formulas as their stored results |
| PowerPoint `.pptx` and LibreOffice Impress `.odp` | slide-by-slide text |
| Rich Text `.rtf` | text, tables as tab-separated rows |
| `.pdf` | best effort: text-based PDFs (for example from LaTeX) work; PDFs exported from Word, LibreOffice or browsers usually embed subset fonts and **cannot be read**: ask for the original `.docx`/`.odt`, or attach the pages as images |

The format is recognised by its content, so a renamed file still works. Not supported: old binary Office files (`.doc`, `.xls`, `.ppt`) and `.xlsb`; you are told so, with the way out: save as `.docx`/`.xlsx`/`.pptx` (or `.odt`/`.ods`/`.odp`), or convert with LibreOffice, e.g. `soffice --headless --convert-to xlsx --outdir out file.xls` (the agent can offer to run it, and you approve the command). Images, charts and formatting inside documents are not included.

**Writing:** the agent has two tools, both of which ask for your approval first (with a preview, and a warning if the file already exists):
- `write_spreadsheet` creates `.xlsx` or `.ods` from sheets of rows. A text cell starting with `=` is a formula in Excel syntax (`=SUM(B2:B10)`, `=Medidas!B2*2`); it is calculated when you open the file (and converted to LibreOffice syntax for `.ods`). The header row is bold and frozen, columns are sized to fit.
- `write_document` creates `.docx` or `.odt` from blocks: title, headings, paragraphs, bullet and numbered lists, tables, code and page breaks (plain text, no inline formatting or images).

Both writers use only the Python standard library. The files were checked against a real LibreOffice (opened, formulas calculated, round-tripped through its own `.docx`/`.odt`/`.xlsx`/`.ods`/`.rtf`/`.doc`/`.xls` exports); the unit tests repeat that check automatically when LibreOffice is installed, and are skipped otherwise. I could not test them in Microsoft Office itself, and Word and Excel are stricter than LibreOffice, so treat that as unverified.

## Safety model

- **Folder boundary for file tools.** Every path is resolved (symlinks, junctions, `..`). Paths outside the chosen folder are refused unless you approve that specific access in a red dialog; the approval covers that one call. The harness's own code and the saved sessions stay read-only even then, and `~/.pyharness` (your login tokens) is never reachable.
- **Network.** `fetch_url` is GET-only and blocks localhost and private addresses, including on redirects.
- **Widgets.** Model-written HTML runs in a sandboxed iframe served from the *other* loopback hostname (`localhost` vs `127.0.0.1`), which is a different origin from the app: it cannot reach the app page, its token or its API. Its CSP blocks every network request except loading the bundled libraries (and cdnjs/jsDelivr), and it may not open windows or navigate the app. Scripts can use `eval` (Jspreadsheet's formula engine needs it); that grants nothing new, since widgets already run arbitrary scripts inside the sandbox.
- **Attachments** are validated (size, count, image type by content), file names are sanitised, Office files are read with zip-bomb and XML-entity protection, and copies are written only inside the project folder.
- **Local UI.** It listens on `127.0.0.1` only, requires a random per-run token and checks the `Host` header.
- **Credentials.** Login tokens are stored in `~/.pyharness/auth.json` and API keys in `api_keys.json` next to `harness.py`. The agent can never read either (file tools refuse them, directory searches skip them, and shell commands that name them are refused); the key file is created owner-only and is listed in `.gitignore`.
- **What is *not* sandboxed:** shell commands. They run with your permissions and can touch anything on the machine. Their only protection is your approval, so read the command itself, not just the explanation. The harness also scans commands for paths outside the working folder and turns the dialog red when it finds one, but that is best-effort (it cannot see paths a shell builds at run time): a normal-coloured command is not proof of safety. Also beware of prompt injection from web pages the agent reads.

## Things to know

- Not affiliated with OpenAI. Sign-in, model list and usage status use the same flow and undocumented endpoints as the Codex CLI, so they can change without notice. Use it according to the terms of your plan.
- Developed and tested on Linux. Windows is a goal but has not been exercised yet.
- Login needs `localhost:1455` free for a minute.
- Saved sessions contain your conversation history and unsaved attachments: treat them as private (they are git-ignored here).
- 3D widgets (three.js, Plotly 3D) need WebGL (a GPU/driver the browser can use); D3, 2D Plotly charts, KaTeX, math.js and the spreadsheet do not.

## Development

```
python -m unittest discover -s tests
```

### Versioning and releases

The version lives in `pyharness/__init__.py` (`__version__`, shown by `python harness.py --version`) and follows [semantic versioning](https://semver.org). A release is a git tag `vX.Y.Z` plus a GitHub release whose only asset is `myPyHarness.zip`, a zip of the repository at that tag:

```
git archive --format=zip --prefix=myPyHarness-X.Y.Z/ -o myPyHarness.zip vX.Y.Z
gh release create vX.Y.Z myPyHarness.zip --title "vX.Y.Z" --notes "..."
```

The asset name stays the same on every release so the "latest version" link above always points to the newest one. Bump `__version__` and the version line at the top of both READMEs first (a test checks they match).

Layout: `harness.py` (entry point), `pyharness/` (`auth`, `llm`, `agent`, `tools`, `attachments`, `office`, `server` + `ui.html`, `sessions`, `status`, `i18n`, `vendor/` with the offline libraries), `tools/vendor_libs.py` (maintainers), `tests/`.

## License

[Apache License 2.0](LICENSE). The bundled third-party libraries keep their own licences: see [THIRD_PARTY_LICENSES.md](THIRD_PARTY_LICENSES.md).
