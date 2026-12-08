"""The dashboard page, as a Python string literal.

Deliberately not a bundled data file. The spec's only `datas` entry is a 41-byte build
artifact, and the repo's one real source asset (`assets/speak-summary.md`) is clone-resident
by design, which cannot work for a frozen EXE living in `%LOCALAPPDATA%` with no reliable
path back to the clone. The `_MEIPASS` lookup that would be needed degrades silently to a
default on OSError, and the same silent degrade here would mean a blank page served by a
healthy daemon. A string literal cannot be forgotten in a spec edit.

A raw string, so the backslash escapes in the script reach the browser unchanged rather
than being eaten by Python first. Never put three double quotes inside it.

`__TS_TOKEN__` is substituted at serve time. The page is same-origin, and no route sends
CORS headers, so cross-origin script cannot read the token out of it; that plus the Host
allowlist is what makes a write endpoint on an unauthenticated loopback port acceptable.

Self-contained on purpose: no external scripts, fonts or images, and no build step.
Palette is Catppuccin Mocha, matching the rest of the stack.

Tabs: Status (cards, a 24-hour chart, live sessions, a speak box), Voices (every Kokoro
voice, auditioned in the browser, with the pool and the default editable), Projects (which
voice each project gets and why, with pins applied live), Timeline, Log and Settings.
"""

from __future__ import annotations

