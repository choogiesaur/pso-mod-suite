# pso-mod-suite

A small build harness for modding **Phantasy Star Online Episode I & II Plus**
(GameCube, `GPOE8P`). It layers your own changes on top of a decompilation without
touching the decomp, builds the game executable (`PsoV3.dol`), and can rebuild a
disc image with your custom assets dropped in over the vanilla files.

One command rebuilds whatever you changed — a source edit for the DOL, a new asset,
or both.

```
python build.py            # build the DOL
python build.py --iso      # build the DOL, then a modded .iso
```

## What goes where

```
pso-mod-suite/
  build.py            the orchestrator
  modsuite.json       paths and options (edit this first)
  overrides/          your modified decomp files, mirroring decomp paths
  assets/             custom disc files, mirroring their path inside the disc
  decomp/             <- you drop the decomp here (git-ignored)
  work/               generated composed build tree (git-ignored)
  dist/               build outputs: PsoV3.dol, <disc>.mod.iso (git-ignored)
  docs/WORKFLOW.md    day-to-day usage
```

Only `build.py`, `modsuite.json`, `overrides/`, `assets/` and the docs are part of
this repo. The decomp, the work tree, build outputs and any disc image are
git-ignored — game data never lives here.

## Setup

1. **Drop in the decomp.** Put the decompilation in `decomp/` (so `decomp/configure.py`
   exists), or set `decomp_dir` in `modsuite.json` to an existing checkout, e.g.
   `"../pso-decomp"`.

2. **Install the decomp's build dependencies** (see its own README): **Python 3.10+**
   and **[Ninja](https://ninja-build.org/)** on your `PATH`. On Linux/macOS the
   CodeWarrior compilers run under `wibo`/Wine; the first build downloads the
   compilers, decomp-toolkit and binutils automatically.

3. **Point at your disc.** Set `disc_image` in `modsuite.json` to your own dump of
   the disc (`.iso`/`.gcm`/`.rvz`/`.wia`/`.gcz`/`.ciso`). The DOL build needs it to
   supply the parts of the game that aren't decompiled yet. **You must own the game;
   no game data is included or committed here.**

4. **For `--iso`:** set `pso_utils_dir` to your [`pso-utils`](https://github.com/choogiesaur/pso-utils)
   checkout (default `../pso-utils`). The ISO step uses its `gcrpy`. The ISO step
   needs an `.iso`/`.gcm` source specifically; convert an RVZ/WIA to ISO first
   (Dolphin → right-click → Convert File → ISO).

## modsuite.json

| key | meaning |
|---|---|
| `game_id` | disc/game id (`GPOE8P`). |
| `decomp_dir` | where the decomp lives (default `decomp`). |
| `disc_image` | your disc dump; required to build the DOL. |
| `pso_utils_dir` | `pso-utils` checkout, for `--iso` (default `../pso-utils`). |
| `work_dir` | composed build tree (default `work`). |
| `out_dir` | outputs (default `dist`). |
| `sync_dirs` | decomp folders mirrored into `work` (deletions tracked). |
| `configure_args` | extra args passed to the decomp's `configure.py`. |

Keep machine-specific paths out of git by putting them in `modsuite.local.json`
(git-ignored) — it's not auto-loaded, but you can copy it over `modsuite.json`, or
just edit `modsuite.json` locally.

## How the overlay works

`build.py` keeps `work/` in sync with the decomp (copies changed files, deletes ones
removed upstream) and then copies everything in `overrides/` on top. So:

- The decomp folder is **never modified** — it's a clean reference you can update
  (git pull) any time.
- `overrides/foo/bar.cpp` **replaces** `decomp/foo/bar.cpp` for the build. Mirror the
  decomp's own paths, e.g. `overrides/src/pso/quest/QuestOpcodeHandlers.cpp`.
- **Delete an override** and the next build reverts that file to the decomp's version
  automatically (no stale state).
- Compiler downloads and Ninja's cache live in `work/` and persist between builds, so
  only your changes recompile.

## The ISO step

With `--iso`, after the DOL is built the suite:

1. copies your disc image to `dist/`,
2. writes the new `PsoV3.dol` over the disc's boot DOL in place (this works as long as
   the new DOL fits the original DOL's slot on the disc — our typical code mods do;
   the build stops with a clear message if it doesn't),
3. repacks the disc with every file in `assets/` overlaid onto the matching vanilla
   file (matched by its path inside the disc), via `pso-utils/gcrpy`.

`assets/` can only **overwrite existing** disc files (it can't add brand-new ones);
an asset with no vanilla counterpart is reported and skipped.

See `docs/WORKFLOW.md` for the everyday loop, and `overrides/README.md` /
`assets/README.md` for the path conventions.
