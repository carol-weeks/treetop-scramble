#!/usr/bin/env python3
"""Treetop Scramble - an accessible climbing platform game for GTK3.

Hazel the squirrel climbs a giant tree to win back the Golden Acorn from
Grackle the crow. Grackle throws pinecones that roll along the branches and
tumble down to the branches below. Climb the vine ladders, jump over the
pinecones and the gaps, and reach the acorn at the top-left of the tree.

Made for blind and sighted players:
  * every pinecone is heard in stereo: warning beeps come from its side and
    get higher as it gets closer, and a "jump now" signal tells you when to jump
  * a ladder beacon guides you to the nearest ladder up
  * footsteps rise in pitch on higher branches and move left and right
  * everything important is spoken with a built-in voice (espeak-ng)
  * keys to ask where you are, where the ladders are and where the hazards are
  * optional auto-jump helper, slow game speeds, large text, high contrast

Copyright (C) 2026 carol. Licensed under the GNU AGPL version 3 or later.
"""

import json
import math
import os
import random
import shutil
import struct
import subprocess
import sys
import wave

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, GLib, Gtk  # noqa: E402

import app_voices  # noqa: E402

try:
    gi.require_version("Gst", "1.0")
    from gi.repository import Gst  # noqa: E402
    Gst.init(None)
except (ValueError, ImportError):
    Gst = None

APP_NAME = "Treetop Scramble"
APP_ID = "treetop-scramble"
VERSION = "1.0.0"

# --------------------------------------------------------------------------
# Rules
# --------------------------------------------------------------------------
W = 24              # steps across each branch
CLIMB = 4           # moves to climb a ladder from one branch to the next
JUMP = 10           # ticks in the air
PLAYER_PERIOD = 2   # ticks between player moves
START_X = 1
GOAL_X = 1          # the Golden Acorn sits at the left end of the top branch
SPAWN_X = 3         # where Grackle drops new pinecones
MAX_CONES = 14
BONUS_START = 5000
EXTRA_LIFE_AT = 10000

DIFFICULTIES = {
    "Easy": {"lives": 5, "period": 1, "spawn": 1.5},
    "Normal": {"lives": 4, "period": 0, "spawn": 1.0},
    "Hard": {"lives": 3, "period": 0, "spawn": 0.7},
}
SPEEDS = {"Very slow": 200, "Slow": 150, "Normal": 110, "Fast": 80}

# ladders: (branch, step) = a ladder from that branch up to the next one
LEVELS = [
    {
        "name": "Old Oak", "floors": 5, "spawn": 45, "period": 3, "ladder_chance": 0.25,
        "ladders": [(0, 20), (0, 8), (1, 3), (1, 14), (2, 18), (2, 10), (3, 6), (3, 21)],
        "gaps": [],
        "seeds": [(0, 12), (1, 8), (2, 4), (3, 15), (4, 12)],
        "shield": (2, 14),
        "intro": "A friendly old oak with 5 sturdy branches and no gaps.",
    },
    {
        "name": "Whispering Pine", "floors": 5, "spawn": 38, "period": 3, "ladder_chance": 0.3,
        "ladders": [(0, 4), (0, 17), (1, 20), (1, 7), (2, 2), (2, 12), (3, 18), (3, 9)],
        "gaps": [(1, 10), (2, 16), (3, 5), (3, 13)],
        "seeds": [(0, 10), (1, 14), (2, 9), (3, 20), (4, 14)],
        "shield": (1, 2),
        "intro": "A tall pine with gaps in its branches. Jump over the gaps, or you will fall.",
    },
    {
        "name": "Windy Willow", "floors": 6, "spawn": 36, "period": 2, "ladder_chance": 0.3,
        "ladders": [(0, 6), (0, 18), (1, 1), (1, 12), (2, 8), (2, 21), (3, 3), (3, 15),
                    (4, 10), (4, 20)],
        "gaps": [(1, 16), (2, 4), (3, 10), (4, 6), (5, 14)],
        "seeds": [(0, 14), (1, 8), (2, 15), (3, 6), (4, 17), (5, 7)],
        "shield": (3, 12),
        "wind": True,
        "intro": "A swaying willow with 6 branches. Gusts of wind push you sideways. "
                 "Listen for the whoosh that comes before each gust.",
    },
    {
        "name": "Storm Top", "floors": 6, "spawn": 30, "period": 2, "ladder_chance": 0.4,
        "ladders": [(0, 3), (0, 15), (1, 10), (1, 21), (2, 2), (2, 14), (3, 7), (3, 20),
                    (4, 11), (4, 22)],
        "gaps": [(1, 6), (1, 18), (2, 17), (3, 10), (4, 4), (4, 16), (5, 15)],
        "seeds": [(0, 9), (1, 14), (2, 8), (3, 16), (4, 8), (5, 18)],
        "shield": (2, 20),
        "storm": True,
        "intro": "The tallest tree, in a thunderstorm. Pinecones roll fast and often "
                 "tumble down the ladders.",
    },
]


def steps(n):
    return f"{n} step{'' if n == 1 else 's'}"


def side_word(d):
    return "left" if d < 0 else "right"


def validate_level(lv):
    """Return a list of problems with a level layout (empty when it is fine)."""
    probs = []
    F = lv["floors"]
    gaps = set(lv["gaps"])
    for f, x in lv["ladders"]:
        if not (0 <= f < F - 1 and 0 <= x < W):
            probs.append(f"ladder {f},{x} out of range")
        if (f, x) in gaps or (f + 1, x) in gaps:
            probs.append(f"ladder {f},{x} touches a gap")
    for f, x in gaps:
        if f == 0 or x in (0, W - 1) or f >= F:
            probs.append(f"bad gap {f},{x}")
        if (f - 1, x) in gaps:
            probs.append(f"gap {f},{x} above another gap")
        if (f, x + 1) in gaps or (f, x - 1) in gaps:
            probs.append(f"gap {f},{x} too wide to jump")
    if (F - 1, GOAL_X) in gaps or (F - 1, SPAWN_X) in gaps:
        probs.append("goal or spawn on a gap")
    for f, x in lv["seeds"] + [lv["shield"]]:
        if (f, x) in gaps:
            probs.append(f"item on gap {f},{x}")
    # can the player reach the goal from the start?
    seen, todo = {(0, START_X)}, [(0, START_X)]
    ladders = set(lv["ladders"])
    while todo:
        f, x = todo.pop()
        nxt = []
        for d in (-1, 1):
            if 0 <= x + d < W and (f, x + d) not in gaps:
                nxt.append((f, x + d))
            if 0 <= x + 2 * d < W and (f, x + 2 * d) not in gaps:
                nxt.append((f, x + 2 * d))
        if (f, x) in ladders:
            nxt.append((f + 1, x))
        if (f - 1, x) in ladders:
            nxt.append((f - 1, x))
        for s in nxt:
            if s not in seen:
                seen.add(s)
                todo.append(s)
    if (F - 1, GOAL_X) not in seen:
        probs.append("goal cannot be reached")
    return probs


class Player:
    def __init__(self, shield=False):
        self.floor = 0
        self.x = START_X
        self.rung = 0       # 0 = standing on a branch, 1..CLIMB-1 = on a ladder above it
        self.air = 0        # ticks left in the air
        self.jdir = 0
        self.cool = 0
        self.stun = 0
        self.facing = 1
        self.shield = shield
        self.jump_id = 0

    def state(self):
        return (self.floor, self.x, self.rung)


class Cone:
    def __init__(self, floor, x, wait):
        self.floor = floor
        self.x = x
        self.rung = 0       # >0 while tumbling down a ladder towards this floor
        self.wait = wait
        self.fresh = True   # just arrived; don't take a ladder straight away
        self.hopped = -1
        self.cued = False

    def state(self):
        return (self.floor, self.x, self.rung)


