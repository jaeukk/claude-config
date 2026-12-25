// Render only temporary local pages. Playwright and the browser are build-time dependencies.
const fs = require("node:fs");
const path = require("node:path");
const { createHash } = require("node:crypto");
const { pathToFileURL } = require("node:url");
const options = JSON.parse(fs.readFileSync(0, "utf8"));
const { chromium } = require(options.core);
const save = name => path.join(options.dir, name);
const failures = [];

async function open(browser, file, width, dark = false, audit = true) {
  const url = pathToFileURL(file).href;
  const page = await browser.newPage({
    viewport: { width, height: 844 }, deviceScaleFactor: 2,
    colorScheme: dark ? "dark" : "light", reducedMotion: "reduce",
    offline: true, serviceWorkers: "block", acceptDownloads: false
  });
  await page.route("**/*", route => {
    const dest = route.request().url();
    if (dest.split("#")[0] === url || dest.startsWith("data:")) return route.continue();
    failures.push("attempted resource load outside the report");
    return route.abort();
  });
  page.on("console", m => {
    if (m.type() === "error") failures.push(m.text().slice(0, 180));
  });
  page.on("pageerror", e => failures.push(e.message.slice(0, 180)));
  page.on("requestfailed", () => failures.push("a resource failed to load"));
  await page.goto(url + (audit ? "#audit" : ""), { waitUntil: "load" });
  if (audit) {
    await page.waitForFunction(() => document.body.dataset.audit, null, { timeout: 15000 });
    const issues = await page.evaluate(() => JSON.parse(document.body.dataset.audit).problems);
    failures.push(...issues.map(m => width + "px " + m.slice(0, 180)));
  }
  await page.evaluate(() => Promise.all(Array.from(document.images, img => img.decode())));
  return page;
}

function validate() {
  if (failures.length) throw new Error([...new Set(failures)].slice(0, 10).join("\n"));
}

// Executed in each document at its actual screen width before print transformations.
function metrics() {
  const size = e => parseFloat(getComputedStyle(e).fontSize);
  const visible = e => e.getClientRects().length && !e.closest("[hidden]");
  const elements = q => [...document.querySelectorAll(q)].filter(visible);
  const secondary = elements(".src,.meta,.eyebrow,figcaption,.kicker,.label,summary,.cite,caption,.controls");
  const buttons = elements("button,input:not([type=hidden]),select,summary,.toc a");
  const plots = [...document.querySelectorAll("main div.plot, main div.chart")]
    .filter(e => !e.parentElement.closest(".js-plotly-plot"));
  if (plots.some(e => !e.querySelector(".main-svg") || !e.data?.length))
    throw new Error("missing plot or trace");
  if (document.querySelector("mjx-merror, [data-mjx-error], mjx-container [data-mml-node=merror]"))
    throw new Error("unresolved math");
  const stats = {
    width: innerWidth, overflow: document.documentElement.scrollWidth - innerWidth,
    body: size(document.body), secondary: Math.min(100, ...secondary.map(size)),
    target: Math.min(100, ...buttons.flatMap(e => [e.offsetWidth, e.offsetHeight])),
    controls: buttons.length, plots: plots.length,
    math: document.querySelectorAll("main mjx-container > svg").length,
    figures: document.querySelectorAll("main figure").length
  };
  if (stats.overflow > 0 || (innerWidth === 390 &&
      (stats.body < 16 || stats.secondary < 12 || stats.target < 44)))
    throw new Error("screen check failed " + JSON.stringify(stats));
  return stats;
}

async function captureFigure(page) {
  const figure = page.locator("main figure").nth(options.figure - 1);
  if (!await figure.count()) throw new Error("figure index out of range");
  await figure.evaluate(el => {
    el.hidden = false;
    for (let node = el.parentElement; node; node = node.parentElement)
      if (node.tagName === "DETAILS") node.open = true;
  });
  await figure.evaluate(async root => {
    for (const plot of root.querySelectorAll(".js-plotly-plot")) await Plotly.Plots.resize(plot);
  });
  return figure.screenshot({ animations: "disabled", scale: "css" });
}

