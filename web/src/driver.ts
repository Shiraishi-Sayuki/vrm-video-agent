// Node driver: Playwright + Chromium headless -> render plan -> JPEG frames.
//
// Usage: node web/dist/driver.bundle.mjs --plan plan.json --out build/frames --fps 30
// Writes build/frames/render_summary.json; per-shot frames in f_%05d.jpg.
//
// Determinism: fixed timestep per frame index (t = frame/fps), seeded grain,
// no wall-clock dependency, fixed viewport == project resolution.
import { chromium, type Browser } from 'playwright';
import * as http from 'node:http';
import * as fs from 'node:fs';
import * as path from 'node:path';
import * as url from 'node:url';
import type { PlanPayload, RenderSummary } from './types.js';

interface Args { plan: string; out: string; fps: number; headed: boolean }

function parseArgs(argv: string[]): Args {
  const args: Args = { plan: '', out: 'build/frames', fps: 30, headed: false };
  const readValue = (at: number): string => argv[at] ?? '';
  for (let i = 2; i < argv.length; i++) {
    const a = argv[i]!;
    if (a === '--plan') args.plan = readValue(++i);
    else if (a === '--out') args.out = readValue(++i);
    else if (a === '--fps') args.fps = Number(readValue(++i)) || 30;
    else if (a === '--headed') args.headed = true;
    else if (a === '--help' || a === '-h') {
      console.log('usage: node driver.js --plan plan.json --out build/frames [--fps 30] [--headed]');
      process.exit(0);
    } else { console.error(`unknown arg: ${a}`); process.exit(2); }
  }
  if (!args.plan) { console.error('error: --plan required'); process.exit(2); }
  return args;
}

const MIME: Record<string, string> = {
  '.html': 'text/html', '.js': 'text/javascript', '.mjs': 'text/javascript',
  '.json': 'application/json', '.vrm': 'model/gltf-binary', '.glb': 'model/gltf-binary',
  '.hdr': 'application/octet-stream', '.png': 'image/png', '.jpg': 'image/jpeg',
  '.wav': 'audio/wav', '.mp3': 'audio/mpeg', '.bin': 'application/octet-stream',
};

function serve(root: string, port: number): Promise<http.Server> {
  const { promise, resolve, reject } = Promise.withResolvers<http.Server>();
  const server = http.createServer((req, res) => {
    if (!req.url) { res.writeHead(400); res.end(); return; }
    const u = new URL(req.url, `http://127.0.0.1:${port}`);
    let p = decodeURIComponent(u.pathname);
    if (p === '/') p = '/index.html';
    const fp = path.resolve(root, '.' + p);
    if (!fp.startsWith(path.resolve(root))) { res.writeHead(403); res.end(); return; }
    fs.stat(fp, (err, st) => {
      if (err || !st.isFile()) { res.writeHead(404); res.end(`not found: ${p}`); return; }
      res.writeHead(200, {
        'content-type': MIME[path.extname(fp).toLowerCase()] ?? 'application/octet-stream',
        'content-length': st.size,
        'cache-control': 'no-store',
      });
      fs.createReadStream(fp).pipe(res);
    });
  });
  server.on('error', reject);
  server.listen(port, '127.0.0.1', () => resolve(server));
  return promise;
}

// window shape the page script publishes to the driver
interface RenderWindow {
  __ready?: boolean;
  __error?: string | null;
  __summary?: RenderSummary | null;
}

function pageHtml(bundlePath: string): string {
  return `<!doctype html>
<html><head><meta charset="utf-8"><title>vrm-video renderer</title>
<style>html,body{margin:0;background:#000;overflow:hidden}canvas{display:block}</style></head>
<body><canvas id="c"></canvas>
<script type="module">
  import { createRenderer, renderPlan } from '${bundlePath}';
  const w = window;
  w.__ready = false; w.__error = null; w.__summary = null;
  try {
    const plan = await (await fetch('/plan.json')).json();
    const [width, height] = plan.meta.project.resolution;
    const canvas = document.getElementById('c');
    canvas.width = width; canvas.height = height;
    const rt = await createRenderer(canvas, width, height);
    w.__summary = await renderPlan(rt, plan, {
      onShotStart: (s, n) => console.log('shot ' + s.id + ' (' + (s.index + 1) + '/' + n + ')'),
      onFrame: (s, i) => {
        const data = document.getElementById('c').toDataURL('image/jpeg', 0.92);
        window.__saveFrame(s.id, i, data);
      },
    });
    w.__ready = true;
  } catch (e) {
    w.__error = String(e && e.stack || e);
    console.error(w.__error);
  }
</script></body></html>`;
}

