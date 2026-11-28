import { execFileSync, spawn } from 'node:child_process';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { chromium } from '@playwright/test';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const FRONTEND_DIR = path.resolve(__dirname, '..');
const REPO_ROOT = path.resolve(FRONTEND_DIR, '..');
const OUT_DIR = path.join(REPO_ROOT, 'demo_videos');

const BACKEND_URL = 'http://127.0.0.1:8000';
const FRONTEND_URL = 'http://127.0.0.1:5173';

const args = process.argv.slice(2);
const headed = args.includes('--headed');
const noFfmpeg = args.includes('--no-ffmpeg');
const onlyArg = (
  process.env.PRAVEX_DEMO_ONLY ||
  args.find((a) => a.startsWith('--only='))?.split('=')[1] ||
  args.find((a) => a.startsWith('--cut='))?.split('=')[1] ||
  'all'
)
  .trim()
  .toLowerCase();

const VALID_ONLY = new Set(['manager', 'customer', 'api409', 'full', 'all']);
if (!VALID_ONLY.has(onlyArg)) {
  console.error(`Invalid --only=${onlyArg}. Expected one of: manager, customer, api409, full, all`);
  process.exit(1);
}

const CURSOR_INIT_SCRIPT = () => {
  const setup = () => {
    if (!document.body || document.getElementById('pravex-demo-cursor')) return;
    const style = document.createElement('style');
    style.textContent = `
      #pravex-demo-cursor {
        position: fixed;
        top: 0;
        left: 0;
        width: 20px;
        height: 20px;
        border-radius: 50%;
        border: 2.5px solid #ea580c;
        background: rgba(255, 255, 255, 0.72);
        box-shadow: 0 2px 10px rgba(15, 23, 42, 0.28);
        transform: translate(-50%, -50%);
        pointer-events: none;
        z-index: 2147483647;
        transition: transform 0.08s ease-out, width 0.12s ease, height 0.12s ease, background 0.12s ease;
        opacity: 0;
      }
      #pravex-demo-cursor.visible { opacity: 1; }
      #pravex-demo-cursor.pressed {
        width: 15px;
        height: 15px;
        background: rgba(234, 88, 12, 0.35);
      }
      .pravex-demo-ripple {
        position: fixed;
        width: 14px;
        height: 14px;
        border-radius: 50%;
        border: 2px solid #ea580c;
        transform: translate(-50%, -50%) scale(1);
        pointer-events: none;
        z-index: 2147483646;
        animation: pravexRipple 0.45s ease-out forwards;
      }
      @keyframes pravexRipple {
        from { opacity: 0.9; transform: translate(-50%, -50%) scale(1); }
        to   { opacity: 0;   transform: translate(-50%, -50%) scale(2.8); }
      }
    `;
    document.head.appendChild(style);

    const cursor = document.createElement('div');
    cursor.id = 'pravex-demo-cursor';
    document.body.appendChild(cursor);

    window.addEventListener(
      'mousemove',
      (e) => {
        cursor.style.left = `${e.clientX}px`;
        cursor.style.top = `${e.clientY}px`;
        cursor.classList.add('visible');
      },
      { passive: true }
    );
    window.addEventListener(
      'mousedown',
      (e) => {
        cursor.classList.add('pressed');
        const ripple = document.createElement('div');
        ripple.className = 'pravex-demo-ripple';
        ripple.style.left = `${e.clientX}px`;
        ripple.style.top = `${e.clientY}px`;
        document.body.appendChild(ripple);
        setTimeout(() => ripple.remove(), 480);
      },
      { passive: true }
    );
    window.addEventListener(
      'mouseup',
      () => {
        cursor.classList.remove('pressed');
      },
      { passive: true }
    );
  };

  const boot = () => {
    setup();
    if (document.body) {
      new MutationObserver(() => setup()).observe(document.body, { childList: true, subtree: true });
    }
  };
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', boot, { once: true });
  } else {
    boot();
  }
};

function hasFfmpeg() {
  if (noFfmpeg) return false;
  try {
    execFileSync('ffmpeg', ['-version'], { stdio: 'ignore' });
    return true;
  } catch {
    return false;
  }
}

async function isHttpUp(url) {
  try {
    const res = await fetch(url, { signal: AbortSignal.timeout(1500) });
    return res.ok;
  } catch {
    return false;
  }
}

