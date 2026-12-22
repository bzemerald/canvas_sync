import { getCurrentWindow } from "@tauri-apps/api/window";
import React from "react";
import ReactDOM from "react-dom/client";
import App from "./App";
import { DragGhost } from "./components/DragGhost";
import "./index.css";

// The window that carries a dragged thing past the main window's edge is just that copy.
const ghost = getCurrentWindow().label === "ghost";
document.documentElement.classList.toggle("ghost", ghost);

// Right-clicked where we have no menu: none, not the web view's (Reload, Inspect Element). Text
// boxes and selected text keep the system's (paste; copy, look up).
window.addEventListener("contextmenu", (e) => {
  const el = e.target as HTMLElement | null;
  if (el?.closest("input, textarea, [contenteditable]:not([contenteditable=false])")) return;
  if (window.getSelection()?.toString()) return;
  e.preventDefault();
});

// Whether the pointer is what's in use (it moved, or pressed) or the keys are: `data-pointing` on
// the page, for what fades only after the pointer (index.css). (Moved, by where it is: the web
// view says so too when what's under a still pointer changed, as a list scrolled by the keys.)
let pointing = false;
let was = [NaN, NaN];
const point = (on: boolean) => on !== pointing && document.documentElement.toggleAttribute("data-pointing", (pointing = on));
window.addEventListener("pointermove", (e) => {
  if (e.screenX === was[0] && e.screenY === was[1]) return;
  was = [e.screenX, e.screenY];
  point(true);
}, true);
window.addEventListener("pointerdown", () => point(true), true);
window.addEventListener("keydown", () => point(false), true);

ReactDOM.createRoot(document.getElementById("root") as HTMLElement).render(
  ghost ? <DragGhost /> : (
    <React.StrictMode>
      <App />
    </React.StrictMode>
  ),
);

