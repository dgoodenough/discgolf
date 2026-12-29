/* The few browser globals docs/js reads while its modules load, so they can be
   imported into Node. Nothing here draws: what needs a page is in site.test.mjs. */
const listeners = {};
const nothing = () => {};
globalThis.self = globalThis;
globalThis.location = { hash: "", pathname: "/", search: "", href: "http://site.test/" };
globalThis.history = {
  pushState: (_, __, url) => { location.hash = url.includes("#") ? url.slice(url.indexOf("#")) : ""; },
  replaceState: (_, __, url) => { location.hash = url.includes("#") ? url.slice(url.indexOf("#")) : ""; },
};
globalThis.document = { addEventListener: nothing, querySelector: () => null, querySelectorAll: () => [] };
globalThis.addEventListener = (type, fn) => { (listeners[type] ||= []).push(fn); };
globalThis.dispatchEvent = (ev) => { (listeners[ev.type] || []).forEach((fn) => fn(ev)); return true; };