async function waitForHttp(url, timeoutMs = 30000) {
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    if (await isHttpUp(url)) return;
    await new Promise((r) => setTimeout(r, 400));
  }
  throw new Error(`Timed out waiting for ${url}`);
}

function killTree(child) {
  if (!child) return;
  try {
    if (process.platform === 'win32' && child.pid) {
      execFileSync('taskkill', ['/PID', String(child.pid), '/T', '/F'], { stdio: 'ignore', timeout: 5000 });
    }
  } catch {
    // ignore taskkill errors in restricted environments
  }
  try {
    if (child.exitCode === null) child.kill('SIGKILL');
  } catch {
    // ignore already-exited child
  }
}

async function ensureServers() {
  let spawnedBe = null;
  let spawnedFe = null;

  if (!(await isHttpUp(`${BACKEND_URL}/health`))) {
    const pythonCmd = process.platform === 'win32' ? 'python' : 'python3';
    spawnedBe = spawn(
      pythonCmd,
      ['-m', 'uvicorn', 'app.main:app', '--host', '127.0.0.1', '--port', '8000'],
      { cwd: path.join(REPO_ROOT, 'backend'), stdio: 'ignore', windowsHide: true }
    );
    spawnedBe.unref();
    await waitForHttp(`${BACKEND_URL}/health`, 30000);
  }

  if (!(await isHttpUp(FRONTEND_URL))) {
    const distIndex = path.join(FRONTEND_DIR, 'dist', 'index.html');
    if (!fs.existsSync(distIndex)) {
      console.log('frontend/dist not found; running npm run build...');
      execFileSync(process.platform === 'win32' ? 'npm.cmd' : 'npm', ['run', 'build'], {
        cwd: FRONTEND_DIR,
        stdio: 'inherit',
        shell: process.platform === 'win32',
      });
    }
    spawnedFe = spawn(
      process.platform === 'win32' ? 'npx.cmd' : 'npx',
      ['vite', 'preview', '--host', '127.0.0.1', '--port', '5173'],
      { cwd: FRONTEND_DIR, stdio: 'ignore', shell: process.platform === 'win32', windowsHide: true }
    );
    spawnedFe.unref();
    await waitForHttp(FRONTEND_URL, 25000);
  }

  return () => {
    killTree(spawnedFe);
    killTree(spawnedBe);
    if (spawnedBe) {
      for (const suffix of ['', '-wal', '-shm']) {
        const dbPath = path.join(REPO_ROOT, 'data', `pravex.db${suffix}`);
        try {
          if (fs.existsSync(dbPath)) fs.rmSync(dbPath, { force: true });
        } catch {
          // ignore locked cleanup
        }
      }
    }
  };
}

async function resetScenario(scenarioId = 'BLR-HERO-01') {
  const res = await fetch(`${BACKEND_URL}/api/v1/demo/reset?scenario_id=${encodeURIComponent(scenarioId)}`, {
    method: 'POST',
  });
  if (!res.ok) {
    throw new Error(`Failed resetScenario(${scenarioId}): HTTP ${res.status}`);
  }
}

function fmtTimestamp(ms) {
  const totalSec = Math.max(0, Math.round(ms / 1000));
  const m = String(Math.floor(totalSec / 60)).padStart(2, '0');
  const s = String(totalSec % 60).padStart(2, '0');
  return `${m}:${s}`;
}

async function humanClick(page, locator, pauseAfterMs = 1500) {
  await locator.waitFor({ state: 'visible', timeout: 20000 });
  await locator.evaluate((el) => el.scrollIntoView({ behavior: 'smooth', block: 'center', inline: 'nearest' }));
  // Wait for smooth scroll animation to settle before reading coordinates
  let box = await locator.boundingBox();
  for (let i = 0; i < 10; i++) {
    await page.waitForTimeout(90);
    const nextBox = await locator.boundingBox();
    if (
      box &&
      nextBox &&
      Math.abs(box.y - nextBox.y) < 1 &&
      Math.abs(box.x - nextBox.x) < 1
    ) {
      box = nextBox;
      break;
    }
    box = nextBox;
  }
  if (!box) {
    await locator.click();
  } else {
    const cx = box.x + box.width / 2;
    const cy = box.y + box.height / 2;
    await page.mouse.move(cx, cy, { steps: 18 });
    await page.waitForTimeout(180);
    await page.mouse.down();
    await page.waitForTimeout(55);
    await page.mouse.up();
  }
  if (pauseAfterMs > 0) await page.waitForTimeout(pauseAfterMs);
}