async function main(): Promise<number> {
  const args = parseArgs(process.argv);
  const plan: PlanPayload = JSON.parse(fs.readFileSync(args.plan, 'utf8'));
  const outDir = path.resolve(args.out);
  fs.mkdirSync(outDir, { recursive: true });

  // web/dist/driver.bundle.mjs -> web root = web/, repo root one level up
  const thisFile = url.fileURLToPath(import.meta.url);
  const webRoot = path.resolve(path.dirname(thisFile), '..');
  const repoRoot = path.resolve(webRoot, '..');
  const abs = (p: string): string => (path.isAbsolute(p) ? p : path.resolve(repoRoot, p));

  // Serve the filesystem root and map every absolute asset path onto it:
  // /root/x/assets/hero.vrm -> http://127.0.0.1:PORT/root/x/assets/hero.vrm
  // (fetch in the page is root-relative, so absolute paths work unchanged).
  for (const shot of plan.shots) {
    if (shot.hdri) shot.hdri = abs(shot.hdri);
    for (const prop of shot.props) prop.asset = abs(prop.asset);
    for (const t of shot.tracks) if (t.vrm) t.vrm = abs(t.vrm);
  }

  const port = 8931 + Math.floor(Math.random() * 40);
  // Serve the filesystem root so absolute asset paths map 1:1 onto URLs;
  // the page lives at /index.html and fetches /plan.json, both written here.
  // The bundle URL is the bundle's absolute path (also 1:1 under root '/').
  const bundleAbs = path.join(webRoot, 'dist', 'bundle.js');
  const htmlAt = path.join('/', 'index.html');
  fs.writeFileSync(htmlAt, pageHtml(bundleAbs));
  const planLink = path.join('/', 'plan.json');
  fs.writeFileSync(planLink, JSON.stringify(plan, null, 1));
  const server = await serve('/', port);
  let browser: Browser | null = null;
  try {
    browser = await chromium.launch({
      headless: !args.headed,
      args: [
        '--enable-unsafe-swiftshader',
        process.env.VRM_VIDEO_DISABLE_GPU === '1' ? '--disable-gpu' : '--use-angle=default',
        '--no-sandbox',
        '--disable-dev-shm-usage',
        '--force-device-scale-factor=1',
      ],
    });
    const [w, h] = plan.meta.project.resolution;
    const context = await browser.newContext({
      viewport: { width: w, height: h },
      deviceScaleFactor: 1,
    });
    const page = await context.newPage();
    page.on('console', (m) => {
      if (m.type() === 'error') console.error('page:', m.text());
    });
    page.on('pageerror', (e) => console.error('pageerror:', String(e)));
    // must be registered before navigation so the page can call it immediately
    await page.exposeFunction('__saveFrame', (shotId: string, idx: number, dataUrl: string) => {
      const dir = path.join(outDir, shotId);
      fs.mkdirSync(dir, { recursive: true });
      const b64 = dataUrl.replace(/^data:image\/jpeg;base64,/, '');
      fs.writeFileSync(path.join(dir, `f_${String(idx).padStart(5, '0')}.jpg`), Buffer.from(b64, 'base64'));
    });

    await page.goto(`http://127.0.0.1:${port}/index.html`, { waitUntil: 'load', timeout: 60000 });

    const timeoutMs = 15 * 60 * 1000;
    const started = Date.now();
    let summary: RenderSummary | null = null;
    for (;;) {
      const state = await page.evaluate(() => {
        const rw = window as unknown as RenderWindow; // page-global contract
        return { ready: rw.__ready === true, error: rw.__error ?? null, summary: rw.__summary ?? null };
      });
      if (state.error) throw new Error(`page render failed: ${state.error}`);
      if (state.ready && state.summary) { summary = state.summary; break; }
      if (Date.now() - started > timeoutMs) throw new Error('page render timeout');
      await page.waitForTimeout(400);
    }

    fs.writeFileSync(path.join(outDir, 'render_summary.json'), JSON.stringify(summary, null, 1));
    let total = 0;
    for (const [k, v] of Object.entries(summary)) {
      console.log(`${k}: ${v.frames} frames in ${v.ms}ms`);
      total += v.frames;
    }
    console.log(`total: ${total} frames -> ${outDir}`);
    return 0;
  } finally {
    await browser?.close().catch(() => undefined);
    server.close();
    fs.rmSync(planLink, { force: true });
    fs.rmSync(htmlAt, { force: true });
  }
}

main().then((c) => process.exit(c)).catch((e) => {
  console.error('driver failed:', e instanceof Error ? e.message : e);
  process.exit(1);
});
