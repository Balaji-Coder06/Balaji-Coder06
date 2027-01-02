#!/usr/bin/env node
/**
 * Aurora Nexus (Hybrid) — Zero-dependency animated GIF + static PNG renderer.
 *
 * Uses headless Chromium/Chrome over CDP WebSocket + ffmpeg palette optimization
 * to render crisp, dual-theme (dark + light), reliably looping GitHub GIFs:
 *   - assets/{dark,light}/hero.gif          (Editorial Aurora masthead)
 *   - assets/{dark,light}/city.gif          (Nocturne Atlas 21° skyline + searchlight)
 *   - assets/{dark,light}/hero-static.png   (Accessible reduced-motion fallback)
 *   - assets/{dark,light}/city-static.png   (Accessible reduced-motion fallback)
 */

import { spawn, execFileSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';

function parseArgs(argv) {
  const out = { data: '', outDir: 'assets' };
  for (let i = 2; i < argv.length; i++) {
    if (argv[i] === '--data' && argv[i + 1]) out.data = argv[++i];
    else if (argv[i] === '--out-dir' && argv[i + 1]) out.outDir = argv[++i];
  }
  if (!out.data) throw new Error('Usage: node scripts/render_media.mjs --data <payload.json> [--out-dir assets]');
  return out;
}

function findChrome() {
  const envPath = process.env.CHROME_PATH || process.env.CHROMIUM_PATH;
  if (envPath && fs.existsSync(envPath)) return envPath;
  const candidates = process.platform === 'win32'
    ? [
        'C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe',
        'C:\\Program Files (x86)\\Google\\Chrome\\Application\\chrome.exe',
        'C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe',
        'C:\\Program Files\\Microsoft\\Edge\\Application\\msedge.exe',
      ]
    : [
        '/usr/bin/google-chrome',
        '/usr/bin/chromium',
        '/usr/bin/chromium-browser',
        '/snap/bin/chromium',
      ];
  for (const c of candidates) {
    if (fs.existsSync(c)) return c;
  }
  // Check PATH via which
  try {
    const cmd = process.platform === 'win32' ? 'where.exe' : 'which';
    const res = execFileSync(cmd, [process.platform === 'win32' ? 'chrome' : 'google-chrome'], { stdio: ['ignore', 'pipe', 'ignore'] })
      .toString().trim().split(/\r?\n/)[0];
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
      const wrap = (p) => { clearTimeout(timer); res(p); };
      this.events.set(method, [...(this.events.get(method) || []), wrap]);
    });
  }
  close() { this.ws.close(); }
}

// ---------------------------------------------------------------------------
// 1. Editorial Aurora Hero (Dark + Light, independent square portrait)
// ---------------------------------------------------------------------------