async function smoothScroll(page, targetOrY, pauseMs = 1600) {
  if (typeof targetOrY === 'number') {
    await page.evaluate((y) => window.scrollTo({ top: y, behavior: 'smooth' }), targetOrY);
  } else {
    await targetOrY.waitFor({ state: 'visible', timeout: 20000 });
    await targetOrY.evaluate((el) => el.scrollIntoView({ behavior: 'smooth', block: 'center', inline: 'nearest' }));
  }
  await page.waitForTimeout(pauseMs);
}

async function recordCut({ name, viewport, ffmpegAvailable, allowExpected409 = false, runFn, cueSections }) {
  await resetScenario('BLR-HERO-01');
  fs.mkdirSync(OUT_DIR, { recursive: true });
  const tempVideoDir = path.join(OUT_DIR, `_tmp_${name}`);
  fs.rmSync(tempVideoDir, { recursive: true, force: true });
  fs.mkdirSync(tempVideoDir, { recursive: true });

  const browser = await chromium.launch({ headless: !headed });
  const context = await browser.newContext({
    viewport,
    recordVideo: { dir: tempVideoDir, size: viewport },
  });
  await context.addInitScript(CURSOR_INIT_SCRIPT);

  const page = await context.newPage();
  const consoleErrors = [];
  const pageErrors = [];
  page.on('console', (msg) => {
    if (msg.type() === 'error') {
      const txt = msg.text();
      if (allowExpected409 && txt.includes('status of 409')) return;
      consoleErrors.push(txt);
    }
  });
  page.on('pageerror', (err) => pageErrors.push(err.message));

  const startTime = Date.now();
  const cues = [];
  const cue = (label) => {
    const ts = fmtTimestamp(Date.now() - startTime);
    cues.push({ ts, label });
    console.log(`  [${name}] [${ts}] ${label}`);
  };

  let rawVideoPath = null;
  try {
    await runFn(page, cue);
  } finally {
    const vid = page.video();
    await context.close();
    if (vid) {
      rawVideoPath = await vid.path();
    }
    await browser.close();
  }

  const elapsedMs = Date.now() - startTime;
  const elapsedLabel = fmtTimestamp(elapsedMs);

  const webmOut = path.join(OUT_DIR, `${name}.webm`);
  if (rawVideoPath && fs.existsSync(rawVideoPath)) {
    fs.copyFileSync(rawVideoPath, webmOut);
  }
  fs.rmSync(tempVideoDir, { recursive: true, force: true });

  let finalPath = webmOut;
  let convertedMp4 = false;
  if (ffmpegAvailable && fs.existsSync(webmOut)) {
    const mp4Out = path.join(OUT_DIR, `${name}.mp4`);
    execFileSync(
      'ffmpeg',
      ['-y', '-i', webmOut, '-c:v', 'libx264', '-crf', '18', '-pix_fmt', 'yuv420p', mp4Out],
      { stdio: 'ignore' }
    );
    fs.rmSync(webmOut, { force: true });
    finalPath = mp4Out;
    convertedMp4 = true;
  }

  const sizeBytes = fs.existsSync(finalPath) ? fs.statSync(finalPath).size : 0;
  cueSections.push({ name, file: path.basename(finalPath), duration: elapsedLabel, sizeBytes, convertedMp4, cues });

  if (consoleErrors.length || pageErrors.length) {
    throw new Error(
      `Cut ${name} recorded console/page errors:\nconsole=${JSON.stringify(consoleErrors)}\npage=${JSON.stringify(pageErrors)}`
    );
  }
  if (sizeBytes <= 500 * 1024) {
    throw new Error(`Cut ${name} output too small (${sizeBytes} bytes)`);
  }
  console.log(`✓ Saved ${path.basename(finalPath)} (${(sizeBytes / 1024).toFixed(1)} KB, duration ${elapsedLabel})`);
}

