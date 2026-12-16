// Browser test: drives every dashboard section against tests/e2e/serve_fake.py.
// Usage: node tests/e2e/ui_check.mjs http://127.0.0.1:8765 [screenshotDir]
import { createRequire } from "module";
import fs from "fs";
import os from "os";
import path from "path";

const require = createRequire(import.meta.url);
const { chromium } = require("playwright");
const base = process.argv[2] || "http://127.0.0.1:8765";
const shots = process.argv[3];
const problems = [];
const check = (cond, msg) => { if (!cond) problems.push(msg); console.log(`${cond ? "PASS" : "FAIL"}  ${msg}`); };

const TEXT = `Acme Robotics Services

Acme Robotics builds autonomous warehouse robots for logistics companies. Its flagship product is the PalletPilot robot, which moves pallets safely between storage racks.

Consulting

The consulting team helps manufacturers plan factory automation projects, including layout design and robot fleet sizing.

Support

Customer support is available through a ticket portal with a guaranteed response within one business day.`;
const file = path.join(fs.mkdtempSync(path.join(os.tmpdir(), "isaii-ui-")), "acme_overview.txt");
fs.writeFileSync(file, TEXT);

const browser = await chromium.launch();
const page = await browser.newPage({ viewport: { width: 1440, height: 1000 }, deviceScaleFactor: 1 });
page.on("console", (m) => { if (m.type() === "error") problems.push(`console error: ${m.text()}`); });
page.on("pageerror", (e) => problems.push(`page error: ${e.message}`));
const shot = async (name) => { if (shots) await page.screenshot({ path: path.join(shots, `${name}.png`), fullPage: false }); };

await page.goto(base + "/#overview");
await page.waitForSelector("#overviewTiles .tile");
check((await page.textContent("#overviewTiles")).includes("Vector records"), "overview tiles render");
check((await page.textContent("#topStatus")).includes("vector records"), "top status shows vector store");

// Chunk preview (must not index)
await page.goto(base + "/#chunks");
await page.setInputFiles("#chunkFile", file);
await page.click("#chunkForm button[type=submit]");
await page.waitForSelector("#chunkCards .chunk-card");
const cards = await page.locator("#chunkCards .chunk-card").count();
check(cards > 1, `chunk preview produced ${cards} cards`);
check((await page.textContent("#chunkTiles")).includes("No"), "preview reports file not already indexed");
await page.locator("#chunkCards .chunk-card").nth(1).click();
check((await page.locator("#chunkDetail mark.ov").count()) > 0, "overlap highlighted in chunk detail");
await page.fill("#chunkSearch", "pallets");
check((await page.locator("#chunkCards .chunk-card").count()) < cards, "chunk search filters cards");
await page.fill("#chunkSearch", "");
check((await page.locator("#chunkTimeline svg rect.bar").count()) === cards, "timeline has one bar per chunk");
await shot("chunks");
const stats0 = await (await page.request.get(base + "/api/vectorstore/stats")).json();
check(stats0.record_count === 0, "preview did not write to the vector store");

// Preprocessing view populated from the same preview
await page.goto(base + "/#preprocessing");
check(!(await page.isHidden("#preBody")), "preprocessing view shows the preview");
check((await page.textContent("#preOps")).includes("collapse_spaces"), "preprocessing operations listed");

// Real ingestion via background run
await page.goto(base + "/#ingestion");
await page.setInputFiles("#uploadFile", file);
await page.click("#uploadForm button[type=submit]");
await page.waitForFunction(() => document.querySelector("#ingestResult")?.textContent.includes("Indexed"));
check((await page.locator("#ingestStages .pill.completed").count()) === 5, "all 5 ingestion stages completed");
await shot("ingestion");

