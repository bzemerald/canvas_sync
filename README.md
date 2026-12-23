# Canvas Sync

**All your Canvas courses in one Desktop app.**

![Canvas Sync: a course's overview, with the latest announcements, new files and notes](images/app.png)

## What it does for you

### **Instant preview and local edits.**
 ![Preview on Mac](images/preview.gif)

*(20x faster than Canvas on your school's crappy eduroam)*


### **Powerful searching.** 
![Searching "7b hw on circuit"](images/search-hw-text.png)

*Who would've guessed that this week's homework is in the "01 Course Administration" module?*


### **Pin what you use most.** 
!["Dragging a hw file to pinned"](images/pin.gif)

*Drag anything (homework folder,  equation sheet, an assignment, an announcement) to *Pinned* at the top of the sidebar.*


### **See what's new.** 
![Canvas Sync: a course's overview, with the latest announcements, new files and notes](images/app.png)

*Instead of the default canvas home page (which your instructor creates at the beginning of the semester and forgets to update ever since), you have a customizable course dashboard for all the new information that you care about.*


### **Connect to a desktop LLM app.** 
   ![Claude answering "is my upcoming physics 7b midterm cumulative"](images/ai-midterm.png)
*With one click in Settings, Claude or ChatGPT can read your synced courses and answer your questions.*


## Installation and set up

1. **Download** from this project's
   [Releases page](https://github.com/bzemerald/canvas_cli/releases).
2. **On Macs**, because I can't afford Apple's $99/yr developer account, it will say that the app is damaged and you should move it to trash. Ignore it by clicking "cancel," and go to your Mac's System Setttings → Privacy & Security, scroll down to the security section at the bottom, where you will see a notice that the app was blocked, then click "Open Anyway."
3. **Sign in to Canvas.** The app asks for three things:
   - **Your school's Canvas address**, the one in your browser when you use Canvas
     (e.g. `bcourses.berkeley.edu`).
   - **How to sign in.** The first way is your school's sign-in page (SSO), in a window of the
     app. The other is an access token: in Canvas, click **Account → Settings**, scroll to
     *Approved Integrations*, click **+ New Access Token**, and copy the long code it shows (it's
     only shown once) into the app. After its expiration date, you'll need to make a new token.
   - **A folder** for your course files, e.g. a new folder called `Canvas` in your home folder.
4. If your Mac asks whether Canvas Sync may use your keychain, click **Always Allow**. That's
   where it keeps the sign-in.
5. *(Optional)* Ed Discussion: turn on **Enable Ed Discussion** in Settings. It signs in through Canvas (a course with Ed Discussion in its menu); nothing to type.
6. *(Optional)* Gradescope: turn on **Enable Gradescope** in Settings, and each course's assignments there show up in the course with what they got. It's off until you turn it on because Gradescope's terms don't allow apps to read it; the app asks no more than you would (a page at a time, and it leaves Gradescope alone for hours if it objects).
7. *(Optional)* AI assistants: the last steps of setting up (or Settings → AI assistants, any time) give you a file to install in Claude Desktop (an extension) or ChatGPT Desktop (Work/Codex; a plugin), which lets it see your courses.

A course with a Media Gallery (Kaltura) has a Recordings tab: lectures play in the app beside their transcripts, and what's said in them is found by search.

The first sync downloads all your courses' files, which can take a few minutes. After that it syncs when the app starts and every hour (both can be changed in Settings).


## The command line
The project also includes `canvas`, a command line tool. 

```sh
python3 -m venv .venv && .venv/bin/pip install -e '.[dev]'
.venv/bin/canvas init        
.venv/bin/canvas courses     
.venv/bin/canvas pull -n     # dry run
.venv/bin/canvas pull
```

| command | |
|---|---|
| `pull [PATH…] [-c COURSE] [-n] [-v] [--json]` | fetch new/changed files; with paths, only in those folders/files |
| `status [--json]` | your local edits / moves / deletions since the last pull (offline) |
| `restore PATH…` | put back the Canvas original of a file, or of everything you changed in a folder (your versions go to the Trash) |
| `search QUERY… [-n N] [-o N] [--json]` | search every course (offline), see below |
| `index` | update the search index (runs after every `pull`) |
| `open [COURSE]` | open in Finder |
| `serve [--port N]` | the local API the desktop app uses |
| `gradescope [COURSE…] [--json]` | each course's assignments on Gradescope and what they got, read on the spot (only with Gradescope turned on in the app) |
| `mcp` | your courses for an AI assistant, over MCP (see below) |
| `addon APP [--to FOLDER] [--platform P]` | the file to install in an AI app to use `mcp`: `claude` (an extension, .mcpb) or `chatgpt` (a plugin, .zip) |

## Search

`canvas search 221 mt` searches file names, folder names, the text inside PDFs, Office files
and notebooks, and every page, assignment, announcement and syllabus (and Ed post).

- Words that name a course become a filter: `221`, `math221`, `cs70` (for COMPSCI 70),
  the start of the course name, or your own `[course_aliases]`.
- Abbreviations expand both ways: `mt` ↔ midterm, `hw` ↔ homework / problem set,
  `sol` ↔ solution, … Add your own under `[search.abbreviations]`.
- `mt1` finds "MT1.pdf", "Midterm 1 Solutions" and "midterm1.pdf" alike.
- Results whose name or folder matches come first; files that only mention it inside follow.
- `--open N` opens result N (the file, or the Canvas page).

The index is `.canvas/index.db`, a cache: delete it and `canvas index` rebuilds it.

## AI assistants (MCP)

`canvas mcp` serves what's synced to an AI assistant (Claude Desktop, Claude Code, Cursor...)
over the Model Context Protocol, on stdin and stdout. The assistant can search everything,
read documents and files (PDFs, slides... as text), see what's due, what's new, grades, modules,
folders, and what you changed locally.

It's read-only and offline: nothing is fetched from Canvas or Ed, nothing is marked read, no
setting changes; what's newer than the last sync isn't there (`whats_new` says when that was).
Paths stay inside the sync folder, and `.canvas/` and the tokens are never handed over.
The one thing it writes is who started it: the name the AI app gave, when it connected and last
asked for something (never what), in `~/.config/canvas-sync/links/`. That's how the app's Settings
says an AI app is linked, without reading anything of the AI app's.

What it hands over is yours to say: Settings → AI assistants → Permissions turns each sort of
thing off or on (files, announcements, assignments, pages, the syllabus, modules, Ed, recordings,
grades), and Courses to share turns a whole course off or on; both for every AI app alike, from
its next question (`[assistant] withheld` in config.toml). What's off is left out of every tool,
and the assistant is told it isn't shared, not that there's none.

An AI app gets it by what you install in that app, a file Canvas Sync makes: Settings → AI
assistants in the app, or `canvas addon`.

- **Claude Desktop**: an extension, `Canvas Sync.mcpb`. Opening it is Claude asking whether to
  install it (or Claude's Settings → Extensions).
- **ChatGPT Desktop** (Work / Codex): a plugin, `Canvas Sync for ChatGPT.zip`
  ([Agent Plugins](https://agent-plugins.org)): a skill, and the server. One made on a Mac is a
  Mac's, and Windows's is Windows's (`--platform`): a plugin has one command to start its server.

Neither holds a server, or a path of this computer's: its launcher starts the app's own `canvas
mcp`. The app writes down where it is each time it starts (`~/.config/canvas-sync/mcp-command.txt`:
the program, then its arguments, a line each), so what's installed starts the Canvas Sync you last
opened, is never behind it, and finds it again when it moves. Where nothing was written, it looks
where the app is usually installed.

Canvas Sync writes nothing of an AI app's. (Older versions added themselves to Claude's and
Codex's config files; Settings offers to take such an entry out, the old file kept in
`~/.config/canvas-sync/backups/` first. Beside the extension or plugin, every tool would be there
twice.) Other apps are added by hand, as below.

By hand, `canvas-sync` being the server's name:

```sh
claude mcp add --scope user canvas-sync -- /path/to/canvas-sync/.venv/bin/canvas mcp   # Claude Code
```

```json
{"mcpServers": {"canvas-sync": {"command": "/path/to/canvas-sync/.venv/bin/canvas", "args": ["mcp"]}}}
```

| tool | |
|---|---|
| `list_courses` | your courses: code, name, term, what's new, last synced |
| `search` | everything, as the app's search finds it; by course, kind, dates, source (Ed) |
| `read` | one document's whole text (with Ed replies), or a file's, in parts |
| `list_items`, `course_overview`, `modules`, `grades` | a course, as its tabs show it |
| `upcoming` | what's due in the next days, with Canvas's status |
| `whats_new` | what you haven't opened, or everything since a time; and how the last sync went |
| `list_files`, `local_changes` | folders, and what you changed on this computer |


## Launching/building the desktop app from source

```sh
python3 -m venv .venv && .venv/bin/pip install -e '.[dev]'
cd app && npm install        # and Rust, from https://rustup.rs
npm run tauri dev            # the app starts .venv/bin/canvas serve itself
```

The first launch asks for your Canvas address, how to sign in (your school's sign-in page, or an access token) and the sync folder. The app then syncs on launch and every hour (you can change both in Settings). See [app/README.md](app/README.md) for how the shell and backend fit together.

To build the app as a standalone, in `app/`:

```sh
npm run bundle 
```

This packs the Python backend with PyInstaller into the app (`npm run build:backend` does that
part alone), so the app doesn't need this repo or its `.venv`. `npm run tauri build` makes
one without it, which starts the repo's `.venv/bin/canvas`. It isn't signed with a developer
ID: on another Mac, open it the first time with right-click → Open. The packed backend is a new
program to the Keychain, so macOS may ask before it reads the Canvas token (Always Allow), and
again after a rebuild.

## What ends up on disk

```
~/Canvas/
  .canvas/
    config.toml                     ← layout, sync policies, the app's arrangement; edit freely
    notes/                          ← notes typed on a course's overview in the app
    state.db                        ← what we know (SQLite)
    index.db                        ← the search index
    originals/                      ← pristine copies (APFS clones: ~no extra space)
~/.config/canvas-sync/
  config.toml                       ← which Canvas, which sync folder, whose account; Ed and Gradescope on or off
  app.toml                          ← the app's preferences, the default tabs and overview
```

The Canvas token (or sign-in) and the sign-in to Ed are in the keychain.

In `.canvas/config.toml`, besides the sync settings:

- `[[pinned]]` is the sidebar's Pinned, each entry a thing of any kind.
- `[course_layouts.<id>]` is a course's page as you arranged it: its `tabs`, `overview` and
  `links`, each a list of the course's own things (and web links), with your name for each
  and whether it's hidden.
- `[ed.courses]` says which Ed course each course is (0: none).
- `[gradescope.courses]` says which course on Gradescope each course is (0: none).

## How your changes are treated

| you… | next `pull` |
|---|---|
| edit a file | kept. If Canvas also changed it: your copy becomes `name (mine).pdf`, the new version takes its place (`sync.on_conflict`) |
| delete a file | not downloaded again (`sync.on_local_delete`); `canvas restore` brings it back |
| move or rename a file or folder in Finder | counts as deleting what was there: not downloaded again (`sync.on_local_delete`), and what you moved is yours from then on; `canvas restore` puts the original back where it was |
| rename a course or term in the app | only its name in the app changes (`[course_titles]`, `[term_titles]`); its folder stays as it is |
| rename a folder in the app | only its name in the app changes (`[folder_titles]`); on disk it keeps its name, so syncing and links are as they were |
| delete in the app | to the Trash; files from Canvas aren't downloaded again (restorable). A deleted folder can also stop what Canvas adds to it later (`skip_folders`) |
| stop syncing in the app | the file or folder stays as your own; Canvas updates no longer touch it, new files in a folder aren't downloaded, and the shortcuts in it stay, until you resume (resuming a folder inside one that isn't synced resumes the way to it) |

Files removed from Canvas are kept locally (`sync.on_remote_delete`). An instructor
re-uploading a file (Canvas gives it a new id) is treated as an update, not a new file.

`[[rules]]` in `config.toml` put matching files somewhere else, e.g. every
`files/Lecture Slides/*.pdf` into `Slides/`, or skip them.

## Code map

The CLI is a thin shell; everything goes through `Engine`, which the app's backend
(`server.py`) uses too. In `src/canvas_sync/`:

```
api.py       Canvas REST client: pagination, rate-limit backoff, downloads
discover.py  course → every file + where it appears (CourseSnapshot)
layout.py    file → local path(s). Pure: pins > rules > views
plan.py      remote vs. original vs. disk → list of Actions (nothing is changed)
execute.py   carries out a Plan
engine.py    the public API: courses(), plan(scope), apply(), status(), restore(), list_dir(), search(), find()
sync.py      what a sync does after Canvas: Ed, the index, passages for searching by meaning
state.py     .canvas/state.db: schema and access
config.py    config.toml and app.toml (written with tomlkit, so comments survive)
text.py      text out of PDFs, Office files, notebooks, HTML
search.py    .canvas/index.db (SQLite FTS5): the text inside, and finding it
meaning.py   search by meaning (an English embedding model, optional)
catalog.py   everything search can go to by name
ed.py        Ed: its API (read-only), matching Ed courses to Canvas courses, posts as documents
things.py    what can be put somewhere (a thing), and how it's written down
places.py    the places (Pinned; a course's tabs, overview, tools and links) and their rules
content.py   what the app shows: overview, items, modules, tools
browse.py    a folder as the app shows it: disk + Canvas status, links, deleted files
thumbs.py    preview images for the app's icon view
server.py    local HTTP API for the desktop app (`canvas serve`)
agent.py     your courses for an AI assistant, over MCP (`canvas mcp`): read-only
assistants.py  AI apps it's added to (their config files), and keeping them pointed at it
cli.py       `canvas` command
```

The app (Tauri v2, React, TypeScript) is in `app/`.

## Tests

```sh
.venv/bin/python -m pytest -q tests     # against a fake Canvas (tests/fake_canvas.py) and a fake Ed
cd app && npx tsc --noEmit -p . && npm test && npm run check:i18n
```