// ---------------------------------------------------------------------------
// Cut 1 — 01_manager_demo (1280x720, target 2:15–2:45)
// ---------------------------------------------------------------------------
async function runManagerCut(page, cue) {
  cue('Overview: land on BLR-HERO-01 (INR), hold KPI cards & active disruption');
  await page.goto(FRONTEND_URL);
  await page.getByText('INR ₹').first().waitFor({ state: 'visible', timeout: 20000 });
  await page.getByText('₹1,850').first().waitFor({ state: 'visible', timeout: 20000 });
  await page.waitForTimeout(4500);

  cue('Overview: zoom 10-bay Gantt & inspect OP-BLR-014-2 drawer');
  const gantt = page.getByTestId('workshop-gantt');
  await humanClick(page, gantt.getByRole('button', { name: '4H' }), 2200);
  await humanClick(page, gantt.getByRole('button', { name: '8H' }), 2200);
  await humanClick(page, gantt.locator('.gantt-bar', { hasText: 'OP-BLR-014-2' }), 4200);
  await page.getByRole('dialog').waitFor({ state: 'visible' });
  await humanClick(page, page.getByLabel('Close detail drawer'), 1800);

  cue('Disruptions: inspect PARTS_DELAY + TECH_ABSENCE & Blast-Radius graph');
  await humanClick(page, page.getByRole('button', { name: /Disruptions/i }), 3800);
  await smoothScroll(page, page.getByTestId('blast-radius-graph'), 5500);

  cue('Disruptions: AI Intake Assistant (120-msg eval) — extract & inspect spans');
  const intakePanel = page.getByTestId('ai-intake-panel');
  await smoothScroll(page, intakePanel, 3800);
  await humanClick(page, page.getByRole('button', { name: /Extract candidate event/i }), 1800);
  await page.getByTestId('intake-highlighted-snippet').waitFor({ state: 'visible' });
  await smoothScroll(page, page.getByTestId('intake-highlighted-snippet'), 4500);

  cue('Disruptions: human confirms intake event via Promise Kernel');
  await humanClick(page, page.getByRole('button', { name: /Confirm as event/i }), 3200);
  await page.getByTestId('intake-confirmed-banner').waitFor({ state: 'visible' });
  await page.waitForTimeout(2800);

  cue('Recovery: generate CP-SAT optimal plan & review supplier sourcing + baselines');
  await humanClick(page, page.getByRole('button', { name: /^Overview$/i }), 1800);
  await humanClick(page, page.getByRole('button', { name: /Run recovery plan/i }), 4500);
  await page.getByRole('heading', { name: /RO-BLR-014 can complete at 3:15 PM/i }).waitFor({ state: 'visible' });
  await smoothScroll(page, page.getByRole('heading', { name: /Side-by-side planner comparison/i }), 5500);
  await smoothScroll(page, page.getByTestId('explain-decision-panel'), 5000);

  cue('Verification: inspect C1–C7 PASS, OCC read-set & commit atomically');
  await humanClick(page, page.getByRole('button', { name: /^Verification$/i }), 4800);
  await humanClick(page, page.getByRole('button', { name: /Approve & commit/i }), 1800);
  const reasonBox = page.getByLabel('Approval reason');
  await humanClick(page, reasonBox, 600);
  await reasonBox.fill('Verified C1–C7 BLR-HERO-01 recovery; zero live DMS write-back.');
  await page.waitForTimeout(1100);
  await humanClick(page, page.getByRole('button', { name: /Confirm guarded commit/i }), 3800);
  await page.getByText(/Proposal committed locally/i).waitFor({ state: 'visible' });
  await page.waitForTimeout(3000);

  cue('Agent Arena: launch genuine Barrier(2) concurrent race -> Winner vs 409 Loser');
  await humanClick(page, page.getByRole('button', { name: /^Agent Arena$/i }), 2000);
  await humanClick(page, page.getByRole('button', { name: /Run live conflict race/i }).first(), 1800);
  await page.getByText(/OCC_VERSION_MISMATCH \(STALE_READ_SET\)/i).waitFor({ state: 'visible', timeout: 20000 });
  await smoothScroll(page, page.locator('.arena-result'), 5800);

  cue('History & Audit: inspect replay ledger & verify SHA-256 audit chain');
  await humanClick(page, page.getByRole('button', { name: /History & audit/i }), 3500);
  await smoothScroll(page, page.getByRole('heading', { name: /Outbox intents/i }), 3500);
  await humanClick(page, page.getByRole('button', { name: /Verify hash chain/i }), 4200);
  await page.getByText(/VALID \(/i).first().waitFor({ state: 'visible' });

  cue('Analytics: 120 Paired Seeds, COMPOUND_MULTI_FAULT & 30-Day Carryover Simulation');
  await humanClick(page, page.getByRole('button', { name: /Analytics/i }), 4200);
  const benchView = page.getByTestId('w7-benchmark-view');
  await humanClick(page, benchView.getByRole('button', { name: /COMPOUND_MULTI_FAULT/i }), 4800);
  await smoothScroll(page, page.getByTestId('w7-carryover-card'), 6500);

  cue('Analytics: Data Distributions (300 Working Days / 9,946 ROs) & Supply Lanes');
  await humanClick(page, page.getByRole('tab', { name: /Data Distributions/i }), 3000);
  await page.getByTestId('w7-distributions-view').waitFor({ state: 'visible' });
  await smoothScroll(page, page.getByText(/Lognormal Delay Shocks/i).first(), 5200);
  await smoothScroll(page, page.getByText(/Supply Lane Lead Times/i).first(), 5200);
}

// ---------------------------------------------------------------------------
// Cut 2 — 02_customer_mobile_demo (390x844, target 1:00–1:25)
// ---------------------------------------------------------------------------
async function runCustomerCut(page, cue) {
  cue('Customer View (390x844): open veh-blr-014 read-only delayed state & zero PII');
  await page.goto(`${FRONTEND_URL}/?persona=customer`);
  await page.getByText('READ-ONLY LEDGER PROJECTION').waitFor({ state: 'visible', timeout: 20000 });
  await page.getByText('State v42', { exact: true }).waitFor({ state: 'visible' });
  await page.waitForTimeout(4000);
  await smoothScroll(page, page.getByLabel('6-stage vehicle progress'), 4000);

  cue('Promise Card: inspect original 4:00 PM promise vs unmitigated 6:00 PM delay');
  await humanClick(page, page.getByRole('tab', { name: 'Promise card' }), 5500);
  await humanClick(page, page.getByRole('tab', { name: 'My vehicle status' }), 2500);

  cue('Background advisor commit: run recovery + C1–C7 verify + guarded approve via API');
  const propRes = await fetch(`${BACKEND_URL}/api/v1/recovery/proposals`, { method: 'POST' });
  const prop = await propRes.json();
  await fetch(`${BACKEND_URL}/api/v1/proposals/${prop.proposal_id}/verify`, { method: 'POST' });
  await fetch(`${BACKEND_URL}/api/v1/proposals/${prop.proposal_id}/approve`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      decision: 'APPROVE',
      reason: 'Customer mobile video sync: commit verified BLR-HERO-01 recovery.',
      idempotency_key: `demo-cust-${prop.proposal_id}`,
    }),
  });
  await page.waitForTimeout(1200);

  cue('Refresh Customer View: State v43 synced with updated 3:15 PM (45 min early) promise');
  await humanClick(page, page.getByLabel('Refresh customer projection'), 3500);
  await page.getByText('State v43', { exact: true }).waitFor({ state: 'visible' });
  await humanClick(page, page.getByRole('tab', { name: 'Promise card' }), 6500);
  await page.getByTestId('customer-current-forecast').waitFor({ state: 'visible' });
  await smoothScroll(page, page.getByTestId('customer-promise-status'), 3500);

  cue('Handover tab: review 20-min pickup window & CSI design-target disclosure');
  await humanClick(page, page.getByRole('tab', { name: 'Handover' }), 5500);

  cue('Multi-vehicle selector: switch to a second tokenised vehicle');
  const selector = page.getByLabel('Tokenised vehicle selector');
  await humanClick(page, selector, 800);
  const secondToken = await selector.evaluate((el) => {
    const opts = Array.from(el.options).map((o) => o.value);
    return opts.find((v) => v && v !== 'veh-blr-014') || opts[1] || opts[0];
  });
  await selector.selectOption(secondToken);
  await page.waitForTimeout(7000);
  await humanClick(page, page.getByRole('tab', { name: 'My vehicle status' }), 6000);
  await humanClick(page, page.getByRole('tab', { name: 'Promise card' }), 7500);
}