// Ask a question
await page.goto(base + "/#pipeline");
await page.fill("#askInput", "Which robot moves pallets between storage racks?");
await page.click("#askBtn");
await page.waitForSelector("#answerBox .answer-text");
check((await page.locator("#answerBox .cite-chip").count()) >= 1, "answer has citation chips");
check((await page.textContent("#answerBox")).includes("mapped to a real chunk"), "citation mapped to a real chunk");
check((await page.locator("#pipeDiagram .pipe-node.failed").count()) === 0, "no failed pipeline stages");
await page.click("#pipeDiagram .pipe-node:has-text('LLM generation')");
check((await page.textContent("#stageInspector")).includes("System prompt"), "LLM stage inspector shows prompts");
await shot("pipeline");

// Retrieval & context
await page.goto(base + "/#retrieval");
const rows = await page.locator("#retChart svg g.row").count();
check(rows >= 1, `retrieval chart shows ${rows} candidates`);
check((await page.textContent("#retChart")).includes("accepted"), "retrieval chart labels accepted candidates");
await page.locator("#retChart svg rect.hit").first().click();
check((await page.textContent("#retDetail")).includes("1 −"), "candidate detail shows relevance computation");
await shot("retrieval");
await page.goto(base + "/#context");
check((await page.textContent("#ctxText")).includes("[S1] Source: acme_overview.txt"), "context inspector shows exact context");

// Abstention path
await page.goto(base + "/#pipeline");
await page.fill("#askInput", "zzz qqq xxx");
await page.click("#askBtn");
await page.waitForFunction(() => document.querySelector("#answerBox")?.textContent.includes("Abstained"));
check(true, "abstention outcome displayed");

// Vector DB
await page.goto(base + "/#vectors");
await page.waitForSelector("#vsRecords table");
check((await page.textContent("#vsTiles")).includes("cosine"), "vector DB tiles show cosine metric");
await page.locator("#vsRecords tbody tr").first().click();
await page.waitForSelector("#vsRecords .detail-row");
check((await page.textContent("#vsRecords .detail-row")).includes("Stored vector"), "record detail shows stored vector");

// Embeddings
await page.goto(base + "/#embeddings");
await page.fill("#embText", "autonomous warehouse robots");
await page.click("#embForm button[type=submit]");
await page.waitForSelector("#embResult .chart svg");
check((await page.textContent("#embResult")).includes("256"), "embedding dimensions shown from API");
await page.fill("#cmpA", "warehouse robots");
await page.fill("#cmpB", "robots for warehouses");
await page.click("#cmpForm button[type=submit]");
await page.waitForSelector("#cmpResult .tile");
check((await page.textContent("#cmpResult")).includes("Cosine similarity"), "compare shows cosine similarity");

// Evaluation
await page.goto(base + "/#evaluation");
await page.fill(".eval-row .ev-q", "Which robot moves pallets between storage racks?");
await page.fill(".eval-row .ev-a", "The PalletPilot robot moves pallets.");
await page.fill(".eval-row .ev-s", "acme_overview");
await page.click("#evalRun");
await page.waitForFunction(() => document.querySelector("#evalStatus")?.textContent.includes("completed"));
check((await page.textContent("#evalResults")).includes("context_recall_source"), "evaluation metrics shown");
check((await page.textContent("#evalResults")).includes("Not run"), "not-run metrics listed");
await shot("evaluation");

// Performance & system
await page.goto(base + "/#performance");
await page.waitForSelector("#perfHist svg");
check((await page.textContent("#perfTiles")).includes("Avg query time"), "performance tiles render");
await shot("performance");
await page.goto(base + "/#system");
await page.waitForSelector("#sysTiles .tile");
check((await page.textContent("#sysTiles")).includes("Vector store"), "system health renders");

// Mobile layout
await page.setViewportSize({ width: 390, height: 844 });
await page.goto(base + "/#overview");
await page.click("#menuBtn");
check(await page.isVisible("nav a[data-section=chunks]"), "mobile menu opens");
const overflow = await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth + 1);
check(!overflow, "no horizontal page overflow on mobile");

await browser.close();
if (problems.length) { console.error("\nPROBLEMS:\n" + problems.join("\n")); process.exit(1); }
console.log("\nAll UI checks passed.");