function buildHeroHtml(data, mode) {
  const dark = mode === 'dark';
  const pal = dark
    ? {
        bg0: '#0B0F17', bg1: '#0F1522', bg2: '#0C121D',
        grid: 'rgba(148,163,184,0.055)',
        r1: 'rgba(16,185,129,0.30)', r2: 'rgba(34,211,238,0.24)', r3: 'rgba(99,102,241,0.22)',
        beamMid: 'rgba(45,212,191,0.95)',
        handle: '#2DD4BF', name: '#F8FAFC', role: '#E2E8F0',
        track: 'rgba(148,163,184,0.20)', prog: '#2DD4BF',
        wave: 'rgba(45,212,191,0.82)',
        ring0: '#2DD4BF', ring1: '#38BDF8', ring2: '#818CF8',
        border: 'rgba(148,163,184,0.24)',
        glow: 'rgba(45,212,191,',
      }
    : {
        bg0: '#FAF9F6', bg1: '#F0FDFA', bg2: '#EFF6FF',
        grid: 'rgba(15,23,42,0.045)',
        r1: 'rgba(13,148,136,0.22)', r2: 'rgba(2,132,199,0.18)', r3: 'rgba(79,70,229,0.15)',
        beamMid: 'rgba(15,118,110,0.90)',
        handle: '#0F766E', name: '#0F172A', role: '#334155',
        track: 'rgba(15,23,42,0.12)', prog: '#0F766E',
        wave: 'rgba(15,118,110,0.78)',
        ring0: '#0F766E', ring1: '#0369A1', ring2: '#4F46E5',
        border: 'rgba(15,23,42,0.14)',
        glow: 'rgba(15,118,110,',
      };

  const roles = JSON.stringify(data.roles || ['Software Developer', 'Open Source Contributor', 'CS Undergraduate']);
  const loc = data.location ? ` · ${data.location}` : '';
  const handleLine = `@${data.username}${loc}`;

  return `<!doctype html>
<html><head><meta charset="utf-8"><style>
*{box-sizing:border-box;margin:0;padding:0}
body{width:896px;height:224px;overflow:hidden;background:${dark ? '#0D1117' : '#FFFFFF'};font-family:'Segoe UI',-apple-system,'DejaVu Sans',Inter,sans-serif}
canvas{display:block}
</style></head><body>
<canvas id="c" width="896" height="224"></canvas>
<script>
const canvas = document.getElementById('c');
const ctx = canvas.getContext('2d');
const W = 896, H = 224;
const P = ${JSON.stringify(pal)};
const ROLES = ${roles};
const HANDLE = ${JSON.stringify(handleLine)};
const NAME = ${JSON.stringify(data.name || data.username)};
const avatar = new Image();
let avatarReady = false;
avatar.onload = () => { avatarReady = true; window.setProgress(0); };
avatar.src = ${JSON.stringify(data.portrait_data_uri || '')};

window.setProgress = function(t) {
  const phase = t * Math.PI * 2;
  ctx.clearRect(0, 0, W, H);

  ctx.beginPath(); ctx.roundRect(0, 0, W, H, 16);
  const bg = ctx.createLinearGradient(0, 0, W, H);
  bg.addColorStop(0, P.bg0); bg.addColorStop(0.55, P.bg1); bg.addColorStop(1, P.bg2);
  ctx.fillStyle = bg; ctx.fill();

  ctx.save();
  ctx.beginPath(); ctx.roundRect(0, 0, W, H, 16); ctx.clip();

  // Subtle architectural grid
  ctx.strokeStyle = P.grid; ctx.lineWidth = 1;
  for (let x = 64; x < W; x += 64) { ctx.beginPath(); ctx.moveTo(x, 0); ctx.lineTo(x, H); ctx.stroke(); }
  for (let y = 56; y < H; y += 56) { ctx.beginPath(); ctx.moveTo(0, y); ctx.lineTo(W, y); ctx.stroke(); }

  // Sweeping Aurora Silk Ribbons (unmistakable calm loop)
  const ribbons = [
    { color: P.r1, y: 66, amp: 24, thick: 92, shift: phase },
    { color: P.r2, y: 112, amp: 26, thick: 78, shift: phase + 2.0 },
    { color: P.r3, y: 152, amp: 18, thick: 68, shift: phase + 3.8 },
  ];
  for (const rb of ribbons) {
    ctx.save();
    ctx.filter = 'blur(26px)';
    const xS = 280 + Math.sin(rb.shift) * 190 + Math.cos(phase) * 130;
    ctx.beginPath();
    ctx.moveTo(xS - 290, rb.y + Math.sin(rb.shift) * rb.amp);
    ctx.bezierCurveTo(xS - 80, rb.y - rb.amp * 1.4, xS + 140, rb.y + rb.amp * 1.5, xS + 380, rb.y + Math.cos(rb.shift) * rb.amp);
    ctx.strokeStyle = rb.color; ctx.lineWidth = rb.thick; ctx.lineCap = 'round'; ctx.stroke();
    ctx.restore();
  }

  // Sweeping top hairline beam
  const beamX = ((t) % 1) * (W + 320) - 160;
  const bm = ctx.createLinearGradient(beamX - 160, 0, beamX + 160, 0);
  bm.addColorStop(0, 'rgba(45,212,191,0)');
  bm.addColorStop(0.5, P.beamMid);
  bm.addColorStop(1, 'rgba(99,102,241,0)');
  ctx.fillStyle = bm; ctx.fillRect(beamX - 160, 0, 320, 2.5);

  // Preserved square personal photograph (rounded 16px, calm breathing halo)
  const ax = 32, ay = 32, as = 160, ar = 16;
  const glowA = 0.24 + 0.26 * (0.5 + 0.5 * Math.sin(phase));
  ctx.save();
  ctx.shadowColor = P.glow + glowA.toFixed(2) + ')';
  ctx.shadowBlur = 18 + 10 * (0.5 + 0.5 * Math.sin(phase));
  ctx.beginPath(); ctx.roundRect(ax, ay, as, as, ar);
  ctx.fillStyle = '#1E293B'; ctx.fill();
  ctx.restore();

  if (avatarReady) {
    ctx.save();
    ctx.beginPath(); ctx.roundRect(ax, ay, as, as, ar); ctx.clip();
    ctx.drawImage(avatar, ax, ay, as, as);
    ctx.restore();
  }
  const ring = ctx.createLinearGradient(
    ax + Math.cos(phase) * 80, ay + Math.sin(phase) * 80,
    ax + as - Math.cos(phase) * 80, ay + as - Math.sin(phase) * 80
  );
  ring.addColorStop(0, P.ring0); ring.addColorStop(0.5, P.ring1); ring.addColorStop(1, P.ring2);
  ctx.beginPath(); ctx.roundRect(ax - 1.5, ay - 1.5, as + 3, as + 3, ar + 1.5);
  ctx.strokeStyle = ring; ctx.lineWidth = 2.6; ctx.stroke();

  // Clean editorial typography (zero filler, zero redundant stat cards!)
  const tx = 224;
  ctx.fillStyle = P.handle;
  ctx.font = "700 14.5px 'SFMono-Regular', 'DejaVu Sans Mono', Consolas, monospace";
  ctx.fillText(HANDLE, tx, 70);

  ctx.fillStyle = P.name;
  ctx.font = "800 56px 'Segoe UI', 'DejaVu Sans', Inter, sans-serif";
  ctx.fillText(NAME, tx, 128);

  // Smooth cycling role crossfade (legible even in static snapshot!)
  const rPos = t * ROLES.length;
  const rIdx = Math.floor(rPos) % ROLES.length;
  const rFrac = rPos - Math.floor(rPos);
  let rAlpha = 1, rY = 0;
  if (rFrac < 0.12) { rAlpha = rFrac / 0.12; rY = (1 - rAlpha) * 6; }
  else if (rFrac > 0.88) { rAlpha = (1 - rFrac) / 0.12; rY = -(1 - rAlpha) * 6; }
  ctx.save();
  ctx.globalAlpha = Math.max(0.05, rAlpha);
  ctx.fillStyle = P.role;
  ctx.font = "500 20px 'Segoe UI', 'DejaVu Sans', Inter, sans-serif";
  ctx.fillText(ROLES[rIdx], tx, 164 + rY);
  ctx.restore();

  // Minimal progress rule
  ctx.fillStyle = P.track; ctx.fillRect(tx, 184, 168, 2.5);
  const segW = 168 / ROLES.length;
  ctx.fillStyle = P.prog;
  ctx.fillRect(tx + ((t * (168 - segW))), 184, segW, 2.5);

  // Calm living waveform accent on bottom-right
  const wx0 = W - 208, wy0 = 158;
  ctx.beginPath();
  for (let i = 0; i <= 48; i++) {
    const x = wx0 + i * 3.7;
    const env = Math.sin((i / 48) * Math.PI);
    const y = wy0 + Math.sin(i * 0.36 - phase * 2) * 14 * env + Math.sin(i * 0.18 + phase) * 6 * env;
    if (i === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
  }
  ctx.strokeStyle = P.wave; ctx.lineWidth = 2.2; ctx.stroke();

  ctx.restore();
  ctx.beginPath(); ctx.roundRect(0.75, 0.75, W - 1.5, H - 1.5, 16);
  ctx.strokeStyle = P.border; ctx.lineWidth = 1.2; ctx.stroke();
};
window.setProgress(0);
</script></body></html>`;
}