// ---------------------------------------------------------------------------
// Cut 3 — 03_api_409_swagger_demo (1280x720, target 1:15–1:45)
// ---------------------------------------------------------------------------
async function executeSwaggerOp(page, pathStr, bodyJson = null, pathParams = {}) {
  const opBlock = page.locator(`.opblock:has([data-path="${pathStr}"])`).first();
  await opBlock.waitFor({ state: 'visible', timeout: 20000 });
  const summaryBtn = opBlock.locator('.opblock-summary-control');
  const isOpen = (await opBlock.getAttribute('class'))?.includes('is-open');
  if (!isOpen) {
    await humanClick(page, summaryBtn, 1200);
  }
  const tryBtn = opBlock.getByRole('button', { name: /Try it out/i });
  await humanClick(page, tryBtn, 1000);

  for (const [paramName, paramVal] of Object.entries(pathParams)) {
    const inp = opBlock.locator(`input[placeholder="${paramName}"], tr[data-param-name="${paramName}"] input`).first();
    await humanClick(page, inp, 400);
    await inp.fill(String(paramVal));
    await page.waitForTimeout(400);
  }

  if (bodyJson !== null) {
    const textarea = opBlock.locator('textarea.body-param__text');
    await humanClick(page, textarea, 400);
    await textarea.fill(JSON.stringify(bodyJson, null, 2));
    await page.waitForTimeout(600);
  }

  const execBtn = opBlock.getByRole('button', { name: /^Execute$/i });
  await humanClick(page, execBtn, 1200);

  const liveStatus = opBlock.locator('.live-responses-table tr.response td.response-col_status').first();
  await liveStatus.waitFor({ state: 'visible', timeout: 20000 });
  const statusText = (await liveStatus.textContent())?.trim() || '';
  const bodyPre = opBlock.locator('.live-responses-table pre.microlight').first();
  await smoothScroll(page, liveStatus, 2500);
  const respText = (await bodyPre.textContent()) || '';
  return { opBlock, statusText, respText };
}

