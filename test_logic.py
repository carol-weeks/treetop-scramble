#!/usr/bin/env python3
"""Checks Treetop Scramble's levels and rules by playing many computer games."""
import random
import sys
from collections import deque

import treetop_scramble as t


def check_invariants(g):
    p = g.player
    assert 0 <= p.x < t.W and 0 <= p.floor < g.F, (p.floor, p.x)
    assert 0 <= p.rung < t.CLIMB
    assert 0 <= p.air <= t.JUMP
    if p.rung:
        assert (p.floor, p.x) in g.ladders
    if p.rung == 0 and p.air == 0 and g.state == "play":
        assert (p.floor, p.x) not in g.gaps, "standing on a gap"
    for c in g.cones:
        assert 0 <= c.x < t.W and 0 <= c.floor < g.F and 0 <= c.rung < t.CLIMB
        if c.rung == 0:
            assert (c.floor, c.x) not in g.gaps
        else:
            assert (c.floor, c.x) in g.ladders
    assert len(g.cones) <= t.MAX_CONES
    assert g.score >= 0 and g.bonus >= 0


def plan(g):
    """Breadth-first search from the player to the acorn. Returns the next (floor, x)."""
    p = g.player
    start = (p.floor, p.x)
    goal = (g.F - 1, t.GOAL_X)
    prev = {start: None}
    q = deque([start])
    while q:
        cur = q.popleft()
        if cur == goal:
            break
        f, x = cur
        nxt = []
        for d in (-1, 1):
            if 0 <= x + d < t.W and (f, x + d) not in g.gaps:
                nxt.append((f, x + d))
            elif 0 <= x + 2 * d < t.W and (f, x + 2 * d) not in g.gaps:
                nxt.append((f, x + 2 * d))
        if g.ladder_up(f, x):
            nxt.append((f + 1, x))
        if g.ladder_down(f, x):
            nxt.append((f - 1, x))
        for s in nxt:
            if s not in prev:
                prev[s] = cur
                q.append(s)
    node = goal
    if node not in prev:
        return None
    while prev[node] != start and prev[node] is not None:
        node = prev[node]
    return node


def bot_input(g, mem):
    p = g.player
    for k in ("left", "right", "up", "down"):
        g.release(k)
    if p.air or p.stun:
        return
    if p.rung:
        g.press(mem.get("vert", "up"))
        return
    nxt = plan(g)
    if nxt is None:
        return
    f, x = nxt
    if f > p.floor:
        mem["vert"] = "up"
        g.press("up")
    elif f < p.floor:
        mem["vert"] = "down"
        g.press("down")
    elif abs(x - p.x) == 2:
        g.press("left" if x < p.x else "right")
        g.press("jump")
    else:
        g.press("left" if x < p.x else "right")


def play(seed, mode, max_ticks=6000):
    rng = random.Random(seed)
    diff = list(t.DIFFICULTIES)[seed % 3]
    g = t.Game(diff, start_level=seed % len(t.LEVELS), rng=rng, auto_jump=(mode == "bot"))
    mem = {}
    wins = hops = deaths = 0
    kinds = set()
    for _ in range(max_ticks):
        if g.state == "ready":
            assert g.go()
        if g.state == "won":
            wins += 1
            g.next_level()
            continue
        if g.state == "over":
            break
        if mode == "bot":
            bot_input(g, mem)
        else:
            k = rng.choice(["left", "right", "up", "down", "jump", None, None])
            if k:
                g.press(k)
            if rng.random() < 0.3:
                g.release_all()
        lives_before = g.lives
        evs = g.tick()
        for ev in evs:
            kinds.add(ev[0])
            hops += ev[0] == "hop"
            deaths += ev[0] == "hit"
        assert g.lives <= lives_before + 1
        check_invariants(g)
        # the text helpers must always work
        g.where_text(), g.hazards_text(), g.ladders_text(), g.status_text()
    return wins, hops, deaths, kinds


def main():
    for i, lv in enumerate(t.LEVELS):
        probs = t.validate_level(lv)
        assert not probs, (lv["name"], probs)
    # every sound the game plays must be generated
    names = set(t.Sounds.names(None))
    assert len(names) == len(t.Sounds.names(None))
    src = open(t.__file__).read()
    for n in ["bump", "jump", "land", "hop", "seed", "throw", "noladder", "gust"]:
        assert n in names
    assert "def handle" in src
    total_wins = total_hops = 0
    all_kinds = set()
    games = 400
    for seed in range(games):
        w, h, d, k = play(seed, "bot")
        total_wins += w
        total_hops += h
        all_kinds |= k
    for seed in range(games):
        _, _, _, k = play(10000 + seed, "random", 3000)
        all_kinds |= k
    print(f"{2 * games} games: bot reached the acorn {total_wins} times, "
          f"hopped {total_hops} pinecones")
    print("events seen:", ", ".join(sorted(all_kinds)))
    assert total_wins > games // 2, "the bot should win often with auto-jump"
    for need in ("win", "hop", "hit", "fall", "ladder", "gap", "jumpnow", "warn", "throw",
                 "gust_warn", "thunder", "seed", "shield_get", "drop", "cone_ladder",
                 "respawn", "gameover", "branch", "climb"):
        assert need in all_kinds, f"never saw {need}"
    print("all checks passed")


if __name__ == "__main__":
    sys.exit(main())