// ---------------------------------------------------------------------------
// 2. Nocturne Atlas 21° Contribution City (Dedicated Dark & Light Palettes!)
// ---------------------------------------------------------------------------

function buildCityHtml(data, mode) {
  const dark = mode === 'dark';
  const days = data.calendar_days || [];
  const stats = data.calendar_stats || { total: 0, active_days: 0, busiest_day: 0, busiest_date: '', period_start: '', period_end: '' };

  function fmtMonth(iso) {
    if (!iso) return '';
    const d = new Date(iso + 'T00:00:00Z');
    return d.toLocaleString('en-US', { month: 'short', year: 'numeric', timeZone: 'UTC' }).toUpperCase();
  }
  function fmtDay(iso) {
    if (!iso) return '';
    const d = new Date(iso + 'T00:00:00Z');
    return d.toLocaleString('en-US', { month: 'short', day: 'numeric', timeZone: 'UTC' }).toUpperCase();
  }

  const periodTxt = stats.period_start ? `${fmtMonth(stats.period_start)} – ${fmtMonth(stats.period_end)}` : 'ROLLING 365 DAYS';
  const peakLbl = stats.busiest_day > 0 ? `PEAK · ${fmtDay(stats.busiest_date)} (${stats.busiest_day})` : '';

  const pal = dark
    ? {
        pageBg: '#0D1117', sky0: '#070912', sky1: '#0C1226', sky2: '#090D1C',
        auroraA: 'rgba(45,212,191,0.16)', auroraB: 'rgba(167,139,250,0.14)',
        beamMid: 'rgba(56,189,248,0.22)',
        title: '#F8FAFC', sub: '#94A3B8', total: '#2DD4BF', accent: '#38BDF8',
        platTop: '#0E162B', platEdge: 'rgba(56,189,248,0.28)', platL: '#0B1324', platR: '#070C19',
        ave: 'rgba(56,189,248,0.75)',
        zTop: '#162138', zL: '#10182B', zR: '#0B1120', zEdge: 'rgba(56,189,248,0.14)',
        peakRGB: [245, 158, 11], lowRGB: [22, 185, 175], hiRGB: [139, 92, 246],
        edgeGlint: 'rgba(224,242,254,0.92)', edgeNorm: 'rgba(125,211,252,0.28)',
        winA: 'rgba(125,211,252,', winB: 'rgba(253,224,71,',
        spire: 'rgba(253,224,71,0.90)', spireDot: '#FEF08A', spireText: '#FEF9C3',
        border: 'rgba(56,189,248,0.30)',
        foot: 'rgba(148,163,184,0.82)',
      }
    : {
        pageBg: '#FFFFFF', sky0: '#F8FAFC', sky1: '#EEF2FF', sky2: '#F0FDFA',
        auroraA: 'rgba(15,118,110,0.10)', auroraB: 'rgba(67,56,202,0.09)',
        beamMid: 'rgba(3,105,161,0.16)',
        title: '#0F172A', sub: '#475569', total: '#0F766E', accent: '#0369A1',
        platTop: '#E2E8F0', platEdge: 'rgba(15,23,42,0.18)', platL: '#CBD5E1', platR: '#94A3B8',
        ave: 'rgba(3,105,161,0.72)',
        zTop: '#CBD5E1', zL: '#B4C2D4', zR: '#9AAABE', zEdge: 'rgba(15,23,42,0.12)',
        peakRGB: [180, 83, 9], lowRGB: [15, 118, 110], hiRGB: [67, 56, 202],
        edgeGlint: 'rgba(255,255,255,0.95)', edgeNorm: 'rgba(15,23,42,0.16)',
        winA: 'rgba(255,255,255,', winB: 'rgba(254,243,199,',
        spire: 'rgba(180,83,9,0.90)', spireDot: '#B45309', spireText: '#78350F',
        border: 'rgba(15,23,42,0.16)',
        foot: '#475569',
      };

  return `<!doctype html>
<html><head><meta charset="utf-8"><style>
*{box-sizing:border-box;margin:0;padding:0}
body{width:896px;height:388px;overflow:hidden;background:${pal.pageBg};font-family:'Segoe UI',-apple-system,'DejaVu Sans',Inter,sans-serif}
canvas{display:block}
</style></head><body>
<canvas id="c" width="896" height="388"></canvas>
<script>
const canvas = document.getElementById('c');
const ctx = canvas.getContext('2d');
const W = 896, H = 388;
const P = ${JSON.stringify(pal)};
const DAYS = ${JSON.stringify(days)};
const STATS = ${JSON.stringify(stats)};
const PERIOD = ${JSON.stringify(periodTxt)};
const PEAK_LBL = ${JSON.stringify(peakLbl)};
const MAX_C = Math.max(...DAYS.map(d => d.count), 1);

function lerp(a,b,t){ return a + (b-a)*t; }

const ANG = 21 * Math.PI / 180;
const COSA = Math.cos(ANG), SINA = Math.sin(ANG);
const SPLIT = 27, AVE = 1.6, STEP = 18.0, HW = STEP * 0.43;

const seq = DAYS.length ? DAYS : Array.from({length:365}, () => ({date:'',count:0}));
const entries = seq.map((d, idx) => {
  const w = Math.floor(idx / 7), dow = idx % 7;
  const u = w < SPLIT ? w : (w - SPLIT);
  const v = w < SPLIT ? dow : (dow + 7 + AVE);
  const norm = d.count > 0 ? Math.sqrt(d.count) / Math.sqrt(MAX_C) : 0;
  const maxH = d.count > 0 ? (14 + norm * 112) : 3.5;
  return { idx, date: d.date, count: d.count, u, v, norm, maxH, isPeak: DAYS.length > 0 && d.count === MAX_C && MAX_C > 0, isRecent: idx >= seq.length - 5 && d.count > 0 };
});

function proj(u, v, z=0){ return [(u - v)*COSA, (u + v)*SINA - z]; }
let minX=1e9, maxX=-1e9, minY=1e9, maxY=-1e9;
for (const e of entries) {
  const su = e.u*STEP, sv = e.v*STEP;
  for (const du of [-HW, HW]) for (const dv of [-HW, HW]) {
    const [bx, by] = proj(su+du, sv+dv, -8);
    const [tx, ty] = proj(su+du, sv+dv, e.maxH+18);
    minX=Math.min(minX,bx,tx); maxX=Math.max(maxX,bx,tx);
    minY=Math.min(minY,by,ty); maxY=Math.max(maxY,by,ty);
  }
}
const ZX1=28, ZX2=W-28, ZY1=70, ZY2=H-38;
const SCALE = Math.min((ZX2-ZX1)/(maxX-minX), (ZY2-ZY1)/(maxY-minY));
const OX = (ZX1+ZX2)*0.5 - (minX+maxX)*0.5*SCALE;
const OY = (ZY1+ZY2)*0.5 - (minY+maxY)*0.5*SCALE;
function pt(u,v,z=0){ const [x,y] = proj(u,v,z); return [OX+x*SCALE, OY+y*SCALE]; }

function poly(pts, fill, stroke=null, lw=0.6){
  ctx.beginPath();
  pts.forEach(([x,y],i) => i===0 ? ctx.moveTo(x,y) : ctx.lineTo(x,y));
  ctx.closePath();
  ctx.fillStyle = fill; ctx.fill();
  if (stroke) { ctx.strokeStyle = stroke; ctx.lineWidth = lw; ctx.stroke(); }
}

entries.sort((a,b) => (a.u+a.v) - (b.u+b.v));

window.setProgress = function(t) {
  const phase = t * Math.PI * 2;
  ctx.clearRect(0, 0, W, H);

  const sky = ctx.createLinearGradient(0, 0, 0, H);
  sky.addColorStop(0, P.sky0); sky.addColorStop(0.58, P.sky1); sky.addColorStop(1, P.sky2);
  ctx.fillStyle = sky;
  ctx.beginPath(); ctx.roundRect(0, 0, W, H, 16); ctx.fill();

  ctx.save();
  ctx.beginPath(); ctx.roundRect(0, 0, W, H, 16); ctx.clip();

  // Gentle swaying aurora curtains
  for (let i = 0; i < 20; i++) {
    const x = 60 + i * 42 + Math.sin(phase + i * 0.45) * 16;
    const h = 92 + Math.sin(phase * 2 + i * 0.8) * 26;
    const g = ctx.createLinearGradient(x, 0, x, h);
    g.addColorStop(0, 'rgba(0,0,0,0)');
    g.addColorStop(0.4, i % 2 === 0 ? P.auroraA : P.auroraB);
    g.addColorStop(1, 'rgba(0,0,0,0)');
    ctx.fillStyle = g;
    ctx.fillRect(x - 19, 0, 38, h);
  }

  // Sweeping diagonal searchlight beam
  const beamX = -120 + t * (W + 240);
  const bg = ctx.createLinearGradient(beamX - 96, 0, beamX + 96, 0);
  bg.addColorStop(0, 'rgba(0,0,0,0)');
  bg.addColorStop(0.5, P.beamMid);
  bg.addColorStop(1, 'rgba(0,0,0,0)');
  ctx.save();
  ctx.transform(1, 0, -0.22, 1, 80, 0);
  ctx.fillStyle = bg;
  ctx.fillRect(beamX - 96, 0, 192, H);
  ctx.restore();

  // Clean Editorial Header (zero section numbers!)
  ctx.fillStyle = P.title;
  ctx.font = "700 20px 'Segoe UI', 'DejaVu Sans', Inter, sans-serif";
  ctx.fillText('Contribution City', 28, 36);
  ctx.fillStyle = P.sub;
  ctx.font = "500 12.5px 'SFMono-Regular', 'DejaVu Sans Mono', Consolas, monospace";
  ctx.fillText('Rolling 365-day public skyline', 28, 56);

  ctx.textAlign = 'right';
  ctx.fillStyle = P.total;
  ctx.font = "800 24px 'SFMono-Regular', 'DejaVu Sans Mono', Consolas, monospace";
  ctx.fillText(String(STATS.total ?? '—'), W - 28, 36);
  ctx.fillStyle = P.sub;
  ctx.font = "500 12px 'SFMono-Regular', 'DejaVu Sans Mono', Consolas, monospace";
  ctx.fillText(\`public contributions · \${STATS.active_days ?? '—'} active days\`, W - 28, 55);
  ctx.textAlign = 'left';

  // Reflective isometric plinth
  const pad = STEP * 0.65;
  const maxU = (SPLIT - 1) * STEP;
  const maxV = (13 + AVE) * STEP;
  poly([pt(-pad,-pad,0), pt(maxU+pad,-pad,0), pt(maxU+pad,maxV+pad,0), pt(-pad,maxV+pad,0)], P.platTop, P.platEdge, 1.1);
  poly([pt(-pad,maxV+pad,0), pt(maxU+pad,maxV+pad,0), pt(maxU+pad,maxV+pad,-9), pt(-pad,maxV+pad,-9)], P.platL);
  poly([pt(maxU+pad,-pad,0), pt(maxU+pad,maxV+pad,0), pt(maxU+pad,maxV+pad,-9), pt(maxU+pad,-pad,-9)], P.platR);

  // Moving avenue light dash
  const avMid = ((6.5 + 7 + AVE - 0.5) * 0.5) * STEP;
  const a1 = pt(-pad * 0.8, avMid, 0.5), a2 = pt(maxU + pad * 0.8, avMid, 0.5);
  ctx.save();
  ctx.strokeStyle = P.ave; ctx.lineWidth = 2.1;
  ctx.setLineDash([14, 14]); ctx.lineDashOffset = -t * 112;
  ctx.beginPath(); ctx.moveTo(a1[0], a1[1]); ctx.lineTo(a2[0], a2[1]); ctx.stroke();
  ctx.restore();

  let peakAnchor = null;
  for (const e of entries) {
    const su = e.u * STEP, sv = e.v * STEP;
    const [cxScreen] = pt(su, sv, 0);
    const beamDist = Math.abs(cxScreen - (beamX + 20));
    const glint = e.count > 0 && beamDist < 78 ? (1 - beamDist / 78) : 0;
    const waveH = 1.0 + (e.count > 0 ? 0.08 * Math.sin(phase * 2 - e.u * 0.28) : 0);
    const h = e.maxH * waveH + glint * (e.count > 0 ? 8 : 0);

    let topC, leftC, rightC, edgeC;
    if (e.count <= 0) {
      topC = P.zTop; leftC = P.zL; rightC = P.zR; edgeC = P.zEdge;
    } else {
      const gB = glint * 55;
      const r0 = e.isPeak ? P.peakRGB[0] : lerp(P.lowRGB[0], P.hiRGB[0], e.norm);
      const g0 = e.isPeak ? P.peakRGB[1] : lerp(P.lowRGB[1], P.hiRGB[1], e.norm);
      const b0 = e.isPeak ? P.peakRGB[2] : lerp(P.lowRGB[2], P.hiRGB[2], e.norm);
      topC = \`rgb(\${Math.min(255,Math.round(r0+(${dark ? 35 : 22})+gB))},\${Math.min(255,Math.round(g0+(${dark ? 38 : 24})+gB))},\${Math.min(255,Math.round(b0+(${dark ? 42 : 26})+gB))})\`;
      leftC = \`rgb(\${Math.min(255,Math.round(r0*${dark ? 0.58 : 0.78}+gB*0.4))},\${Math.min(255,Math.round(g0*${dark ? 0.58 : 0.78}+gB*0.4))},\${Math.min(255,Math.round(b0*${dark ? 0.58 : 0.78}+gB*0.4))})\`;
      rightC = \`rgb(\${Math.min(255,Math.round(r0*${dark ? 0.34 : 0.56}+gB*0.25))},\${Math.min(255,Math.round(g0*${dark ? 0.34 : 0.56}+gB*0.25))},\${Math.min(255,Math.round(b0*${dark ? 0.34 : 0.56}+gB*0.25))})\`;
      edgeC = glint > 0.2 ? P.edgeGlint : P.edgeNorm;
    }

    const bL = pt(su-HW, sv+HW, 0), bF = pt(su+HW, sv+HW, 0), bR = pt(su+HW, sv-HW, 0);
    const tB = pt(su-HW, sv-HW, h), tR = pt(su+HW, sv-HW, h), tF = pt(su+HW, sv+HW, h), tL = pt(su-HW, sv+HW, h);
    poly([bL, bF, tF, tL], leftC);
    poly([bF, bR, tR, tF], rightC);
    poly([tB, tR, tF, tL], topC, edgeC, glint > 0.3 ? 1.1 : 0.55);

    if (e.count >= 2 && h > 16) {
      const floors = Math.min(6, Math.floor((h - 5) / 11));
      for (let f = 0; f < floors; f++) {
        const zf = 6 + f * 10;
        const lv = Math.sin(phase * 2 + e.idx * 2.1 + f * 1.9);
        if (lv > -0.25 || glint > 0.25) {
          const wp = pt(su - HW * 0.25, sv + HW + 0.2, zf);
          const a = Math.min(1, 0.35 + glint * 0.55 + Math.max(0, lv) * 0.65);
          ctx.fillStyle = ((f + e.idx) % 3 === 0 ? P.winA : P.winB) + a.toFixed(2) + ')';
          ctx.fillRect(wp[0] - 1.7, wp[1] - 1.2, 3.2, 2.2);
        }
      }
    }

    if (e.isPeak && PEAK_LBL) {
      peakAnchor = { b: pt(su, sv, h), top: pt(su, sv, h + 22) };
    }
  }

  // Draw peak spire & high-contrast pill label ON TOP of all towers
  if (peakAnchor && PEAK_LBL) {
    const [bx, by] = peakAnchor.b;
    const [axTop, ayTop] = peakAnchor.top;
    ctx.strokeStyle = P.spire; ctx.lineWidth = 1.8;
    ctx.beginPath(); ctx.moveTo(bx, by); ctx.lineTo(axTop, ayTop); ctx.stroke();
    const rp = (t * 2) % 1;
    ctx.strokeStyle = P.spire; ctx.globalAlpha = 1 - rp; ctx.lineWidth = 2.1;
    ctx.beginPath(); ctx.arc(axTop, ayTop, 3 + rp * 16, 0, Math.PI * 2); ctx.stroke();
    ctx.globalAlpha = 1;
    ctx.fillStyle = P.spireDot;
    ctx.beginPath(); ctx.arc(axTop, ayTop, 3.5, 0, Math.PI * 2); ctx.fill();
    ctx.font = "700 11.5px 'SFMono-Regular', 'DejaVu Sans Mono', Consolas, monospace";
    const tw = ctx.measureText(PEAK_LBL).width;
    const pw = tw + 16, ph = 20, px = axTop - pw / 2, py = ayTop - 27;
    ctx.fillStyle = ${dark ? "'rgba(9,13,28,0.88)'" : "'rgba(255,255,255,0.92)'"};
    ctx.strokeStyle = P.spire; ctx.lineWidth = 1.1;
    ctx.beginPath(); ctx.roundRect(px, py, pw, ph, 10); ctx.fill(); ctx.stroke();
    ctx.fillStyle = P.spireText;
    ctx.textAlign = 'center';
    ctx.fillText(PEAK_LBL, axTop, py + 14);
    ctx.textAlign = 'left';
  }

  ctx.fillStyle = P.foot;
  ctx.font = "500 11.5px 'SFMono-Regular', 'DejaVu Sans Mono', Consolas, monospace";
  ctx.fillText('SOURCE: PUBLIC GITHUB CONTRIBUTION GRAPH · H1 BACK / H2 FRONT', 28, H - 14);
  ctx.textAlign = 'right';
  ctx.fillStyle = P.accent;
  ctx.fillText(PERIOD, W - 28, H - 14);
  ctx.textAlign = 'left';

  ctx.restore();
  ctx.beginPath(); ctx.roundRect(0.75, 0.75, W - 1.5, H - 1.5, 16);
  ctx.strokeStyle = P.border; ctx.lineWidth = 1.2; ctx.stroke();
};
window.setProgress(0);
</script></body></html>`;
}