async function runApi409Cut(page, cue) {
  cue('Swagger UI: open /docs & inspect 22 typed OpenAPI schemas');
  await page.goto(`${BACKEND_URL}/docs`);
  await page.locator('.swagger-ui .info .title').waitFor({ state: 'visible', timeout: 20000 });
  await page.waitForTimeout(3500);

  await smoothScroll(page, page.locator('.opblock-tag-section').first(), 3000);
  const modelsSec = page.locator('section.models');
  const modelsToggle = modelsSec.locator('h4 button').first();
  if (await modelsToggle.count()) {
    const isModelsOpen = (await modelsSec.getAttribute('class'))?.includes('is-open');
    if (!isModelsOpen) {
      await humanClick(page, modelsToggle, 1800);
    }
    const schemaItems = modelsSec.locator('article.json-schema-2020-12, .model-container');
    await smoothScroll(page, schemaItems.first(), 2500);
    const apiErrAccordion = modelsSec
      .locator('button.json-schema-2020-12-accordion, button.model-box-control')
      .filter({ hasText: 'ApiError' })
      .first();
    if (await apiErrAccordion.count()) {
      await humanClick(page, apiErrAccordion, 3200);
    }
    if ((await modelsSec.getAttribute('class'))?.includes('is-open')) {
      await humanClick(page, modelsToggle, 1400);
    }
  }

  cue('Swagger Step 1: POST /api/v1/recovery/proposals -> 200 OK (capture proposal_id)');
  const step1 = await executeSwaggerOp(page, '/api/v1/recovery/proposals');
  const parsedProp = JSON.parse(step1.respText);
  const proposalId = parsedProp.proposal_id;
  await page.waitForTimeout(3500);

  cue('Swagger Step 2: POST /api/v1/events -> bump state_version cleanly');
  await executeSwaggerOp(page, '/api/v1/events', {
    event_type: 'PARTS_DELAY_RECHECK',
    target: 'RO-BLR-014',
    source: 'swagger-occ-demo',
    idempotency_key: `swagger-occ-${Date.now()}`,
    payload: { note: 'Advance state_version before stale proposal commit' },
  });
  await page.waitForTimeout(3500);

  cue('Swagger Step 3: POST /api/v1/proposals/{proposal_id}/approve -> live HTTP 409 STALE_READ_SET');
  const step3 = await executeSwaggerOp(
    page,
    '/api/v1/proposals/{proposal_id}/approve',
    { decision: 'APPROVE', reason: 'Attempt commit with stale read_set version.' },
    { proposal_id: proposalId }
  );
  if (!step3.statusText.startsWith('409')) {
    throw new Error(`Expected 409 STALE_READ_SET in Swagger UI, got status=${step3.statusText}`);
  }
  await page.waitForTimeout(5500);

  cue('Swagger Step 4: GET /api/v1/audit/verify-chain -> 200 OK valid: true');
  await executeSwaggerOp(page, '/api/v1/audit/verify-chain');
  await page.waitForTimeout(5000);
}

