# Changelog

What changed for people using Canvas Sync, by version. Each version's part is its release's notes
on GitHub, and what Check for updates shows. `npm run release` (in `app/`) dates Unreleased as the
new version.

## Unreleased

- Settings is laid out anew: a bar at the top goes to each part, settings read left to right
  (what it's called, then its choices, all in sight), parts are divided by a line. How often to sync and the language are choices laid side by side, and what AI
  apps can read (each sort of thing, each course) is on the page, not in dialogs. "Sync when the
  app opens" is "Sync when the app starts": it's when the app is launched, not when its window
  comes back.
- Recordings start playing sooner: a course's Kaltura stays signed in to between recordings (each used
  to sign in again), the pointer resting on a recording in the list gets it ready, one opened lately
  opens at once, and its video no longer waits for its captions or its second video.
- Recordings are streamed: both videos start within a few seconds, going anywhere in them takes a
  second or two, and their quality follows the network (Automatic, in the quality menu) or is the one
  you choose. What can't be streamed plays as before.
- A new recording is marked as new until you open it, and counted in Recordings, the course and the sidebar.
- Recordings are listed with a picture of each, from partway into the lecture (of its second video when
  the first had no signal), how long it is, and its date.
- A recording whose first video had no signal all through opens with its second as the large one.
- A recording goes on from where you left it (or Start over), and its picture in the list shows how far
  into it you are, or that you've watched it to the end.
- Settings opens whole: its parts no longer come in one by one, moving the rest.
- Settings stops at its top and bottom when scrolled, and doesn't bounce past them.
- Settings' parts are Account, Sync, Search, Gradescope, Ed Discussion, AI assistants, Appearance,
  General. A setting that couldn't be saved says so beside it.
- Settings says how you're signed in to Canvas: with SSO, or with an access token.
- Signing in to Canvas starts on the sign-in page (SSO), now the first of the two ways; an access
  token is the other.
- AI apps are linked by what you install in them yourself: Settings → AI assistants gives you an
  extension for Claude (it opens in Claude, which asks before installing) or a plugin for ChatGPT
  (a dialog shows how it's added there, in words and a small animation, and downloads it), and no longer writes to
  their settings files.
- What's installed in an AI app starts the Canvas Sync you last opened, wherever it is: moving or
  reinstalling the app doesn't break the link.
- A link an older version wrote into an AI app's settings file can be removed in Settings.
- Settings says whether each AI app is linked: linked now (and when it last asked for something),
  linked to another copy of Canvas Sync, or when it last was. It knows from Canvas Sync's own
  side, when the AI app starts it: nothing of the AI app's is read, and what was asked isn't kept.
- Settings → AI assistants → Permissions chooses what AI apps can read: an icon each for files,
  announcements, assignments, pages, the syllabus, modules, Ed, recordings and grades, ringed when
  shared and struck through when not; a click turns it. The same for every AI app, from its next
  question.
- AI apps aren't told where your sync folder is on the computer (a path with your user name in it)
  unless you turn on Folder location, the last of Permissions. Without it they read everything as
  before; only apps that open files themselves (Claude Code, say) need it.
- AI apps reading a recording's transcript see when each paragraph is said, so they can tell you where
  in the lecture something is.
- AI apps can look at a synced image, or a PDF's pages, as pictures (`view`): scans, handwritten
  notes and figures that have no text to read. It needs no path of your computer's, and gives
  only what's shared. Pictures inside an announcement, assignment, page or Ed post too: what an
  AI app reads says where each is, and it can look at the ones already on this computer (synced
  files, and pictures the app has shown); nothing is fetched for it.
- Courses to share, below it, keeps a whole course from AI apps: each course is its sidebar icon,
  ringed or struck through the same way.
- Hidden courses (and ones not synced any more) aren't shared with AI apps unless you turn them
  on under Courses to share → Hidden courses, which says how many are.
- Setting up asks whether to read Ed and Gradescope too, when a course you chose to sync has one in
  its menu (it says which courses; Ed starts on, Gradescope off). It can be skipped, and changed
  later in Settings.
- Setting up for the first time ends by offering to link the AI apps found on this computer (it
  can be skipped, and done later in Settings), and then asks what they can read.
- `canvas addon claude` and `canvas addon chatgpt` write those files from the command line.
- The sidebar can be put away, with the button beside the window's controls: the page takes its
  room, and the toolbar the whole top of the window.
- Put away, the sidebar comes out over the page while the pointer is on its button, and goes back
  when the pointer leaves it (a click on the button still keeps it out). Its button has a dot
  when a sync failed, you're signed out, or there's an update.
- Back and forward are beside the sidebar's button, and the page's name starts the toolbar.
- What the pointer lights up goes out with a very short fade when the pointer leaves (and comes
  on at once, as before).
- A course's page no longer says Loading… while something slow is on its way from the network (a
  recording's video, an Ed thread's replies, an image on another site): what's on this computer
  opens at once, whatever else is being waited for.
