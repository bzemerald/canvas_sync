// How ChatGPT's plugin is added there, shown before it's downloaded: the steps in words, and a
// small drawing of ChatGPT's window that goes through them (ours, not a picture of the app).
import { FileArchive, MousePointer2 } from "lucide-react";
import { useEffect, useState } from "react";
import { createPortal } from "react-dom";
import type * as api from "../lib/api";
import { t } from "../lib/i18n";
import type { Assistants } from "./Assistants";
import { Button, Dialog } from "./Dialog";

const EACH = 2000; // ms a step is shown
// Where the pointer is at each step, in the drawing (left, top).
const POINTER = [["13%", "40%"], ["91%", "17%"], ["80%", "49%"], ["50%", "50%"], ["79%", "82%"]] as const;

const lit = "bg-accent text-on-accent";
const move = "transition-all duration-500 ease-out";

/** ChatGPT's window, drawn: its sidebar with Plugins, the page's Add and its menu, then the box
 * the plugin is dropped in. `step`: which of the five it's at. (The words in it are ChatGPT's own.) */
function Drawing({ step }: { step: number }) {
  const bar = "h-1.5 rounded-full bg-line";
  const box = step >= 3; // the upload box is up
  return (
    <div aria-hidden className="relative h-48 overflow-hidden rounded-lg border border-line bg-bg text-[10px] leading-none select-none">
      <div className="absolute inset-y-0 left-0 flex w-[27%] flex-col gap-2 border-r border-line bg-sidebar p-2.5">
        <div className="flex gap-1 pb-1">{[0, 1, 2].map((i) => <span key={i} className="size-1.5 rounded-full bg-line" />)}</div>
        <div className={`${bar} w-3/4`} />
        <div className={`${bar} w-2/3`} />
        <div className={`-mx-1 rounded px-1 py-1 ${move} ${step === 0 ? lit : "bg-selected text-fg"}`}>Plugins</div>
        <div className={`${bar} w-1/2`} />
        <div className={`${bar} mt-2 w-3/5 opacity-60`} />
        <div className={`${bar} w-4/5 opacity-60`} />
      </div>
      <div className="absolute inset-y-0 right-0 left-[27%] p-3">
        <div className="flex items-center justify-between">
          <span className="text-xs font-semibold text-fg">Plugins</span>
          <span className={`rounded-full px-2 py-1 ${move} ${step === 1 || step === 2 ? lit : "bg-chip text-fg"}`}>Add ⌄</span>
        </div>
        <div className="mt-3 h-4 rounded-full border border-line" />
        <div className="mt-3 grid grid-cols-2 gap-x-4 gap-y-3">
          {[0, 1, 2, 3].map((i) => (
            <div key={i} className="flex items-center gap-1.5">
              <span className="size-4 shrink-0 rounded bg-chip" />
              <span className={`${bar} flex-1`} />
            </div>
          ))}
        </div>
        {/* Add's menu */}
        <div className={`absolute top-9 right-3 w-[46%] rounded-md border border-line bg-panel p-1 shadow-lg ${move} ${step === 2 ? "opacity-100" : "pointer-events-none -translate-y-1 opacity-0"}`}>
          <div className="px-1.5 py-1 text-muted">Create plugin</div>
          <div className="px-1.5 py-1 text-muted">Add a marketplace</div>
          <div className={`rounded px-1.5 py-1 ${lit}`}>Upload plugin archive</div>
        </div>
      </div>
      {/* The box the plugin goes in */}
      <div className={`absolute inset-0 flex items-center justify-center bg-black/25 ${move} ${box ? "opacity-100" : "pointer-events-none opacity-0"}`}>
        <div className="w-[70%] rounded-lg border border-line bg-panel p-2.5 shadow-xl">
          <div className="text-xs font-semibold text-fg">New Plugin</div>
          <div className={`mt-2 flex h-14 items-center justify-center rounded-md border border-dashed ${move} ${step === 3 ? "border-accent" : "border-line"}`} />
          <div className="mt-2 flex justify-end gap-1.5">
            <span className="rounded-full border border-line px-2 py-1 text-fg-soft">Cancel</span>
            <span className={`rounded-full px-2 py-1 ${move} ${step === 4 ? lit : "bg-chip text-muted"}`}>Add plugin</span>
          </div>
        </div>
      </div>
      {/* The plugin, dragged in from outside the window */}
      <div className={`absolute flex -translate-x-1/2 -translate-y-1/2 items-center gap-1 rounded border border-line bg-panel px-1.5 py-1 text-fg shadow transition-all duration-1000 ease-out ${box ? "opacity-100" : "opacity-0"}`}
        style={box ? { left: "50%", top: "50%" } : { left: "8%", top: "108%" }}>
        <FileArchive className="size-3 text-accent" />.zip
      </div>
      <MousePointer2 className="absolute size-4 fill-fg text-bg transition-all duration-700 ease-out"
        style={{ left: POINTER[step][0], top: POINTER[step][1] }} />
    </div>
  );
}

/** The steps, one lit at a time in turn (a click on one shows it). */
function useSteps(count: number) {
  const [step, setStep] = useState(0);
  useEffect(() => {
    const next = setTimeout(() => setStep((s) => (s + 1) % count), EACH);
    return () => clearTimeout(next);
  }, [step, count]);
  return [step, setStep] as const;
}

/** Opened by "Get the Plugin": how it's added in ChatGPT, and the button that downloads it.
 * `saved`: where it went, once it's downloaded. */
export function PluginGuide({ app, of, saved, onClose }: { app: api.Assistant; of: Assistants; saved: string | null; onClose: () => void }) {
  const steps = [
    t("In the ChatGPT app, open Plugins, at the top left."),
    t("Click Add, at the top right."),
    t("Choose Upload plugin archive."),
    t("Drag the downloaded plugin in."),
    t("Click Add plugin."),
  ];
  const [step, setStep] = useSteps(steps.length);
  const got = saved !== null;
  return createPortal(
    <Dialog title={t("Add the plugin in ChatGPT")} onClose={onClose} width="max-w-md"
      footer={
        <>
          <Button onClick={onClose}>{got ? t("Close") : t("Cancel")}</Button>
          <Button primary={!got} disabled={of.busy !== null} onClick={() => of.give(app)}>{got ? t("Download Again") : t("Download the Plugin")}</Button>
        </>
      }>
      <p className="pb-3 text-fg-soft">{t("Download the plugin, then add it in the ChatGPT app yourself:")}</p>
      <Drawing step={step} />
      <ol className="space-y-0.5 py-3">
        {steps.map((s, i) => (
          <li key={i}>
            <button onClick={() => setStep(i)} className={`flex w-full items-baseline gap-2 rounded-md px-2 py-1 text-left transition-colors ${i === step ? "bg-chip text-fg" : "text-fg-soft"}`}>
              <span className={`flex size-4 shrink-0 items-center justify-center self-center rounded-full text-[10px] ${i === step ? "bg-accent text-on-accent" : "bg-chip text-muted"}`}>{i + 1}</span>
              {s}
            </button>
          </li>
        ))}
      </ol>
      {of.errors[app.id] && <p className="pb-2 text-danger">{of.errors[app.id]}</p>}
      {saved && <p className="pb-2 text-ok">{saved}</p>}
    </Dialog>,
    document.body,
  );
}