async function compare(browser, images) {
  const label = options.figure ? "Figure " + options.figure : "Visual comparison";
  const css = [
    "*{box-sizing:border-box}body{margin:0;background:#f1f4f7;color:#172736;font:16px/1.45 system-ui}",
    "main{max-width:1420px;margin:auto;padding:clamp(14px,3vw,34px)}",
    "h1{font-size:clamp(22px,3vw,30px);letter-spacing:-.03em;margin:0 0 6px}",
    "p{margin:0 0 18px;color:#43586a}section{display:grid;gap:16px;grid-template-columns:1fr 1fr}",
    "figure{margin:0;background:white;min-width:0;border:1px solid #d6dee6;border-radius:12px;overflow:hidden;padding:0 12px 12px}",
    "figcaption{margin:0 -12px 12px;padding:12px 18px;font-weight:650;background:#e5ebf1}",
    "figure+figure figcaption{background:#d8efe8;color:#0d574d}img{display:block;max-width:100%;height:auto;margin:auto}",
    "figcaption{display:flex;align-items:center;gap:8px;flex-wrap:wrap;justify-content:space-between}small{font:12px monospace}",
    "@media(max-width:640px){section{grid-template-columns:1fr}}"
  ].join("");
  const markup = images.map((src, i) => {
    const bytes = Buffer.from(src.split(",")[1], "base64");
    const digest = createHash("sha256").update(bytes).digest("hex");
    const label = options.figure ? "Preview" : options.dates[i] + " UTC";
    return '<figure><figcaption>' + (i ? "After" : "Before") + '<small title="' + digest + '">' +
      label + ' · SHA-256 ' + digest.slice(0, 10) + '</small></figcaption><img alt="' +
      (i ? "New version" : "Prior version") + '" src="' + src + '"></figure>';
  }).join("");
  const html = '<!doctype html><html lang="en"><meta charset="utf-8">' +
    '<meta name="viewport" content="width=device-width,initial-scale=1">' +
    '<title>' + label + '</title><style>' + css + '</style><main><h1>' + label +
    '</h1><p>CHECK_RESULT</p><section>' + markup + '</section></main></html>';
  const file = save("comparison.html");
  fs.writeFileSync(file, html);
  const page = await open(browser, file, 1380, false, false);
  const identical = await page.evaluate(() => {
    const [a, b] = document.images;
    if (a.naturalWidth !== b.naturalWidth || a.naturalHeight !== b.naturalHeight) return false;
    if (a.naturalWidth * a.naturalHeight > 24000000) throw new Error("image too large for comparison");
    const canvas = document.createElement("canvas");
    canvas.width = a.naturalWidth;
    canvas.height = a.naturalHeight;
    const ctx = canvas.getContext("2d", { willReadFrequently: true });
    function pixels(img) {
      ctx.clearRect(0, 0, canvas.width, canvas.height);
      ctx.drawImage(img, 0, 0);
      return ctx.getImageData(0, 0, canvas.width, canvas.height).data;
    }
    const first = pixels(a), second = pixels(b);
    return first.every((v, i) => v === second[i]);
  });
  const result = (identical ? "No visible change. The rendered pixels match." : "The rendered images differ.") +
    (options.figure ? " Both views show the initial settings." : "");
  fs.writeFileSync(file, html.replace("CHECK_RESULT", result));
  await page.locator("p").evaluate((p, v) => { p.textContent = v; }, result);
  await page.locator("main").screenshot({ path: save("comparison.png"), scale: "css" });
  const phone = await open(browser, file, 390, false, false);
  if (!await phone.evaluate(() => document.documentElement.scrollWidth <= innerWidth &&
      document.images[0].getBoundingClientRect().bottom <= document.images[1].getBoundingClientRect().top))
    throw new Error("comparison does not stack on a phone");
  return result;
}

