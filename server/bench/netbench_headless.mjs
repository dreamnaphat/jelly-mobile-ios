// Runs netbench.html's own script in Node (no browser), against a running netbench server.
// Checks the page end-to-end and gives a baseline measured from this Mac.
//
//   NET=mac-loopback       node bench/netbench_headless.mjs bench/netbench.html "$(cat .netbench_token)"
//   NET=mac-via-cloudflare node bench/netbench_headless.mjs bench/netbench.html "$(cat .netbench_token)" https://<tunnel>
import { readFileSync } from "node:fs";

const [, , htmlPath, token, originArg] = process.argv;
const origin = originArg || "http://127.0.0.1:8790";
const o = new URL(origin);
const script = readFileSync(htmlPath, "utf8").match(/<script>([\s\S]*)<\/script>/)[1];

// Just enough DOM for the page script.
const el = () => ({
  textContent: "", innerHTML: "", hidden: true, disabled: false, value: "",
  handlers: {}, addEventListener(t, f) { this.handlers[t] = f; }, appendChild() {}, querySelector: () => el(),
});
const els = {};
globalThis.document = {
  getElementById: (id) => (els[id] ||= el()),
  querySelector: () => ({ value: process.env.NET || "node-test" }),
  createElement: el,
};
globalThis.location = { search: `?k=${token}`, protocol: o.protocol, host: o.host };
const realFetch = fetch;
globalThis.fetch = (u, opts) => realFetch(origin + u, opts);
Object.defineProperty(globalThis, "navigator", { value: { clipboard: { writeText: async () => {} } }, configurable: true });

new Function(script)();
await els.go.handlers.click();
console.log("status:", els.status.textContent);
