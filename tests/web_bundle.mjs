// Runs a topic's web.js (as the website does) on the web data files, for some practices, and
// prints the bundle it makes as JSON. Used by tests/test_web_data.py (WebPageTests).
//     node tests/web_bundle.mjs <topic> <code> [<code> ...]
import { readFileSync } from "node:fs";
import vm from "node:vm";

const [topic, ...codes] = process.argv.slice(2);
const root = new URL("..", import.meta.url).pathname;
const read = p => readFileSync(root + p, "utf8");
const ctx = vm.createContext({});
// the bits of the shared and loader scripts web.js uses
vm.runInContext(read("common/dashboard_shared.js") + "\n" + read("common/dashboard_web.js").split("\n(() => {")[0]
  + "\n" + read(`${topic}/dashboards/benchmarking/web.js`) + "\nthis.WEB_TOPIC = WEB_TOPIC;", ctx);
const get = async p => JSON.parse(read(`data/${topic}/web/${p}`));
const N = await get("national.json");
const picks = codes.map(c => N.practices.findIndex(p => p[0] === c));
const B = await ctx.WEB_TOPIC.build(N, picks, get);
process.stdout.write(JSON.stringify(B));
