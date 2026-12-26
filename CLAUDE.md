# canvas-sync

A CLI that mirrors Canvas course files into a local folder (README.md covers it), and
**Canvas Sync**, a desktop app built on it: a course hub where students can do what they need
without the Canvas website or Finder.

## Working with the user

- The user writes in Chinese: reply in Chinese. Code, comments and commit messages are English.
- Direction: everything a course has (files, announcements, assignments, pages, modules, tools,
  grades) in one app. Mac first, but keep the Windows paths working (the code has them).
- The design goal is flexibility. Instructors put updates, the syllabus and assignments in
  different places (announcements, a page, a module, Ed, Gradescope, a website), and students
  should be able to make every course look alike. Within a course, be extremely flexible:
  anything of it can be put anywhere in it, and most things can be renamed or hidden. Between
  courses, keep a clear border: a course's places hold only its own things (and web links);
  Favorites is the one place where courses meet. Build new features on the one model below (things
  in places), not beside it; a special case for one kind of thing or one place is a smell.
- Frontend and UX decisions are Claude's: make them, say what was decided in the report, and
  don't ask the user to choose.
- Requests come as numbered batches. Do them all, check each one in the running app, then
  report per item in Chinese, with the commit for each.
- What changes for users goes in `CHANGELOG.md`'s `## Unreleased`, in the same commit, under
  `### Added`, `### Changed` or `### Fixed`: one sentence each, in English, written like a commit
  subject, without how it works; what's about the same thing is one entry. Not refactors, tests, or the repo's own docs.

## Git

