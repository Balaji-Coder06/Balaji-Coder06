#!/usr/bin/env node
/**
 * Aurora Nexus — Zero-dependency animated GIF + static PNG renderer.
 *
 * Uses headless Chromium/Chrome over CDP WebSocket + ffmpeg palette optimization
 * to render crisp, dual-theme (dark + light), reliably looping GitHub GIFs:
 *   - assets/{dark,light}/hero.gif          (Editorial Aurora masthead)
 *   - assets/{dark,light}/city.gif          (Twin boulevard skyline)
 *   - assets/{dark,light}/hero-static.png   (Accessible reduced-motion fallback)
 *   - assets/{dark,light}/city-static.png   (Accessible reduced-motion fallback)
 */

import { spawn, execFileSync } from 'node:child_process';
import { createHash } from 'node:crypto';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';

function parseArgs(argv) {
  const out = { data: '', outDir: 'assets' };
  for (let i = 2; i < argv.length; i++) {
    if (argv[i] === '--data' && argv[i + 1]) out.data = argv[++i];
    else if (argv[i] === '--out-dir' && argv[i + 1]) out.outDir = argv[++i];
  }
  if (!out.data)
    throw new Error('Usage: node scripts/render_media.mjs --data <payload.json> [--out-dir assets]');
  return out;
}

function findChrome() {
  const envPath = process.env.CHROME_PATH || process.env.CHROMIUM_PATH;
  if (envPath && fs.existsSync(envPath)) return envPath;
  const candidates =
    process.platform === 'win32'
      ? [
          'C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe',
          'C:\\Program Files (x86)\\Google\\Chrome\\Application\\chrome.exe',
          'C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe',
          'C:\\Program Files\\Microsoft\\Edge\\Application\\msedge.exe',
        ]
      : ['/usr/bin/google-chrome', '/usr/bin/chromium', '/usr/bin/chromium-browser', '/snap/bin/chromium'];
  for (const c of candidates) {
    if (fs.existsSync(c)) return c;
  }
  // Check PATH via which
  try {
    const cmd = process.platform === 'win32' ? 'where.exe' : 'which';
    const res = execFileSync(cmd, [process.platform === 'win32' ? 'chrome' : 'google-chrome'], {
      stdio: ['ignore', 'pipe', 'ignore'],
    })
      .toString()
      .trim()
      .split(/\r?\n/)[0];
    if (res && fs.existsSync(res)) return res;
  } catch {}
  throw new Error('Could not locate Chrome/Chromium. Set CHROME_PATH env variable.');
}

function fileUrl(p) {
  return 'file:///' + p.replace(/\\/g, '/').replace(/^\/+/, '');
}

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

class CDP {
  constructor(wsUrl) {
    this.ws = new WebSocket(wsUrl);
    this.id = 0;
    this.pending = new Map();
    this.events = new Map();
    this.ready = new Promise((res, rej) => {
      this.ws.addEventListener('open', res);
      this.ws.addEventListener('error', rej);
    });
    this.ws.addEventListener('message', (ev) => {
      const msg = JSON.parse(ev.data);
      if (msg.id && this.pending.has(msg.id)) {
        const { res, rej } = this.pending.get(msg.id);
        this.pending.delete(msg.id);
        if (msg.error) rej(new Error(msg.error.message));
        else res(msg.result);
      } else if (msg.method && this.events.has(msg.method)) {
        const list = this.events.get(msg.method);
        this.events.delete(msg.method);
        list.forEach((fn) => fn(msg.params));
      }
    });
  }
  send(method, params = {}) {
    const id = ++this.id;
    return new Promise((res, rej) => {
      this.pending.set(id, { res, rej });
      this.ws.send(JSON.stringify({ id, method, params }));
    });
  }
  once(method, timeoutMs = 15000) {
    return new Promise((res) => {
      const timer = setTimeout(res, timeoutMs);
      const wrap = (p) => {
        clearTimeout(timer);
        res(p);
      };
      this.events.set(method, [...(this.events.get(method) || []), wrap]);
    });
  }
  close() {
    this.ws.close();
  }
}