- A course's lists (announcements, Ed, recordings...) can be made wider or narrower by dragging
  their edge (double-click: as they were).
- A course's Ed opens faster and its edges drag smoothly however many threads it has.
- The sidebar's edge can be dragged to make it wider or narrower (double-click: as it was);
  dragged well past its narrowest, it's put away, and it can be dragged back out from the window's
  left edge.
- Lecture recordings on Kaltura (a course's Media Gallery) are in the app:
  a Recordings tab, where a recording plays beside its transcript (a paragraph's time plays from
  there), and what's said in lectures is found by search.
- A lecture recorded as two videos (the room and the screen) plays both together: one inside the
  other, as it opens (click the small one to swap them, drag it to move it), side by side (a
  button between them swaps their sides), or only one; under the pointer a video has buttons to
  enlarge it and to close it; the videos grow and shrink to where they go (one that's closed,
  into the layout button, and back out of it), and so does the player going into and out of
  full screen.
- Recordings have the app's own player: full screen, speed, and keys (Space, ← → for 5 seconds,
  J L for 10, ↑ ↓ and M for the volume, < > for speed, S for the layout, X to swap two videos,
  F for full screen; the seek bar, the volume and the menus work from the keyboard too),
  menus for the speed, the layout and the quality (360p to 1080p, for both videos), and
  captions over the video (C). Pointing at the seek bar shows the time there, a picture of
  each video shown as it is then, and (with captions on) what's said then. A recording shows its picture until its video is there.
- While a recording plays, its transcript follows: the paragraph being said comes up under the video.
- Closing the window pauses a recording that's playing.
- A recording's transcript can be searched: what's typed is marked in it, with a way through what's found.
- Searching a course's tab in its search box marks what's found in what's open, with the way through
  them at the window's bottom right (↩ in the box: the next; its ×: clear the search).
- A recording's transcript can be downloaded, as plain text or as an SRT file with its times.
- A recording's video can be downloaded, at the quality chosen (each with its size): both videos
  when they're side by side, else the main one. It goes on when you leave the recording, and
  coming back shows how far it's got.
- Before downloading a recording or its transcript, a word that whether you may, and what for, is
  for your course's policy to say; you can ask not to be told again for that course.
- The quick search shortcut can be turned off, with a switch beside it in Settings: the keys are
  left to other apps, and kept for when it's turned on again.
- The changelog is in the app: Settings → Version → Changelog.
- After an update, the sidebar says so where it offered the update; click it for what's new.
- An expired sign-in or token is found as the app opens, not at the next sync: a browser sign-in
  is renewed quietly if it can be, and otherwise the sidebar's top says so (click to sign in).
- Signing in checks your school's address first: a page about Canvas (canvas.it.umich.edu, say)
  is swapped for the Canvas it links to, instead of a sign-in window that says "Access Denied".
  An address that answers with a sign-in page of its own is taken as typed: signing in tells.
- Settings → Appearance: a theme (light, dark, or the same as the system) and a color scheme for
  the whole app (Classic, Graphite, Ocean, Mint, Clay, Iris). Every window changes as you choose,
  the search window too. A scheme is a few colors that all the others are made from, so everything
  follows it: the sidebar, what's selected, buttons, badges, the pages you read.
- Ed needs no token any more. Settings has "Enable Ed Discussion": turned on, it signs in to Ed
  through Canvas (a course whose menu has Ed Discussion), with either way of signing in to Canvas,
  syncs at once, and stays signed in. Connected with a token before, it's on, and signs in anew.
  Turned off, what came from Ed goes. The part is called Ed Discussion.