- Work on a feature branch, never on main.
- Merge into main (fast-forward) only when asked; never push unless asked.
- Commit messages: the subject says what changed for the user, as a plain sentence ("Pin almost
  anything, by dragging it to Pinned"); the body explains the behavior; end with the
  Co-Authored-By line.

## Layout

- `src/canvas_sync/`: the Python package.
  - `things.py`: what can be put somewhere (a thing), and how it's written down; the old formats.
  - `places.py`: the places (Favorites; a course's tabs, overview, Tools and links, pins), their rules.
  - `cli.py`: the `canvas` command.
  - `engine.py`, `plan.py`, `execute.py`: sync. `sync.py`: what a sync does after Canvas (Ed,
    the index, meaning), for the app and `canvas pull` alike.
  - `migrations.py`: what older versions left (folders renamed on disk, old config formats),
    made as this one keeps it, when the backend starts; the command line and `canvas mcp` do
    only the folders.
  - `finding.py`: the app's search of what things say (`find`: the index's, with misspellings
    taken for what's there, and by meaning when that's on).
  - `discover.py`: finding files through modules and pages; and pages, when a course hides its list
    of them, through its front page and what links to them. (What Canvas refuses, a link to a file
    that's gone say, is no warning: it would be one every sync. What couldn't be asked is.)
  - `ed.py`: Ed (edstem.org): its unofficial API (read-only; off until turned on in Settings, `ed`
    in `~/.config/canvas-sync/config.toml`). Signed in to by opening a course's Ed from Canvas
    (`sign_in`, an LTI launch: lti.py), which leaves a sign-in that lasts two weeks and is renewed
    with each sync (`session`): no token is typed. Which Canvas course each Ed course is.
  - `lti.py`: opening a course's external tool as a browser signed in to Canvas does (an LTI
    launch: forms sent on, some of them Canvas's), with either sign-in: a browser's cookies, or,
    for a token, the one-time link Canvas gives for the tool (`start`), which signs in whoever
    follows it. `kaltura.py` (recordings), `gradescope.py` and `ed.py` open theirs with it. `gradescope.py`: a course's assignments on Gradescope and what they got,
    read off its page there (no API; read-only), each a document of the course (an assignment,
    `source` gradescope, id `gs-<id>`, said as Canvas says its own). Gradescope's terms don't allow
    it, so it's off until turned on (Settings; `gradescope` in `~/.config/canvas-sync/config.toml`)
    and asks no more than a person would (`Visit`: one sign-in a sync, a page at a time with a
    pause, and at a refusal it stops and is left alone for hours, `resting`). Anything new that
    asks Gradescope something goes through `Visit` (the app keeps one, signed in from sync to
    sync: `Backend.gradescope`). Which course each is there: `[gradescope.courses]`, found by
    opening the course's tool, or chosen in Settings from your courses there (state.db).
    An assignment there that Canvas has too (named as the same work: `on_canvas`) is Canvas's
    wherever documents are read (`documents.together`: Canvas's takes what Gradescope knows;
    the copy is skipped, `canvas_copy`). What reads `state.documents()` to list, count or index
    goes through `together`. A submission's own page (each question's score) is read when its
    assignment is opened (`fetch_detail`, as Ed's replies are), kept with the document through
    syncs, and shown under the assignment's text, apart from it (`documents.how_graded`: it's
    grades, so it isn't indexed, and AI apps get it only when grades are shared).
  - `paths.py`: where canvas-sync's own things are in a sync folder (`.canvas`, its config.toml,
    notes), and `under` (whether a path is in a folder).
  - `state.py`: `.canvas/state.db` (SQLite).
  - `times.py`: reading the times Canvas and Ed write (`time_of`).
  - `courses.py`: what a course is called (`course_label`), and the parts of its code people type.
  - `documents.py`: a document's text, its address on the web, and whether it's from Ed, from
    what Canvas and Ed say of it.
  - `urls.py`: where things are on Canvas (a course, its views, a file, a module, a document).
  - `search.py`: `.canvas/index.db` (FTS5): the text inside.
  - `catalog.py`: everything search can go to by name (`GET /catalog`); `state.py` keeps what
    you open (`POST /opened`).
  - `meaning.py`: search by meaning (English; off unless turned on in Settings: a small model is
    downloaded to the app's folder, `models/`; passages and their vectors go in index.db).
  - `content.py`: what the app shows (overview, items, modules, tools).
  - `notes.py`: the notes typed in the app (`.canvas/notes`).
  - `server.py`: the app's HTTP API (`canvas serve`): it puts `routes/` together (`account.py`:
    Settings, the account, Ed, AI apps; `courses.py`: courses, their pages and places, Favorites;
    `files.py`; `search.py`, with search by meaning; `opening.py`: opening things outside the
    app). `backend.py`: what they share (`Backend`: the account, the sync running, an Engine per
    request; `reading`: one that takes turns, for a route that reads a lot and writes nothing: several
    at once hand Python's lock around at every row). Routes stay thin: what they do is in the modules, so the command line and
    `agent.py` get the same answers. Tests patch Canvas at `backend.CanvasClient`.
  - `agent.py`: `canvas mcp`, the courses for an AI assistant over MCP (the `mcp` SDK, 2.x:
    `MCPServer`). Read-only: nothing marked seen, no Canvas or Ed calls. `view` gives a file as
    pictures (an image, a PDF's pages: `thumbs.pictures`), in the result itself, so a model sees
    it with no path of this computer's; and a picture in a document, by the number `read` marks
    it with (`content.numbered_images`), when it's here already (`content.media_here`: a synced
    file, or what the app fetched to show it, `.canvas/cache/media`). Nothing is fetched for it. All it writes is who
    started it and when, in the app's own folder (`links/`: `assistants.linked`, from a middleware
    around every message; never what was asked), which is how Settings says what's linked without
    reading anything of an AI app's.
    `access.py`: what AI apps may read, for every tool alike (`Scope`): the student withholds
    things in Settings (config.toml's `[assistant] withheld`, things; for now views of no course:
    that sort of thing in every course; and courses, all of each), from every AI app alike. A course
    put away (hidden, or not synced any more) isn't shared unless turned on there (`shared`, beside
    `withheld`; `unshared` is what both come to, `choose` what's kept of a change). A new tool asks
    its `Scope`, and its result says what was left out (`note`).
    `assistants.py`: what's installed in AI apps to use it, a package of each app's own kind that
    the app hands over (Settings; `canvas addon`) and the user installs there: Claude's extension
    (.mcpb), ChatGPT's plugin (.zip, agent-plugins.org). Nothing of an AI app's is written, but for
    taking out what older versions added to their config files, when asked.
    `addons/`: what the packages are made of. They hold no server and no path: a launcher (Node,
    which Claude brings; sh or cmd for ChatGPT) starts the app's `canvas mcp`, where the app said it
    is when it last started (`point`: `mcp-command.txt` in `~/.config/canvas-sync`), else where
    it's usually installed. Claude runs its launcher where stdin and stdout aren't file
    descriptors (`tests/claude_host.js` is that).
    Claude's page for the extension draws `long_description` as markdown, but not all of it (tried
    in Claude Desktop 19.56994.1, 2026-12-22). Drawn: paragraphs, bold, italic, inline code, code
    blocks, links (the domain shown after) and bare URLs, bullet and numbered lists (nested too,
    widely spaced), block quotes, emoji. Not drawn: headings (the #s go, the text stays plain:
    same size, same weight), strikethrough, tables, task lists and HTML (all as typed). So a
    part's title there is a bold lead-in, not a heading.
    Tests point `assistants.HOME` at a temporary home (conftest.py): never the real apps.
  - `config.py`: config.toml and app.toml, written with tomlkit so comments survive.