class Game:
    """All the rules, with no GTK code, so it can be tested on its own."""

    def __init__(self, difficulty="Normal", start_level=0, rng=None, auto_jump=False):
        self.rng = rng or random.Random()
        self.diff = DIFFICULTIES[difficulty]
        self.difficulty = difficulty
        self.level_index = start_level % len(LEVELS)
        self.lap = 0
        self.score = 0
        self.lives = self.diff["lives"]
        self.extra_given = False
        self.auto_jump = auto_jump
        self.events = []
        self.hdir = self.vdir = self.tap_h = self.tap_v = 0
        self.want_jump = False
        self.player = Player()
        self.levels_done = 0
        self.load_level()

    # ---- setup --------------------------------------------------------
    @property
    def level(self):
        return LEVELS[self.level_index]

    @property
    def level_number(self):
        return self.lap * len(LEVELS) + self.level_index + 1

    def load_level(self):
        lv = self.level
        self.F = lv["floors"]
        self.ladders = set(lv["ladders"])
        self.gaps = set(lv["gaps"])
        self.seeds = set(lv["seeds"])
        self.shield_item = lv["shield"]
        f = 0.85 ** self.lap
        self.spawn_every = max(14, int(lv["spawn"] * self.diff["spawn"] * f))
        self.period = max(2, lv["period"] + self.diff["period"] - (1 if self.lap >= 2 else 0))
        self.ladder_chance = lv["ladder_chance"]
        self.bonus = BONUS_START
        self.reset_positions()

    def reset_positions(self):
        self.player = Player(self.player.shield)
        self.cones = []
        self.spawn_timer = 8
        self.t = 0
        self.dying = 0
        self.gust_timer = self.rng.randint(60, 110)
        self.gust_dir = 0
        self.gust_pending = 0
        self.thunder_timer = self.rng.randint(40, 120)
        self.hdir = self.vdir = self.tap_h = self.tap_v = 0
        self.want_jump = False
        self.state = "ready"

    def next_level(self):
        self.levels_done += 1
        self.level_index += 1
        if self.level_index >= len(LEVELS):
            self.level_index = 0
            self.lap += 1
        self.load_level()

    def go(self):
        if self.state == "ready":
            self.state = "play"
            return True
        return False

    # ---- map helpers --------------------------------------------------
    def floor_dir(self, f):
        """Pinecones roll right on the top branch, then left, right, ... below."""
        return 1 if (self.F - 1 - f) % 2 == 0 else -1

    def ladder_up(self, f, x):
        return (f, x) in self.ladders and f < self.F - 1

    def ladder_down(self, f, x):
        return f > 0 and (f - 1, x) in self.ladders

    def emit(self, *ev):
        self.events.append(ev)

    def add_score(self, n):
        self.score += n
        if not self.extra_given and self.score >= EXTRA_LIFE_AT:
            self.extra_given = True
            self.lives += 1
            self.emit("extralife")

    # ---- input --------------------------------------------------------
    def press(self, k):
        if k == "left":
            self.hdir = self.tap_h = -1
        elif k == "right":
            self.hdir = self.tap_h = 1
        elif k == "up":
            self.vdir = self.tap_v = 1
        elif k == "down":
            self.vdir = self.tap_v = -1
        elif k == "jump":
            self.want_jump = True

    def release(self, k):
        if (k == "left" and self.hdir == -1) or (k == "right" and self.hdir == 1):
            self.hdir = 0
        elif (k == "up" and self.vdir == 1) or (k == "down" and self.vdir == -1):
            self.vdir = 0

    def release_all(self):
        self.hdir = self.vdir = 0

    # ---- the tick -----------------------------------------------------
    def tick(self):
        self.events = []
        if self.state == "dying":
            self.dying -= 1
            if self.dying <= 0:
                self.lives -= 1
                if self.lives <= 0:
                    self.state = "over"
                    self.emit("gameover")
                else:
                    self.reset_positions()
                    self.emit("respawn", self.lives)
            return self.events
        if self.state != "play":
            return self.events
        self.t += 1
        pprev = self.player.state()
        self.tick_player()
        if self.state != "play":
            return self.events
        prevs = [(c, c.state()) for c in self.cones]
        self.tick_cones()
        self.collide(pprev, prevs)
        if self.state != "play":
            return self.events
        self.tick_spawn()
        self.tick_timers()
        self.jump_cues()
        return self.events

    def tick_player(self):
        p = self.player
        if p.stun > 0:
            p.stun -= 1
            self.want_jump = False
            return
        if p.air > 0:
            p.air -= 1
            if p.jdir and p.air in (JUMP - 3, JUMP - 6):
                nx = p.x + p.jdir
                if 0 <= nx < W:
                    p.x = nx
                    self.arrive(cues=False)
                    if self.state != "play":
                        return
                else:
                    self.emit("bump")
            if p.air == 0:
                self.emit("land")
                if not self.check_fall():
                    self.arrive()
            return
        if p.cool > 0:
            p.cool -= 1
        if self.want_jump:
            self.want_jump = False
            if p.rung == 0:
                p.air = JUMP
                p.jdir = self.hdir
                p.jump_id += 1
                if p.jdir:
                    p.facing = p.jdir
                self.emit("jump")
                return
        if p.cool > 0:
            return
        v = self.vdir or self.tap_v
        h = self.hdir or self.tap_h
        self.tap_v = self.tap_h = 0
        if p.rung > 0:
            if v == 1:
                p.rung += 1
                p.cool = PLAYER_PERIOD
                if p.rung >= CLIMB:
                    p.floor += 1
                    p.rung = 0
                    self.emit("branch", p.floor)
                    self.arrive()
                else:
                    self.emit("climb", p.rung)
            elif v == -1:
                p.rung -= 1
                p.cool = PLAYER_PERIOD
                if p.rung == 0:
                    self.emit("branch", p.floor)
                    self.arrive()
                else:
                    self.emit("climb", p.rung)
            elif h:
                p.cool = PLAYER_PERIOD * 3
                self.emit("noladder")
            return
        if v == 1 and self.ladder_up(p.floor, p.x):
            p.rung = 1
            p.cool = PLAYER_PERIOD
            self.emit("climb", 1)
            return
        if v == -1 and self.ladder_down(p.floor, p.x):
            p.floor -= 1
            p.rung = CLIMB - 1
            p.cool = PLAYER_PERIOD
            self.emit("climb", p.rung)
            return
        if h:
            p.facing = h
            p.cool = PLAYER_PERIOD
            nx = p.x + h
            if not 0 <= nx < W:
                p.cool = PLAYER_PERIOD * 3
                self.emit("bump")
                return
            p.x = nx
            self.emit("step", p.floor, p.x)
            if not self.check_fall():
                self.arrive()
        elif v:
            p.cool = PLAYER_PERIOD * 3
            self.emit("noladder")

    def check_fall(self):
        p = self.player
        if p.air or p.rung:
            return False
        fell = False
        while p.floor > 0 and (p.floor, p.x) in self.gaps:
            p.floor -= 1
            fell = True
        if fell:
            p.stun = 6
            self.emit("fall", p.floor)
            self.arrive(cues=False)
        return fell

    def arrive(self, cues=True):
        p = self.player
        key = (p.floor, p.x)
        if p.rung == 0:
            if key in self.seeds:
                self.seeds.discard(key)
                self.add_score(50)
                self.emit("seed")
            if key == self.shield_item:
                self.shield_item = None
                p.shield = True
                self.emit("shield_get")
            if p.floor == self.F - 1 and p.x <= GOAL_X:
                self.win()
                return
        if cues and p.air == 0 and p.rung == 0:
            up, down = self.ladder_up(*key), self.ladder_down(*key)
            if up or down:
                self.emit("ladder", up, down)
            if (p.floor, p.x + p.facing) in self.gaps:
                self.emit("gap", p.facing)

    def win(self):
        self.state = "won"
        bonus = self.bonus
        self.add_score(bonus)
        self.emit("win", bonus)

    def tick_cones(self):
        p = self.player
        for c in list(self.cones):
            if c.wait > 0:
                c.wait -= 1
                continue
            c.wait = self.period - 1
            if c.rung > 0:
                c.rung -= 1
                if c.rung == 0:
                    c.fresh = True
                continue
            if not c.fresh and self.ladder_down(c.floor, c.x) and \
                    self.rng.random() < self.ladder_chance:
                c.floor -= 1
                c.rung = CLIMB - 1
                c.cued = False
                if c.floor == p.floor:
                    self.emit("cone_ladder", c.x)
                continue
            c.fresh = False
            nx = c.x + self.floor_dir(c.floor)
            if not 0 <= nx < W:
                if c.floor == 0:
                    self.cones.remove(c)
                    continue
                c.floor -= 1
                c.fresh = True
                c.cued = False
                if c.floor == p.floor:
                    self.emit("drop", c.x)
                continue
            c.x = nx
            dropped = False
            while c.floor > 0 and (c.floor, c.x) in self.gaps:
                c.floor -= 1
                dropped = True
            if dropped:
                c.fresh = True
                c.cued = False
                if c.floor == p.floor:
                    self.emit("drop", c.x)
                continue
            if c.floor == p.floor and p.rung == 0:
                dist = p.x - c.x
                if dist * self.floor_dir(c.floor) > 0 and abs(dist) <= 6:
                    self.emit("warn", -1 if c.x < p.x else 1, abs(dist))

    def approaching(self):
        """Pinecones rolling towards the player on the same branch: (cone, distance)."""
        p = self.player
        out = []
        for c in self.cones:
            if c.floor == p.floor and c.rung == 0 and p.rung == 0:
                dist = p.x - c.x
                if dist * self.floor_dir(c.floor) > 0:
                    out.append((c, abs(dist)))
        return out

    def jump_cues(self):
        p = self.player
        if p.air or p.rung or p.stun:
            return
        for c, dist in self.approaching():
            if c.cued:
                continue
            arrive = c.wait + 1 + (dist - 1) * self.period
            if arrive + self.period <= JUMP:
                c.cued = True
                self.emit("jumpnow", -1 if c.x < p.x else 1)
                if self.auto_jump:
                    self.want_jump = True

    def collide(self, pprev, prevs):
        p = self.player
        pnow = p.state()
        for c, cprev in prevs:
            if c not in self.cones:
                continue
            cnow = c.state()
            if cnow == pnow or (cnow == pprev and cprev == pnow):
                if p.air > 0 and p.rung == 0 and c.rung == 0:
                    if c.hopped != p.jump_id:
                        c.hopped = p.jump_id
                        self.add_score(100)
                        self.emit("hop")
                elif p.shield:
                    p.shield = False
                    self.cones.remove(c)
                    self.emit("shield_break")
                else:
                    self.die()
                    return

    def die(self):
        self.state = "dying"
        self.dying = 18
        self.emit("hit", self.lives - 1)

    def tick_spawn(self):
        self.spawn_timer -= 1
        if self.spawn_timer > 0:
            return
        q = max(1, self.spawn_every // 4)
        self.spawn_timer = self.spawn_every + self.rng.randint(-q, q)
        if len(self.cones) >= MAX_CONES:
            return
        c = Cone(self.F - 1, SPAWN_X, self.period)
        self.cones.append(c)
        self.emit("throw")
        p = self.player
        if p.state() == c.state() and not p.air:
            if p.shield:
                p.shield = False
                self.cones.remove(c)
                self.emit("shield_break")
            else:
                self.die()

    def tick_timers(self):
        if self.t % 20 == 0 and self.bonus > 0:
            self.bonus = max(0, self.bonus - 100)
            if self.bonus == 1000:
                self.emit("bonus_low")
        if self.level.get("wind"):
            if self.gust_pending:
                self.gust_pending -= 1
                if self.gust_pending == 0:
                    self.gust()
            else:
                self.gust_timer -= 1
                if self.gust_timer <= 0:
                    self.gust_timer = self.rng.randint(80, 140)
                    self.gust_dir = self.rng.choice((-1, 1))
                    self.gust_pending = 10
                    self.emit("gust_warn", self.gust_dir)
        if self.level.get("storm"):
            self.thunder_timer -= 1
            if self.thunder_timer <= 0:
                self.thunder_timer = self.rng.randint(80, 200)
                self.emit("thunder")

    def gust(self):
        p = self.player
        self.emit("gust", self.gust_dir)
        if p.rung or p.air or p.stun:
            return
        nx = p.x + self.gust_dir
        if 0 <= nx < W:
            p.x = nx
            if not self.check_fall():
                self.arrive()

    # ---- spoken information -------------------------------------------
    def beacon_offset(self):
        """Signed steps to the nearest ladder up (or to the acorn on the top branch)."""
        p = self.player
        if p.floor == self.F - 1:
            return GOAL_X - p.x
        xs = [x for (f, x) in self.ladders if f == p.floor]
        if not xs:
            return None
        best = min(xs, key=lambda x: (abs(x - p.x), x))
        return best - p.x

    def nearest_text(self, xs, what):
        p = self.player
        if not xs:
            return ""
        if p.x in xs:
            return f"{what} right here"
        parts = []
        left = [x for x in xs if x < p.x]
        right = [x for x in xs if x > p.x]
        if left:
            parts.append(f"{steps(p.x - max(left))} left")
        if right:
            parts.append(f"{steps(min(right) - p.x)} right")
        return f"{what}: " + " and ".join(parts)

    def ladders_text(self):
        p = self.player
        if p.rung:
            return (f"You are on a ladder, {p.rung} of {CLIMB} rungs up from branch "
                    f"{p.floor + 1}. Up arrow climbs, down arrow goes back down.")
        out = []
        if p.floor == self.F - 1:
            d = p.x - GOAL_X
            out.append("This is the top branch. The golden acorn is "
                       + ("right here." if d <= 0 else f"{steps(d)} to the left."))
        else:
            out.append(self.nearest_text([x for (f, x) in self.ladders if f == p.floor],
                                         "Ladder up"))
        down = self.nearest_text([x for (f, x) in self.ladders if f == p.floor - 1],
                                 "Ladder down")
        if down:
            out.append(down)
        return ". ".join(o for o in out if o) + "."

    def where_text(self):
        p = self.player
        if p.rung:
            return self.ladders_text()
        parts = [f"Branch {p.floor + 1} of {self.F}, step {p.x + 1} of {W} from the left. "
                 f"Facing {side_word(p.facing)}."]
        parts.append(self.ladders_text())
        gaps = self.nearest_text([x for (f, x) in self.gaps if f == p.floor], "Gaps")
        if gaps:
            parts.append(gaps + ".")
        if p.floor == self.F - 1:
            parts.append(f"Grackle the crow drops pinecones at step {SPAWN_X + 1}.")
        rolls = side_word(self.floor_dir(p.floor))
        parts.append(f"Pinecones on this branch roll to the {rolls}.")
        return " ".join(parts)

    def hazards_text(self):
        p = self.player
        here, near_ladder, others = [], [], 0
        for c in sorted(self.cones, key=lambda c: abs(c.x - p.x)):
            if c.floor == p.floor and c.rung == 0:
                d = c.x - p.x
                if d == 0:
                    here.append("one right on top of you")
                    continue
                toward = (p.x - c.x) * self.floor_dir(c.floor) > 0
                here.append(f"{steps(abs(d))} {side_word(d)}, rolling "
                            f"{'toward' if toward else 'away from'} you")
            elif c.rung and c.floor == p.floor:
                near_ladder.append(f"one tumbling down the ladder at step {c.x + 1}")
            else:
                others += 1
        parts = []
        if here:
            parts.append("Pinecones on your branch: " + "; ".join(here) + ".")
        else:
            parts.append("No pinecones on your branch.")
        if near_ladder:
            parts.append("Also " + "; ".join(near_ladder) + ".")
        if others:
            parts.append(f"{others} more on other branches.")
        return " ".join(parts)

    def status_text(self):
        shield = " You have a leaf shield." if self.player.shield else ""
        return (f"Level {self.level_number}, {self.level['name']}. Score {self.score}. "
                f"{self.lives} {'life' if self.lives == 1 else 'lives'}. "
                f"Bonus {self.bonus}.{shield}")

    def intro_text(self):
        lv = self.level
        lap = f" Lap {self.lap + 1}, faster!" if self.lap else ""
        return (f"Level {self.level_number}: {lv['name']}.{lap} {lv['intro']} "
                f"Climb to the top branch and go left to the golden acorn. "
                f"Press Space to start.")


# --------------------------------------------------------------------------
# Speech and sound
# --------------------------------------------------------------------------
class Speaker:
    """The voice chosen in app_voices. Messages queue up; urgent ones interrupt."""

    def __init__(self):
        self.exe = shutil.which("espeak-ng") or shutil.which("espeak")
        self.proc = None
        self.rate = 175
        self.enabled = True
        self.queue = []
        self.last = ""

    def busy(self):
        return (self.proc is not None and self.proc.poll() is None) or bool(self.queue)

    def say(self, text, urgent=False):
        if not text:
            return
        self.last = text
        if not self.exe or not self.enabled:
            return
        if urgent:
            self.stop()
        self.queue.append(text)
        self.pump()

    def pump(self):
        if self.queue and not (self.proc is not None and self.proc.poll() is None):
            text = self.queue.pop(0)
            try:
                self.proc = app_voices.start(text, self.rate)
            except OSError:
                self.proc = None
        return True

    def stop(self):
        self.queue.clear()
        if self.proc is not None and self.proc.poll() is None:
            self.proc.terminate()
        self.proc = None


PANS = [-0.9, -0.45, 0.0, 0.45, 0.9]


def pan_index(x):
    return min(4, x * 5 // W)


class Sounds:
    """Stereo sound effects, synthesised once into WAV files and played with GStreamer."""
    RATE = 22050

    def __init__(self):
        self.enabled = True
        self.playing = []
        self.dir = os.path.join(GLib.get_user_cache_dir(), APP_ID, "sounds-1")
        self.ok = Gst is not None and Gst.ElementFactory.find("playbin") is not None
        if self.ok:
            try:
                self.make_all()
            except OSError:
                self.ok = False

    def tone(self, freq, dur, vol=0.4, kind="sine", decay=6.0, f_end=None, attack=0.006):
        n = int(self.RATE * dur)
        out, ph = [], 0.0
        for i in range(n):
            t = i / self.RATE
            f = freq if f_end is None else freq + (f_end - freq) * i / n
            ph += 2 * math.pi * f / self.RATE
            if kind == "square":
                s = 0.5 if math.sin(ph) >= 0 else -0.5
            elif kind == "tri":
                s = 2 / math.pi * math.asin(math.sin(ph))
            else:
                s = math.sin(ph) + 0.2 * math.sin(2 * ph)
            env = min(1.0, t / attack) * math.exp(-t * decay) * min(1.0, (dur - t) * 60)
            out.append(s * env * vol)
        return out

    def noise(self, dur, vol=0.4, decay=20.0, smooth=1, swell=False, seed=7):
        rng = random.Random(seed)
        n = int(self.RATE * dur)
        raw = [rng.uniform(-1, 1) for _ in range(n)]
        if smooth > 1:
            acc, buf = 0.0, []
            for i, v in enumerate(raw):
                acc += v
                if i >= smooth:
                    acc -= raw[i - smooth]
                buf.append(acc / smooth)
            raw = buf
        out = []
        for i, v in enumerate(raw):
            t = i / self.RATE
            env = math.sin(math.pi * t / dur) if swell else math.exp(-t * decay)
            out.append(v * env * vol * (1.8 if smooth > 1 else 1))
        return out

    def mix(self, parts):
        end = max(int(off * self.RATE) + len(s) for off, s in parts)
        buf = [0.0] * end
        for off, s in parts:
            o = int(off * self.RATE)
            for i, v in enumerate(s):
                buf[o + i] += v
        return buf

    def write(self, name, samples, pan=0.0):
        a = (pan + 1) * math.pi / 4
        gl, gr = math.cos(a) * 1.414, math.sin(a) * 1.414
        gl, gr = min(1.0, gl), min(1.0, gr)
        path = os.path.join(self.dir, name + ".wav")
        frames = bytearray()
        for v in samples:
            v = max(-1.0, min(1.0, v))
            frames += struct.pack("<hh", int(v * gl * 30000), int(v * gr * 30000))
        with wave.open(path + ".tmp", "wb") as w:
            w.setnchannels(2)
            w.setsampwidth(2)
            w.setframerate(self.RATE)
            w.writeframes(bytes(frames))
        os.replace(path + ".tmp", path)

    def names(self):
        out = ["bump", "jump", "land", "branch", "ladder_up", "ladder_down", "ladder_both",
               "gap", "fall", "throw", "hop", "seed", "shield_get", "shield_break", "hit",
               "lifelost", "gameover", "respawn", "go", "win", "bonus_tick", "gust",
               "thunder", "extralife", "pause", "resume", "click", "beacon_here",
               "bonus_low", "noladder", "level", "welcome"]
        out += [f"step_{f}_{p}" for f in range(6) for p in range(5)]
        out += [f"climb_{r}" for r in range(1, CLIMB)]
        out += [f"warn_{s}_{d}" for s in "LR" for d in range(1, 7)]
        out += [f"jumpnow_{s}" for s in "LR"] + [f"gust_warn_{s}" for s in "LR"]
        out += [f"drop_{p}" for p in range(5)] + [f"coneladder_{p}" for p in range(5)]
        out += [f"beacon_{s}_{n}" for s in "LR" for n in range(3)]
        return out

    def make_all(self):
        os.makedirs(self.dir, exist_ok=True)
        if all(os.path.exists(os.path.join(self.dir, n + ".wav")) for n in self.names()):
            return
        m, t, nz, wr = self.mix, self.tone, self.noise, self.write
        for f in range(6):
            base = 330 * 2 ** (f * 3 / 12)
            snd = m([(0, t(base, 0.07, 0.3, "tri", 35, base * 0.8)), (0, nz(0.025, 0.18, 120, 3))])
            for p in range(5):
                wr(f"step_{f}_{p}", snd, PANS[p])
        wr("bump", m([(0, t(90, 0.15, 0.5, "square", 20, 60)), (0, nz(0.08, 0.3, 40, 4))]))
        wr("noladder", m([(0, t(220, 0.09, 0.25, "square", 25)), (0.1, t(196, 0.12, 0.25, "square", 20))]))
        wr("jump", t(300, 0.22, 0.3, "square", 6, 950))
        wr("land", m([(0, nz(0.07, 0.4, 60, 6)), (0, t(130, 0.09, 0.3, "sine", 30))]))
        for r in range(1, CLIMB):
            wr(f"climb_{r}", m([(0, t(420 * 2 ** (r * 4 / 12), 0.09, 0.3, "tri", 25)),
                                (0, nz(0.03, 0.15, 100, 2))]))
        wr("branch", m([(0, t(660, 0.12, 0.3, "tri", 12)), (0.1, t(990, 0.25, 0.3, "tri", 8))]))
        wr("ladder_up", m([(0, t(523, 0.12, 0.3, "sine", 12)), (0.1, t(784, 0.2, 0.3, "sine", 9))]))
        wr("ladder_down", m([(0, t(784, 0.12, 0.3, "sine", 12)), (0.1, t(523, 0.2, 0.3, "sine", 9))]))
        wr("ladder_both", m([(0, t(523, 0.1, 0.3, "sine", 12)), (0.09, t(784, 0.1, 0.3, "sine", 12)),
                             (0.18, t(523, 0.2, 0.3, "sine", 9))]))
        wr("gap", m([(0, nz(0.35, 0.3, 0, 25, swell=True)), (0, t(700, 0.35, 0.15, "sine", 3, 300))]))
        wr("fall", m([(0, t(900, 0.55, 0.3, "square", 2, 150)), (0.55, nz(0.15, 0.6, 30, 5)),
                      (0.55, t(90, 0.2, 0.4, "sine", 12))]))
        caw = m([(0, t(720, 0.16, 0.28, "square", 7, 480)), (0, nz(0.16, 0.12, 8, 2)),
                 (0.2, t(680, 0.2, 0.28, "square", 6, 420)), (0.2, nz(0.2, 0.12, 8, 2, seed=3))])
        wr("throw", caw)
        for s, sv in (("L", -1), ("R", 1)):
            for d in range(1, 7):
                f = 1500 - (d - 1) * 160
                wr(f"warn_{s}_{d}", t(f, 0.07, 0.12 + 0.045 * (7 - d), "tri", 25), sv * 0.85)
            wr(f"jumpnow_{s}", m([(0, t(1760, 0.05, 0.35, "square", 30)),
                                  (0.06, t(2349, 0.08, 0.35, "square", 25))]), sv * 0.5)
            wr(f"gust_warn_{s}", m([(0, nz(0.7, 0.4, 0, 30, swell=True)),
                                    (0, t(300, 0.7, 0.1, "sine", 1, 700))]), sv * 0.9)
            for n, vol in enumerate((0.3, 0.18, 0.1)):
                wr(f"beacon_{s}_{n}", m([(0, t(660, 0.09, vol, "sine", 18)),
                                         (0.1, t(880, 0.09, vol, "sine", 18))]), sv * 0.8)
        for p in range(5):
            wr(f"drop_{p}", m([(0, nz(0.1, 0.5, 30, 6)), (0, t(220, 0.18, 0.35, "sine", 14, 90))]),
               PANS[p])
            wr(f"coneladder_{p}", m([(i * 0.07, t(900 - i * 120, 0.05, 0.25, "tri", 30))
                                     for i in range(5)]), PANS[p])
        wr("beacon_here", t(990, 0.15, 0.2, "sine", 10))
        wr("hop", m([(0, t(1047, 0.08, 0.3, "square", 15)), (0.07, t(1568, 0.18, 0.3, "square", 10))]))
        wr("seed", m([(0, t(1319, 0.06, 0.3, "sine", 20)), (0.05, t(1760, 0.14, 0.3, "sine", 12))]))
        wr("shield_get", m([(i * 0.06, t(f, 0.3, 0.22, "sine", 6))
                            for i, f in enumerate([523, 659, 784, 1047, 1319, 1568])]))
        wr("shield_break", m([(0, nz(0.3, 0.5, 12, 1)), (0, t(1200, 0.4, 0.25, "tri", 5, 300))]))
        wr("hit", m([(0, t(220, 0.4, 0.35, "square", 5, 70)), (0, nz(0.2, 0.4, 15, 2))]))
        wr("lifelost", m([(i * 0.2, t(f, 0.3, 0.3, "tri", 5))
                          for i, f in enumerate([523, 494, 466, 440])]))
        wr("gameover", m([(i * 0.35, t(f, 0.5, 0.3, "tri", 3))
                          for i, f in enumerate([392, 330, 262, 196])]))
        wr("respawn", m([(0, t(523, 0.5, 0.2, "sine", 4)), (0, t(659, 0.5, 0.2, "sine", 4)),
                         (0, t(784, 0.5, 0.2, "sine", 4))]))
        wr("go", m([(0, t(784, 0.12, 0.3, "square", 10)), (0.15, t(1568, 0.3, 0.3, "square", 6))]))
        wr("win", m([(i * 0.12, t(f, 0.4, 0.28, "tri", 4))
                     for i, f in enumerate([523, 659, 784, 1047, 784, 1047, 1319])] +
                    [(0.9, t(1568, 1.0, 0.25, "tri", 2)), (0.9, t(1047, 1.0, 0.2, "tri", 2))]))
        wr("level", m([(i * 0.1, t(f, 0.25, 0.25, "square", 8))
                       for i, f in enumerate([392, 523, 659, 784, 659, 784])]))
        wr("welcome", m([(i * 0.12, t(f, 0.35, 0.22, "tri", 5))
                         for i, f in enumerate([440, 554, 659, 880])]))
        wr("bonus_tick", t(1200, 0.04, 0.2, "square", 40))
        wr("bonus_low", m([(0, t(988, 0.12, 0.3, "square", 10)), (0.18, t(988, 0.12, 0.3, "square", 10))]))
        wr("gust", nz(0.5, 0.5, 0, 12, swell=True, seed=11))
        wr("thunder", m([(0, nz(0.15, 0.6, 15, 2)), (0.05, nz(2.2, 0.7, 1.6, 90, seed=5))]))
        wr("extralife", m([(i * 0.08, t(f, 0.2, 0.25, "square", 10))
                           for i, f in enumerate([659, 784, 1319, 1047, 1175, 1568])]))
        wr("pause", m([(0, t(880, 0.1, 0.25, "sine", 15)), (0.1, t(660, 0.15, 0.25, "sine", 12))]))
        wr("resume", m([(0, t(660, 0.1, 0.25, "sine", 15)), (0.1, t(880, 0.15, 0.25, "sine", 12))]))
        wr("click", m([(0, nz(0.02, 0.4, 120)), (0, t(1200, 0.03, 0.2, "sine", 80))]))

    def play(self, name):
        if not (self.ok and self.enabled and name):
            return
        pb = Gst.ElementFactory.make("playbin", None)
        if pb is None:
            return
        pb.set_property("uri", GLib.filename_to_uri(os.path.join(self.dir, name + ".wav"), None))
        bus = pb.get_bus()
        bus.add_signal_watch()
        bus.connect("message", self.on_message, pb)
        self.playing.append(pb)
        pb.set_state(Gst.State.PLAYING)

    def on_message(self, bus, msg, pb):
        if msg.type in (Gst.MessageType.EOS, Gst.MessageType.ERROR):
            pb.set_state(Gst.State.NULL)
            bus.remove_signal_watch()
            if pb in self.playing:
                self.playing.remove(pb)


def screen_reader_running():
    try:
        return subprocess.run(["pgrep", "-x", "orca"], stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL).returncode == 0
    except OSError:
        return False


# --------------------------------------------------------------------------
# Settings
# --------------------------------------------------------------------------
CONFIG = os.path.join(GLib.get_user_config_dir(), APP_ID, "settings.json")
DEFAULTS = {"speech": True, "speak_focus": None, "sounds": True, "large": False,
            "contrast": False, "rate": 175, "speed": "Normal", "difficulty": "Normal",
            "start_level": 0, "auto_jump": False, "beacon": True, "speak_cues": True,
            "best": 0}


def load_settings():
    s = dict(DEFAULTS)
    try:
        with open(CONFIG) as f:
            s.update(json.load(f))
    except (OSError, ValueError):
        pass
    if s["speak_focus"] is None:
        s["speak_focus"] = not screen_reader_running()
    if s["speed"] not in SPEEDS:
        s["speed"] = "Normal"
    if s["difficulty"] not in DIFFICULTIES:
        s["difficulty"] = "Normal"
    return s


def save_settings(s):
    try:
        os.makedirs(os.path.dirname(CONFIG), exist_ok=True)
        with open(CONFIG, "w") as f:
            json.dump(s, f, indent=1)
    except OSError:
        pass


# --------------------------------------------------------------------------
# Window
# --------------------------------------------------------------------------
HELP = """HOW TO PLAY TREETOP SCRAMBLE

Grackle the crow has stolen the Golden Acorn and flown to the top of a giant
tree. Help Hazel the squirrel climb up and win it back! Grackle throws
pinecones that roll along the branches and tumble down to the branches below.

THE TREE
Each tree has 5 or 6 branches, 24 steps wide. You start at the bottom left.
Vine ladders join the branches. Climb to the top branch, then go LEFT to the
Golden Acorn at the far left end. Grackle drops pinecones at step 4 of the
top branch. Pinecones roll right on the top branch, fall off the end, roll
left on the next branch down, and so on. Sometimes they tumble down ladders.
Some branches have gaps: jump over them or you fall to the branch below.

KEYS WHILE PLAYING
Left / Right arrows  walk (hold to keep walking)
Up / Down arrows     climb a ladder (stand on the ladder first)
Space                jump. Hold Left or Right while jumping to jump 2 steps.
                     Jumping over a pinecone scores 100 points.
F   where am I (branch, step, ladders, gaps)
L   ladders and the acorn        H   hazards (pinecones near you)
S   score, lives and bonus       Full stop  repeat the last message
P or Escape  pause.  While paused, Q goes back to the menu.
B   ladder beacon on or off      J   auto-jump helper on or off
F1  this help      F2  speech on or off     F3  sounds on or off
F4  speak focused buttons        F5 / F6  slower or faster voice
F7  large text     F8  high contrast        Ctrl+Q  quit

SOUNDS THAT HELP YOU PLAY
Footsteps: come from the left or right speaker as you walk, and get higher
  on higher branches.
Warning beeps: a pinecone is rolling toward you on your branch. The beep
  comes from its side, gets louder and higher as it comes closer.
Double high blip ("jump now"): jump right away to hop over the pinecone.
Rising two notes: a ladder up is here.  Falling two notes: a ladder down.
Whoosh: a gap is just ahead of you.
Ladder beacon: soft double ping from the side of the nearest ladder up (or
  the acorn on the top branch). Louder means closer.
Crow caw: Grackle has thrown a pinecone.  Thud: a pinecone dropped onto
  your branch.  Rattle: a pinecone is tumbling down a ladder to your branch.
Bright chime: you picked up a seed (50 points).
Sparkle: you picked up a leaf shield. It blocks one pinecone.

SCORING
Seeds 50, jumping a pinecone 100, and the bonus counter when you reach the
acorn. The bonus counts down while you play. Extra life at 10,000 points.
After the fourth tree you go round again, faster.

LEVELS
1 Old Oak: no gaps.  2 Whispering Pine: gaps in the branches.
3 Windy Willow: gusts of wind push you; a whoosh from one side warns you
  first.  4 Storm Top: thunder, fast pinecones, lots of ladder tumbles.
"""

COL_NORMAL = {"sky1": (0.62, 0.84, 0.98), "sky2": (0.93, 0.97, 1.0), "trunk": (0.55, 0.38, 0.22),
              "branch": (0.45, 0.29, 0.14), "edge": (0.25, 0.15, 0.05),
              "ladder": (0.18, 0.55, 0.2), "cone": (0.42, 0.24, 0.1), "cone2": (0.75, 0.55, 0.3),
              "hero": (0.9, 0.5, 0.15), "hero2": (1.0, 0.85, 0.65), "crow": (0.12, 0.12, 0.16),
              "gold": (0.98, 0.78, 0.1), "seed": (0.95, 0.88, 0.6), "leaf": (0.2, 0.75, 0.25),
              "text": (0.1, 0.1, 0.1), "storm1": (0.25, 0.3, 0.4), "storm2": (0.45, 0.5, 0.6)}
COL_CONTRAST = {"sky1": (0, 0, 0), "sky2": (0, 0, 0), "trunk": (0.15, 0.15, 0.15),
                "branch": (1, 1, 1), "edge": (1, 1, 1), "ladder": (1, 1, 0),
                "cone": (1, 0.25, 0.25), "cone2": (1, 0.6, 0.6), "hero": (0, 1, 1),
                "hero2": (0.7, 1, 1), "crow": (1, 0.3, 1), "gold": (1, 1, 0),
                "seed": (0.3, 1, 0.3), "leaf": (0.3, 1, 0.3), "text": (1, 1, 1),
                "storm1": (0, 0, 0), "storm2": (0, 0, 0)}

KEYMAP = {"left": "left", "kp_left": "left", "right": "right", "kp_right": "right",
          "up": "up", "kp_up": "up", "down": "down", "kp_down": "down",
          "space": "jump"}


class TreetopScramble(Gtk.Window):
    def __init__(self):
        super().__init__(title=APP_NAME)
        self.set_default_size(1100, 800)
        self.settings = load_settings()
        self.speaker = Speaker()
        self.sounds = Sounds()
        self.game = None
        self.timer = None
        self.paused = False
        self.flash = 0
        self.win_wait = 0
        self.over_wait = 0
        self.last_msg = ""
        self.css = Gtk.CssProvider()
        Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(), self.css,
                                                 Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        self.stack = Gtk.Stack()
        self.stack.set_transition_type(Gtk.StackTransitionType.NONE)
        self.add(self.stack)
        self.stack.add_named(self.build_menu(), "menu")
        self.stack.add_named(self.build_game(), "game")
        self.stack.add_named(self.build_over(), "over")
        self.connect("key-press-event", self.on_key)
        self.connect("key-release-event", self.on_key_release)
        self.connect("focus-out-event", self.on_focus_out)
        self.connect("delete-event", self.on_quit)
        self.connect("set-focus", self.on_set_focus)
        GLib.timeout_add(100, self.speaker.pump)
        self.apply_settings()
        self.show_all()
        self.stack.set_visible_child_name("menu")
        self.start_button.grab_focus()
        self.sounds.play("welcome")
        self.say(f"Welcome to {APP_NAME}! Help Hazel the squirrel climb the tree and win "
                 f"back the golden acorn. Press Enter to start climbing, or Tab to "
                 f"change the options. Press F1 at any time for help.")

    # ---- speech, settings and style -------------------------------------
    def say(self, text, urgent=False):
        self.speaker.say(text, urgent)

    def message(self, text, urgent=True):
        self.last_msg = text
        self.msg_label.set_text(text)
        self.say(text, urgent)

    def apply_settings(self):
        s = self.settings
        self.speaker.enabled = s["speech"]
        self.speaker.rate = s["rate"]
        self.sounds.enabled = s["sounds"]
        self.apply_style()

    def apply_style(self):
        s = self.settings
        size = 20 if s["large"] else 13
        css = (f"* {{ font-size: {size}pt; }} "
               f".title {{ font-size: {int(size * 2.2)}pt; font-weight: bold; }} "
               f".hud {{ font-size: {int(size * 1.15)}pt; font-weight: bold; }} ")
        if s["contrast"]:
            css += ("window, box, grid, label, stack { background-color: black; color: white; } "
                    "button, combobox button, checkbutton { background-image: none; "
                    "background-color: black; color: white; border: 2px solid yellow; } "
                    "*:focus { outline: 4px solid yellow; outline-offset: 2px; } ")
        else:
            css += "*:focus { outline: 3px solid #1a5fb4; outline-offset: 2px; } "
        self.css.load_from_data(css.encode())
        if hasattr(self, "area"):
            self.area.queue_draw()

    def set_setting(self, key, value):
        self.settings[key] = value
        save_settings(self.settings)
        self.apply_settings()

    @staticmethod
    def name_of(widget, name, description=None):
        acc = widget.get_accessible()
        if acc is not None:
            acc.set_name(name)
            if description:
                acc.set_description(description)

    def describe(self, w):
        combo = w if isinstance(w, Gtk.ComboBox) else w.get_ancestor(Gtk.ComboBox)
        if combo is not None:
            name = combo.get_accessible().get_name() or ""
            return f"{name}: {combo.get_active_text()}, combo box"
        if isinstance(w, Gtk.CheckButton):
            return f"{w.get_label().replace('_', '')}, {'checked' if w.get_active() else 'not checked'}"
        if isinstance(w, Gtk.Button) and w.get_label():
            return w.get_label().replace("_", "") + ", button"
        acc = w.get_accessible()
        return acc.get_name() if acc is not None else ""

    def on_set_focus(self, window, widget):
        if widget is None or not self.settings["speak_focus"]:
            return
        if self.stack.get_visible_child_name() == "game":
            return
        text = self.describe(widget)
        if text:
            self.sounds.play("click")
            self.say(text, urgent=True)

    # ---- menu -------------------------------------------------------------
    def build_menu(self):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        box.set_border_width(30)
        title = Gtk.Label(label=APP_NAME)
        title.get_style_context().add_class("title")
        box.pack_start(title, False, False, 0)
        story = Gtk.Label(label="Grackle the crow has stolen the Golden Acorn! Help Hazel the "
                                "squirrel climb the giant tree, jump over rolling pinecones and "
                                "win it back.")
        story.set_line_wrap(True)
        box.pack_start(story, False, False, 0)

        grid = Gtk.Grid(row_spacing=10, column_spacing=16)
        grid.set_halign(Gtk.Align.CENTER)
        s = self.settings

        def combo(row, label, items, active, key, convert):
            lab = Gtk.Label(label=label, use_underline=True, xalign=1)
            c = Gtk.ComboBoxText()
            for it in items:
                c.append_text(it)
            c.set_active(active)
            lab.set_mnemonic_widget(c)
            self.name_of(c, label.replace("_", ""))
            c.connect("changed", self.on_combo, key, convert)
            grid.attach(lab, 0, row, 1, 1)
            grid.attach(c, 1, row, 1, 1)
            return c

        diffs = list(DIFFICULTIES)
        combo(0, "_Difficulty", diffs, diffs.index(s["difficulty"]), "difficulty", lambda i: diffs[i])
        speeds = list(SPEEDS)
        combo(1, "Game _speed", speeds, speeds.index(s["speed"]), "speed", lambda i: speeds[i])
        combo(2, "Starting _tree", [f"{i + 1}. {lv['name']}" for i, lv in enumerate(LEVELS)],
              s["start_level"] % len(LEVELS), "start_level", lambda i: i)

        def check(row, label, key, desc):
            c = Gtk.CheckButton.new_with_mnemonic(label)
            c.set_active(s[key])
            self.name_of(c, label.replace("_", ""), desc)
            c.connect("toggled", self.on_check, key)
            grid.attach(c, 1, row, 1, 1)
            return c

        self.auto_check = check(3, "_Auto-jump helper (jumps over pinecones for you)", "auto_jump",
                                "Hazel jumps by herself when a pinecone comes")
        self.beacon_check = check(4, "_Ladder beacon sound", "beacon",
                                  "A soft ping from the side of the nearest ladder up")
        check(5, "Speak ladders and _gaps", "speak_cues",
              "Say ladder up, ladder down and gap ahead as you walk")
        box.pack_start(grid, False, False, 0)
        vrow = app_voices.voice_row(before=self.speaker.stop, get_rate=lambda: self.speaker.rate)
        vrow.set_halign(Gtk.Align.CENTER)
        box.pack_start(vrow, False, False, 0)

        buttons = Gtk.Box(spacing=12)
        buttons.set_halign(Gtk.Align.CENTER)
        self.start_button = Gtk.Button.new_with_mnemonic("_Start climbing")
        self.start_button.connect("clicked", lambda *_: self.new_game())
        help_b = Gtk.Button.new_with_mnemonic("_How to play (F1)")
        help_b.connect("clicked", lambda *_: self.show_help())
        quit_b = Gtk.Button.new_with_mnemonic("_Quit")
        quit_b.connect("clicked", lambda *_: self.quit())
        for b in (self.start_button, help_b, quit_b):
            buttons.pack_start(b, False, False, 0)
        box.pack_start(buttons, False, False, 0)
        self.best_label = Gtk.Label(label=f"Best score: {s['best']}")
        box.pack_start(self.best_label, False, False, 0)
        keys = Gtk.Label(label="Arrows walk and climb. Space jumps. F where am I, H hazards, "
                               "L ladders, S score, P pause, F1 help.")
        keys.set_line_wrap(True)
        box.pack_end(keys, False, False, 0)
        return box

    def on_combo(self, c, key, convert):
        self.set_setting(key, convert(c.get_active()))
        if self.settings["speak_focus"]:
            self.say(c.get_active_text(), urgent=True)

    def on_check(self, c, key):
        self.set_setting(key, c.get_active())
        if self.game is not None and key == "auto_jump":
            self.game.auto_jump = c.get_active()
        if self.settings["speak_focus"]:
            self.say("checked" if c.get_active() else "not checked", urgent=True)

    # ---- game screen ------------------------------------------------------
    def build_game(self):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        box.set_border_width(8)
        self.hud = Gtk.Label(xalign=0)
        self.hud.get_style_context().add_class("hud")
        box.pack_start(self.hud, False, False, 0)
        self.area = Gtk.DrawingArea()
        self.area.set_can_focus(True)
        self.area.set_vexpand(True)
        self.area.connect("draw", self.draw)
        self.name_of(self.area, "Tree", "The game. Press F to hear where you are, F1 for help.")
        box.pack_start(self.area, True, True, 0)
        self.msg_label = Gtk.Label(xalign=0)
        self.msg_label.set_line_wrap(True)
        self.msg_label.set_selectable(False)
        box.pack_start(self.msg_label, False, False, 0)
        hint = Gtk.Label(label="Arrows walk/climb, Space jump, F where am I, H hazards, "
                               "L ladders, S score, P pause, F1 help", xalign=0)
        hint.set_line_wrap(True)
        box.pack_start(hint, False, False, 0)
        return box

    def update_hud(self):
        g = self.game
        if g is None:
            return
        shield = "   Leaf shield" if g.player.shield else ""
        text = (f"Level {g.level_number}: {g.level['name']}   Score {g.score}   "
                f"Lives {g.lives}   Bonus {g.bonus}   Branch {g.player.floor + 1}/{g.F}{shield}")
        if self.hud.get_text() != text:
            self.hud.set_text(text)

    # ---- game over screen ---------------------------------------------------
    def build_over(self):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16)
        box.set_border_width(40)
        self.over_title = Gtk.Label(label="Game over")
        self.over_title.get_style_context().add_class("title")
        box.pack_start(self.over_title, False, False, 0)
        self.over_text = Gtk.Label()
        self.over_text.set_line_wrap(True)
        box.pack_start(self.over_text, False, False, 0)
        row = Gtk.Box(spacing=12)
        row.set_halign(Gtk.Align.CENTER)
        self.again_button = Gtk.Button.new_with_mnemonic("Play _again")
        self.again_button.connect("clicked", lambda *_: self.new_game())
        menu_b = Gtk.Button.new_with_mnemonic("_Main menu")
        menu_b.connect("clicked", lambda *_: self.to_menu())
        quit_b = Gtk.Button.new_with_mnemonic("_Quit")
        quit_b.connect("clicked", lambda *_: self.quit())
        for b in (self.again_button, menu_b, quit_b):
            row.pack_start(b, False, False, 0)
        box.pack_start(row, False, False, 0)
        return box

    # ---- flow -------------------------------------------------------------
    def new_game(self):
        s = self.settings
        self.game = Game(s["difficulty"], s["start_level"], auto_jump=s["auto_jump"])
        self.paused = False
        self.stack.set_visible_child_name("game")
        self.area.grab_focus()
        if self.timer:
            GLib.source_remove(self.timer)
        self.timer = GLib.timeout_add(SPEEDS[s["speed"]], self.on_tick)
        lives = self.game.lives
        self.start_level(f"{s['difficulty']} game, {lives} lives. ")

    def start_level(self, prefix=""):
        self.sounds.play("level")
        self.message(prefix + self.game.intro_text())
        self.update_hud()
        self.area.queue_draw()

    def to_menu(self):
        if self.timer:
            GLib.source_remove(self.timer)
            self.timer = None
        self.game = None
        self.paused = False
        self.best_label.set_text(f"Best score: {self.settings['best']}")
        self.stack.set_visible_child_name("menu")
        self.start_button.grab_focus()
        self.say("Main menu.", urgent=True)

    def game_over(self):
        g = self.game
        best = self.settings["best"]
        new_best = g.score > best
        if new_best:
            self.set_setting("best", g.score)
        self.over_title.set_text("Game over")
        text = (f"Hazel reached level {g.level_number}, {g.level['name']}, and climbed "
                f"{g.levels_done} {'tree' if g.levels_done == 1 else 'trees'}. "
                f"Final score {g.score}. "
                + ("That's a new best score!" if new_best else f"Best score {max(best, g.score)}."))
        self.over_text.set_text(text)
        if self.timer:
            GLib.source_remove(self.timer)
            self.timer = None
        self.stack.set_visible_child_name("over")
        self.again_button.grab_focus()
        self.say("Game over. " + text + " Press Enter to play again.", urgent=True)

    def on_tick(self):
        g = self.game
        if g is None:
            self.timer = None
            return False
        if self.stack.get_visible_child_name() != "game" or self.paused:
            return True
        if self.flash > 0:
            self.flash -= 1
        if g.state == "won":
            self.win_wait -= 1
            if self.win_wait > 20 and self.win_wait % 2 == 0:
                self.sounds.play("bonus_tick")
            if self.win_wait <= 0 and not self.speaker.busy():
                g.next_level()
                self.start_level("Next tree! ")
            self.area.queue_draw()
            return True
        if g.state == "over":
            self.over_wait -= 1
            if self.over_wait <= 0:
                self.game_over()
            return True
        events = g.tick()
        warned = self.handle(events)
        if (self.settings["beacon"] and g.state == "play" and not warned and g.t % 14 == 7
                and g.player.rung == 0 and g.player.air == 0):
            d = g.beacon_offset()
            if d:
                n = 0 if abs(d) <= 3 else (1 if abs(d) <= 9 else 2)
                self.sounds.play(f"beacon_{'L' if d < 0 else 'R'}_{n}")
        self.update_hud()
        self.area.queue_draw()
        return True

    def handle(self, events):
        g = self.game
        speech = []
        warn = None
        cues = self.settings["speak_cues"]
        play = self.sounds.play
        for ev in events:
            k = ev[0]
            if k == "step":
                play(f"step_{min(ev[1], 5)}_{pan_index(ev[2])}")
            elif k in ("bump", "jump", "land", "hop", "seed", "throw", "noladder", "gust"):
                play(k)
            elif k == "climb":
                play(f"climb_{ev[1]}")
            elif k == "branch":
                play("branch")
                top = ev[1] == g.F - 1
                speech.append(f"Branch {ev[1] + 1}" + (", the top! Go left to the golden acorn"
                                                       if top else ""))
            elif k == "ladder":
                up, down = ev[1], ev[2]
                play("ladder_both" if up and down else ("ladder_up" if up else "ladder_down"))
                if cues:
                    speech.append("Ladders up and down" if up and down else
                                  ("Ladder up" if up else "Ladder down"))
            elif k == "gap":
                play("gap")
                if cues:
                    speech.append("Gap ahead")
            elif k == "fall":
                play("fall")
                speech.append(f"You fell to branch {ev[1] + 1}")
            elif k == "warn":
                if warn is None or ev[2] < warn[2]:
                    warn = ev
            elif k == "jumpnow":
                play(f"jumpnow_{'L' if ev[1] < 0 else 'R'}")
            elif k == "drop":
                play(f"drop_{pan_index(ev[1])}")
            elif k == "cone_ladder":
                play(f"coneladder_{pan_index(ev[1])}")
            elif k == "shield_get":
                play("shield_get")
                speech.append("Leaf shield! It blocks one pinecone")
            elif k == "shield_break":
                play("shield_break")
                speech.append("Your leaf shield blocked a pinecone")
            elif k == "hit":
                play("hit")
                GLib.timeout_add(500, lambda: (play("lifelost"), False)[1])
                left = ev[1]
                speech.append("Ouch! A pinecone got Hazel. " +
                              (f"{left} {'life' if left == 1 else 'lives'} left."
                               if left > 0 else "No lives left."))
            elif k == "respawn":
                play("respawn")
                self.message(f"Back to the bottom of {g.level['name']}. "
                             f"{ev[1]} {'life' if ev[1] == 1 else 'lives'} left. "
                             f"Press Space to climb again.")
            elif k == "gameover":
                play("gameover")
                self.over_wait = 25
            elif k == "win":
                play("win")
                self.win_wait = 40
                self.message(f"Hazel grabbed the golden acorn! Bonus {ev[1]} points. "
                             f"Score {g.score}. Grackle flies to the next tree.")
            elif k == "extralife":
                play("extralife")
                speech.append("Extra life!")
            elif k == "gust_warn":
                play(f"gust_warn_{'L' if ev[1] > 0 else 'R'}")
                speech.append(f"Wind blowing {side_word(ev[1])}")
            elif k == "thunder":
                play("thunder")
                self.flash = 3
            elif k == "bonus_low":
                play("bonus_low")
                speech.append("Hurry, the bonus is running low")
        if warn is not None:
            play(f"warn_{'L' if warn[1] < 0 else 'R'}_{warn[2]}")
        if speech:
            self.message(". ".join(speech) + ".")
        return warn is not None

    def toggle_pause(self):
        g = self.game
        if g is None or g.state in ("over",):
            return
        self.paused = not self.paused
        g.release_all()
        if self.paused:
            self.sounds.play("pause")
            self.message("Paused. Press P or Escape to carry on, Q for the main menu, "
                         "F for where you are.")
        else:
            self.sounds.play("resume")
            self.message("Go!")
        self.area.queue_draw()

    # ---- keys -------------------------------------------------------------
    def on_key(self, widget, ev):
        name = (Gdk.keyval_name(ev.keyval) or "").lower()
        ctrl = ev.state & Gdk.ModifierType.CONTROL_MASK
        if ctrl and name == "q":
            self.quit()
            return True
        if name in ("f1", "f2", "f3", "f4", "f5", "f6", "f7", "f8"):
            self.function_key(name)
            return True
        if self.stack.get_visible_child_name() != "game" or self.game is None:
            return False
        g = self.game
        if self.paused:
            if name in ("p", "escape"):
                self.toggle_pause()
            elif name == "q":
                self.to_menu()
            elif name == "f":
                self.message(g.where_text())
            return True
        if name in ("p", "escape", "pause"):
            self.toggle_pause()
            return True
        if g.state == "ready" and name in ("space", "return", "kp_enter"):
            if g.go():
                self.sounds.play("go")
                self.speaker.stop()
                self.msg_label.set_text("Climb!")
            return True
        if name in KEYMAP:
            if g.state == "play":
                g.press(KEYMAP[name])
            return True
        info = {"f": g.where_text, "l": g.ladders_text, "h": g.hazards_text, "s": g.status_text}
        if name in info:
            self.message(info[name]())
        elif name == "period":
            self.say(self.last_msg or "Nothing yet.", urgent=True)
        elif name == "b":
            on = not self.settings["beacon"]
            self.set_setting("beacon", on)
            self.beacon_check.set_active(on)
            self.message(f"Ladder beacon {'on' if on else 'off'}.")
        elif name == "j":
            on = not self.settings["auto_jump"]
            self.set_setting("auto_jump", on)
            self.auto_check.set_active(on)
            g.auto_jump = on
            self.message(f"Auto-jump helper {'on' if on else 'off'}.")
        return True

    def on_key_release(self, widget, ev):
        name = (Gdk.keyval_name(ev.keyval) or "").lower()
        if self.game is not None and name in KEYMAP:
            self.game.release(KEYMAP[name])
        return False

    def on_focus_out(self, *_):
        if self.game is not None:
            self.game.release_all()
        return False

    def function_key(self, name):
        s = self.settings
        if name == "f1":
            self.show_help()
        elif name == "f2":
            on = not s["speech"]
            if not on:
                self.say("Speech off.", urgent=True)
            self.set_setting("speech", on)
            if on:
                self.say("Speech on.", urgent=True)
        elif name == "f3":
            self.set_setting("sounds", not s["sounds"])
            self.say(f"Sounds {'on' if s['sounds'] else 'off'}.", urgent=True)
        elif name == "f4":
            self.set_setting("speak_focus", not s["speak_focus"])
            self.say(f"Speak focused buttons {'on' if s['speak_focus'] else 'off'}.", urgent=True)
        elif name in ("f5", "f6"):
            rate = max(80, min(400, s["rate"] + (-25 if name == "f5" else 25)))
            self.set_setting("rate", rate)
            self.say(f"Voice speed {rate}.", urgent=True)
        elif name == "f7":
            self.set_setting("large", not s["large"])
            self.say(f"Large text {'on' if s['large'] else 'off'}.", urgent=True)
        elif name == "f8":
            self.set_setting("contrast", not s["contrast"])
            self.say(f"High contrast {'on' if s['contrast'] else 'off'}.", urgent=True)

    def show_help(self):
        was_paused = self.paused
        if self.game is not None and self.stack.get_visible_child_name() == "game":
            self.paused = True
            self.game.release_all()
        d = Gtk.Dialog(title=f"{APP_NAME} help", transient_for=self, modal=True)
        d.add_button("_Close", Gtk.ResponseType.CLOSE)
        d.set_default_size(860, 640)
        tv = Gtk.TextView(editable=False, wrap_mode=Gtk.WrapMode.WORD, cursor_visible=True,
                          monospace=True)
        tv.get_buffer().set_text(HELP)
        self.name_of(tv, "Help text")
        sc = Gtk.ScrolledWindow()
        sc.set_vexpand(True)
        sc.add(tv)
        d.get_content_area().pack_start(sc, True, True, 0)
        d.show_all()
        tv.grab_focus()
        self.say("Help. Use the arrow keys to read, Escape to close.", urgent=True)
        d.run()
        d.destroy()
        self.paused = was_paused
        if self.stack.get_visible_child_name() == "game":
            self.area.grab_focus()
            if self.paused:
                self.say("Still paused. Press P to carry on.", urgent=True)

    def on_quit(self, *_):
        self.quit()
        return True

    def quit(self):
        self.speaker.stop()
        save_settings(self.settings)
        Gtk.main_quit()

    # ---- drawing ----------------------------------------------------------
    def draw(self, area, cr):
        w, h = area.get_allocated_width(), area.get_allocated_height()
        col = COL_CONTRAST if self.settings["contrast"] else COL_NORMAL
        g = self.game
        storm = g is not None and g.level.get("storm")
        top = col["storm1" if storm else "sky1"]
        bottom = col["storm2" if storm else "sky2"]
        if self.flash and not self.settings["contrast"]:
            top = bottom = (0.95, 0.95, 1.0)
        for i in range(20):
            k = i / 19
            cr.set_source_rgb(*[a + (b - a) * k for a, b in zip(top, bottom)])
            cr.rectangle(0, h * i / 20, w, h / 20 + 1)
            cr.fill()
        if g is None:
            return
        m = 20
        F = g.F
        cw = (w - 2 * m) / W
        rh = (h - 2 * m) / (F - 1 + 0.9)

        def fy(f):
            return h - m - f * rh

        def cx(x):
            return m + (x + 0.5) * cw

        # trunk
        cr.set_source_rgb(*col["trunk"])
        cr.rectangle(w / 2 - cw * 1.2, fy(F - 1) - rh * 0.3, cw * 2.4, h)
        cr.fill()
        # branches
        thick = max(6, rh * 0.12)
        for f in range(F):
            y = fy(f)
            for x in range(W):
                if (f, x) in g.gaps:
                    continue
                cr.set_source_rgb(*col["branch"])
                cr.rectangle(m + x * cw, y, cw + 0.5, thick)
                cr.fill()
            cr.set_source_rgb(*col["edge"])
            cr.set_line_width(1.5)
            for x in range(W):
                if (f, x) not in g.gaps:
                    cr.move_to(m + x * cw, y + thick)
                    cr.line_to(m + (x + 1) * cw, y + thick)
            cr.stroke()
        # ladders
        cr.set_source_rgb(*col["ladder"])
        for f, x in g.ladders:
            x0, x1 = cx(x) - cw * 0.3, cx(x) + cw * 0.3
            y0, y1 = fy(f), fy(f + 1)
            cr.set_line_width(max(2, cw * 0.08))
            cr.move_to(x0, y0)
            cr.line_to(x0, y1)
            cr.move_to(x1, y0)
            cr.line_to(x1, y1)
            for r in range(1, 6):
                yy = y0 + (y1 - y0) * r / 6
                cr.move_to(x0, yy)
                cr.line_to(x1, yy)
            cr.stroke()
        # seeds and shield
        for f, x in g.seeds:
            cr.set_source_rgb(*col["seed"])
            cr.save()
            cr.translate(cx(x), fy(f) - cw * 0.2)
            cr.scale(cw * 0.14, cw * 0.2)
            cr.new_path()
            cr.arc(0, 0, 1, 0, 2 * math.pi)
            cr.restore()
            cr.fill()
        if g.shield_item:
            f, x = g.shield_item
            self.draw_leaf(cr, cx(x), fy(f) - cw * 0.35, cw * 0.35, col["leaf"])
        # goal acorn and crow
        self.draw_acorn(cr, cx(GOAL_X), fy(F - 1) - cw * 0.45, cw * 0.4, col)
        self.draw_crow(cr, cx(SPAWN_X), fy(F - 1) - rh * 0.55, cw * 0.55, col)
        # cones
        for c in g.cones:
            y = fy(c.floor) - (c.rung / CLIMB) * rh
            self.draw_cone(cr, cx(c.x), y - cw * 0.28, cw * 0.28, col)
        # player
        p = g.player
        y = fy(p.floor) - (p.rung / CLIMB) * rh
        if p.air:
            prog = (JUMP - p.air) / JUMP
            y -= math.sin(math.pi * prog) * rh * 0.45
        dying = g.state == "dying"
        self.draw_hero(cr, cx(p.x), y, cw * 0.42, p.facing, col, dying, p.shield)
        # overlays
        text = None
        if self.paused:
            text = "Paused - press P"
        elif g.state == "ready":
            text = "Press Space to start"
        elif g.state == "won":
            text = "Golden Acorn!"
        if text:
            cr.set_source_rgba(0, 0, 0, 0.55)
            cr.rectangle(0, h / 2 - 50, w, 100)
            cr.fill()
            cr.set_source_rgb(1, 1, 1)
            cr.select_font_face("Sans", 0, 1)
            cr.set_font_size(40 if self.settings["large"] else 32)
            ext = cr.text_extents(text)
            cr.move_to(w / 2 - ext.width / 2 - ext.x_bearing, h / 2 - ext.height / 2 - ext.y_bearing)
            cr.show_text(text)
            cr.new_path()

    @staticmethod
    def draw_cone(cr, x, y, r, col):
        cr.save()
        cr.translate(x, y)
        cr.scale(r * 0.8, r)
        cr.new_path()
        cr.arc(0, 0, 1, 0, 2 * math.pi)
        cr.restore()
        cr.set_source_rgb(*col["cone"])
        cr.fill()
        cr.set_source_rgb(*col["cone2"])
        cr.set_line_width(max(1, r * 0.12))
        for k in (-0.4, 0.1, 0.6):
            cr.move_to(x - r * 0.6, y + k * r)
            cr.line_to(x, y + (k - 0.35) * r)
            cr.line_to(x + r * 0.6, y + k * r)
        cr.stroke()

    @staticmethod
    def draw_leaf(cr, x, y, r, rgb):
        cr.set_source_rgb(*rgb)
        cr.new_path()
        cr.move_to(x - r, y)
        cr.curve_to(x - r * 0.3, y - r, x + r * 0.5, y - r * 0.8, x + r, y)
        cr.curve_to(x + r * 0.5, y + r * 0.8, x - r * 0.3, y + r, x - r, y)
        cr.fill()

    @staticmethod
    def draw_acorn(cr, x, y, r, col):
        cr.set_source_rgb(*col["gold"])
        cr.save()
        cr.translate(x, y + r * 0.2)
        cr.scale(r * 0.75, r)
        cr.new_path()
        cr.arc(0, 0, 1, 0, 2 * math.pi)
        cr.restore()
        cr.fill()
        cr.set_source_rgb(*[v * 0.6 for v in col["gold"]])
        cr.new_path()
        cr.arc(x, y - r * 0.45, r * 0.8, math.pi, 2 * math.pi)
        cr.close_path()
        cr.fill()
        cr.rectangle(x - r * 0.08, y - r * 1.5, r * 0.16, r * 0.3)
        cr.fill()

    @staticmethod
    def draw_crow(cr, x, y, r, col):
        cr.set_source_rgb(*col["crow"])
        cr.save()
        cr.translate(x, y)
        cr.scale(r, r * 0.7)
        cr.new_path()
        cr.arc(0, 0, 1, 0, 2 * math.pi)
        cr.restore()
        cr.fill()
        cr.new_path()
        cr.arc(x - r * 0.8, y - r * 0.6, r * 0.45, 0, 2 * math.pi)
        cr.fill()
        cr.move_to(x + r * 0.7, y - r * 0.1)
        cr.line_to(x + r * 1.5, y - r * 0.5)
        cr.line_to(x + r * 1.2, y + r * 0.2)
        cr.fill()
        cr.set_source_rgb(1.0, 0.75, 0.1)
        cr.move_to(x - r * 1.2, y - r * 0.7)
        cr.line_to(x - r * 1.7, y - r * 0.5)
        cr.line_to(x - r * 1.2, y - r * 0.45)
        cr.fill()
        cr.set_source_rgb(1, 1, 1)
        cr.new_path()
        cr.arc(x - r * 0.9, y - r * 0.7, r * 0.1, 0, 2 * math.pi)
        cr.fill()

    @staticmethod
    def draw_hero(cr, x, y, r, facing, col, dying, shield):
        body = (0.6, 0.6, 0.6) if dying else col["hero"]
        # tail
        cr.set_source_rgb(*body)
        cr.set_line_width(r * 0.45)
        cr.set_line_cap(1)
        cr.new_path()
        tx = x - facing * r * 0.7
        cr.move_to(tx, y - r * 0.4)
        cr.curve_to(tx - facing * r * 0.9, y - r * 0.7, tx - facing * r * 0.6, y - r * 2.0,
                    tx + facing * r * 0.1, y - r * 1.6)
        cr.stroke()
        # body
        cr.save()
        cr.translate(x, y - r * 0.65)
        cr.scale(r * 0.6, r * 0.65)
        cr.new_path()
        cr.arc(0, 0, 1, 0, 2 * math.pi)
        cr.restore()
        cr.fill()
        cr.set_source_rgb(*col["hero2"])
        cr.save()
        cr.translate(x + facing * r * 0.15, y - r * 0.55)
        cr.scale(r * 0.3, r * 0.4)
        cr.new_path()
        cr.arc(0, 0, 1, 0, 2 * math.pi)
        cr.restore()
        cr.fill()
        # head and ear
        hx, hy = x + facing * r * 0.45, y - r * 1.4
        cr.set_source_rgb(*body)
        cr.new_path()
        cr.arc(hx, hy, r * 0.42, 0, 2 * math.pi)
        cr.fill()
        cr.move_to(hx - facing * r * 0.1, hy - r * 0.3)
        cr.line_to(hx - facing * r * 0.25, hy - r * 0.75)
        cr.line_to(hx + facing * r * 0.15, hy - r * 0.35)
        cr.fill()
        cr.set_source_rgb(0, 0, 0)
        cr.new_path()
        cr.arc(hx + facing * r * 0.18, hy - r * 0.05, r * 0.08, 0, 2 * math.pi)
        cr.fill()
        if shield:
            cr.set_source_rgb(*col["leaf"])
            cr.set_line_width(max(2, r * 0.12))
            cr.new_path()
            cr.arc(x, y - r * 0.9, r * 1.35, 0, 2 * math.pi)
            cr.stroke()


def main():
    if "--version" in sys.argv:
        print(f"{APP_NAME} {VERSION}")
        return
    GLib.set_prgname(APP_ID)
    GLib.set_application_name(APP_NAME)
    TreetopScramble()
    Gtk.main()


if __name__ == "__main__":
    main()