PAGE = r"""<!doctype html>
<html lang="en"><head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>terminal-stack TTS</title>
<style>
  :root {
    --base:#1e1e2e; --mantle:#181825; --crust:#11111b; --surface:#313244;
    --surface2:#45475a; --overlay:#6c7086; --text:#cdd6f4; --subtext:#a6adc8;
    --green:#a6e3a1; --yellow:#f9e2af; --red:#f38ba8; --peach:#fab387;
    --blue:#89b4fa; --mauve:#cba6f7; --teal:#94e2d5; --pink:#f5c2e7; --sky:#89dceb;
  }
  * { box-sizing:border-box; }
  body { margin:0; background:var(--base); color:var(--text);
         font:13px/1.5 ui-monospace,"Cascadia Code",Consolas,monospace; }
  header { display:flex; align-items:center; gap:10px; flex-wrap:wrap;
           padding:10px 16px; background:var(--mantle);
           border-bottom:1px solid var(--surface); position:sticky; top:0; z-index:5; }
  h1 { font-size:14px; margin:0 6px 0 0; font-weight:600; letter-spacing:.02em; }
  h1 .logo { color:var(--mauve); }
  .spacer { flex:1; }
  .pill { padding:2px 8px; border-radius:10px; background:var(--surface);
          color:var(--subtext); font-size:11px; white-space:nowrap; border:0; font-family:inherit; }
  .pill b { color:var(--text); font-weight:600; }
  .pill.good { color:var(--green); } .pill.warn { color:var(--yellow); }
  .pill.bad { color:var(--red); } .pill.mute { color:var(--crust); background:var(--peach); }
  button.pill { cursor:pointer; }
  button.pill:hover { background:var(--surface2); }
  button.pill.mute:hover { background:var(--yellow); }
  nav { display:flex; gap:2px; padding:0 16px; background:var(--mantle);
        border-bottom:1px solid var(--surface); position:sticky; top:43px; z-index:4;
        overflow-x:auto; }
  nav button { background:none; border:0; border-bottom:2px solid transparent;
               color:var(--subtext); padding:8px 14px; cursor:pointer; font:inherit;
               white-space:nowrap; }
  nav button:hover { color:var(--text); }
  nav button[aria-selected="true"] { color:var(--text); border-bottom-color:var(--mauve); }
  nav kbd { color:var(--overlay); font-size:10px; margin-left:4px; }
  main { padding:12px 16px 60px; max-width:1500px; }
  section[hidden] { display:none; }
  h3 { font-size:11px; margin:18px 0 8px; color:var(--overlay); text-transform:uppercase;
       letter-spacing:.08em; font-weight:600; }
  .grid { display:grid; grid-template-columns:repeat(auto-fill,minmax(210px,1fr)); gap:10px; }
  .card { background:var(--mantle); border:1px solid var(--surface); border-radius:6px;
          padding:10px 12px; }
  .card h2 { font-size:11px; margin:0 0 6px; color:var(--overlay);
             text-transform:uppercase; letter-spacing:.08em; font-weight:600; }
  .card .v { font-size:16px; } .card .n { color:var(--subtext); font-size:11px; margin-top:4px; }
  .split { display:grid; grid-template-columns:minmax(0,3fr) minmax(280px,2fr); gap:12px; }
  @media (max-width:1000px) { .split { grid-template-columns:1fr; } }
  .chart { display:flex; align-items:flex-end; gap:3px; height:110px; padding:8px 10px 0;
           background:var(--mantle); border:1px solid var(--surface); border-radius:6px; }
  .chart .bar { flex:1; display:flex; flex-direction:column-reverse; height:100%;
                position:relative; min-width:4px; }
  .chart .bar i { display:block; width:100%; border-radius:2px 2px 0 0; }
  .chart .bar .s { background:var(--green); } .chart .bar .o { background:var(--surface2); }
  .chart .bar:hover::after { content:attr(data-tip); position:absolute; bottom:100%;
      left:50%; transform:translateX(-50%); background:var(--crust); color:var(--text);
      padding:2px 6px; border-radius:4px; white-space:nowrap; font-size:11px; z-index:2; }
  .axis { display:flex; justify-content:space-between; color:var(--overlay); font-size:10px;
          padding:2px 10px 0; }
  table { width:100%; border-collapse:collapse; background:var(--mantle);
          border:1px solid var(--surface); border-radius:6px; overflow:hidden; }
  th { text-align:left; color:var(--overlay); font-weight:600; font-size:11px;
       text-transform:uppercase; letter-spacing:.06em; padding:6px 10px;
       border-bottom:1px solid var(--surface); white-space:nowrap; }
  td { padding:5px 10px; border-top:1px solid var(--base); vertical-align:middle; }
  tr:hover td { background:#24243a; }
  td.num { text-align:right; color:var(--subtext); }
  .dim { color:var(--overlay); }
  .stream { background:var(--mantle); border:1px solid var(--surface); border-radius:6px;
            height:calc(100vh - 190px); overflow-y:auto; padding:6px 0; }
  .row { display:flex; gap:10px; padding:1px 12px; white-space:pre-wrap;
         word-break:break-word; align-items:baseline; }
  .row:hover { background:var(--surface); }
  .row .rp { visibility:hidden; }
  .row:hover .rp { visibility:visible; }
  .t { color:var(--overlay); flex:0 0 auto; }
  .who { color:var(--blue); flex:0 0 auto; cursor:pointer; }
  .who:hover { text-decoration:underline; }
  .m { flex:1; }
  .cont { color:var(--overlay); padding-left:34px; }
  .lv-warning .m { color:var(--yellow); } .lv-error .m, .lv-critical .m { color:var(--red); }
  .lv-debug { color:var(--overlay); }
  .d { flex:0 0 96px; }
  .d-spoken { color:var(--green); } .d-deduped, .d-muted, .d-cooldown { color:var(--overlay); }
  .d-suppressed_dnd { color:var(--peach); }
  .d-failed, .d-synth_failed, .d-play_failed, .d-dropped_stale { color:var(--red); }
  .tools { display:flex; gap:8px; align-items:center; margin-bottom:10px; flex-wrap:wrap; }
  input[type=search], input[type=text], input[type=number], input[type=password], select,
  textarea { background:var(--mantle); border:1px solid var(--surface); color:var(--text);
      border-radius:4px; padding:4px 8px; font:inherit; }
  input:focus, select:focus, textarea:focus { outline:1px solid var(--mauve); }
  input[type=search] { min-width:200px; }
  input[type=range] { accent-color:var(--mauve); vertical-align:middle; }
  input[type=checkbox] { accent-color:var(--mauve); }
  textarea { width:100%; resize:vertical; min-height:54px; }
  button.act { background:var(--surface); border:0; color:var(--text); font:inherit;
        border-radius:4px; padding:4px 10px; cursor:pointer; white-space:nowrap; }
  button.act:hover { background:var(--surface2); }
  button.act[aria-pressed="true"] { background:var(--mauve); color:var(--mantle); }
  button.act.primary { background:var(--mauve); color:var(--mantle); }
  button.act.primary:hover { background:var(--pink); }
  button.act.danger { background:var(--red); color:var(--mantle); }
  button.act.small { padding:1px 7px; font-size:12px; }
  button.act:disabled { opacity:.5; cursor:default; }
  .seg { display:inline-flex; border-radius:4px; overflow:hidden; }
  .seg button.act { border-radius:0; }
  .note { color:var(--subtext); font-size:11px; }
  .empty { color:var(--overlay); padding:14px 12px; }
  fieldset { border:1px solid var(--surface); border-radius:6px; margin:0 0 12px;
             padding:10px 12px; background:var(--mantle); }
  legend { color:var(--overlay); font-size:11px; text-transform:uppercase;
           letter-spacing:.08em; padding:0 6px; }
  .f { display:grid; grid-template-columns:260px 1fr; gap:10px; align-items:start;
       padding:5px 0; border-top:1px solid var(--base); }
  .f:first-of-type { border-top:0; }
  .f > label { color:var(--subtext); padding-top:4px; }
  .f .hint { color:var(--overlay); font-size:11px; }
  .f .over { color:var(--peach); font-size:11px; }
  .f.dirty > label { color:var(--yellow); }
  .warnbar { background:var(--surface); border-left:3px solid var(--yellow);
             padding:6px 10px; margin-bottom:10px; font-size:12px; }
  .infobar { background:var(--mantle); border:1px solid var(--surface);
             border-left:3px solid var(--blue); padding:6px 10px; margin-bottom:10px;
             font-size:12px; display:flex; gap:10px; align-items:center; flex-wrap:wrap; }
  .errbar { background:var(--surface); border-left:3px solid var(--red);
            padding:6px 10px; margin-bottom:10px; font-size:12px; }
  .savebar { position:sticky; bottom:0; background:var(--mantle);
             border-top:1px solid var(--surface); padding:8px 0; display:flex; gap:8px;
             align-items:center; }
  pre.result { background:var(--mantle); border:1px solid var(--surface); border-radius:6px;
               padding:10px; white-space:pre-wrap; margin:8px 0 0; }
  code { color:var(--teal); }

  /* voices */
  .vgrid { display:grid; grid-template-columns:repeat(auto-fill,minmax(200px,1fr)); gap:8px; }
  .voice { background:var(--mantle); border:1px solid var(--surface); border-radius:8px;
           padding:10px 12px; display:flex; flex-direction:column; gap:6px;
           transition:border-color .15s, transform .15s; }
  .voice:hover { border-color:var(--surface2); }
  .voice.playing { border-color:var(--mauve); box-shadow:0 0 0 1px var(--mauve) inset; }
  .voice.loading { border-color:var(--overlay); }
  .voice.missing { opacity:.55; }
  .voice .top { display:flex; align-items:center; gap:8px; }
  .voice .name { font-size:15px; font-weight:600; flex:1; overflow:hidden;
                 text-overflow:ellipsis; white-space:nowrap; }
  .voice .id { color:var(--overlay); font-size:11px; }
  .voice .badges { display:flex; gap:4px; flex-wrap:wrap; min-height:18px; }
  .voice .btns { display:flex; gap:4px; flex-wrap:wrap; }
  .avatar { width:30px; height:30px; border-radius:50%; display:flex; align-items:center;
            justify-content:center; font-weight:700; color:var(--crust); flex:0 0 auto; }
  .b { font-size:10px; padding:0 6px; border-radius:8px; background:var(--surface);
       color:var(--subtext); white-space:nowrap; }
  .b.def { background:var(--yellow); color:var(--crust); }
  .b.pool { background:var(--teal); color:var(--crust); }
  .b.pin { background:var(--mauve); color:var(--crust); }
  .b.auto { background:var(--blue); color:var(--crust); }
  .b.warn { background:var(--peach); color:var(--crust); }
  .b.live { background:var(--green); color:var(--crust); }
  .eq { display:inline-flex; gap:2px; align-items:flex-end; height:14px; width:16px;
        visibility:hidden; }
  .playing .eq { visibility:visible; }
  .eq span { width:3px; background:var(--mauve); animation:eq .8s ease-in-out infinite; }
  .eq span:nth-child(2) { animation-delay:.2s; } .eq span:nth-child(3) { animation-delay:.4s; }
  @keyframes eq { 0%,100% { height:3px; } 50% { height:14px; } }
  .chips { display:inline-flex; gap:4px; flex-wrap:wrap; }
  .chip { background:var(--surface); color:var(--subtext); border:0; border-radius:12px;
          padding:2px 10px; cursor:pointer; font:inherit; font-size:12px; }
  .chip[aria-pressed="true"] { background:var(--blue); color:var(--crust); }
  .toggle { display:inline-flex; align-items:center; gap:6px; cursor:pointer;
            background:var(--mantle); border:1px solid var(--surface); border-radius:6px;
            padding:5px 10px; }
  .toggle input { margin:0; }
  td select { max-width:220px; }
  .dot { display:inline-block; width:8px; height:8px; border-radius:50%;
         background:var(--green); margin-right:4px; }

  #toasts { position:fixed; right:16px; bottom:16px; display:flex; flex-direction:column;
            gap:6px; z-index:20; }
  .toast { background:var(--crust); border:1px solid var(--surface2); border-radius:6px;
           padding:8px 12px; max-width:420px; box-shadow:0 4px 18px #0008;
           animation:in .18s ease-out; }
  .toast.err { border-color:var(--red); color:var(--red); }
  .toast.ok { border-color:var(--green); }
  @keyframes in { from { transform:translateY(8px); opacity:0; } }
  #nowplaying { display:none; }
  #nowplaying.on { display:inline-flex; align-items:center; gap:6px; }
  #nowplaying .eq { visibility:visible; }
</style></head><body>

<header>
  <h1><span class="logo">&#9835;</span> terminal-stack TTS</h1>
  <span class="pill" id="p-state">connecting...</span>
  <button class="pill" id="p-mute" title="Toggle mute (m)"></button>
  <span class="pill" id="p-engine"></span>
  <span class="pill" id="p-mode"></span>
  <span class="pill" id="p-silent"></span>
  <span class="spacer"></span>
  <span class="pill" id="nowplaying"><span class="eq"><span></span><span></span><span></span></span>
    <span id="np-text"></span></span>
  <button class="pill" id="p-stop" title="Stop all audio (Esc)">&#9632; stop</button>
  <span class="pill" id="p-ver"></span>
</header>

<nav role="tablist">
  <button role="tab" data-tab="status" aria-selected="true">Status<kbd>1</kbd></button>
  <button role="tab" data-tab="voices" aria-selected="false">Voices<kbd>2</kbd></button>
  <button role="tab" data-tab="projects" aria-selected="false">Projects<kbd>3</kbd></button>
  <button role="tab" data-tab="timeline" aria-selected="false">Timeline<kbd>4</kbd></button>
  <button role="tab" data-tab="log" aria-selected="false">Log<kbd>5</kbd></button>
  <button role="tab" data-tab="settings" aria-selected="false">Settings<kbd>6</kbd></button>
</nav>

<main>
  <!-- ── status ─────────────────────────────────────────────────────────── -->
  <section id="status">
    <div class="grid" id="cards"></div>
    <p class="note" id="status-note"></p>
    <div class="split">
      <div>
        <h3>Last 24 hours</h3>
        <div class="chart" id="chart"></div>
        <div class="axis"><span id="chart-from"></span><span>
          <span style="color:var(--green)">&#9632;</span> spoken
          <span style="color:var(--surface2)">&#9632;</span> held back</span>
          <span>now</span></div>
        <h3>Live sessions</h3>
        <div id="sessions"></div>
      </div>
      <div>
        <h3>Say something</h3>
        <fieldset>
          <textarea id="say-text" placeholder="Type a line. Ctrl+Enter speaks it."></textarea>
          <div class="tools" style="margin:8px 0 0">
            <select id="say-as" title="Speak as a project (its voice) or a specific voice"></select>
            <button class="act primary" id="say-go">Speak on speakers</button>
            <button class="act" id="say-preview">Preview here</button>
          </div>
          <div class="note">Speakers go through the daemon (ducks music, respects mute).
            Preview plays in this tab only.</div>
        </fieldset>
        <h3>Quick lines</h3>
        <div class="chips" id="quick"></div>
      </div>
    </div>
  </section>

  <!-- ── voices ─────────────────────────────────────────────────────────── -->
  <section id="voices" hidden>
    <div id="v-error"></div>
    <div class="infobar" id="v-summary"></div>
    <div class="tools">
      <input type="search" id="v-filter" placeholder="search voices (/)">
      <span class="chips" id="v-lang"></span>
      <span class="chips" id="v-sex"></span>
      <button class="chip" id="v-onlypool" aria-pressed="false">pool only</button>
    </div>
    <div class="tools">
      <input type="text" id="v-text" size="56"
        placeholder="Hello, I am {name}. This is how I sound.">
      <label class="note">speed <input type="range" id="v-speed" min="0.5" max="2" step="0.05"
        value="1"> <span id="v-speed-val">1.00</span></label>
      <span class="seg"><button class="act" id="v-out-tab" aria-pressed="true">in this tab</button
        ><button class="act" id="v-out-spk" aria-pressed="false">on speakers</button></span>
      <button class="act primary" id="v-playall">&#9654; Play all shown</button>
      <button class="act" id="v-shuffle">Surprise me</button>
    </div>
    <div class="vgrid" id="vgrid"></div>
  </section>

  <!-- ── projects ───────────────────────────────────────────────────────── -->
  <section id="projects" hidden>
    <div class="tools">
      <label class="toggle"><input type="checkbox" id="pj-byproject">
        a voice per project</label>
      <label class="toggle"><input type="checkbox" id="pj-persession">
        a voice per session</label>
      <span class="spacer"></span>
      <button class="act primary" id="pj-unique">Give every project its own voice</button>
      <button class="act" id="pj-cli">Copy as tstack commands</button>
    </div>
    <div id="pj-layer"></div>
    <div class="tools">
      <input type="search" id="pj-filter" placeholder="filter projects">
      <input type="text" id="pj-new" placeholder="add a project by name" size="26">
      <button class="act" id="pj-add">Add</button>
      <span class="note" id="pj-note"></span>
    </div>
    <div id="pj-table"></div>
    <p class="note">Projects come from the last 30 days of history plus live sessions. A pin wins
      over the pool; "auto" is the pool voice the name hashes to, the same every time.
      Changes apply to the very next line, no restart.</p>
  </section>

  <!-- ── timeline ───────────────────────────────────────────────────────── -->
  <section id="timeline" hidden>
    <div class="tools">
      <input type="search" id="tl-filter" placeholder="filter (project, session, line)">
      <select id="tl-decision"><option value="">every decision</option>
        <option>spoken</option><option>deduped</option><option>muted</option>
        <option>suppressed_dnd</option><option>coalesced</option><option>cooldown</option>
        <option>synth_failed</option><option>play_failed</option>
        <option>dropped_stale</option></select>
      <button class="act" id="tl-sort" aria-pressed="true">newest first</button>
      <button class="act" id="tl-follow" aria-pressed="true">following</button>
      <span class="note" id="tl-note"></span>
    </div>
    <div class="stream" id="tl"></div>
  </section>

  <!-- ── log ────────────────────────────────────────────────────────────── -->
  <section id="log" hidden>
    <div class="tools">
      <input type="search" id="lg-filter" placeholder="filter">
      <button class="act" id="lg-sort" aria-pressed="true">newest first</button>
      <button class="act" id="lg-follow" aria-pressed="true">following</button>
      <button class="act" id="lg-clear">clear</button>
      <span class="note" id="lg-note"></span>
    </div>
    <div class="stream" id="lg"></div>
  </section>

  <!-- ── settings ───────────────────────────────────────────────────────── -->
  <section id="settings" hidden>
    <div class="warnbar">
      These are <b>machine-local overrides</b> written to
      <code>~/.claude/tts/local.json</code>. They win over the saved settings and survive
      every apply, but they do not travel to your other machines. For a setting that
      should propagate, use <code>tstack config tts ...</code> from WSL. A field showing an
      override has a <b>use saved</b> button that removes it.
    </div>
    <div class="tools"><input type="search" id="st-filter" placeholder="find a setting"></div>
    <div id="secrets"></div>
    <div id="fields"></div>
    <div class="savebar">
      <button class="act primary" id="save" disabled>Save</button>
      <button class="act" id="revert" disabled>Discard changes</button>
      <span class="note" id="save-note"></span>
    </div>
  </section>
</main>
<div id="toasts"></div>

<script>
const TOKEN = "__TS_TOKEN__";
const $ = (id) => document.getElementById(id);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => (
  {"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));

/* ── plumbing ─────────────────────────────────────────────────────────────── */
async function get(url) {
  const res = await fetch(url, { headers: { 'Accept': 'application/json' } });
  if (!res.ok) throw new Error(url + ' -> ' + res.status);
  return res.json();
}
async function post(url, body) {
  const res = await fetch(url, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', 'X-TS-Token': TOKEN },
    body: JSON.stringify(body || {}),
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.error || (url + ' -> ' + res.status));
  return data;
}
function toast(msg, kind) {
  const el = document.createElement('div');
  el.className = 'toast ' + (kind || '');
  el.textContent = msg;
  $('toasts').appendChild(el);
  setTimeout(() => el.remove(), kind === 'err' ? 7000 : 3200);
}
const fail = (err) => toast(String(err && err.message || err), 'err');
const ago = (ts) => ts ? secs(Date.now() / 1000 - ts) : 'never';
const secs = (n) => {
  if (n === null || n === undefined || n === '-') return 'never';
  if (n < 90) return Math.round(n) + 's ago';
  if (n < 5400) return Math.round(n / 60) + 'm ago';
  if (n < 172800) return (n / 3600).toFixed(1) + 'h ago';
  return Math.round(n / 86400) + 'd ago';
};

/* ── tabs + keys ──────────────────────────────────────────────────────────── */
const TABS = ['status', 'voices', 'projects', 'timeline', 'log', 'settings'];
const loaded = {};
function showTab(name) {
  if (!TABS.includes(name)) name = 'status';
  document.querySelectorAll('nav button').forEach((o) =>
    o.setAttribute('aria-selected', String(o.dataset.tab === name)));
  for (const t of TABS) $(t).hidden = t !== name;
  if (location.hash !== '#' + name) history.replaceState(null, '', '#' + name);
  if (name === 'voices' && !loaded.voices) { loaded.voices = true; loadVoices(); }
  if (name === 'projects') loadProjects();
  if (name === 'settings' && !loaded.settings) { loaded.settings = true; loadSettings(); }
}
document.querySelectorAll('nav button').forEach((b) => b.onclick = () => showTab(b.dataset.tab));
window.addEventListener('hashchange', () => showTab(location.hash.slice(1)));
document.addEventListener('keydown', (e) => {
  const typing = /^(INPUT|TEXTAREA|SELECT)$/.test(e.target.tagName);
  if (e.key === 'Escape') { stopAll(); if (typing) e.target.blur(); return; }
  if (typing || e.ctrlKey || e.metaKey || e.altKey) return;
  if (e.key >= '1' && e.key <= '6') { showTab(TABS[+e.key - 1]); e.preventDefault(); }
  else if (e.key === 'm') { toggleMute(); }
  else if (e.key === '/') {
    const box = document.querySelector('section:not([hidden]) input[type=search]');
    if (box) { box.focus(); e.preventDefault(); }
  }
});

/* ── audio: previews play in the tab, one at a time, queued ───────────────── */
const player = { audio: null, gen: 0, url: null };
function nowPlaying(text) {
  $('nowplaying').className = 'pill' + (text ? ' on' : '');
  $('np-text').textContent = text || '';
}
function markVoice(id, cls) {
  document.querySelectorAll('.voice').forEach((c) => {
    c.classList.toggle('playing', cls === 'playing' && c.dataset.id === id);
    c.classList.toggle('loading', cls === 'loading' && c.dataset.id === id);
  });
}
function stopBrowser() {
  player.gen++;
  if (player.audio) { player.audio.pause(); player.audio = null; }
  if (player.url) { URL.revokeObjectURL(player.url); player.url = null; }
  markVoice(null); nowPlaying('');
}
function stopAll() {
  stopBrowser();
  post('/v1/stop').catch(() => {});
}
async function fetchSample(voice, text, speed) {
  const res = await fetch('/v1/voices/sample', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', 'X-TS-Token': TOKEN },
    body: JSON.stringify({ voice, text, speed }),
  });
  if (!res.ok) {
    const data = await res.json().catch(() => ({}));
    throw new Error(data.error || ('sample failed: ' + res.status));
  }
  return URL.createObjectURL(await res.blob());
}
function playUrl(url, gen) {
  return new Promise((resolve) => {
    if (gen !== player.gen) { URL.revokeObjectURL(url); return resolve(false); }
    const a = new Audio(url);
    player.audio = a; player.url = url;
    const done = () => { URL.revokeObjectURL(url); if (player.url === url) player.url = null;
                         resolve(gen === player.gen); };
    a.onended = done; a.onerror = done;
    a.play().catch(done);
  });
}
/* Each item: {voice, text, label}. The next sample is fetched while the current one plays,
   so a run of voices has no gap of synthesis time between them. */
async function playQueue(items, speed) {
  stopBrowser();
  const gen = player.gen;
  let next = items.length ? fetchSample(items[0].voice, items[0].text, speed) : null;
  for (let i = 0; i < items.length; i++) {
    const item = items[i];
    markVoice(item.voice, 'loading');
    nowPlaying(item.label + (items.length > 1 ? ` (${i + 1}/${items.length})` : ''));
    let url;
    try { url = await next; }
    catch (err) { fail(err); if (gen !== player.gen) return; url = null; }
    if (gen !== player.gen) { if (url) URL.revokeObjectURL(url); return; }
    next = i + 1 < items.length
      ? fetchSample(items[i + 1].voice, items[i + 1].text, speed) : null;
    if (next) next.catch(() => {});
    if (!url) continue;
    markVoice(item.voice, 'playing');
    const keepGoing = await playUrl(url, gen);
    if (!keepGoing) return;
  }
  markVoice(null); nowPlaying('');
}
async function speakOnSpeakers(text, voice, project) {
  try {
    const r = await post('/v1/speak', { text, voice: voice || '', project: project || '' });
    toast(r.muted ? 'Muted: nothing spoken (unmute first)' : 'Speaking on speakers',
          r.muted ? 'err' : 'ok');
  } catch (err) { fail(err); }
}

/* ── header + status ──────────────────────────────────────────────────────── */
let muted = false;
async function toggleMute() {
  try {
    const r = await post('/v1/mute', { enabled: !muted, by: 'dashboard' });
    muted = r.muted;
    toast(muted ? 'Muted' : 'Unmuted', 'ok');
    refreshStatus();
  } catch (err) { fail(err); }
}
$('p-mute').onclick = toggleMute;
$('p-stop').onclick = stopAll;

const card = (title, value, note) =>
  `<div class="card"><h2>${esc(title)}</h2><div class="v">${esc(value)}</div>` +
  (note ? `<div class="n">${esc(note)}</div>` : '') + `</div>`;

async function refreshStatus() {
  try {
    const [st, mu, sum] = await Promise.all([
      get('/v1/status'), get('/v1/mute'), get('/v1/history/summary')]);
    muted = !!mu.muted;
    $('p-state').textContent = 'daemon up';
    $('p-state').className = 'pill good';
    $('p-ver').innerHTML = 'build <b>' + esc(String(st.version).slice(0, 12)) + '</b>';
    $('p-mute').textContent = muted ? ('\u{1F507} ' + (mu.describe || 'MUTED')) : '\u{1F50A} not muted';
    $('p-mute').className = 'pill ' + (muted ? 'mute' : '');
    $('p-engine').innerHTML = 'engine <b>' + esc(st.lastEngine || '-') + '</b>';
    $('p-mode').innerHTML = 'summarizer <b>' + esc(st.summarizerMode) + '</b>';
    $('p-mode').className = 'pill ' + (st.summarizerDegraded ? 'warn' : '');
    $('p-silent').textContent = 'last spoke ' + secs(sum.daemon_silent_for);
    $('p-silent').className = 'pill ' + (sum.daemon_silent_for === null ? 'warn' : '');

    const cards = [
      card('Spoken (24h)', sum.spoken, 'durable, survives restarts'),
      card('Deduped (24h)', sum.deduped, 'one event, several hooks'),
      card('Duplicate bursts', sum.dupes, sum.dupes ? 'inspect the timeline' : 'none'),
      card('Queue', Array.isArray(st.queue) ? st.queue.length : st.queue, 'waiting to speak'),
      card('Audio', st.audio, 'duck state'),
      card('Engine', st.lastEngine || 'none yet', 'last synth'),
      card('This process', `${st.spoken} spoken / ${st.suppressed} suppressed`,
           'counters die with the daemon'),
      card('Music', st.musicMode, 'while speaking'),
    ];
    if (st.summarizerDegraded)
      cards.unshift(card('Summarizer degraded', st.summarizerDegraded + 'x',
                         st.summarizerLastDegrade || 'fell back to template'));
    $('cards').innerHTML = cards.join('');
    $('status-note').textContent = st.lastLine ? 'Last line: ' + st.lastLine : '';
  } catch (err) {
    $('p-state').textContent = 'daemon unreachable';
    $('p-state').className = 'pill bad';
    $('status-note').textContent = String(err);
  }
}

async function refreshChart() {
  try {
    const { hours } = await get('/v1/history/hourly?hours=24');
    const peak = Math.max(1, ...hours.map((h) => h.spoken + h.other));
    $('chart').innerHTML = hours.map((h) => {
      const when = new Date(h.ts * 1000);
      const tip = `${when.getHours()}:00  ${h.spoken} spoken, ${h.other} held back`;
      return `<div class="bar" data-tip="${esc(tip)}">` +
        `<i class="s" style="height:${(h.spoken / peak) * 100}%"></i>` +
        `<i class="o" style="height:${(h.other / peak) * 100}%"></i></div>`;
    }).join('');
    if (hours.length)
      $('chart-from').textContent = new Date(hours[0].ts * 1000).getHours() + ':00';
  } catch (err) { $('chart').innerHTML = `<div class="empty">${esc(err)}</div>`; }
}

async function refreshSessions() {
  try {
    const { sessions } = await get('/v1/sessions');
    if (!sessions.length) {
      $('sessions').innerHTML = '<div class="empty">No live sessions. A session appears ' +
        'with its first hook and expires after a few idle hours.</div>';
      return;
    }
    sessions.sort((a, b) => b.lastSeen - a.lastSeen);
    $('sessions').innerHTML = '<table><tr><th>Spoken as</th><th>Agent</th><th>State</th>' +
      '<th>Voice</th><th>Seen</th><th></th></tr>' + sessions.map((s) =>
        `<tr><td><span class="dot"></span>${esc(s.spoken)}</td>` +
        `<td class="dim">${esc(s.source || '')}</td><td>${esc(s.lastState || '')}</td>` +
        `<td>${esc(s.voice)} <span class="b ${s.voiceSource === 'pinned' ? 'pin' :
          s.voiceSource === 'pool' ? 'auto' : ''}">${esc(s.voiceSource)}</span></td>` +
        `<td class="dim">${esc(ago(s.lastSeen))}</td>` +
        `<td><button class="act small" data-hear="${esc(s.voice)}" ` +
        `data-proj="${esc(s.spoken)}">&#9654;</button></td></tr>`).join('') + '</table>';
    $('sessions').querySelectorAll('[data-hear]').forEach((b) => b.onclick = () =>
      playQueue([{ voice: b.dataset.hear, label: b.dataset.proj,
                   text: doneLine(b.dataset.proj) }]));
  } catch (err) { $('sessions').innerHTML = `<div class="empty">${esc(err)}</div>`; }
}

/* ── shared voice + project state ─────────────────────────────────────────── */
let V = null;          // /v1/voices
let P = null;          // /v1/projects
let doneTemplate = "Done in {project}. I'm waiting for you.";
const doneLine = (project) => doneTemplate.replace(/\{project\}/g, project);
const voiceById = (id) => (V && V.voices.find((v) => v.id === id)) || null;
const LANGS = { a: 'American', b: 'British', e: 'Spanish', f: 'French', h: 'Hindi',
                i: 'Italian', j: 'Japanese', p: 'Portuguese', z: 'Chinese' };
const HUES = ['#f38ba8', '#fab387', '#f9e2af', '#a6e3a1', '#94e2d5', '#89dceb',
              '#89b4fa', '#b4befe', '#cba6f7', '#f5c2e7'];
const hue = (s) => { let h = 0; for (const c of s) h = (h * 31 + c.charCodeAt(0)) >>> 0;
                     return HUES[h % HUES.length]; };

async function ensureVoices(force) {
  if (!V || force) V = await get('/v1/voices');
  return V;
}

/* ── speak box ────────────────────────────────────────────────────────────── */
async function fillSayAs() {
  try {
    await ensureVoices();
    const projects = P ? P.projects.map((p) => p.name) : [];
    const sel = $('say-as');
    const keep = sel.value;
    sel.innerHTML = '<option value="">default voice</option>' +
      (projects.length ? '<optgroup label="as a project">' + projects.map((p) =>
        `<option value="p:${esc(p)}">${esc(p)}</option>`).join('') + '</optgroup>' : '') +
      '<optgroup label="a voice">' + V.voices.filter((v) => v.available).map((v) =>
        `<option value="v:${esc(v.id)}">${esc(v.label)} (${esc(v.id)})</option>`).join('') +
      '</optgroup>';
    if (keep) sel.value = keep;
  } catch (err) { /* the speak box still works with the default voice */ }
}
function sayTarget() {
  const v = $('say-as').value;
  if (v.startsWith('p:')) {
    const name = v.slice(2);
    const proj = P && P.projects.find((p) => p.name === name);
    return { project: name, voice: proj ? proj.voice : '' };
  }
  if (v.startsWith('v:')) return { voice: v.slice(2) };
  return { voice: V ? V.default : '' };
}
$('say-go').onclick = () => {
  const text = $('say-text').value.trim();
  if (!text) return toast('Type something first', 'err');
  const t = sayTarget();
  speakOnSpeakers(text, t.voice, t.project);
};
$('say-preview').onclick = () => {
  const text = $('say-text').value.trim();
  if (!text) return toast('Type something first', 'err');
  const t = sayTarget();
  if (!t.voice) return toast('Pick a voice or a project', 'err');
  playQueue([{ voice: t.voice, text, label: t.project || t.voice }]);
};
$('say-text').onkeydown = (e) => {
  if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) { e.preventDefault(); $('say-go').click(); }
};
const QUICK = [
  "Done in {project}. I'm waiting for you.", 'Permission needed in {project}.',
  'Error in {project}. You may want to look.', 'I have a question for you.',
  'All tests pass and the branch is ready to merge.', 'The build is green. Ship it.',
];
$('quick').innerHTML = QUICK.map((q, i) =>
  `<button class="chip" data-q="${i}">${esc(q)}</button>`).join('');
$('quick').querySelectorAll('[data-q]').forEach((b) => b.onclick = () => {
  const t = sayTarget();
  $('say-text').value = QUICK[+b.dataset.q].replace(/\{project\}/g,
    t.project || 'terminal-stack');
  $('say-text').focus();
});

/* ── voices tab ───────────────────────────────────────────────────────────── */
const vf = { lang: 'en', sex: '', pool: false };
function voiceUsers() {
  const users = {};
  for (const p of (P ? P.projects : [])) (users[p.voice] = users[p.voice] || []).push(p.name);
  return users;
}
function shownVoices() {
  const q = $('v-filter').value.trim().toLowerCase();
  return V.voices.filter((v) => {
    if (vf.lang === 'en' && !v.english) return false;
    if (vf.lang && vf.lang !== 'en' && v.lang !== vf.lang) return false;
    if (vf.sex && v.sex !== vf.sex) return false;
    if (vf.pool && !v.inPool) return false;
    if (q && !(v.id + ' ' + v.label + ' ' + v.describe).toLowerCase().includes(q)) return false;
    return true;
  });
}
function sampleText(v) {
  const raw = $('v-text').value.trim() || 'Hello, I am {name}. This is how I sound.';
  return raw.replace(/\{name\}/g, v.label).replace(/\{project\}/g, 'terminal-stack');
}
const outSpeakers = () => $('v-out-spk').getAttribute('aria-pressed') === 'true';
function audition(list) {
  if (!list.length) return;
  if (outSpeakers()) {
    // The daemon has no queue for raw lines, so only the first goes to the speakers.
    speakOnSpeakers(sampleText(list[0]), list[0].id);
    if (list.length > 1) toast('Speakers play one voice at a time; use "in this tab" for a run');
    return;
  }
  playQueue(list.map((v) => ({ voice: v.id, text: sampleText(v), label: v.label })),
            +$('v-speed').value);
}
function renderVoiceFilters() {
  const langs = [...new Set(V.voices.map((v) => v.lang))].sort();
  const opts = [['en', 'English'], ['', 'All']].concat(
    langs.map((l) => [l, LANGS[l] || l.toUpperCase()]));
  $('v-lang').innerHTML = opts.map(([k, label]) =>
    `<button class="chip" data-lang="${esc(k)}" aria-pressed="${k === vf.lang}">` +
    `${esc(label)}</button>`).join('');
  $('v-sex').innerHTML = [['', 'any'], ['female', 'female'], ['male', 'male']].map(([k, l]) =>
    `<button class="chip" data-sex="${k}" aria-pressed="${k === vf.sex}">${l}</button>`).join('');
  $('v-lang').querySelectorAll('[data-lang]').forEach((b) => b.onclick = () => {
    vf.lang = b.dataset.lang; renderVoiceFilters(); renderVoices(); });
  $('v-sex').querySelectorAll('[data-sex]').forEach((b) => b.onclick = () => {
    vf.sex = b.dataset.sex; renderVoiceFilters(); renderVoices(); });
}
function renderVoiceSummary() {
  const english = V.voices.filter((v) => v.english && v.available).map((v) => v.id);
  $('v-summary').innerHTML =
    `<span>Default <b>${esc(V.default)}</b></span>` +
    `<span>Pool <b>${V.pool.length}</b> voice${V.pool.length === 1 ? '' : 's'}</span>` +
    `<span>Per project <b>${V.byProject ? 'on' : 'off'}</b></span>` +
    `<span>Engine <b>${esc(V.engine)}</b></span>` +
    `<span class="spacer"></span>` +
    `<button class="act small" id="v-pool-english">Pool = all ${english.length} English</button>` +
    `<button class="act small" id="v-pool-shown">Pool = shown</button>` +
    `<button class="act small" id="v-pool-clear">Clear pool</button>`;
  $('v-pool-english').onclick = () => setPool(english, 'every English voice');
  $('v-pool-shown').onclick = () =>
    setPool(shownVoices().filter((v) => v.available).map((v) => v.id), 'the shown voices');
  $('v-pool-clear').onclick = () => setPool([], 'nothing');
}
function renderVoices() {
  if (!V) return;
  const users = voiceUsers();
  const list = shownVoices();
  $('v-playall').textContent = `▶ Play all ${list.length} shown`;
  if (!list.length) {
    $('vgrid').innerHTML = '<div class="empty">No voice matches.</div>';
    return;
  }
  $('vgrid').innerHTML = list.map((v) => {
    const who = users[v.id] || [];
    const badges = [
      v.isDefault ? '<span class="b def">default</span>' : '',
      v.inPool ? '<span class="b pool">pool</span>' : '',
      !v.available ? '<span class="b warn">not in Kokoro</span>' : '',
      who.length ? `<span class="b pin" title="${esc(who.join(', '))}">` +
        `${who.length} project${who.length === 1 ? '' : 's'}</span>` : '',
    ].join('');
    return `<div class="voice${v.available ? '' : ' missing'}" data-id="${esc(v.id)}">
      <div class="top"><div class="avatar" style="background:${hue(v.id)}">` +
      `${esc(v.label.slice(0, 1))}</div>
        <div style="flex:1;min-width:0"><div class="name">${esc(v.label)}</div>
        <div class="id">${esc(v.id)} &middot; ${esc(v.describe)}</div></div>
        <span class="eq"><span></span><span></span><span></span></span></div>
      <div class="badges">${badges}</div>
      <div class="btns">
        <button class="act small primary" data-play="${esc(v.id)}">&#9654; play</button>
        <button class="act small" data-pool="${esc(v.id)}">${v.inPool ? '&minus; pool' : '+ pool'}</button>
        ${v.isDefault ? '' : `<button class="act small" data-def="${esc(v.id)}">make default</button>`}
      </div></div>`;
  }).join('');
  $('vgrid').querySelectorAll('[data-play]').forEach((b) => b.onclick = () =>
    audition([voiceById(b.dataset.play)]));
  $('vgrid').querySelectorAll('[data-pool]').forEach((b) => b.onclick = () => {
    const id = b.dataset.pool;
    const pool = V.pool.includes(id) ? V.pool.filter((x) => x !== id) : V.pool.concat([id]);
    setPool(pool, null);
  });
  $('vgrid').querySelectorAll('[data-def]').forEach((b) => b.onclick = async () => {
    try {
      await post('/v1/config/set', { updates: { 'kokoro.voice': b.dataset.def } });
      toast('Default voice is now ' + b.dataset.def, 'ok');
      await refreshVoiceData();
    } catch (err) { fail(err); }
  });
}
async function setPool(pool, what) {
  if (what && !confirm(`Set the voice pool to ${what} (${pool.length} voices)?`)) return;
  try {
    const r = await post('/v1/config/set', { updates: { 'voices.pool': pool } });
    if (r.errors && Object.keys(r.errors).length) throw new Error(JSON.stringify(r.errors));
    toast(`Pool: ${pool.length} voice${pool.length === 1 ? '' : 's'}`, 'ok');
    await refreshVoiceData();
  } catch (err) { fail(err); }
}
async function refreshVoiceData() {
  [V, P] = await Promise.all([get('/v1/voices'), get('/v1/projects')]);
  if (loaded.voices) { renderVoiceSummary(); renderVoices(); }
  if (!$('projects').hidden) renderProjects();
  fillSayAs();
}
async function loadVoices() {
  try {
    await ensureVoices(true);
    if (!P) P = await get('/v1/projects').catch(() => null);
    $('v-error').innerHTML = V.error
      ? `<div class="errbar">${esc(V.error)}. Showing only the voices your settings name; ` +
        'start Kokoro (<code>tstack services up kokoro</code>) to see and play the rest.</div>'
      : '';
    renderVoiceFilters(); renderVoiceSummary(); renderVoices();
  } catch (err) { $('vgrid').innerHTML = `<div class="empty">${esc(err)}</div>`; }
}
$('v-filter').oninput = () => renderVoices();
$('v-onlypool').onclick = () => {
  vf.pool = !vf.pool;
  $('v-onlypool').setAttribute('aria-pressed', String(vf.pool));
  renderVoices();
};
$('v-speed').oninput = () => { $('v-speed-val').textContent = (+$('v-speed').value).toFixed(2); };
$('v-out-tab').onclick = () => { $('v-out-tab').setAttribute('aria-pressed', 'true');
                                 $('v-out-spk').setAttribute('aria-pressed', 'false'); };
$('v-out-spk').onclick = () => { $('v-out-spk').setAttribute('aria-pressed', 'true');
                                 $('v-out-tab').setAttribute('aria-pressed', 'false'); };
$('v-playall').onclick = () => audition(shownVoices().filter((v) => v.available));
$('v-shuffle').onclick = () => {
  const pick = shownVoices().filter((v) => v.available);
  if (!pick.length) return;
  const v = pick[Math.floor(Math.random() * pick.length)];
  document.querySelector(`.voice[data-id="${v.id}"]`)?.scrollIntoView(
    { behavior: 'smooth', block: 'center' });
  audition([v]);
};

/* ── projects tab ─────────────────────────────────────────────────────────── */
const addedProjects = new Set();
function voiceOptions(selected, autoLabel) {
  const groups = {};
  for (const v of V.voices) {
    if (!v.available && v.id !== selected) continue;
    (groups[v.describe] = groups[v.describe] || []).push(v);
  }
  return `<option value="">${esc(autoLabel)}</option>` + Object.keys(groups).sort().map((g) =>
    `<optgroup label="${esc(g)}">` + groups[g].map((v) =>
      `<option value="${esc(v.id)}"${v.id === selected ? ' selected' : ''}>` +
      `${esc(v.label)} (${esc(v.id)})${v.inPool ? ' *' : ''}</option>`).join('') +
    '</optgroup>').join('');
}
function renderProjects() {
  if (!P || !V) return;
  $('pj-byproject').checked = P.byProject;
  $('pj-persession').checked = P.perSession;
  $('pj-layer').innerHTML = P.pinsLayer === 'local'
    ? '<div class="infobar">Pins made here are saved on this machine only ' +
      '(<code>local.json</code>), and they hide pins made with ' +
      '<code>tstack config tts voice-for</code>. <span class="spacer"></span>' +
      '<button class="act small" id="pj-copy2">Copy as tstack commands</button>' +
      '<button class="act small" id="pj-clearlocal">Drop dashboard pins</button></div>'
    : '';
  if ($('pj-clearlocal')) {
    $('pj-copy2').onclick = copyCli;
    $('pj-clearlocal').onclick = async () => {
      if (!confirm('Drop the pins made in this page and go back to the saved ones?')) return;
      try { await post('/v1/config/clear', { keys: ['voices.projects'] });
            toast('Back to the saved pins', 'ok'); await refreshVoiceData(); }
      catch (err) { fail(err); }
    };
  }
  const rows = P.projects.slice();
  for (const name of addedProjects)
    if (!rows.find((r) => r.name.toLowerCase() === name.toLowerCase()))
      rows.push({ name, spoken: 0, lastTs: null, sessions: 0, voice: P.default,
                  source: 'default', pinned: '', sessionVoices: [] });
  const q = $('pj-filter').value.trim().toLowerCase();
  const shown = rows.filter((r) => !q || r.name.toLowerCase().includes(q));
  const counts = {};
  for (const r of rows) counts[r.voice] = (counts[r.voice] || 0) + 1;
  $('pj-note').textContent = `${rows.length} project${rows.length === 1 ? '' : 's'}, ` +
    `${new Set(rows.map((r) => r.voice)).size} distinct voice(s)`;
  if (!shown.length) {
    $('pj-table').innerHTML = '<div class="empty">No projects yet. They appear after their ' +
      'first announcement, or add one by name above.</div>';
    return;
  }
  $('pj-table').innerHTML = '<table><tr><th>Project</th><th>Last heard</th>' +
    '<th class="num">Spoken 30d</th><th>Voice</th><th>Why</th><th></th></tr>' +
    shown.map((r) => {
      const auto = r.source === 'pinned'
        ? (P.byProject && P.pool.length ? 'auto (pool)' : `default (${P.default})`)
        : (r.source === 'pool' ? `auto: ${r.voice}` : `default: ${r.voice}`);
      const shared = counts[r.voice] > 1
        ? `<span class="b warn" title="shared with ${counts[r.voice] - 1} other project(s)">` +
          'shared</span>' : '';
      const why = r.source === 'pinned' ? '<span class="b pin">pinned</span>'
        : r.source === 'pool' ? '<span class="b auto">pool</span>' : '<span class="b">default</span>';
      return `<tr data-name="${esc(r.name)}">` +
        `<td>${r.sessions ? '<span class="dot" title="live session"></span>' : ''}` +
        `<b>${esc(r.name)}</b></td>` +
        `<td class="dim">${esc(ago(r.lastTs))}</td><td class="num">${r.spoken || 0}</td>` +
        `<td><select data-assign="${esc(r.name)}">${voiceOptions(r.pinned, auto)}</select></td>` +
        `<td>${why} ${shared}</td>` +
        `<td><button class="act small primary" data-try="${esc(r.name)}" ` +
        `title="preview here">&#9654;</button> ` +
        `<button class="act small" data-spk="${esc(r.name)}" ` +
        `title="say it on the speakers">&#128266;</button></td></tr>`;
    }).join('') + '</table>';
  $('pj-table').querySelectorAll('[data-assign]').forEach((s) => s.onchange = () =>
    assign(s.dataset.assign, s.value));
  $('pj-table').querySelectorAll('[data-try]').forEach((b) => b.onclick = () => {
    const r = rows.find((x) => x.name === b.dataset.try);
    playQueue([{ voice: r.voice, text: doneLine(r.name), label: r.name }]);
  });
  $('pj-table').querySelectorAll('[data-spk]').forEach((b) => b.onclick = () =>
    speakOnSpeakers(doneLine(b.dataset.spk), '', b.dataset.spk));
}
async function assign(project, voice) {
  try {
    const r = await post('/v1/voices/assign', { project, voice });
    toast(voice ? `${project} now speaks as ${r.voice}` : `${project}: back to ${r.source} (${r.voice})`,
          'ok');
    await refreshVoiceData();
    playQueue([{ voice: r.voice, text: doneLine(project), label: project }]);
  } catch (err) { fail(err); }
}
async function loadProjects() {
  try {
    await ensureVoices();
    P = await get('/v1/projects');
    renderProjects();
  } catch (err) { $('pj-table').innerHTML = `<div class="empty">${esc(err)}</div>`; }
}
$('pj-filter').oninput = () => renderProjects();
$('pj-add').onclick = () => {
  const name = $('pj-new').value.trim();
  if (!name || /[,=]/.test(name)) return toast('A project name without commas or =', 'err');
  addedProjects.add(name);
  $('pj-new').value = '';
  renderProjects();
};
$('pj-new').onkeydown = (e) => { if (e.key === 'Enter') $('pj-add').click(); };
for (const [id, key] of [['pj-byproject', 'voices.byProject'],
                         ['pj-persession', 'voices.perSession']]) {
  $(id).onchange = async () => {
    try {
      await post('/v1/config/set', { updates: { [key]: $(id).checked } });
      toast(`${key} ${$(id).checked ? 'on' : 'off'}, applied now`, 'ok');
      await refreshVoiceData();
    } catch (err) { fail(err); }
  };
}
$('pj-unique').onclick = async () => {
  const rows = P.projects;
  const candidates = (P.pool.length ? P.pool
    : V.voices.filter((v) => v.english && v.available).map((v) => v.id));
  if (!candidates.length) return toast('No voices to hand out', 'err');
  const pins = {};
  const used = new Set();
  for (const r of rows) if (r.pinned) { pins[r.name.toLowerCase()] = r.pinned; used.add(r.pinned); }
  const todo = rows.filter((r) => !r.pinned);
  for (const r of todo) {
    let pick = candidates.includes(r.voice) && !used.has(r.voice) ? r.voice
      : candidates.find((c) => !used.has(c));
    if (!pick) pick = candidates[Object.keys(pins).length % candidates.length];
    pins[r.name.toLowerCase()] = pick;
    used.add(pick);
  }
  const short = todo.length + rows.filter((r) => r.pinned).length > candidates.length;
  if (!confirm(`Pin ${todo.length} project(s) so each has its own voice` +
               (short ? ` (only ${candidates.length} voices, so some will still share)` : '') +
               '? Pinned projects keep their voice.')) return;
  const csv = Object.entries(pins).sort().map(([k, v]) => `${k}=${v}`).join(',');
  try {
    await post('/v1/config/set', { updates: { 'voices.projects': csv } });
    toast(`Pinned ${todo.length} project(s)`, 'ok');
    await refreshVoiceData();
  } catch (err) { fail(err); }
};
async function copyCli() {
  const lines = [];
  if (P.pool.length) lines.push(`tstack config tts voice-pool ${P.pool.join(',')}`);
  lines.push(`tstack config tts voice-by-project ${P.byProject ? 'on' : 'off'}`);
  for (const r of P.projects) if (r.pinned)
    lines.push(`tstack config tts voice-for ${r.name} ${r.pinned}`);
  const text = lines.join('\n');
  try { await navigator.clipboard.writeText(text); toast('Copied ' + lines.length +
    ' command(s). Run them in WSL to save everywhere.', 'ok'); }
  catch (err) { prompt('Copy these:', text); }
}
$('pj-cli').onclick = copyCli;

/* ── timeline + log ───────────────────────────────────────────────────────── */
/* Newest-first is the default for both streams, and new rows arrive at the top. "Following"
   therefore means "stay pinned to the newest end", which is the top in that order and the
   bottom in the other. Toggling the order just reverses the DOM, so no refetch is needed. */
function panel(boxId, sortId, followId, filterId, extra) {
  const box = $(boxId);
  const state = { newestFirst: true, following: true };
  $(sortId).onclick = () => {
    state.newestFirst = !state.newestFirst;
    $(sortId).setAttribute('aria-pressed', String(state.newestFirst));
    $(sortId).textContent = state.newestFirst ? 'newest first' : 'oldest first';
    for (const row of [...box.children].reverse()) box.appendChild(row);
    box.scrollTop = state.newestFirst ? 0 : box.scrollHeight;
  };
  $(followId).onclick = () => {
    state.following = !state.following;
    $(followId).setAttribute('aria-pressed', String(state.following));
    $(followId).textContent = state.following ? 'following' : 'paused';
  };
  const filter = () => {
    const q = $(filterId).value.trim().toLowerCase();
    for (const row of box.children)
      row.style.display = (!q || row.textContent.toLowerCase().includes(q)) &&
        (!extra || extra(row)) ? '' : 'none';
  };
  $(filterId).oninput = filter;
  return {
    box,
    /* `html` is one row. Callers pass rows oldest-first; each insert at the newest end
       leaves the newest row at the visible edge either way. */
    add(html) {
      const top = state.newestFirst;
      const atEdge = top ? box.scrollTop <= 40
                         : box.scrollTop + box.clientHeight >= box.scrollHeight - 40;
      box.insertAdjacentHTML(top ? 'afterbegin' : 'beforeend', html);
      while (box.childElementCount > 2000)
        (top ? box.lastElementChild : box.firstElementChild).remove();
      if (state.following && atEdge) box.scrollTop = top ? 0 : box.scrollHeight;
    },
    filter,
    clear() { box.innerHTML = ''; },
  };
}
const tl = panel('tl', 'tl-sort', 'tl-follow', 'tl-filter',
  (row) => !$('tl-decision').value || row.dataset.d === $('tl-decision').value);
const lg = panel('lg', 'lg-sort', 'lg-follow', 'lg-filter');
$('lg-clear').onclick = () => lg.clear();
$('tl-decision').onchange = () => tl.filter();
$('tl').addEventListener('click', (e) => {
  const who = e.target.closest('.who');
  if (who) { $('tl-filter').value = who.textContent; tl.filter(); return; }
  const rp = e.target.closest('.rp');
  if (rp) speakOnSpeakers(rp.dataset.line, '', rp.dataset.project);
});

let lastTs = 0;
const seen = new Set();
async function refreshTimeline() {
  try {
    const url = lastTs ? `/v1/history?limit=200&since=${lastTs}` : '/v1/history?limit=200';
    const data = await get(url);
    const rows = (data.rows || []).slice().reverse();   // API is newest first
    let added = 0;
    for (const r of rows) {
      if (seen.has(r.id)) continue;         // `since` is >=, so re-delivery happens
      seen.add(r.id);
      lastTs = Math.max(lastTs, r.ts);
      if (tl.box.querySelector('.empty')) tl.clear();
      const when = new Date(r.ts * 1000).toLocaleTimeString();
      const ms = r.play_ms ? ` ${(r.play_ms / 1000).toFixed(1)}s` : '';
      const replay = r.line
        ? `<button class="act small rp" title="say it again" data-line="${esc(r.line)}" ` +
          `data-project="${esc(r.project || '')}">&#8635;</button>` : '';
      tl.add(`<div class="row" data-d="${esc(r.decision)}"><span class="t">${esc(when)}</span>` +
        `<span class="d d-${esc(r.decision)}">${esc(r.decision)}</span>` +
        `<span class="who">${esc(r.project || r.session_key || '')}</span>` +
        `<span class="m">${esc(r.line || r.state || '')}` +
        `<span class="dim">${esc(r.engine ? ' ' + r.engine : '')}${esc(ms)}</span></span>` +
        `${replay}</div>`);
      added++;
    }
    if (added) tl.filter();
    if (!tl.box.childElementCount)
      // An empty result is ambiguous: history fails open and returns [] when its database
      // is unusable, so "all quiet" is not a safe thing to claim.
      tl.box.innerHTML = '<div class="empty">No decisions recorded yet. ' +
        'If this stays empty while audio plays, the history database is unreadable.</div>';
    $('tl-note').textContent = seen.size + ' rows';
  } catch (err) { $('tl-note').textContent = String(err); }
}

function startLog() {
  const stream = new EventSource('/v1/logs/stream');
  stream.onopen = () => { $('lg-note').textContent = 'streaming'; };
  stream.onerror = () => { $('lg-note').textContent = 'stream dropped, retrying'; };
  stream.addEventListener('meta', (e) => {
    $('lg-note').textContent = (JSON.parse(e.data).note) || ''; });
  stream.addEventListener('line', (e) => {
    const p = JSON.parse(e.data);
    lg.add(p.ts
      ? `<div class="row lv-${esc(p.level)}"><span class="t">${esc(p.ts.slice(11, 19))}</span>` +
        `<span class="who">${esc(p.logger.replace(/^ttsd\.?/, '') || 'ttsd')}</span>` +
        `<span class="m">${esc(p.message)}</span></div>`
      : `<div class="row cont">${esc(p.raw)}</div>`);
    if ($('lg-filter').value) lg.filter();
  });
}

/* ── settings ─────────────────────────────────────────────────────────────── */
let schema = [], effective = {}, pending = {};

const control = (f, value) => {
  const id = 'f-' + f.key;
  if (f.kind === 'bool')
    return `<input type="checkbox" id="${id}" data-key="${esc(f.key)}"` +
           `${value ? ' checked' : ''}>`;
  if (f.kind === 'enum')
    return `<select id="${id}" data-key="${esc(f.key)}">` + f.options.map((o) =>
      `<option${o === value ? ' selected' : ''}>${esc(o)}</option>`).join('') + `</select>`;
  if (f.kind === 'csv')
    return `<input type="text" id="${id}" data-key="${esc(f.key)}" size="60" ` +
           `value="${esc(Array.isArray(value) ? value.join(',') : value)}">`;
  if ((f.kind === 'int' || f.kind === 'float') && f.range && f.range.length === 2) {
    const step = f.kind === 'int' ? 1 : (f.range[1] - f.range[0] <= 1 ? 0.05 : 1);
    return `<input type="range" id="${id}-r" min="${f.range[0]}" max="${f.range[1]}" ` +
           `step="${step}" value="${esc(value)}" data-mirror="${id}"> ` +
           `<input type="number" id="${id}" data-key="${esc(f.key)}" step="any" ` +
           `style="width:90px" value="${esc(value)}">`;
  }
  if (f.kind === 'int' || f.kind === 'float')
    return `<input type="number" id="${id}" data-key="${esc(f.key)}" step="any" ` +
           `value="${esc(value)}">`;
  return `<input type="text" id="${id}" data-key="${esc(f.key)}" size="46" ` +
         `value="${esc(value)}">`;
};

function renderSettings() {
  const groups = [...new Set(schema.map((f) => f.group))];
  $('fields').innerHTML = groups.map((group) => {
    const fields = schema.filter((f) => f.group === group);
    const banner = group === 'Needs a restart'
      ? '<div class="warnbar">A config reload cannot apply these: the daemon reads them ' +
        'once at startup. Save, then restart. ' +
        '<button class="act danger" id="restart">Restart the daemon</button></div>'
      : group === 'Shell fallback only'
      ? '<div class="warnbar">The daemon never reads these. They affect the shell and ' +
        'PowerShell fallback path, which is what speaks when the daemon is down.</div>'
      : '';
    return `<fieldset data-group="${esc(group)}"><legend>${esc(group)}</legend>${banner}` +
      fields.map((f) => {
      const e = effective[f.key] || {};
      const over = e.layer === 'local'
        ? `<div class="over">overriding the saved value: ${esc(JSON.stringify(e.saved))} ` +
          `<button class="act small" data-unset="${esc(f.key)}">use saved</button></div>`
        : '';
      return `<div class="f" id="w-${esc(f.key)}" data-search="${esc((f.label + ' ' + f.key +
        ' ' + (f.note || '')).toLowerCase())}"><label for="f-${esc(f.key)}">` +
        `${esc(f.label)}<div class="hint">${esc(f.key)}</div></label><div>` +
        control(f, e.effective) +
        (f.note ? `<div class="hint">${esc(f.note)}</div>` : '') + over + `</div></div>`;
    }).join('') + `</fieldset>`;
  }).join('');

  $('fields').querySelectorAll('[data-key]').forEach((el) => {
    el.oninput = el.onchange = () => {
      const key = el.dataset.key;
      pending[key] = el.type === 'checkbox' ? el.checked : el.value;
      $('w-' + key).classList.add('dirty');
      const range = $('f-' + key + '-r');
      if (range) range.value = el.value;
      $('save').disabled = $('revert').disabled = false;
      $('save-note').textContent = Object.keys(pending).length + ' unsaved';
    };
  });
  $('fields').querySelectorAll('[data-mirror]').forEach((r) => {
    r.oninput = () => { const box = $(r.dataset.mirror); box.value = r.value; box.oninput(); };
  });
  $('fields').querySelectorAll('[data-unset]').forEach((b) => b.onclick = async () => {
    try {
      await post('/v1/config/clear', { keys: [b.dataset.unset] });
      toast(b.dataset.unset + ': back to the saved value', 'ok');
      loadSettings();
    } catch (err) { fail(err); }
  });
  const restart = $('restart');
  if (restart) restart.onclick = async () => {
    if (!confirm('Restart the TTS daemon? Anything speaking now stops.')) return;
    try { await post('/v1/daemon/restart'); $('save-note').textContent = 'restarting...'; }
    catch (err) { $('save-note').textContent = String(err); }
  };
  filterSettings();
}
function filterSettings() {
  const q = $('st-filter').value.trim().toLowerCase();
  document.querySelectorAll('#fields .f').forEach((row) => {
    row.style.display = !q || row.dataset.search.includes(q) ? '' : 'none'; });
  document.querySelectorAll('#fields fieldset').forEach((fs) => {
    fs.style.display = [...fs.querySelectorAll('.f')].some((r) => r.style.display !== 'none')
      ? '' : 'none'; });
}
$('st-filter').oninput = filterSettings;

function renderSecrets(info) {
  const s = info || {};
  const where = s.set ? `set, from the ${s.source === 'store' ? 'secret store' : 'environment'}`
                      : 'not set';
  const tail = s.set && s.tail ? ` (...${esc(s.tail)})` : '';
  $('secrets').innerHTML = `<fieldset><legend>Secrets</legend>
    <div class="f"><label>Anthropic API key<div class="hint">for the haiku summarizer</div></label>
      <div>
        <input type="password" id="sec-key" size="46" placeholder="${esc(where)}${tail}">
        <button class="act" id="sec-save">Save key</button>
        <button class="act" id="sec-clear">Clear</button>
        <div class="hint">Stored in the daemon's state directory, never in either config
          store and never in git. An environment variable also works, but the daemon starts
          at logon and cannot see one exported later.</div>
        <div class="hint" id="sec-note"></div>
      </div></div>
    <div class="f"><label>Summarizer test<div class="hint">what actually runs</div></label>
      <div><button class="act" id="test-run">Test the current mode</button>
        <div class="hint">A missing key makes haiku behave exactly like template. This says
          which mode ran, where the key came from, and whether it fell back.</div>
        <pre class="result" id="test-out" hidden></pre></div></div>
    </fieldset>`;

  $('sec-save').onclick = async () => {
    const value = $('sec-key').value;
    if (!value) { $('sec-note').textContent = 'nothing entered'; return; }
    try {
      await post('/v1/secrets/set', { name: 'anthropicApiKey', value });
      $('sec-key').value = '';
      $('sec-note').textContent = 'saved';
      loadSettings();
    } catch (err) { $('sec-note').textContent = String(err); }
  };
  $('sec-clear').onclick = async () => {
    try {
      await post('/v1/secrets/set', { name: 'anthropicApiKey', value: '' });
      $('sec-note').textContent = 'cleared';
      loadSettings();
    } catch (err) { $('sec-note').textContent = String(err); }
  };
  $('test-run').onclick = async () => {
    $('test-out').hidden = false;
    $('test-out').textContent = 'running...';
    try {
      const r = await post('/v1/summarizer/test', {});
      $('test-out').textContent =
        `mode requested : ${r.mode}\n` +
        `ran            : ${r.ran}\n` +
        `key            : ${r.key}\n` +
        `took           : ${r.ms} ms\n` +
        `fell back      : ${r.fell_back ? 'yes' : 'no'}` +
        (r.reason ? `  (${r.reason})` : '') + `\n` +
        `spoken line    : ${r.line}\n\n` +
        `note           : ${r.note}`;
    } catch (err) { $('test-out').textContent = String(err); }
  };
}

async function loadSettings() {
  try {
    const [sch, eff] = await Promise.all([
      get('/v1/config/schema'), get('/v1/config/effective')]);
    schema = sch.fields || [];
    effective = eff.values || {};
    pending = {};
    const tpl = effective['announce.templates.waiting'];
    if (tpl && tpl.effective) doneTemplate = String(tpl.effective);
    renderSecrets(eff.secrets && eff.secrets.anthropicApiKey);
    renderSettings();
    $('save').disabled = $('revert').disabled = true;
    $('save-note').textContent = '';
  } catch (err) { $('save-note').textContent = String(err); }
}

$('save').onclick = async () => {
  $('save').disabled = true;
  try {
    const res = await post('/v1/config/set', { updates: pending });
    if (res.errors && Object.keys(res.errors).length) {
      $('save-note').textContent = 'rejected: ' + Object.entries(res.errors)
        .map(([k, v]) => `${k} (${v})`).join(', ');
    } else {
      $('save-note').textContent = 'saved ' + (res.written || 0) + ' setting(s)';
      toast('Saved ' + (res.written || 0) + ' setting(s)', 'ok');
    }
    await loadSettings();
    V = null;
  } catch (err) {
    $('save-note').textContent = String(err);
    $('save').disabled = false;
  }
};
$('revert').onclick = () => loadSettings();

/* ── boot ─────────────────────────────────────────────────────────────────── */
get('/v1/config/effective').then((eff) => {
  const tpl = eff.values && eff.values['announce.templates.waiting'];
  if (tpl && tpl.effective) doneTemplate = String(tpl.effective);
}).catch(() => {});
get('/v1/projects').then((p) => { P = p; fillSayAs(); }).catch(() => fillSayAs());
refreshStatus(); refreshChart(); refreshSessions(); refreshTimeline(); startLog();
showTab(location.hash.slice(1) || 'status');
setInterval(refreshStatus, 3000);
setInterval(refreshTimeline, 2000);
setInterval(refreshSessions, 5000);
setInterval(refreshChart, 60000);
</script></body></html>
"""