- `app/`: Tauri v2, React 19, TypeScript, Vite, Tailwind v4.
  - `src/lib/navigation.ts`: where the window is (`View`), its history, and the rules of a
    course's tabs (which tab shows a thing, the tab at the end); `navigation.test.ts`.
  - `src/lib/useSync.ts`: the sync as the window follows it (polling, starting one, signing in
    again quietly when a browser sign-in expired).
  - `src/MainWindow.tsx`: the window: its state, going places, menus, favorites and pins. What it's
    drawn with: `src/components/Sidebar.tsx` (Favorites, terms, rows, the sync status),
    `Toolbar.tsx` (breadcrumb, search box), `Notice.tsx`, `Results.tsx` (a smart folder's).
  - `src/components/CourseView.tsx`: tabs, readers, modules, grades.
  - `src/components/Player.tsx`: a recording's player: its video, or its two (camera and screen)
    played together, the second kept with the first (`src/lib/follow.ts`); its own controls, keys.
    They're streamed (HLS: `src/lib/stream.ts`; the Mac's web view plays it itself, elsewhere hls.js,
    so the CSP has Kaltura in `connect-src` and `blob:` in `media-src`); a stream that fails, or says
    nothing for 10 s, is played as its MP4, from where it was. MP4s begin with megabytes of index, so then the first loads
    first, and the second once it can play. Kaltura's public demo (partner 243342, entry 0_uka1msg4)
    tries all that without signing in. Where they are is asked ahead and kept an hour (`src/lib/recordings.ts`,
    `ahead.ts`). In kaltura.py: opening a course's gallery takes 3 s, so it's kept open (`_GALLERIES`);
    a recording's page, a second; a player's session gives only its own recording's addresses.
    How far into each you are is noted as it plays (`src/lib/watched.ts`: every 10 s, paused, left; its
    last two minutes are its end), kept in state.db (`watched`), and where it goes on from. That's apart
    from what's new: opening one marks it seen.
    Its picture in the list (`src/lib/pictures.ts`, `kaltura.pictures`) is a third of the way in, as its
    start is often black; a room's camera or screen may have no signal all term, and then it's the
    second video's (a picture with nothing in it is known by its size). The player opens with the
    second large when three more looks at the first are blank too (`emptyFirst`): never animated, and not
    once you've arranged them.
  - `src/lib/edge.ts`: an edge dragged to resize what's beside it (the sidebar's, a list's): the
    width is set on the element while it's dragged and told to React at the end.
  - `src/lib/peek.ts`: something put away that comes out over the page while the pointer is on its
    button, and goes back when it has left (`usePeek`: the sidebar, put away).
  - `src/lib/pointing.ts`: the pointer, for how what it lights up looks (index.css: `hover:` comes
    on at once and fades out, `--fade`): whether it's in use or the keys are (`data-pointing`), and
    what it went over too fast to have been on, lit as if it had been (`data-hover`).
  - `src/components/Home.tsx`: home, and what it and a course's new tab are made of (`SearchPage`: a
    box in the middle over tiles, what's found under it as you type).
  - `src/components/Overview.tsx`: the overview's cards.
  - `src/components/Settings.tsx`: Settings, one page read as a form: what a setting is called on the
    left, what changes it beside it with its choices in sight (no dropdown or dialog for a few
    choices: `Controls.tsx` has the switch, the segmented choice); parts under headings
    with a line between, and a bar that stays at the top to go to each. A dialog is for what's
    confirmed or done in steps.
    What it shows is loaded before it's opened (`src/lib/settingsLoads.ts`) and remembered
    (`useRemembered`), so it's drawn whole: what a new part loads goes there too.
  - `src/components/Setup.tsx`: getting to the app, a stack of screens (sign in, a missing folder,
    the courses; Ed and Gradescope, `OtherSites.tsx`, when a course that syncs has one in its menu:
    `GET /courses/menus` asks Canvas, `sync.in_menus`; last, the first time, linking an AI app or
    skipping it, and what a linked one may read).
    `Assistants.tsx`: the AI apps found here and handing each its package, for those steps and Settings;
    and what they may read (`useAccess`: an icon for each view that can be withheld and for each
    course, ringed when shared, struck through when not).
  - `src/components/FileBrowser.tsx`, `HitBrowser.tsx` (search results); what they share as a
    file manager (selecting, Quick Look, keys, dragging, the menu) is `Browser.ts` (`useBrowser`).
  - `src/Launcher.tsx`: the search window (⌘⇧Space).
  - `src/lib/query.ts`: what a query says: a course, a kind, a time, a status ("cs70 作业 本周
    未交"), numbered things ("hw3" = Homework 3 = Problem Set 3), words; `src/lib/find.ts`: what
    that finds as you type, by name (match-sorter) and from the index (`GET /find`), weighted in
    one place (`W`); `src/lib/queries.test.ts`: what should come first for what students type
    (run it after changing a weight);
    `src/components/Found.tsx`: how it's shown (the query's parts as chips), in the search
    window and under a page's search box.
  - `src/lib/marks.ts`: what a query's words look like in text; `src/components/Marked.tsx`: marks
    them on the page search opened, whatever the page (`found` on the view, so going back has them),
    and what a tab's own box narrows it to; with the way through them. One inside another (a
    recording's transcript box) makes the outer stand down: one set of marks at a time.
  - `src/lib/api.ts`: every backend call and its types. What the backend goes to the network for
    before answering (a recording's videos, an Ed thread's replies, an image elsewhere) goes two at
    a time and takes a `signal` (`afar`; `src/lib/slots.ts`): the web view keeps six connections to
    the backend, and those held them all while a course's page waited. A new call of that kind
    should go through it, and its caller let go of it when it's left (`useLoaded` gives a signal).
  - `src/lib/useLoaded.ts`: what's loaded, remembered by key; `reload(...keys)` says what
    changed (nothing named: everything, as after a sync), and what follows those keys
    (`useLoaded(…, { follow: true })`, `useReloads`) loads again. No `version` props.
  - `src/lib/schemes.ts`: the color schemes, three colors each, light and dark (the page, the text,
    the accent); `src/index.css` makes every other color from those, the same way in each (and again
    wherever the three are set on an element: `data-scheme`, a scheme's sample in Settings).
    `src/lib/appearance.ts`: light or dark (or as the system is) and the scheme, put on `<html>` as a
    window loads (`data-mode`, the three), kept in app.toml, told to the other windows when changed
    (`public/appearance.js` puts on what was last chosen before the first paint).
    `schemes.test.ts`: every scheme reads (contrast), with index.css's own numbers.
  - `src/components/BrandIcon.tsx`: the mark of another site or app (Canvas, Ed, Gradescope, Claude, ChatGPT),
    before its name in Settings.
  - `src/lib/update.ts`: Check for updates (Tauri's updater, from GitHub's releases; checks by itself
    in a release build). `src/lib/changelog.ts`: CHANGELOG.md, built in (`?raw`; vite.config.ts
    allows it), and whether the app was just updated (`useUpdated`); `ChangelogDialog.tsx`.
  - `src/lib/things.ts`: things (as in things.py), their keys, changing a place's list.
  - `src/lib/kinds.ts`: each kind of thing as both windows show it (icon, what one is called,
    what they're called together), and each of a course's views (icon, name as a tab, a card, a row).
  - `src/lib/canvas.ts`: where a course and its documents are on Canvas, for what came without
    an address (as urls.py).
  - `src/components/Things.tsx`: a thing's name, icon, menu; dragging it (`useThing`).
  - `src/components/Place.ts`: what's done in any place (`usePlace`: put, move, rename, hide,
    take away with Undo, its part of a menu) and its dragging (`usePlaceDrag`). Favorites, the tabs,
    the cards and Tools and links all go through it: a new place should too.
  - `src-tauri/` starts `.venv/bin/canvas serve --exit-with-stdin` (on Windows `python -m
    canvas_sync`: Smart App Control may block `.venv\Scripts\canvas.exe`, which is unsigned; the
    command line too, there).
    `src-tauri/src/quicklook.rs`: Quick Look (macOS), the system's panel, zooming out of the icon
    that has the file's `data-ql` (`src/lib/quicklook.ts`).
    `src-tauri/src/dragout.rs`: dragging files out to other apps, the system's drag (a copy).
    `src-tauri/src/tray.rs`: the tray icon (Windows): closing the window hides it, as on macOS.
- `tests/`: pytest against `tests/fake_canvas.py`, a fake Canvas served over httpx.
  `tests/shared/*.json`: cases for what the backend and the app each work out for themselves,
  run by both (`tests/test_shared.py`, `app/src/lib/shared.test.ts`): they must agree.

## Commands

- Python tests: `.venv/bin/python -m pytest -q tests`
- Frontend checks, in `app/`: `npx tsc --noEmit -p .`, `npm test` (vitest), `npm run build`,
  `npm run check:i18n` (it must report nothing missing and nothing unused).
- A standalone app: `npm run bundle` in `app/` (the backend packed in, by PyInstaller:
  `scripts/build-backend.mjs`, `src-tauri/tauri.bundle.json`).
- A release: `npm run release -- <version>` in `app/` writes the version everywhere, dates
  CHANGELOG.md's Unreleased as it (refusing an empty one), commits and tags; pushing the tag runs
  `.github/workflows/release.yml` (Mac and Windows, a draft release with `latest.json`; its notes
  are the version's part of CHANGELOG.md, `scripts/changelog.mjs`, and the app shows them with
  the update); publishing the draft is what Check for updates sees. A beta is the same with `0.5.0-beta.1`:
  Unreleased is its notes and stays as it is, and GitHub has it as a pre-release, which Check for
  updates doesn't see (from a beta, it finds the version itself, not the next beta). Updates are signed with
  `~/.tauri/canvas-sync.key` (the GitHub secret `TAURI_SIGNING_PRIVATE_KEY`); its public half
  is in tauri.conf.json, so a lost key means apps already out can't update.
- Running the app: `npm run tauri dev` in `app/`. It's usually already running in the user's
  terminal (check `ps`). Frontend edits hot-reload. The Python server keeps running old code
  until the app restarts: `touch app/src-tauri/src/lib.rs`, and tauri dev rebuilds and
  relaunches it. On Windows, don't: that relinks the exe, and Smart App Control judges each new
  exe and may block it ("An Application Control policy has blocked this file"). Restart tauri
  dev instead (with nothing changed, cargo reuses the exe); cargo is in `~/.cargo/bin`.

## Conventions

- **UI strings are English, translated:**
  - Write `t("English")`, or `tx()` when the string holds elements, or `tn("1 item", "{n}
    items", { n })` when it counts `{n}`. The Chinese goes in `app/src/lib/zh.ts`, keyed by the
    English (by the plural, for `tn`).
  - The same English needing different Chinese gets a context suffix: `t("Restore@@file")`
    (the part after `@@` only tells them apart).
  - No Chinese in the code outside zh.ts, except data (words students type, a language's own
    name): `i18n-ignore` on a line exempts it from the check.
- **Comments are short and plain:** what something is, or why. Match the file's density.
- **Colors are the tokens** (index.css: `bg-bg`, `text-muted`, `border-line`, `bg-accent`...), never
  a hex or a Tailwind palette color in a component: that's what lets a scheme change them all. But
  for what's the same whatever the scheme: a video's controls (on black), a brand's mark, a course's
  own color. A new token is made from the three (`--base`, `--ink`, `--accent`), not given a value.
- **Things and places** (the model everything is built on):
  - A *thing* is `{type, ...}`: course, folder, file, doc (announcement / assignment / page; post,
    on Ed; recording, on Kaltura; Ed's ids are `ed-<id>`, Gradescope's `gs-<id>`), module, tool, link, search (a smart folder is a search in Favorites),
    note, view (one of a course's views: overview, modules, announcements, ed (what it has on
    Ed), assignments, grades, files, syllabus, pages, recordings, tools = Tools and links, canvas). Same
    fields in config.toml, the API and the app.
  - `post` is a kind, a thread on Ed that isn't an announcement. The `ed` view is where things are
    from (`on_ed` in content.py, `fromEd` in the app: an announcement or post whose id starts `ed-`), not a kind: what's new
    in a view is counted and marked by view (`NEWS_VIEWS`), and an announcement on Ed counts in both.
  - A *place* is a list of entries: a thing, `title` (your name for it there; "" = its own),
    `hidden`. Places: `favorites` (anything), and per course `tabs`, `overview`, `links`, `pins`, which
    hold only the course's things (`Place.holds`, `ofCourse` in the app): its views, documents,
    modules, tools, notes, folders and files in its folder, searches of just it; web links.
  - A course's places have *own* things (its views; in links its tools, syllabus, Canvas):
    hidden, never taken away. The rest were put there, and can be taken away (with Undo).
  - A course's tabs and overview follow the default (app.toml) until arranged: then what's
    stored has own things in it. `Place.arranged/settle/added` in places.py; the app sends
    whole lists (`PUT /favorites`, `PUT /courses/<id>/layout/<place>`), the backend settles them.
  - *Pinned* is to the top of the lists a thing is in (`pins`: announcements, assignments, Ed, pages,
    recordings, grades, modules, a folder's files). A list that has them says so to `useThing`
    (`list`: Pin to top in the menu), orders itself with `pinnedFirst` and marks them (`PinMark`); what's
    searched for stays best first. The window has every course's (`GET /pins`: All files shows them too).
  - In the app: `open(thing)` opens anything where it opens; `ways(thing)` is what its menu
    offers; each place renders a thing its own way (a tab shows it, a card sums it up).
  - Old config formats (`[[pinned]]`, which Favorites was, `type` or not; `tab_items`, `cards`, `hidden_links`, app.toml's
    `tab_order`...) are read by `old_*` in things.py and rewritten once, when the server starts (migrations.py: `update`).
    (`[folder_names]` also moves folders, so it's undone where anything starts, the command line
    and `canvas mcp` too: `migrate_folder_names`.)
- **Dragging uses pointer events, not HTML5 drag and drop:**
  - `lib/drag.ts` (`trackDrag`): threshold, the copy that follows the pointer, auto-scroll, the
    swallowed click.
  - `lib/reorder.tsx` (`useReorder`): rows, columns, cards. Options: `thing` (what an item is,
    to drop in another place), `zone` (its own place), `remove` (dragged off the list: take it
    away).
  - `lib/dropZones.ts` (`useDropZone`): places that take drops. The innermost under the pointer
    takes it; places inside one another don't take each other's items.
  - `useThing()(entry)` (components/Things.tsx) makes anything on screen draggable to a place,
    with `ways` + `placeItems` (Add to favorites, Add to overview) in its right-click menu.
  - `lib/dragOut.ts` (trackDrag's `out`): files, folders and courses dragged past the window's
    edge become the system's drag (Finder, the desktop, other apps); back over the window, a
    place can still take them.
- **Where settings live:**
  - `<sync folder>/.canvas/config.toml`: sync rules, and app things tied to courses:
    - `[[favorites]]`: Favorites, entries of any thing.
    - `[course_layouts.<id>]`: `tabs`, `overview`, `links`, `pins`, each a list of entries (the
      course's own things leave out `course`).
    - `[course_titles]` (by course id), `[term_titles]` (by the term's name on Canvas),
      `[folder_titles]` (by the folder's path): what the app calls them; on disk they keep their
      names. Paths come only from Canvas and the layout: a file moved or renamed in Finder counts
      as deleted. (`migrate_folder_names`: folders older versions renamed on disk go back.)
    - `[course_icons]`, `[sidebar]` order, hidden courses.
    - `[ed.courses]`: each course's Ed course (0: none, as chosen).
    - `[gradescope.courses]`: each course's course on Gradescope (0: none).
    - `[assistant]` `withheld`: what AI apps aren't shown (access.py), a list of things; `shared`:
      the hidden courses they're shown all the same. (Rows that say more than a thing are another
      version's: not read, and left as they are.) `folder`: true when they're told where the sync
      folder is (`Scope.folder`; `list_courses`' `sync_root`). Off unless turned on: anything new
      that would say an absolute path asks it.
  - Notes typed on an overview: `<sync folder>/.canvas/notes/<course>/<id>.md`.
  - `~/.config/canvas-sync/app.toml`: app prefs (language, `appearance` and `color_scheme`, auto
    sync, the default `tabs` and `overview`: views of no course). Tests must never touch the real
    one (conftest.py points `CANVAS_SYNC_HOME` elsewhere).
  - The Canvas token is in the keychain; so is the sign-in to Ed (`edstem-session:<region>`), its region
    in `~/.config/canvas-sync/config.toml` (with whose Canvas account it is: `user_id`).

## Checking the app's UI

The tools are in `.claude/ui-test/`. On macOS, build them once with `.claude/ui-test/build.sh`.

- `idle.sh [seconds]`: the user may be at the Mac, and their clicks mix with yours.
  - Drive the UI only after 3 idle minutes; wait for that in the background.
  - Between steps, check that `canvas-desktop` is still in front, and stop if it isn't. (Your
    own clicks reset the idle time.)
- `front.sh`: brings the app forward and waits until the window has settled (Stage Manager).
- `shot.sh out.png`, then `python3 halve.py out.png small.png [x y w h]`: screenshots are 2x,
  halved they're in window points.
- `bin/mouse click|rclick|dclick|move|scroll|drag|press|dragto|release ...`: input in window
  points. Use `press`/`dragto`/`release` to screenshot mid-drag.

On Windows, drive the page itself instead of the mouse, over WebView2's remote debugging:

- Start the app with it: `WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS=--remote-debugging-port=9222
  npm run tauri dev` (in the background; it ends with your session, so tell the user to start
  theirs again afterwards).
- `node .claude/ui-test/cdp.mjs "<js>" [seconds]`: runs JS in the main window (click with
  `.click()`, read with `innerText`), and prints the console errors and exceptions that follow.
  That's how a blank window turns into a stack trace. (It also replays what was logged before.)
- `powershell -File .claude/ui-test/win.ps1 shot out.png`: the window as drawn, even behind
  others; `win.ps1 idle`: seconds since the user's last input. It doesn't take the mouse, but
  still wait for 3 idle minutes: the user sees the app change.
- WebView2 is Chromium: what works in WebKit on the Mac may not (`scrollIntoView` returns a
  promise, so an effect written `() => el.scrollIntoView()` crashes React).

Rules, learned the hard way:

- **Back up first.** `~/Desktop/Canvas` is the user's real sync folder (`root` in
  `~/.config/canvas-sync/config.toml` says). Copy
  `~/Desktop/Canvas/.canvas/config.toml` and `~/.config/canvas-sync/app.toml` aside before
  testing. Afterwards restore them, delete leftovers (test notes), and restart the app so the UI
  matches.
- **Look before clicking a menu item.** Screenshot after a menu opens and click from that
  (menus differ by context; a mis-click once deleted a card).
- **Wait a second after a screenshot before clicking.** For about a second after a capture,
  macOS's screenshot process takes clicks, and the app never sees them. (This once looked like
  a broken Undo button.)
- **Let the sidebar settle.** Its sync status changes height while syncing, which shifts
  everything below it.
- **Don't type Latin text with synthetic keystrokes.** The Chinese input method garbles it.
  Paste instead: save the clipboard (`pbpaste`), `pbcopy` the text, ⌘V with `osascript -e 'tell
  application "System Events" to keystroke "v" using command down'`, restore it after. Keys
  (`key code 36` enter, `53` esc, ⌘⇧Space for the search window) are fine.
- **The search window is a window of its own.** `shot.sh` and `bin/mouse` work on the main one;
  capture it with `screencapture -x -o -l <id>` (its id: `bin/winid canvas-desktop`, "Canvas
  Search"). Opening things from search records them in state.db (`opened`, `picks`): clear what
  testing added.
- **Ask before any Canvas calls of your own** (API scripts, opening tools). The app's own
  syncing is fine.
- **Leave the user's own customizations alone.** An odd setting the user made isn't a test
  leftover.
- **Give the screen back.** Before `front.sh`, note what's in front (`idle.sh` says: VS Code, the
  terminal). When you're done in the app, bring that forward again: `osascript -e 'tell
  application "System Events" to set frontmost of process "Code" to true'`.
- **Check the screen before driving it.** After a while idle the Mac shows its screen saver, or
  locks: window captures come back black. `CGSSessionScreenIsLocked` (Quartz's
  `CGSessionCopyCurrentDictionary()`) tells which: locked, stop (keystrokes would go to the
  password field); not locked, moving the mouse a pixel wakes the screen.