async function run() {
  const args = parseArgs(process.argv);
  const data = JSON.parse(fs.readFileSync(args.data, 'utf-8'));
  const chrome = findChrome();
  const tmpRoot = fs.mkdtempSync(path.join(os.tmpdir(), 'aurora-render-'));
  const port = 9300 + Math.floor(Math.random() * 400);

  const proc = spawn(chrome, [
    '--headless=new', '--disable-gpu', '--no-sandbox', '--disable-dev-shm-usage',
    '--disable-crash-reporter', '--hide-scrollbars',
    `--remote-debugging-port=${port}`,
    `--user-data-dir=${path.join(tmpRoot, 'profile')}`,
    'about:blank',
  ], { stdio: 'ignore' });

  try {
    for (let i = 0; i < 50; i++) {
      try { const r = await fetch(`http://127.0.0.1:${port}/json/version`); if (r.ok) break; } catch {}
      await sleep(200);
    }
    const pages = await (await fetch(`http://127.0.0.1:${port}/json/list`)).json();
    const cdp = new CDP(pages.find((p) => p.type === 'page').webSocketDebuggerUrl);
    await cdp.ready;
    await cdp.send('Page.enable');
    await cdp.send('Runtime.enable');

    const jobs = [
      { kind: 'hero', mode: 'dark',  w: 896, h: 224, frames: 30, fps: 10, colors: 80, pick: 6 },
      { kind: 'hero', mode: 'light', w: 896, h: 224, frames: 30, fps: 10, colors: 80, pick: 6 },
      { kind: 'city', mode: 'dark',  w: 896, h: 388, frames: 42, fps: 10, colors: 96, pick: 20 },
      { kind: 'city', mode: 'light', w: 896, h: 388, frames: 42, fps: 10, colors: 96, pick: 20 },
    ];

    for (const j of jobs) {
      const modeDir = path.join(args.outDir, j.mode);
      fs.mkdirSync(modeDir, { recursive: true });
      const htmlPath = path.join(tmpRoot, `${j.kind}-${j.mode}.html`);
      const framesDir = path.join(tmpRoot, `frames-${j.kind}-${j.mode}`);
      fs.mkdirSync(framesDir, { recursive: true });
      fs.writeFileSync(htmlPath, j.kind === 'hero' ? buildHeroHtml(data, j.mode) : buildCityHtml(data, j.mode), 'utf-8');

      await cdp.send('Emulation.setDeviceMetricsOverride', { width: j.w, height: j.h, deviceScaleFactor: 1, mobile: false });
      const loaded = cdp.once('Page.loadEventFired');
      await cdp.send('Page.navigate', { url: fileUrl(htmlPath) });
      await loaded;
      await sleep(220);

      for (let i = 0; i < j.frames; i++) {
        await cdp.send('Runtime.evaluate', { expression: `window.setProgress(${(i / j.frames).toFixed(6)});`, awaitPromise: true });
        const shot = await cdp.send('Page.captureScreenshot', { format: 'png', clip: { x: 0, y: 0, width: j.w, height: j.h, scale: 1 } });
        const buf = Buffer.from(shot.data, 'base64');
        fs.writeFileSync(path.join(framesDir, `f_${String(i).padStart(3, '0')}.png`), buf);
        if (i === j.pick) {
          fs.writeFileSync(path.join(modeDir, `${j.kind}-static.png`), buf);
        }
      }

      const gifPath = path.join(modeDir, `${j.kind}.gif`);
      const pattern = path.join(framesDir, 'f_%03d.png');
      execFileSync('ffmpeg', [
        '-y', '-framerate', String(j.fps), '-i', pattern,
        '-filter_complex', `split[s0][s1];[s0]palettegen=max_colors=${j.colors}:stats_mode=diff[p];[s1][p]paletteuse=dither=bayer:bayer_scale=3:diff_mode=rectangle`,
        '-loop', '0', gifPath,
      ], { stdio: 'ignore' });
      const kb = (fs.statSync(gifPath).size / 1024).toFixed(0);
      const pngKb = (fs.statSync(path.join(modeDir, `${j.kind}-static.png`)).size / 1024).toFixed(0);
      console.log(`[ok] ${j.mode}/${j.kind}.gif (${kb} KB) + ${j.kind}-static.png (${pngKb} KB)`);
    }

    cdp.close();
  } finally {
    proc.kill();
    fs.rmSync(tmpRoot, { recursive: true, force: true });
  }
}

run().catch((err) => { console.error(err); process.exit(1); });
