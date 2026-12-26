# Changelog

What changed for people using Canvas Sync, by version. Each version's part is its release's notes
on GitHub, and what Check for updates shows. `npm run release` (in `app/`) dates Unreleased as the
new version.

## Unreleased

### Added

- Lecture recordings on Kaltura have a Recordings tab, listed with pictures, lengths and dates, and new ones are marked.
- Recordings play in the app's own player, with speed, quality, captions, full screen and keyboard shortcuts.
- A lecture recorded as two videos plays both together, one inside the other, side by side, or just one.
- A recording's transcript follows as it plays, and can be searched, in it or from the app's search.
- A recording goes on from where you left it, and the list shows how far into it you are.
- Recordings and their transcripts can be downloaded.
- Home, on top of the sidebar, has a search box for everything over this term's courses, and the app opens on it.
- Search boxes suggest things to search for, recordings included.
- Searching in a course's tab marks what's found in what's open, with buttons to go through it.
- The quick search shortcut can be turned off in Settings.
- Pin to top keeps something first in its own list.
- Add to overview, in right-click menus, puts a card for something on its course's overview.
- Settings → Appearance has light and dark themes and six color schemes.
- The sidebar can be resized or put away, and comes out while the pointer is on its button.
- A course's lists can be made wider or narrower by dragging their edge.
- Gradescope can be read when syncing (off until you turn it on, as its terms don't allow apps to read it), for assignments, due dates and scores.
- Setting up offers to read Ed and Gradescope when your courses use them, and to link the AI apps on this computer.
- A link an older version wrote into an AI app's settings file can be removed in Settings.
- You choose which kinds of things and which courses AI apps can read, and hidden courses aren't shared unless you turn them on.
- AI apps can look at images and PDF pages, and see when things are said in a recording.
- After an update the sidebar links to what's new, and the changelog is in Settings → Version.

### Changed

- Pinned, in the sidebar, is now Favorites, with what you had pinned still in it.
- Settings is laid out anew, on one page with a bar at the top to go to each part.
- Ed no longer needs a token: turned on in Settings, it signs in through Canvas.
- AI apps are linked by an extension for Claude or a plugin for ChatGPT, from Settings → AI assistants or `canvas addon`, which also shows whether each is linked.
- AI apps aren't told where your sync folder is unless you turn on Folder location.
- Signing in to Canvas starts with SSO, and finds your school's Canvas from a page about it.
- Signing in as someone else turns Ed and Gradescope off and removes what came from them.
- Courses, folders and Ed open faster, and no longer wait for something slow on the network.

### Fixed

- An expired sign-in is noticed as the app opens, and renewed by itself when it can be.
- A course that hides its list of pages has the pages it links to synced all the same.
- A problem with Ed, Gradescope or recordings no longer fails the whole sync, nor does a link to a deleted file bring up a warning.
- AI apps can list the sync folder again when a term's folder was deleted from it.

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