- Signing in as someone else turns Ed and Gradescope off and removes what came from them (signing
  in again as yourself keeps them), and signing out forgets the sign-in to Ed.
- A problem with Ed, Gradescope or recordings no longer fails the whole sync.
- Settings shows whose Canvas account this is as a card: a border, and a fill a shade off the page.
- In Settings, other sites and apps have their icons before their names: Canvas, Ed, Gradescope,
  Claude, ChatGPT (and where AI apps are linked while setting up).
- Settings no longer scrolls sideways (a scrollbar along its bottom, with scrollbars always shown).
- Settings → Gradescope can read Gradescope when syncing (off until you turn it on): each
  course's assignments there show up in the course, tagged Gradescope, with what they got or whether they're handed in, and when they're due, in
  Assignments, Grades and search. Gradescope's terms don't allow apps to read it, so it's asked
  no more than you would ask: one sign-in a sync, a page at a time, and it's left alone for hours
  if it objects. Read-only. `canvas gradescope` (the command line) shows the same, read on the spot
  (only with Gradescope turned on, and not while it's left alone).
  A course whose menu doesn't open Gradescope can be read too: Settings lists your courses on
  Gradescope, and you select which course of yours each is. Work that's on Gradescope with its
  grade on Canvas under the same name (or nearly: "Midterm 1" and "MT1") is one assignment:
  Canvas's, with Gradescope's due date and whether it's handed in, and Canvas's grade once it has one.
  Opening an assignment that's on Gradescope shows how it was graded there: when it was handed
  in, each question's score, and what points were given or taken for (its page is read when you
  open it, once, and again only after its score changes or a day has passed). AI apps are given
  what's read of Gradescope as assignments and grades, under the permissions those have.
- Turning Gradescope on in Settings syncs at once, with "Syncing…" beside the switch, which is
  dimmed while a sync runs (it can't be changed then).
- Everything in the app answers a little sooner: its settings are read again only when they've changed.
- AI apps can list the sync folder again when a term's folder was deleted from it.
- AI apps' searches are answered sooner when some courses aren't shared with them.
- Opening many folders at once, and what's loaded again after a sync, takes a fraction of the time it did.
- Offline, a recording says it can't be played within 15 seconds, however many were opened before it.
- Home, on top of the sidebar: a search box for everything in the middle of the page, over this term's courses.
  The app opens on it.
- Home and a course's new tab suggest something to search for in their box, as the search window does.
- What search suggests includes a course's recordings, and no longer takes a section (LEC 001) for lecture 1.
- Pinned, in the sidebar, is called Favorites now: Add to favorites puts something there. What you had pinned is in it.
- Favorites, when there's nothing in it, says just “Drag anything here”.
- Pin to top keeps something first in its own list: an announcement, an assignment, a page, a recording,
  a post on Ed, a module, a grade, or a file or folder in its folder.
- Add to overview, in the menu of whatever a course's overview can have a card for, puts it there.
- A course that hides its list of pages has them synced all the same: its front page, and the pages
  that it, announcements, assignments and other pages link to, with the files on them.
- A link to a file that's gone from Canvas no longer has every sync say some things couldn't be read.

## 0.4.0 — 2026-11-15

- Copy files and folders with ⌘C (Ctrl+C on Windows), or Copy in their right-click menu, to paste
  them in Finder or Explorer, or attach them in a chat.
- Right-click menus on macOS are the system's own.
- Right-click the course's name at the top for the course's menu.
- Right-clicking where there's no menu shows nothing, instead of Reload.
- A change to config.toml or the app's preferences is written whole or not at all: a crash or a
  full disk part way leaves the old file.
- `canvas pull` keeps a browser sign-in that Canvas renewed, as the app does, so it stays signed in
  longer.
- Windows: one installer (-setup.exe), not two, so Canvas Sync can't be installed twice.

## 0.3.0 — 2026-11-10

- Sign in with a browser, for schools that don't allow access tokens.
- Signing in goes a step at a time, with a way back, and asks where to keep the sync folder.
- When a sign-in expires, sign in again from the sidebar; what failed syncs again.
- Switching account or school signs out first, then starts over.
- The sign-in and course pages show the version, and can check for updates.
- Sync problems are said plainly in the sidebar.
- A sync folder that goes missing while the app runs is asked about right away.
- Clicking outside a dialog no longer closes it.