// ---------------------------------------------------------------------------
// Cut 4 — 04_full_walkthrough_4min (1280x720, strictly < 3:55)
// ---------------------------------------------------------------------------
async function runFullWalkthroughCut(page, cue) {
  cue('Overview: BLR-HERO-01 INR command centre & Gantt zoom');
  await page.goto(FRONTEND_URL);
  await page.getByText('INR ₹').first().waitFor({ state: 'visible', timeout: 20000 });
  await page.getByText('₹1,850').first().waitFor({ state: 'visible', timeout: 20000 });
  await page.waitForTimeout(2500);
  const gantt = page.getByTestId('workshop-gantt');
  await humanClick(page, gantt.getByRole('button', { name: '4H' }), 1400);
  await humanClick(page, gantt.getByRole('button', { name: '8H' }), 1400);

  cue('Disruptions: Blast-Radius graph & AI Intake Extract (highlighted evidence spans)');
  await humanClick(page, page.getByRole('button', { name: /Disruptions/i }), 2200);
  await smoothScroll(page, page.getByTestId('blast-radius-graph'), 3200);
  await smoothScroll(page, page.getByTestId('ai-intake-panel'), 2200);
  await humanClick(page, page.getByRole('button', { name: /Extract candidate event/i }), 2200);
  await page.getByTestId('intake-highlighted-snippet').waitFor({ state: 'visible' });
  await smoothScroll(page, page.getByTestId('intake-highlighted-snippet'), 2600);

  cue('Recovery: run CP-SAT optimization across 10 bays & 16 technicians');
  await humanClick(page, page.getByRole('button', { name: /^Overview$/i }), 1200);
  await humanClick(page, page.getByRole('button', { name: /Run recovery plan/i }), 3000);
  await page.getByRole('heading', { name: /RO-BLR-014 can complete at 3:15 PM/i }).waitFor({ state: 'visible' });
  await smoothScroll(page, page.getByRole('heading', { name: /Side-by-side planner comparison/i }), 2800);

  cue('Verification: inspect C1–C7 checks & commit recovery atomically');
  await humanClick(page, page.getByRole('button', { name: /^Verification$/i }), 2600);
  await humanClick(page, page.getByRole('button', { name: /Approve & commit/i }), 1200);
  await page.getByLabel('Approval reason').fill('Full walkthrough: verified C1–C7 commit on BLR-HERO-01.');
  await page.waitForTimeout(700);
  await humanClick(page, page.getByRole('button', { name: /Confirm guarded commit/i }), 2400);
  await page.getByText(/Proposal committed locally/i).waitFor({ state: 'visible' });

  cue('Customer View toggle: live-synced approved promise & handover projection');
  await humanClick(page, page.getByRole('button', { name: 'Switch to Customer View' }), 2400);
  await page.getByText('State v43', { exact: true }).waitFor({ state: 'visible' });
  await humanClick(page, page.getByRole('tab', { name: 'Promise card' }), 3200);
  await humanClick(page, page.getByRole('tab', { name: 'Handover' }), 2600);

  cue('Back to Manager Console -> Agent Arena Barrier(2) concurrency race');
  await humanClick(page, page.getByRole('button', { name: 'Back to Manager Console' }), 1600);
  await humanClick(page, page.getByRole('button', { name: /^Agent Arena$/i }), 1400);
  await humanClick(page, page.getByRole('button', { name: /Run live conflict race/i }).first(), 1500);
  await page.getByText(/OCC_VERSION_MISMATCH \(STALE_READ_SET\)/i).waitFor({ state: 'visible', timeout: 20000 });
  await smoothScroll(page, page.locator('.arena-result'), 3600);

  cue('Analytics: 120-seed benchmark, 30-day carryover & 300-day distributions');
  await humanClick(page, page.getByRole('button', { name: /Analytics/i }), 2600);
  const benchView = page.getByTestId('w7-benchmark-view');
  await humanClick(page, benchView.getByRole('button', { name: /COMPOUND_MULTI_FAULT/i }), 3000);
  await smoothScroll(page, page.getByTestId('w7-carryover-card'), 3800);
  await humanClick(page, page.getByRole('tab', { name: /Data Distributions/i }), 3400);

  cue('Claim Boundary & Provenance modal: inspect honest Stage 3 guardrails & close');
  await humanClick(page, page.getByLabel('Open Claim Boundary and Provenance'), 3200);
  await page.getByRole('dialog', { name: 'Claim Boundary and Provenance' }).waitFor({ state: 'visible' });
  await humanClick(page, page.getByLabel('Close claim boundary modal'), 1600);
}