// ---------------------------------------------------------------------------
// 1. Editorial Aurora Hero (Dark + Light, independent square portrait)
// ---------------------------------------------------------------------------

// Serialize only this self-contained drawing function into the local canvas page.
function scene(data, kind, dark, mobile) {
  const c = document.querySelector('canvas');
  const ctx = c.getContext('2d');
  const W = Number(c.dataset.width),
    H = Number(c.dataset.height);
  ctx.scale(c.width / W, c.height / H);
  ctx.imageSmoothingQuality = 'high';
  const ink = dark ? '#f4faff' : '#101936';
  const secondary = dark ? '#cbdcf2' : '#364666';
  const mint = dark ? '#45f2cf' : '#00675e';
  const blue = dark ? '#62dfff' : '#005e91';
  const violet = dark ? '#c0a5ff' : '#6039ad';
  const pi = Math.PI;
  function rect(x, y, w, h, r, fill) {
    ctx.beginPath();
    ctx.roundRect(x, y, w, h, r);
    ctx.fillStyle = fill;
    ctx.fill();
  }
  function label(s, x, y, size, color = ink, weight = 600, width = W, align = 'left') {
    ctx.font = weight + ' ' + size + 'px "Segoe UI",Arial,sans-serif';
    ctx.textAlign = align;
    ctx.fillStyle = color;
    ctx.fillText(s, x, y, width);
  }
  function gradient(x, y, u, v, ...colors) {
    const g = ctx.createLinearGradient(x, y, u, v);
    colors.forEach((color, i) => g.addColorStop(i / (colors.length - 1), color));
    return g;
  }
  function glow(x, y, r, color) {
    const g = ctx.createRadialGradient(x, y, 0, x, y, r);
    g.addColorStop(0, color);
    g.addColorStop(1, color.slice(0, 7) + '00');
    ctx.fillStyle = g;
    ctx.fillRect(x - r, y - r, r * 2, r * 2);
  }
  const photo = new Image();
  if (kind === 'hero') photo.src = data.portrait_data_uri;
  function hero(t) {
    const a = t * 2 * pi;
    const x = mobile ? 250 : 286;
    const edge = mobile ? 216 : 246;
    glow(
      (mobile ? 385 : 570) + 85 * Math.sin(a),
      76 + Math.cos(a) * 58,
      155,
      dark ? '#0debc350' : '#14b8aa36',
    );
    const spectrum = gradient(0, 0, W, 0, '#34edb6', '#2cdcf9', '#7476ff', '#ce86ff');
    // A soft moving crest behind the upper edge of the lettering.
    const crest = ctx.createLinearGradient(0, 0, 0, mobile ? 70 : 135);
    crest.addColorStop(0, dark ? '#41dfff34' : '#26dacf27');
    crest.addColorStop(1, '#22aaff00');
    ctx.beginPath();
    ctx.moveTo(0, 0);
    for (let j = 0; j <= 100; j++) {
      const f = j / 100;
      ctx.lineTo(f * W, (mobile ? 33 : 62) + 22 * Math.sin(10 * f + a) + 15 * Math.cos(6 * f - a));
    }
    ctx.lineTo(W, 0);
    ctx.fillStyle = crest;
    ctx.fill();
    // Layered light curtains, with fixed type and portrait above them.
    ctx.save();
    ctx.globalCompositeOperation = dark ? 'lighter' : 'source-over';
    for (let i = 0; i < 36; i++) {
      ctx.beginPath();
      for (let j = 0; j <= 120; j++) {
        const f = j / 120;
        const energy = mobile ? 0.36 : 0.31 + 1.45 * Math.exp(-((f - 0.72) ** 2) / 0.003);
        const y =
          (mobile ? 247 : 237) +
          i * 0.86 +
          energy * (33 * Math.sin(f * 9 + a + i * 0.065) + 20 * Math.sin(f * 15 - a - i * 0.04));
        ctx.lineTo(f * W, y);
      }
      ctx.strokeStyle = spectrum;
      ctx.lineWidth = i === 15 ? 3.5 : 3;
      ctx.globalAlpha = (i === 15 ? 0.94 : 0.06) * (dark ? 1 : 0.83);
      ctx.stroke();
    }
    ctx.restore();
    rect(14, 14, edge + 4, edge + 4, 20, spectrum);
    ctx.save();
    rect(16, 16, edge, edge, 18, ink);
    ctx.clip();
    const side = Math.min(photo.width, photo.height);
    ctx.drawImage(photo, (photo.width - side) / 2, (photo.height - side) / 2, side, side, 16, 16, edge, edge);
    ctx.restore();
    const width = W - x - (mobile ? 14 : 220);
    label('@' + data.username, x, 54, mobile ? 23 : 21, mint, 700, width);
    label(
      data.name,
      x,
      mobile ? 117 : 128,
      mobile ? 55 : 76,
      gradient(x, 0, x + width, 0, ink, blue, mint),
      900,
      width,
    );
    data.roles.forEach((role, i) =>
      label(
        role,
        x,
        (mobile ? 160 : 163) + i * (mobile ? 34 : 29),
        mobile ? 24 : 23,
        i === 2 ? secondary : ink,
        600,
        width,
      ),
    );
    data.quick.forEach(([name, n], i) => {
      const bx = mobile ? 14 + i * 190 : W - 202,
        by = mobile ? 285 : 19 + i * 82;
      rect(bx, by, 177, 72, 14, dark ? '#080f23ee' : '#ffffffef');
      rect(bx, by + 16, 4, 40, 2, [mint, blue, violet][i]);
      label(n, bx + 17, by + 34, 31, [mint, blue, violet][i], 800, 145);
      label(name, bx + 17, by + 59, 19, secondary, 600, 150);
    });
  }

  // Two chronological blocks of weeks separated by a lighted boulevard.
  const peak = Math.max(1, ...data.calendar_days.map((d) => d.count));
  const entries = data.calendar_days
    .map(({ count }, i) => {
      const week = Math.floor(i / 7),
        u = week % 27,
        v = (i % 7) + (week >= 27 ? 9 : 0);
      const norm = Math.sqrt(count / peak);
      return { u, v, i, count, norm, h: count ? 12 + norm * 150 : 0 };
    })
    .sort((a, b) => a.u + a.v - b.u - b.v);
  const sx = 18,
    sy = 8.6;
  const top = Math.min(...entries.map((e) => (e.u + e.v) * sy - e.h)) - 12;
  const bottom = Math.max(...entries.map((e) => (e.u + e.v) * sy)) + 19;
  const left = mobile ? 10 : 252,
    y0 = mobile ? 155 : 12;
  const scale = Math.min((W - left - 12) / (43 * sx), (H - y0 - 12) / (bottom - top));
  const cx = (W + left - 12) / 2 - 5.5 * sx * scale,
    cy = (H + y0 - 12) / 2 - ((bottom + top) / 2) * scale;
  function point(u, v, z = 0) {
    return [cx + (u - v) * sx * scale, cy + ((u + v) * sy - z) * scale];
  }
  function poly(points, color, stroke) {
    ctx.beginPath();
    points.forEach(([x, y]) => ctx.lineTo(x, y));
    ctx.closePath();
    ctx.fillStyle = color;
    ctx.fill();
    if (stroke) {
      ctx.strokeStyle = stroke;
      ctx.lineWidth = 0.8;
      ctx.stroke();
    }
  }
  const colors = [
    ['#4cf9bf', '#18ba94', '#08796e'],
    ['#65eaff', '#10b9db', '#096999'],
    ['#98afff', '#6277ee', '#3e43b1'],
    ['#dfacff', '#a26afb', '#6032b0'],
  ];
  function city(t) {
    const stats = data.calendar_stats;
    const date = (s) =>
      new Date(s + 'T00:00:00Z').toLocaleDateString('en-US', {
        month: 'short',
        day: 'numeric',
        year: 'numeric',
        timeZone: 'UTC',
      });
    label('PUBLIC CONTRIBUTIONS', 26, 43, mobile ? 20 : 18, mint, 800, mobile ? 275 : 223);
    label(stats.total.toLocaleString('en-US'), 24, mobile ? 116 : 126, 82, ink, 900, 215);
    const details = [
      [stats.active_days, 'active days'],
      [stats.busiest_day, 'peak · ' + date(stats.busiest_date).split(',')[0]],
    ];
    details.forEach(([n, title], i) => {
      const x = mobile ? 316 : 26,
        y = mobile ? 54 + i * 53 : 229 + i * 61;
      label(n, x, y, 34, i ? violet : blue, 800, 62);
      label(title, x + 68, y - 3, mobile ? 23 : 19, ink, 600, mobile ? 185 : 150);
    });
    if (!mobile)
      label(date(stats.period_start) + ' – ' + date(stats.period_end), 26, 161, 17, secondary, 600, 227);
    const ly = mobile ? H - 29 : H - 39;
    if (!mobile) label('DAILY ACTIVITY', 26, ly - 39, 17, secondary, 700);
    const lx = mobile ? 112 : 26;
    label('Less', lx, ly, mobile ? 24 : 17, secondary);
    [dark ? '#34466a' : '#bacce3', ...colors.map((c) => c[1])].forEach((color, i) =>
      rect(
        lx + (mobile ? 72 : 44) + i * (mobile ? 39 : 25),
        ly - (mobile ? 22 : 16),
        mobile ? 32 : 20,
        mobile ? 25 : 20,
        5,
        color,
      ),
    );
    label('More', lx + (mobile ? 276 : 174), ly, mobile ? 24 : 17, secondary);
    const sweep = t * 54 - 6;
    ctx.save();
    if (mobile) ctx.translate(0, -38);
    poly(
      [point(-0.5, -0.5), point(26.5, -0.5), point(26.5, 15.5), point(-0.5, 15.5)],
      dark ? '#070d20' : '#9cb2d2',
    );
    for (const v of [7.18, 7.82]) {
      poly([point(-0.45, v), point(26.4, v), point(26.4, v + 0.09), point(-0.45, v + 0.09)], blue);
      glow(...point(13 - 13 * Math.cos(2 * pi * t), v), 12, '#52eaffbb');
    }
    for (const { u, v, i, count, h, norm } of entries) {
      const corners = (z) => [
        point(u - 0.46, v - 0.46, z),
        point(u + 0.46, v - 0.46, z),
        point(u + 0.46, v + 0.46, z),
        point(u - 0.46, v + 0.46, z),
      ];
      const base = corners(0);
      const dist = u - v + 15 - sweep;
      poly(base, Math.abs(dist) < 1.4 ? (dark ? '#306080' : '#9ce5fc') : dark ? '#1a2a46' : '#deeaf8');
      if (!count) continue;
      const [roof, lit, shade] = colors[Math.min(3, Math.floor(norm * 4))];
      // Rebuild one narrow band at a time. All towers reach full height at rest.
      const z = h * (1 - 0.76 * Math.max(0, 1 - Math.abs(dist - 1) / 4) ** 2);
      const r = corners(z);
      poly([base[3], base[2], r[2], r[3]], lit);
      poly([base[1], base[2], r[2], r[1]], shade);
      for (let k = 6; k < z - 4; k += 7) {
        for (let j = 0; j < 3; j++) {
          if (Math.sin(i * 31 + k + j * 4 + t * 2 * pi) < 0.1 && Math.abs(dist) > 2) continue;
          const b = v - 0.34 + j * 0.27;
          poly(
            [
              point(u + 0.46, b, k),
              point(u + 0.46, b + 0.15, k),
              point(u + 0.46, b + 0.15, k + 3),
              point(u + 0.46, b, k + 3),
            ],
            '#daffff',
          );
        }
      }
      poly(r, roof, '#ffffff88');
      if (Math.abs(dist) < 2.5) glow(...point(u, v, z), 24, '#b4fcffef');
    }
    ctx.restore();
  }
  window.setProgress = async (t) => {
    if (kind === 'hero') await photo.decode();
    ctx.fillStyle = dark ? '#0d1117' : '#ffffff';
    ctx.fillRect(0, 0, W, H);
    ctx.save();
    rect(0, 0, W, H, 22, dark ? '#0d162b' : '#f3f7ff');
    ctx.clip();
    glow(130, 0, 420, dark ? '#11cba448' : '#1afaca32');
    glow(W - 80, H, 410, dark ? '#b85cff48' : '#9e66ff35');
    if (kind === 'hero') hero(t);
    else city(t);
    ctx.restore();
    ctx.beginPath();
    ctx.roundRect(1, 1, W - 2, H - 2, 21);
    ctx.strokeStyle = gradient(0, 0, W, H, mint + '99', blue + '55', violet + '99');
    ctx.lineWidth = 2;
    ctx.stroke();
  };
}

