// hls.js without what recordings' streams don't have (captions of its own, other languages): it comes without types.
declare module "hls.js/light" {
  export { default } from "hls.js";
}