// Keep print-ready graphics at high resolution while leaving prose, links and math selectable.
async function printReport(page) {
  await page.emulateMedia({ media: "print", colorScheme: "light" });
  await page.evaluate(async () => {
    dispatchEvent(new Event("beforeprint"));
    document.querySelectorAll(".controls").forEach(box => {
      const state = document.createElement("div");
      state.className = "static-state";
      const settings = Array.from(box.querySelectorAll("label,.computed,button[aria-pressed=true]"),
        item => Array.from(item.childNodes, node => node.textContent.trim()).filter(Boolean).join(" ")).filter(Boolean);
      state.textContent = "Initial settings" + (settings.length ? " · " + settings.join(" · ") : "");
      box.after(state);
    });
    for (const m of document.querySelectorAll('mjx-container[display="true"] > svg')) {
      if (m.clientWidth > m.parentElement.clientWidth) {
        m.style.width = "100%";
        m.style.height = "auto";
      }
    }
    for (const plot of document.querySelectorAll(".js-plotly-plot"))
      await Plotly.Plots.resize(plot);
    await document.fonts.ready;
  });
  const text = await page.evaluate(() => {
    const copy = document.querySelector("main").cloneNode(true);
    copy.querySelectorAll("script,style,svg,.js-plotly-plot,mjx-container,.controls,.tabs,.static-state").forEach(n => n.remove());
    copy.style.cssText = "position:absolute;left:-2000px;width:390px";
    document.body.append(copy);
    const expected = copy.innerText;
    copy.remove();
    return expected;
  });
  const graphics = await page.locator(
    "main :is(.js-plotly-plot,img,figure svg,figure canvas):not(.js-plotly-plot *,svg *,mjx-container *)"
  ).elementHandles();
  const images = [];
  for (const el of graphics) {
    if (!await el.isVisible()) throw new Error("hidden graphic after expanding all panels");
    const data = await el.screenshot({ animations: "disabled" });
    images.push(await el.evaluate(async (old, src) => {
      const img = new Image();
      img.className = "print-graphic";
      if (old.classList.contains("chart")) img.dataset.chart = "true";
      img.alt = old.getAttribute("aria-label") || old.getAttribute("alt") || "Figure";
      img.src = src;
      await img.decode();
      old.replaceWith(img);
      return [img.naturalWidth, img.naturalHeight];
    }, "data:image/png;base64," + data.toString("base64")));
  }
  await page.evaluate(() => {
    window.scrollTo(0, 0);
    const clipped = [...document.querySelectorAll("main .table-wrap, main pre, main .scroll-x")]
      .some(el => el.scrollWidth > el.clientWidth + 1);
    if (clipped || document.documentElement.scrollWidth > innerWidth + 1)
      throw new Error("clipped content in print layout");
  });
  await page.pdf({
    path: save("report.pdf"), printBackground: true, preferCSSPageSize: true,
    displayHeaderFooter: true, headerTemplate: "<div></div>",
    footerTemplate: '<div style="width:100%;font:9px sans-serif;text-align:center;color:#526478"><span class="pageNumber"></span> / <span class="totalPages"></span></div>'
  });
  await page.emulateMedia({ media: "screen", colorScheme: "light" });
  await page.evaluate(() => {
    const card = document.createElement("article");
    card.className = "snapshot";
    const add = node => { if (node) card.appendChild(node.cloneNode(true)); };
    const label = document.createElement("div");
    label.textContent = document.querySelector(".controls") ? "Snapshot · Initial settings" : "Report preview";
    card.appendChild(label);
    add(document.querySelector("h1"));
    add(document.querySelector("main .summary") || document.querySelector("main > p:not(.meta), main .callout"));
    const fig = document.querySelector("main figure img[data-chart]") || document.querySelector("main figure img.print-graphic");
    add(fig);
    add(fig?.closest("figure")?.querySelector("figcaption"));
    card.querySelectorAll("script, .src").forEach(e => e.remove());
    document.body.appendChild(card);
  });
  await page.addStyleTag({ content:
    ".snapshot{background:#fbfcfe;border-top:6px solid #1b5db3;padding:22px;color:#162d47;font-size:17px;line-height:1.45}" +
    ".snapshot>div:first-child{font:650 12px var(--sans);letter-spacing:.1em;text-transform:uppercase;color:#1b5db3}" +
    ".snapshot h1{font-size:25px;letter-spacing:-.02em}.snapshot>*+*{margin-top:16px}" +
    ".snapshot .summary{background:#edf3fa;border:0;padding:16px}.snapshot img{display:block;margin-inline:auto}" +
    ".snapshot figcaption::before{content:none}.snapshot .summary ul{padding-left:1.15em}" });
  await page.locator(".snapshot").screenshot({ path: save("preview.png"), animations: "disabled" });
  return { text, images };
}

async function run(browser) {
  if (options.images) return { comparison: await compare(browser, options.images) };
  const [desktop, phone] = await Promise.all([
    open(browser, save("report.html"), 1280), open(browser, save("report.html"), 390, true)
  ]);
  validate();
  const result = {
    desktop: await desktop.evaluate(metrics), phone: await phone.evaluate(metrics),
    audit: await desktop.evaluate(() => JSON.parse(document.body.dataset.audit)),
    dom: await desktop.locator("main").evaluate(e => e.outerHTML)
  };
  if (options.before) {
    const before = await open(browser, options.before, 1280);
    const pair = await Promise.all([captureFigure(before), captureFigure(desktop)]);
    result.comparison = await compare(browser, pair.map(p => "data:image/png;base64," + p.toString("base64")));
  }
  result.print = await printReport(phone);
  return result;
}

(async () => {
  const browser = await chromium.launch({ executablePath: options.chrome, args: ["--disable-background-networking"] });
  try {
    const report = await run(browser);
    validate();
    process.stdout.write(JSON.stringify(report));
  } finally {
    await browser.close();
  }
})().catch(e => { console.error(String(e).slice(0, 1800)); process.exitCode = 1; });