function buildPage(data, job) {
  const payload = JSON.stringify(data).replaceAll('<', '\\u003c');
  return `<!doctype html><meta charset="utf-8"><body style="margin:0;background:${job.mode === 'dark' ? '#0d1117' : 'white'}">
    <canvas data-width="${job.w}" data-height="${job.h}" width="${Math.round(job.w * job.scale)}" height="${Math.round(job.h * job.scale)}"></canvas>
    <script>(${scene})(${payload},'${job.kind}',${job.mode === 'dark'},${job.mobile})</script>`;
}

async function run() {
  const args = parseArgs(process.argv);
  const data = JSON.parse(fs.readFileSync(args.data, 'utf-8'));
  // Cache only public input digests. Each scene has independent dependencies.
  const stateFile = path.join(args.outDir, 'render-state.json');
  const state = fs.existsSync(stateFile) ? JSON.parse(fs.readFileSync(stateFile, 'utf8')) : {};
  const renderer = fs.readFileSync(new URL(import.meta.url));
  const pending = new Set();
  for (const kind of ['hero', 'city']) {
    const isCity = kind === 'city';
    if (isCity && (!data.calendar_synced || data.calendar_days.length !== 365)) continue;
    const inputs = isCity
      ? [data.calendar_days, data.calendar_stats]
      : [data.username, data.name, data.roles, data.quick, data.portrait_data_uri];
    const digest = createHash('sha256')
      .update(renderer)
      .update(process.platform)
      .update(JSON.stringify(inputs))
      .digest('hex');
    const complete = ['dark', 'light'].every((mode) =>
      ['', 'mobile'].every((layout) =>
        ['.gif', '-static.png'].every(
          (suffix) =>
            fs.statSync(path.join(args.outDir, mode, layout, kind + suffix), { throwIfNoEntry: false })?.size,
        ),
      ),
    );
    if (complete && state[kind] === digest) continue;
    pending.add(kind);
    state[kind] = digest;
  }
  if (!pending.size) {
    console.log('No changed media inputs.');
    return;
  }
  const chrome = findChrome();
  const tmpRoot = fs.mkdtempSync(path.join(os.tmpdir(), 'aurora-render-'));
  const port = 9300 + Math.floor(Math.random() * 400);

  const proc = spawn(
    chrome,
    [
      '--headless=new',
      '--disable-gpu',
      '--disable-dev-shm-usage',
      '--disable-crash-reporter',
      '--hide-scrollbars',
      `--remote-debugging-port=${port}`,
      `--user-data-dir=${path.join(tmpRoot, 'profile')}`,
      'about:blank',
    ],
    { stdio: 'ignore' },
  );

  try {
    for (let i = 0; i < 50; i++) {
      try {
        const r = await fetch(`http://127.0.0.1:${port}/json/version`);
        if (r.ok) break;
      } catch {}
      await sleep(200);
    }
    const pages = await (await fetch(`http://127.0.0.1:${port}/json/list`)).json();
    const cdp = new CDP(pages.find((p) => p.type === 'page').webSocketDebuggerUrl);
    await cdp.ready;
    await cdp.send('Page.enable');
    await cdp.send('Runtime.enable');

    const jobs = [];
    for (const mode of ['dark', 'light']) {
      for (const mobile of [false, true]) {
        jobs.push({
          kind: 'hero',
          scale: mobile ? 1.1 : 1.25,
          mode,
          mobile,
          w: mobile ? 586 : 924,
          h: mobile ? 374 : 278,
          frames: 56,
          fps: 14,
          colors: 256,
          pick: 12,
        });
        if (data.calendar_synced && data.calendar_days.length === 365) {
          jobs.push({
            kind: 'city',
            scale: mobile ? 1.2 : 1.5,
            mode,
            mobile,
            w: mobile ? 586 : 924,
            h: mobile ? 554 : 460,
            frames: 75,
            fps: 15,
            colors: 224,
            pick: 0,
          });
        } else console.warn('Incomplete calendar, preserving existing city.');
      }
    }

    for (const j of jobs) {
      if (!pending.has(j.kind)) continue;
      const modeDir = path.join(args.outDir, j.mode, j.mobile ? 'mobile' : '');
      console.log(`Rendering ${modeDir}/${j.kind}`);
      fs.mkdirSync(modeDir, { recursive: true });
      const htmlPath = path.join(tmpRoot, `${j.kind}-${j.mode}-${j.mobile}.html`);
      const framesDir = path.join(tmpRoot, `frames-${j.kind}-${j.mode}-${j.mobile}`);
      fs.mkdirSync(framesDir, { recursive: true });
      fs.writeFileSync(htmlPath, buildPage(data, j), 'utf-8');

      await cdp.send('Emulation.setDeviceMetricsOverride', {
        width: j.w,
        height: j.h,
        deviceScaleFactor: 1,
        mobile: false,
      });
      const loaded = cdp.once('Page.loadEventFired');
      await cdp.send('Page.navigate', { url: fileUrl(htmlPath) });
      await loaded;
      await sleep(220);

      for (let i = 0; i < j.frames; i++) {
        const evaluation = await cdp.send('Runtime.evaluate', {
          expression: `window.setProgress(${(i / j.frames).toFixed(6)}).then(() => document.querySelector('canvas').toDataURL())`,
          returnByValue: true,
          awaitPromise: true,
        });
        if (evaluation.exceptionDetails) throw new Error(JSON.stringify(evaluation.exceptionDetails));
        const buf = Buffer.from(evaluation.result.value.split(',')[1], 'base64');
        fs.writeFileSync(path.join(framesDir, `f_${String(i).padStart(3, '0')}.png`), buf);
        if (i === j.pick) {
          fs.writeFileSync(path.join(modeDir, `${j.kind}-static.png`), buf);
        }
      }

      const gifPath = path.join(modeDir, `${j.kind}.gif`);
      const pattern = path.join(framesDir, 'f_%03d.png');
      execFileSync(
        'ffmpeg',
        [
          '-y',
          '-loglevel',
          'error',
          '-framerate',
          String(j.fps),
          '-i',
          pattern,
          '-filter_complex',
          `split[s0][s1];[s0]palettegen=max_colors=${j.colors}:stats_mode=full[p];[s1][p]paletteuse=dither=bayer:bayer_scale=5:diff_mode=rectangle`,
          '-loop',
          '0',
          gifPath,
        ],
        { stdio: ['ignore', 'ignore', 'inherit'] },
      );
      const kb = (fs.statSync(gifPath).size / 1024).toFixed(0);
      const pngKb = (fs.statSync(path.join(modeDir, `${j.kind}-static.png`)).size / 1024).toFixed(0);
      console.log(`[ok] ${modeDir}/${j.kind}.gif (${kb} KB) + ${j.kind}-static.png (${pngKb} KB)`);
    }

    fs.writeFileSync(stateFile, JSON.stringify(state, null, 2) + '\n');
    cdp.close();
  } finally {
    if (proc.exitCode === null && proc.signalCode === null) {
      const stopped = new Promise(resolve => proc.once('exit', resolve));
      proc.kill();
      await Promise.race([stopped, sleep(2000)]);
    }
    fs.rmSync(tmpRoot, { recursive: true, force: true, maxRetries: 5 });
  }
}

run().catch((err) => {
  if (process.env.GITHUB_ACTIONS) {
    const message = String(err.message).slice(0, 500).replaceAll('%', '%25').replace(/[\r\n]/g, ' ');
    console.error(`::error::Media generation failed: ${message}`);
  }
  console.error(err);
  process.exit(1);
});
