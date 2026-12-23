// What a file can be called, on any system.

/** A name without what a file's can't have (on Windows: / \ : * ? " < > | and control
 * characters; a space or a dot at its end), each put as "-". */
export const fileNameOf = (name: string) =>
  // eslint-disable-next-line no-control-regex
  name.replace(/[/\\:*?"<>|\x00-\x1f]/g, "-").replace(/[. ]+$/, "").trim() || "-";
