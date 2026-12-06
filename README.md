# Treetop Scramble

An accessible climbing platform game for Linux (NixOS), written in Python with GTK 3.

Grackle the crow has stolen the Golden Acorn and flown to the top of a giant tree.
Help **Hazel the squirrel** climb the vine ladders, jump over the rolling pinecones
Grackle throws, leap the gaps in the branches and win the acorn back.

Made for **blind and sighted players** alike: the whole game can be played by ear.

## Features

- 4 trees, each with its own twist: Old Oak, Whispering Pine (gaps), Windy Willow
  (gusts of wind) and Storm Top (thunder and fast pinecones). Then go round again, faster.
- Pinecones roll along the branches, fall off the ends and tumble down ladders
- Seeds to collect, a leaf shield that blocks one pinecone, a bonus timer, extra life at 10,000
- Easy, Normal and Hard, and four game speeds from Very slow to Fast
- **Over 90 stereo sound effects**: footsteps, jumps, landings, ladder rungs, crow caws,
  pinecone thuds and rattles, warning beeps, wind, thunder, fanfares and more

## Playing by sound

- **Warning beeps** come from the side a pinecone is rolling in from, and get louder and higher as it nears
- A **"jump now" double blip** tells you the right moment to jump
- **Footsteps** move between the speakers as you walk, and get higher on higher branches
- Rising notes mean a **ladder up**, falling notes a **ladder down**, a whoosh means a **gap ahead**
- A soft **ladder beacon** pings from the side of the nearest ladder up (B turns it on or off)
- Spoken messages with a built-in voice (espeak-ng); everything is also shown as text
- Ask any time: **F** where am I, **L** ladders, **H** hazards, **S** score, **.** repeat
- **Auto-jump helper** (J) jumps over pinecones for you
- Large text (F7), high contrast (F8), voice speed (F5/F6). Press F1 in the game for the full help.

## Keys

Arrows walk and climb, Space jumps (hold Left or Right to jump forward 2 steps),
P or Escape pauses.

## Build and run (NixOS)

```sh
nix-build                 # builds into ./result
./result/bin/treetop-scramble
```

Rules test (validates every tree, then plays 800 computer games):
`nix-shell --run "python3 test_logic.py"`.

## License

Copyright (C) 2026 carol. Licensed under the GNU Affero General Public License,
version 3 or later (AGPL-3.0). See [LICENSE](LICENSE).

## Voices

The desktop app can speak with any English voice in Speech Dispatcher (such as OpenEVV and RHVoice) or
with classic eSpeak. Choose one in the "Voice for all my apps" list. Your choice works in all the apps.

## Android

The Android app is in `mobile/`. Build it with `cd mobile/android && nix-shell sdk.nix --run ./build.sh`.
Keep `mobile/android/release.keystore` and its password file safe. They are not in git, and updates must be signed with the same key.
