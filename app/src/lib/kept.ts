// Something the backend keeps, changed from here: a change shows at once and is sent in its turn,
// one at a time, in the order made. Each is made from what the backend last said (not from what
// was on screen when it was asked for), so an answer never undoes a later change, and one that
// fails takes back only itself.

export interface Kept<S> {
  /** As it is to show: what the backend last said, with the changes still to be kept (null: not loaded). */
  shown(): S | null;
  /** What the backend says now (loaded, or loaded again): changes still waiting stay on top of it. */
  said(state: S): void;
  /** `change`, at once; `send` gets what it comes to when its turn comes, and answers with what's
   * kept. Failing, the change is taken back and `failed` told. */
  change(change: (state: S) => S, send: (to: S) => Promise<S>, failed: (error: Error) => void): void;
}

/** `onChange`: what's shown may be different now. `before`: what to show until the backend has
 * said (as it was last time); nothing changes until then, since it may not be so any more. */
export function kept<S>(onChange: () => void, before: S | null = null): Kept<S> {
  let server: S | null = null;
  const waiting: ((state: S) => S)[] = [];
  let turn: Promise<void> = Promise.resolve();
  return {
    shown: () => (server === null ? before : waiting.reduce<S>((s, change) => change(s), server)),
    said(state) {
      server = state;
      onChange();
    },
    change(change, send, failed) {
      if (server === null) return;
      waiting.push(change);
      onChange();
      turn = turn.then(async () => {
        try {
          server = await send(change(server!));
        } catch (e) {
          failed(e as Error);
        }
        waiting.splice(waiting.indexOf(change), 1);
        onChange();
      });
    },
  };
}
