// Treetop Scramble for Android: screen, sound and touch controls. Copyright (C) 2026 carol. GNU AGPL v3 or later.
"use strict";
const SPEED = { "Very slow": 200, Slow: 150, Normal: 110, Fast: 80 };
const opt = Object.assign({ difficulty: "Easy", speed: screenReader() ? "Very slow" : "Slow", start: 0, auto: true, beacon: true, best: 0 }, store.get("opt", {}));
const save = () => store.set("opt", opt);
let g = null, timer = null, paused = false, winWait = 0, overWait = 0, autoWalk = false, shown = "";
// A short sound from the left (-1) to the right (1).
function snd(notes, pan, type, vol) {
  if (!prefs.sound) return;
  try {
    ac = ac || new AudioContext(); ac.resume(); let t = ac.currentTime + .01; const sp = ac.createStereoPanner(); sp.pan.value = pan || 0; sp.connect(ac.destination);
    for (const [f, d] of notes) { const o = ac.createOscillator(), a = ac.createGain(); o.type = type || "triangle"; o.frequency.value = f; a.gain.setValueAtTime(vol || .3, t); a.gain.exponentialRampToValueAtTime(.001, t + d); o.connect(a).connect(sp); o.start(t); o.stop(t + d); t += d; }
  } catch (e) { /* no sound available */ }
}
const panOf = x => (x / (W - 1)) * 1.8 - .9;
const S = { bump: [[80,.15]], jump: [[300,.06],[500,.06],[800,.08]], land: [[130,.09]], hop: [[1047,.08],[1568,.18]], seed: [[1319,.06],[1760,.14]], throw: [[720,.12],[480,.06],[680,.14]], noladder: [[220,.09],[196,.12]], gust: [[300,.2],[200,.3]], fall: [[900,.15],[500,.15],[200,.2],[90,.2]], shield_get: [[523,.06],[784,.06],[1047,.06],[1568,.25]], shield_break: [[1200,.15],[300,.25]], hit: [[220,.2],[100,.3]], win: [[523,.12],[659,.12],[784,.12],[1047,.12],[1319,.5]], gameover: [[392,.35],[330,.35],[262,.35],[196,.5]], respawn: [[523,.15],[784,.3]], extralife: [[659,.08],[1319,.08],[1568,.2]], thunder: [[60,.5],[45,.9]], bonus_low: [[988,.12],[988,.12]] };
function handle(ev) {
  const talk = []; let warn = null;
  for (const [k, a, b] of ev) {
    if (S[k]) snd(S[k], 0, k === "throw" || k === "hit" ? "sawtooth" : "triangle");
    if (k === "step") snd([[330 * 2 ** (a / 4), .07]], panOf(b));
    else if (k === "climb") snd([[420 * 2 ** (a / 3), .09]], 0);
    else if (k === "branch") { snd([[660,.12],[990,.25]]); talk.push(`Branch ${a + 1}` + (a === g.F - 1 ? ", the top! Go left to the golden acorn" : "")); if (autoWalk) stopWalk(); }
    else if (k === "ladder") { snd(a && b ? [[523,.1],[784,.1],[523,.2]] : a ? [[523,.12],[784,.2]] : [[784,.12],[523,.2]], 0, "sine"); talk.push(a && b ? "Ladders up and down" : a ? "Ladder up" : "Ladder down"); if (autoWalk) stopWalk(); }
    else if (k === "gap") { snd([[700,.15],[300,.2]], 0, "sine"); talk.push("Gap ahead"); if (autoWalk) stopWalk(); }
    else if (k === "fall") talk.push(`You fell to branch ${a + 1}`);
    else if (k === "warn") { if (!warn || b < warn[1]) warn = [a, b]; }
    else if (k === "jumpnow") snd([[1760,.06],[2349,.1]], a * .5, "square", .2);
    else if (k === "drop") snd([[220,.08],[90,.12]], panOf(a));
    else if (k === "cone_ladder") snd([[900,.05],[780,.05],[660,.05],[540,.05]], panOf(a));
    else if (k === "shield_get") talk.push("Leaf shield! It blocks one pinecone");
    else if (k === "shield_break") talk.push("Your leaf shield blocked a pinecone");
    else if (k === "hit") talk.push("Ouch! A pinecone got Hazel. " + (a > 0 ? `${a} ${a === 1 ? "life" : "lives"} left` : "No lives left"));
    else if (k === "respawn") { autoWalk = false; talk.push("Press Start to climb again"); ready(); }
    else if (k === "gameover") overWait = 12;
    else if (k === "win") { winWait = 45; stopWalk(); talk.push(`Hazel grabbed the golden acorn! Bonus ${a} points. Score ${g.score}`); }
    else if (k === "extralife") talk.push("Extra life!");
    else if (k === "gust_warn") { snd([[300,.3],[600,.4]], a > 0 ? -.9 : .9, "sine"); talk.push("Wind blowing " + side(a)); }
    else if (k === "bonus_low") talk.push("Hurry, the bonus is running low");
  }
  if (warn) snd([[1500 - (warn[1] - 1) * 160, .07]], warn[0] * .85, "triangle", .12 + .045 * (7 - warn[1]));
  if (talk.length) say(talk.join(". ") + ".");
  return warn;
}
function loop() {
  if (!g || paused) return;
  if (g.state === "won") { if (--winWait <= 0) { g.nextLevel(); intro("Next tree! "); } draw(); return; }
  if (g.state === "over") { if (--overWait <= 0) over(); return; }
  const w = handle(g.tick());
  if (opt.beacon && g.state === "play" && !w && g.t % 14 === 7 && !g.p.rung && !g.p.air) { const d = g.beacon(); if (d) snd([[660,.09],[880,.09]], d < 0 ? -.8 : .8, "sine", Math.abs(d) <= 3 ? .25 : Math.abs(d) <= 9 ? .15 : .08); }
  draw();
}
function stopWalk() { autoWalk = false; if (g) g.releaseAll(); }
const ACT = { Left: "left", Right: "right", "Climb up": "up", "Climb down": "down", Jump: "jump" };
function act(label) {
  if (!g || paused) return; if (g.state === "ready") { if (label === "Jump") begin(); return; }
  if (label === "Jump left" || label === "Jump right") { g.jumpDir = label === "Jump left" ? -1 : 1; g.wantJump = true; return; }
  g.press(ACT[label]);
}
function begin() { if (g && g.state === "ready") { g.go(); $("startBtn").hidden = true; say("Go!"); } }
function ready() { $("startBtn").hidden = false; }
function controls() {
  const pad = $("pad"); pad.textContent = "";
  for (const l of ["Jump left","Climb up","Jump right","Left","Jump","Right","Walk stop","Climb down","Pause"]) {
    const b = el("button", { type: "button", textContent: l === "Walk stop" ? "Stop" : l }); pad.append(b);
    if (l === "Pause") { b.onclick = () => pause(); continue; }
    if (l === "Walk stop") { b.onclick = stopWalk; continue; }
    if (screenReader()) {
      // With TalkBack you cannot hold a button, so one double tap keeps walking or climbing until something happens.
      b.onclick = () => { if (!ACT[l] || l === "Jump") { act(l); return; } stopWalk(); act(l); autoWalk = true; };
    } else {
      b.addEventListener("pointerdown", e => { e.preventDefault(); act(l); });
      for (const n of ["pointerup","pointercancel","pointerleave"]) b.addEventListener(n, () => { if (g && ACT[l]) g.release(ACT[l]); });
      b.addEventListener("contextmenu", e => e.preventDefault());
      b.addEventListener("keydown", e => { if ((e.key === "Enter" || e.key === " ") && !e.repeat) act(l); }); b.addEventListener("keyup", () => { if (g && ACT[l]) g.release(ACT[l]); });
    }
  }
  const ask = $("ask"); ask.textContent = ""; const st = button("Start", begin); st.id = "startBtn";
  ask.append(st, button("Where am I", () => say(g.where())), button("Pinecones", () => say(g.hazards())), button("Score", () => say(g.status())));
}
const KEYS = { ArrowLeft: "left", ArrowRight: "right", ArrowUp: "up", ArrowDown: "down" };
addEventListener("keydown", e => { if (!g || paused || !KEYS[e.key]) return; e.preventDefault(); if (!e.repeat) g.press(KEYS[e.key]); });
addEventListener("keyup", e => { if (g && KEYS[e.key]) g.release(KEYS[e.key]); });
function intro(pre) { ready(); say(`${pre}Level ${g.number}: ${g.level.name}. ${g.level.intro} Climb to the top branch and go left to the golden acorn. Press Start.`); draw(); }
function newGame() {
  g = new Game(opt.difficulty, opt.start, opt.auto); paused = false; autoWalk = false; $("menu").hidden = true; $("play").hidden = false; controls(); clearInterval(timer); timer = setInterval(loop, SPEED[opt.speed]); if (native) native.keepAwake(true);
  intro(`${opt.difficulty} game, ${g.lives} lives. `); $("startBtn").focus();
}
function end() { clearInterval(timer); g = null; $("play").hidden = true; $("menu").hidden = false; if (native) native.keepAwake(false); }
function over() { const s = g.score, d = g.done, nb = s > opt.best; if (nb) { opt.best = s; save(); } end(); const m = $("menu"); m.textContent = ""; m.append(el("h2", { textContent: "Game over" }), el("p", { textContent: `Score ${s}. Best ${opt.best}.` }), button("Play again", newGame), button("Main menu", menu)); m.querySelector("button").focus(); say(`Game over. Hazel climbed ${d} ${d === 1 ? "tree" : "trees"}. Final score ${s}. ` + (nb ? "That's a new best score!" : `Best score ${opt.best}.`)); }
function pause() {
  if (!g || paused) return; paused = true; stopWalk(); $("play").hidden = true; const m = $("menu"); m.hidden = false; m.textContent = "";
  m.append(button("Carry on", resume), button("Where am I", () => say(g.where())), button("Quit to menu", () => { end(); menu(); })); m.firstChild.focus(); say("Paused.");
}
function resume() { paused = false; $("menu").hidden = true; $("play").hidden = false; draw(); say(g.state === "ready" ? "Press Start." : "Go!"); $("pad").firstChild.focus(); }
function menu() {
  end(); const m = $("menu"); m.textContent = "";
  const sel = (label, items, key, idx) => { const s = el("select", { onchange: () => { opt[key] = idx ? +s.value : s.value; save(); } }, ...items.map((t, i) => el("option", { value: idx ? i : t, textContent: t }))); s.value = opt[key]; return field(label, s); };
  const chk = (t, k) => el("label", { className: "check" }, el("input", { type: "checkbox", checked: opt[k], onchange: e => { opt[k] = e.target.checked; save(); } }), " " + t);
  m.append(el("p", { textContent: "Best score: " + opt.best }), button("Start game", newGame), sel("Difficulty", Object.keys(DIFF), "difficulty"), sel("Speed", Object.keys(SPEED), "speed"), sel("Start at", LEVELS.map(l => l.name), "start", true), chk("Auto-jump over pinecones", "auto"), chk("Ladder beacon sound", "beacon"),
    el("details", {}, el("summary", { textContent: "How to play" }), el("p", { textContent: "Grackle the crow stole the Golden Acorn. Help Hazel the squirrel climb the tree. Walk to a ladder, climb up, and at the top go left to the acorn. Pinecones roll along the branches: jump over them when you hear two high blips. Jump left or right to cross a gap. Beeps come from the side a pinecone is on, and a soft double ping comes from the side of the nearest ladder. Headphones help. With TalkBack, double tap Left or Right to keep walking; Hazel stops at ladders and gaps, or when you press Stop." })), settingsPanel());
  $("title").focus(); say("Treetop Scramble. Main menu.");
}
function draw() {
  if (!g || $("play").hidden) return; const c = $("cv"), w = c.width = c.clientWidth * devicePixelRatio, h = c.height = c.clientHeight * devicePixelRatio, x = c.getContext("2d"), hc = prefs.dark;
  x.fillStyle = hc ? "#000" : "#bfe3fa"; x.fillRect(0, 0, w, h);
  const cw = w / W, fh = h / g.F, X = n => (n + .5) * cw, Y = f => h - (f + .25) * fh, r = Math.min(cw * .55, fh * .25);
  x.font = `bold ${fh * .22}px sans-serif`; x.fillStyle = hc ? "#fff" : "#123"; 
  for (let f = 0; f < g.F; f++) for (let i = 0; i < W; i++) if (!g.gap(f, i)) { x.fillStyle = hc ? "#fff" : "#7a4b20"; x.fillRect(i * cw, Y(f), cw + 1, fh * .1); }
  x.strokeStyle = hc ? "#0ff" : "#1c7a1c"; x.lineWidth = cw * .2; for (const k of g.ladders) { const f = Math.floor(k / 100), n = k % 100; for (const d of [-.25, .25]) { x.beginPath(); x.moveTo(X(n) + d * cw, Y(f)); x.lineTo(X(n) + d * cw, Y(f + 1)); x.stroke(); } }
  const ball = (f, n, col, up) => { x.fillStyle = col; x.beginPath(); x.arc(X(n), Y(f) - r - (up || 0), r, 0, 7); x.fill(); };
  for (const k of g.seeds) ball(Math.floor(k / 100), k % 100, "#e0b000"); if (g.shieldItem !== null) ball(Math.floor(g.shieldItem / 100), g.shieldItem % 100, "#00b050");
  ball(g.F - 1, 1, "#ffc400"); ball(g.F - 1, SPAWN_X, hc ? "#888" : "#222", r); for (const k of g.cones) ball(k.floor, k.x, "#d02020", k.rung / CLIMB * fh);
  const p = g.p; ball(p.floor, p.x, g.state === "dying" ? "#888" : hc ? "#ff0" : "#ff7a00", p.rung / CLIMB * fh + (p.air ? fh * .3 : 0)); if (p.shield) { x.strokeStyle = "#00b050"; x.stroke(); }
}
document.addEventListener("visibilitychange", () => { if (document.hidden && g && !paused) pause(); });
window.appBack = () => { if (!g) { if ($("menu").querySelector("details")) return false; menu(); return true; } if (paused) { end(); menu(); } else pause(); return true; };
menu();