function writeCueSheet(newSections, ffmpegAvailable) {
  const cachePath = path.join(OUT_DIR, '.cues_cache.json');
  let mergedMap = {};
  if (onlyArg !== 'all' && fs.existsSync(cachePath)) {
    try {
      mergedMap = JSON.parse(fs.readFileSync(cachePath, 'utf-8'));
    } catch {
      mergedMap = {};
    }
  }
  for (const sec of newSections) {
    mergedMap[sec.name] = sec;
  }
  fs.writeFileSync(cachePath, JSON.stringify(mergedMap, null, 2), 'utf-8');
  const cueSections = Object.values(mergedMap).sort((a, b) => a.name.localeCompare(b.name));

  const lines = [
    '# PRAVEX Demo Video Cue Sheet',
    '',
    `- **Generated:** ${new Date().toISOString()}`,
    `- **Branch / Scenario:** \`BLR-HERO-01\` (INR, 10 bays, 16 technicians)`,
    `- **Video Format:** ${ffmpegAvailable ? 'H.264 MP4 (`ffmpeg -crf 18`)' : 'VP8 WebM (install `ffmpeg` to transcode to H.264 `.mp4`)'}`,
    '',
  ];
  for (const sec of cueSections) {
    lines.push(`## \`${sec.file}\` (${sec.duration}, ${(sec.sizeBytes / 1024).toFixed(1)} KB)`);
    lines.push('');
    if (!sec.convertedMp4) {
      lines.push(
        `> Convert command: \`ffmpeg -y -i demo_videos/${sec.file} -c:v libx264 -crf 18 -pix_fmt yuv420p demo_videos/${sec.name}.mp4\``
      );
      lines.push('');
    }
    for (const c of sec.cues) {
      lines.push(`- **\`${c.ts}\`** — ${c.label}`);
    }
    lines.push('');
  }
  const cuePath = path.join(OUT_DIR, 'cue_sheet.md');
  fs.writeFileSync(cuePath, lines.join('\n'), 'utf-8');
  console.log(`✓ Wrote cue sheet -> ${cuePath}`);
}

async function main() {
  const ffmpegAvailable = hasFfmpeg();
  console.log(`PRAVEX Playwright Demo Recorder (only=${onlyArg}, headed=${headed}, ffmpeg=${ffmpegAvailable})`);
  const stopServers = await ensureServers();
  const cueSections = [];

  try {
    const plan = [
      { key: 'manager', name: '01_manager_demo', viewport: { width: 1280, height: 720 }, fn: runManagerCut },
      { key: 'customer', name: '02_customer_mobile_demo', viewport: { width: 390, height: 844 }, fn: runCustomerCut },
      { key: 'api409', name: '03_api_409_swagger_demo', viewport: { width: 1280, height: 720 }, allowExpected409: true, fn: runApi409Cut },
      { key: 'full', name: '04_full_walkthrough_4min', viewport: { width: 1280, height: 720 }, fn: runFullWalkthroughCut },
    ];

    for (const item of plan) {
      if (onlyArg !== 'all' && onlyArg !== item.key) continue;
      console.log(`\nRecording ${item.name} (${item.viewport.width}x${item.viewport.height})...`);
      await recordCut({
        name: item.name,
        viewport: item.viewport,
        ffmpegAvailable,
        allowExpected409: Boolean(item.allowExpected409),
        runFn: item.fn,
        cueSections,
      });
    }

    writeCueSheet(cueSections, ffmpegAvailable);
    if (!ffmpegAvailable) {
      console.log('\nffmpeg was not found on PATH; kept .webm files. Convert with:');
      for (const sec of cueSections) {
        console.log(
          `  ffmpeg -y -i demo_videos/${sec.file} -c:v libx264 -crf 18 -pix_fmt yuv420p demo_videos/${sec.name}.mp4`
        );
      }
    }
  } finally {
    await resetScenario('S-MATH-01').catch(() => {});
    stopServers();
  }
  process.exit(0);
}

main().catch((err) => {
  console.error(err);
  process.exit(1);
});
