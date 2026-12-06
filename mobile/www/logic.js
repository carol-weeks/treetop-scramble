// Treetop Scramble rules. Copyright (C) 2026 carol. GNU AGPL v3 or later.
"use strict";
const LV = typeof LEVELS !== "undefined" ? LEVELS : require("./levels.js");
const W = 24, CLIMB = 4, JUMP = 10, PERIOD = 2, GOAL_X = 1, SPAWN_X = 3;
const DIFF = { Easy: { lives: 5, period: 1, spawn: 1.5 }, Normal: { lives: 4, period: 0, spawn: 1 }, Hard: { lives: 3, period: 0, spawn: .7 } };
const K = (f, x) => f * 100 + x, ri = (a, b) => a + Math.floor(Math.random() * (b - a + 1));
const stepsText = n => n + (n === 1 ? " step" : " steps"), side = d => d < 0 ? "left" : "right";
class Game {
  constructor(difficulty, start, autoJump) { this.diff = DIFF[difficulty]; this.index = start; this.lap = 0; this.score = 0; this.lives = this.diff.lives; this.extra = false; this.autoJump = autoJump; this.done = 0; this.events = []; this.p = { shield: false }; this.load(); }
  get level() { return LV[this.index]; }
  get number() { return this.lap * LV.length + this.index + 1; }
  load() { const l = this.level, set = a => new Set(a.map(([f, x]) => K(f, x))); this.F = l.floors; this.ladders = set(l.ladders); this.gaps = set(l.gaps); this.seeds = set(l.seeds); this.shieldItem = K(...l.shield); this.spawnEvery = Math.max(14, Math.floor(l.spawn * this.diff.spawn * .85 ** this.lap)); this.period = Math.max(2, l.period + this.diff.period - (this.lap >= 2 ? 1 : 0)); this.bonus = 5000; this.reset(); }
  reset() { this.p = { floor: 0, x: 1, rung: 0, air: 0, jdir: 0, cool: 0, stun: 0, facing: 1, shield: this.p.shield, jumpId: 0 }; this.cones = []; this.spawnT = 8; this.t = 0; this.dying = 0; this.gustT = ri(60, 110); this.gustDir = 0; this.gustIn = 0; this.thunderT = ri(40, 120); this.h = this.v = this.tapH = this.tapV = this.jumpDir = 0; this.wantJump = false; this.state = "ready"; }
  nextLevel() { this.done++; if (++this.index >= LV.length) { this.index = 0; this.lap++; } this.load(); }
  go() { if (this.state === "ready") this.state = "play"; }
  dir(f) { return (this.F - 1 - f) % 2 === 0 ? 1 : -1; }
  up(f, x) { return f < this.F - 1 && this.ladders.has(K(f, x)); }
  down(f, x) { return f > 0 && this.ladders.has(K(f - 1, x)); }
  gap(f, x) { return this.gaps.has(K(f, x)); }
  emit(...e) { this.events.push(e); }
  add(n) { this.score += n; if (!this.extra && this.score >= 10000) { this.extra = true; this.lives++; this.emit("extralife"); } }
  press(k) { if (k === "left") this.h = this.tapH = -1; else if (k === "right") this.h = this.tapH = 1; else if (k === "up") this.v = this.tapV = 1; else if (k === "down") this.v = this.tapV = -1; else if (k === "jump") this.wantJump = true; }
  release(k) { if ((k === "left" && this.h === -1) || (k === "right" && this.h === 1)) this.h = 0; if ((k === "up" && this.v === 1) || (k === "down" && this.v === -1)) this.v = 0; }
  releaseAll() { this.h = this.v = 0; }
  tick() {
    this.events = [];
    if (this.state === "dying") { if (--this.dying <= 0) { if (--this.lives <= 0) { this.state = "over"; this.emit("gameover"); } else { this.reset(); this.emit("respawn", this.lives); } } return this.events; }
    if (this.state !== "play") return this.events;
    this.t++; const p = this.p, pk = () => K(p.floor, p.x) * 10 + p.rung, ck = c => K(c.floor, c.x) * 10 + c.rung, pp = pk();
    this.tickPlayer(); if (this.state !== "play") return this.events;
    const prev = this.cones.map(c => [c, ck(c)]); this.tickCones();
    for (const [c, cp] of prev) {
      if (!this.cones.includes(c)) continue; const cn = ck(c), pn = pk();
      if (cn === pn || (cn === pp && cp === pn)) {
        if (p.air > 0 && !p.rung && !c.rung) { if (c.hopped !== p.jumpId) { c.hopped = p.jumpId; this.add(100); this.emit("hop"); } }
        else if (!this.block(c)) return this.events;
      }
    }
    if (--this.spawnT <= 0) {
      const q = Math.max(1, Math.floor(this.spawnEvery / 4)); this.spawnT = this.spawnEvery + ri(-q, q);
      if (this.cones.length < 14) { const c = { floor: this.F - 1, x: SPAWN_X, rung: 0, wait: this.period, fresh: true, hopped: -1, cued: false }; this.cones.push(c); this.emit("throw"); if (pk() === ck(c) && !p.air && !this.block(c)) return this.events; }
    }
    this.timers(); if (this.state === "play") this.cues(); return this.events;
  }
  block(c) { if (this.p.shield) { this.p.shield = false; this.cones.splice(this.cones.indexOf(c), 1); this.emit("shield_break"); return true; } this.state = "dying"; this.dying = 18; this.emit("hit", this.lives - 1); return false; }
  tickPlayer() {
    const p = this.p;
    if (p.stun > 0) { p.stun--; this.wantJump = false; return; }
    if (p.air > 0) {
      p.air--;
      if (p.jdir && (p.air === JUMP - 3 || p.air === JUMP - 6)) { const n = p.x + p.jdir; if (n >= 0 && n < W) { p.x = n; this.arrive(false); if (this.state !== "play") return; } else this.emit("bump"); }
      if (p.air === 0) { this.emit("land"); if (!this.fall()) this.arrive(true); }
      return;
    }
    if (p.cool > 0) p.cool--;
    if (this.wantJump) { this.wantJump = false; const d = this.jumpDir || this.h; this.jumpDir = 0; if (!p.rung) { p.air = JUMP; p.jdir = d; p.jumpId++; if (d) p.facing = d; this.emit("jump"); return; } }
    if (p.cool > 0) return;
    const v = this.v || this.tapV, h = this.h || this.tapH; this.tapV = this.tapH = 0;
    if (p.rung > 0) {
      if (v) { p.rung += v; p.cool = PERIOD; if (p.rung >= CLIMB) { p.floor++; p.rung = 0; } if (p.rung === 0) { this.emit("branch", p.floor); this.arrive(true); } else this.emit("climb", p.rung); }
      else if (h) { p.cool = PERIOD * 3; this.emit("noladder"); }
      return;
    }
    if (v === 1 && this.up(p.floor, p.x)) { p.rung = 1; p.cool = PERIOD; this.emit("climb", 1); return; }
    if (v === -1 && this.down(p.floor, p.x)) { p.floor--; p.rung = CLIMB - 1; p.cool = PERIOD; this.emit("climb", p.rung); return; }
    if (h) { p.facing = h; p.cool = PERIOD; const n = p.x + h; if (n < 0 || n >= W) { p.cool = PERIOD * 3; this.emit("bump"); return; } p.x = n; this.emit("step", p.floor, n); if (!this.fall()) this.arrive(true); }
    else if (v) { p.cool = PERIOD * 3; this.emit("noladder"); }
  }
  fall() { const p = this.p; let fell = false; if (p.air || p.rung) return false; while (p.floor > 0 && this.gap(p.floor, p.x)) { p.floor--; fell = true; } if (fell) { p.stun = 6; this.emit("fall", p.floor); this.arrive(false); } return fell; }
  arrive(cues) {
    const p = this.p, k = K(p.floor, p.x);
    if (!p.rung) { if (this.seeds.delete(k)) { this.add(50); this.emit("seed"); } if (k === this.shieldItem) { this.shieldItem = null; p.shield = true; this.emit("shield_get"); } if (p.floor === this.F - 1 && p.x <= GOAL_X) { this.state = "won"; const b = this.bonus; this.add(b); this.emit("win", b); return; } }
    if (cues && !p.air && !p.rung) { const u = this.up(p.floor, p.x), d = this.down(p.floor, p.x); if (u || d) this.emit("ladder", u, d); if (this.gap(p.floor, p.x + p.facing)) this.emit("gap"); }
  }
  tickCones() {
    const p = this.p;
    for (const c of [...this.cones]) {
      if (c.wait > 0) { c.wait--; continue; } c.wait = this.period - 1;
      if (c.rung > 0) { if (--c.rung === 0) c.fresh = true; continue; }
      if (!c.fresh && this.down(c.floor, c.x) && Math.random() < this.level.ladder_chance) { c.floor--; c.rung = CLIMB - 1; c.cued = false; if (c.floor === p.floor) this.emit("cone_ladder", c.x); continue; }
      c.fresh = false; const n = c.x + this.dir(c.floor); let dropped = false;
      if (n < 0 || n >= W) { if (c.floor === 0) { this.cones.splice(this.cones.indexOf(c), 1); continue; } c.floor--; dropped = true; } else { c.x = n; while (c.floor > 0 && this.gap(c.floor, c.x)) { c.floor--; dropped = true; } }
      if (dropped) { c.fresh = true; c.cued = false; if (c.floor === p.floor) this.emit("drop", c.x); continue; }
      const d = p.x - c.x; if (c.floor === p.floor && !p.rung && d * this.dir(c.floor) > 0 && Math.abs(d) <= 6) this.emit("warn", c.x < p.x ? -1 : 1, Math.abs(d));
    }
  }
  cues() { const p = this.p; if (p.air || p.rung || p.stun) return; for (const c of this.cones) { const d = p.x - c.x; if (c.cued || c.floor !== p.floor || c.rung || d * this.dir(c.floor) <= 0) continue; if (c.wait + 1 + (Math.abs(d) - 1) * this.period + this.period <= JUMP) { c.cued = true; this.emit("jumpnow", c.x < p.x ? -1 : 1); if (this.autoJump) this.wantJump = true; } } }
  timers() {
    if (this.t % 20 === 0 && this.bonus > 0) { this.bonus -= 100; if (this.bonus === 1000) this.emit("bonus_low"); }
    const p = this.p;
    if (this.level.wind) {
      if (this.gustIn) { if (--this.gustIn === 0) { this.emit("gust"); const n = p.x + this.gustDir; if (!p.rung && !p.air && !p.stun && n >= 0 && n < W) { p.x = n; if (!this.fall()) this.arrive(true); } } }
      else if (--this.gustT <= 0) { this.gustT = ri(80, 140); this.gustDir = Math.random() < .5 ? -1 : 1; this.gustIn = 10; this.emit("gust_warn", this.gustDir); }
    }
    if (this.level.storm && --this.thunderT <= 0) { this.thunderT = ri(80, 200); this.emit("thunder"); }
  }
  xs(set, f) { return [...set].filter(k => Math.floor(k / 100) === f).map(k => k % 100); }
  beacon() { const p = this.p; if (p.floor === this.F - 1) return GOAL_X - p.x; const b = this.xs(this.ladders, p.floor).map(x => x - p.x).sort((a, c) => Math.abs(a) - Math.abs(c)); return b.length ? b[0] : 0; }
  near(xs, what) { const x = this.p.x; if (!xs.length) return ""; if (xs.includes(x)) return what + " right here. "; const l = xs.filter(a => a < x), r = xs.filter(a => a > x), o = []; if (l.length) o.push(stepsText(x - Math.max(...l)) + " left"); if (r.length) o.push(stepsText(Math.min(...r) - x) + " right"); return what + ": " + o.join(" and ") + ". "; }
  where() { const p = this.p; if (p.rung) return `You are on a ladder, ${p.rung} of ${CLIMB} rungs up from branch ${p.floor + 1}.`; return `Branch ${p.floor + 1} of ${this.F}, step ${p.x + 1} of ${W}. ` + (p.floor === this.F - 1 ? `Top branch. The golden acorn is ${stepsText(p.x - GOAL_X)} to the left. ` : this.near(this.xs(this.ladders, p.floor), "Ladder up")) + this.near(this.xs(this.ladders, p.floor - 1), "Ladder down") + this.near(this.xs(this.gaps, p.floor), "Gaps") + `Pinecones here roll ${side(this.dir(p.floor))}.`; }
  hazards() { const p = this.p, o = this.cones.filter(c => c.floor === p.floor && !c.rung).sort((a, b) => Math.abs(a.x - p.x) - Math.abs(b.x - p.x)).map(c => c.x === p.x ? "one right on top of you" : `${stepsText(Math.abs(c.x - p.x))} ${side(c.x - p.x)}, rolling ${(p.x - c.x) * this.dir(c.floor) > 0 ? "toward" : "away from"} you`); return o.length ? "Pinecones on your branch: " + o.join("; ") + "." : "No pinecones on your branch."; }
  status() { return `Level ${this.number}, ${this.level.name}. Score ${this.score}. ${this.lives} ${this.lives === 1 ? "life" : "lives"}. Bonus ${this.bonus}.` + (this.p.shield ? " You have a leaf shield." : ""); }
}
if (typeof module !== "undefined") module.exports = { Game, W, K };
