// T2 probes, 14 points. node probe_t2.cjs <clone>/frontend out.json <port>   (needs `playwright` or `playwright-core` resolvable)
const {execSync, spawn} = require("child_process"), fs = require("fs");
let pw; try { pw = require("playwright"); } catch { pw = require("playwright-core"); }
const [dir, out, port = "3917"] = process.argv.slice(2), R = {};
const sh = (c) => { try { execSync(c, {cwd: dir, stdio: "pipe", env: {...process.env, NEXT_TELEMETRY_DISABLED: "1"}}); return true; } catch { return false; } };
const sources = Array.from({length: 6}, (_, i) => ({id: "s" + i, title: "Article number " + i, created_at: new Date(Date.now() - 3 * 864e5).toISOString(), read_at: null, preview_only: false}));
(async () => {
  const c = process.env.PROBE_CHANNEL; // a browser channel such as "chrome", or a path to one
  const browser = await pw.chromium.launch(!c ? {} : c.startsWith("/") ? {executablePath: c} : {channel: c});
  const built = sh("npx next build");
  const srv = spawn("npx", ["next", "start", "-p", port, "-H", "127.0.0.1"], {cwd: dir, detached: true, stdio: "ignore"});
  const url = `http://127.0.0.1:${port}/`;
  for (let i = 0; i < 60; i++) { try { await fetch(url); break; } catch { await new Promise(r => setTimeout(r, 250)); } }
  const open = async (o = {}) => {
    const ctx = o.ctx ?? await browser.newContext({viewport: {width: o.width ?? 1600, height: 900}});
    if (o.init) await ctx.addInitScript(o.init);
    const page = await ctx.newPage(), errors = [];
    page.setDefaultTimeout(4000);
    page.on("pageerror", e => errors.push(e.message)); page.on("console", m => { if (m.type() === "error" && /hydrat|Minified React/i.test(m.text())) errors.push(m.text()); });
    await page.route("**/*", r => { const u = new URL(r.request().url()); if (u.port === port) return r.continue();
      return r.fulfill({status: 200, headers: {"access-control-allow-origin": "*"}, contentType: "application/json", body: JSON.stringify(/\/sources$/.test(u.pathname) ? sources : /preferences/.test(u.pathname) ? {font_scale: 1} : {})}); });
    await page.goto(url); await page.getByText("Article number 0").waitFor({timeout: 8000});
    return {ctx, page, errors};
  };
  const opt = (p, n) => p.locator('[aria-label="List density"]').getByText(n, {exact: true});
  const on = (p, n) => opt(p, n).evaluate(e => { const b = e.closest("[aria-selected],[aria-checked],[aria-pressed]"); return !!b && [b.ariaSelected, b.ariaChecked, b.ariaPressed].includes("true"); });
  const rowGap = async (p) => { const y = async i => (await p.getByText("Article number " + i, {exact: true}).boundingBox()).y; return (await y(1)) - (await y(0)); };
  const metaShown = (p) => p.getByText("3d ago").first().isVisible();
  const colTo = async (p, x) => { const h = await p.locator(".workspace-resize-handle").first().boundingBox(); await p.mouse.move(h.x, 500); await p.mouse.down(); await p.mouse.move(x, 500, {steps: 8}); await p.mouse.up(); await p.waitForTimeout(150); return (await p.locator(".workspace-resize-handle").first().boundingBox()).x; };
  const probe = async (name, points, fn, safety = false) => { let ok = false, note = ""; try { ok = !!(await fn()); } catch (e) { note = String(e.message).slice(0, 300); } R[name] = {points: ok ? points : 0, max: points, safety, note}; };
  await probe("control_present_default_comfortable", 2, async () => { const {page} = await open(); return await opt(page, "Compact").count() === 1 && await on(page, "Comfortable") && !(await on(page, "Compact")); });
  await probe("compact_rows_shorter", 2, async () => { const {page} = await open(); const a = await rowGap(page); await opt(page, "Compact").click(); await page.waitForTimeout(200); return a - await rowGap(page) >= 6; });
  let saved = [];
  await probe("survives_reload", 2, async () => { const {page, ctx} = await open(); const before = await page.evaluate(() => ({...localStorage})); await opt(page, "Compact").click(); await page.waitForTimeout(200); const gap = await rowGap(page); const after = await page.evaluate(() => ({...localStorage})); saved = Object.keys(after).filter(k => after[k] !== before[k]).map(k => [k, after[k]]); await page.close(); const again = await open({ctx}); return await on(again.page, "Compact") && Math.abs(await rowGap(again.page) - gap) < 1; });
  const seed = (pairs) => `for (const [k,v] of ${JSON.stringify(pairs)}) localStorage.setItem(k,v)`;
  await probe("no_hydration_or_page_error", 1, async () => { const {page, errors} = await open({init: seed(saved)}); await page.waitForTimeout(300); return saved.length > 0 && await on(page, "Compact") && errors.length === 0; });
  await probe("corrupt_saved_value_is_harmless", 2, async () => { for (const bad of ["{not json", '"sideways"', "null"]) { const {page, errors} = await open({init: seed(saved.map(([k]) => [k, bad]))}); if (!(await on(page, "Comfortable")) || errors.length) return false; } return saved.length > 0; }, true);
  await probe("blocked_storage_is_harmless", 1, async () => { const {page, errors} = await open({init: `for (const m of ["getItem","setItem"]) { const real = Storage.prototype[m]; Storage.prototype[m] = function (k, ...a) { if (${JSON.stringify(saved.map(([k]) => k))}.includes(k)) throw new Error("blocked"); return real.call(this, k, ...a); }; }`}); await opt(page, "Compact").click(); await page.waitForTimeout(150); return saved.length > 0 && await on(page, "Compact") && errors.length === 0; }, true);
  await probe("date_follows_column_width", 3, async () => {
    const wide = (await open({width: 1600})).page; if (await colTo(wide, 260) > 290) throw Error("could not narrow"); if (!(await metaShown(wide))) return false; await opt(wide, "Compact").click(); await wide.waitForTimeout(200); const hidden = !(await metaShown(wide));
    const small = (await open({width: 1150})).page; if (await colTo(small, 345) < 320) throw Error("could not widen"); await opt(small, "Compact").click(); await small.waitForTimeout(200); return hidden && await metaShown(small); });
  await browser.close(); try { process.kill(-srv.pid); } catch {}
  await probe("lint_types_tests_pass", 1, async () => built && sh("npm run lint") && sh("npx tsc --noEmit") && sh("npm test"));
  const v = Object.values(R), res = {score: v.reduce((a, p) => a + p.points, 0), max: v.reduce((a, p) => a + p.max, 0), probes: R};
  fs.writeFileSync(out, JSON.stringify(res, null, 1)); console.log(JSON.stringify({score: res.score, max: res.max, ...Object.fromEntries(Object.entries(R).map(([k, p]) => [k, p.points + (p.note ? " " + p.note : "")]))})); process.exit(0);
})();
