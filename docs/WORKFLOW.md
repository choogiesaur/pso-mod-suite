# Workflow

One-time setup is in the top-level `README.md`. This is the everyday loop.

## Changed game code (the DOL)

1. Edit the file **in `overrides/`** (copy it from the decomp first if it isn't there
   yet, keeping its path). Never edit the decomp folder itself.
2. Build:
   ```
   python build.py
   ```
   The result is `dist/PsoV3.dol`. Only your changed units recompile (Ninja cache in
   `work/` persists).

## Added or changed assets

1. Drop the game-ready file in `assets/`, at its disc path (see `assets/README.md`).
2. Build the disc:
   ```
   python build.py --iso
   ```
   The result is `dist/<disc>.mod.iso`, with the new DOL and your assets in place.

## Both at once

```
python build.py --iso
```
builds the DOL and the ISO in one go.

## Just re-pack the ISO (no code change)

If the DOL in `dist/` is already current and you only touched assets:
```
python build.py --no-dol
```
This skips the compile and rebuilds the ISO from `dist/PsoV3.dol`. It reuses
`dist/psov3.elf` (written beside the DOL during a full build) to patch `movie.rel`,
so run a full `python build.py --iso` at least once before relying on `--no-dol`.

## About `movie.rel` (the title movies)

The ISO step rewrites `movie.rel`'s relocations into the DOL so the opening/title
movies keep playing after your DOL changes their addresses — without it the title
screen goes black and freezes. It happens automatically; see the README's "The ISO
step" for details, or set `patch_movie_rel: false` in `modsuite.json` to disable.

## Useful flags

| flag | effect |
|---|---|
| `--iso` | also build the disc image |
| `--no-dol` | skip the compile, reuse `dist/PsoV3.dol` (implies `--iso`) |
| `--clean` | delete `work/` and recompose from scratch (also re-downloads compilers) |
| `--configure` | force the decomp's `configure.py` to re-run |
| `-j N` | Ninja parallelism |

## After updating the decomp

When you pull a newer decomp into `decomp/`, the next build mirrors the changes into
`work/` automatically. Re-check your `overrides/` against the new decomp versions
(they're full-file copies, so an upstream change to an overridden file is masked by
your copy until you merge it).

## Testing

- `dist/PsoV3.dol` runs in Dolphin by replacing the game's DOL, or boots via the usual
  GameCube paths.
- `dist/<disc>.mod.iso` runs in Dolphin or on hardware like any disc image.
- Quest `.qst` edits are a separate tool (`pso-resilience/tools/qstpatch`); this suite
  is for the DOL and disc assets.
