# assets/

Custom disc files that **overwrite the vanilla versions** when you build with `--iso`.
**Mirror the path the file has inside the disc.** The path here under `assets/` is
matched against the disc's file table (FST).

```
assets/
  data/map/<something>.rel        -> overwrites that file inside the disc
  data/<archive>.gsl              -> overwrites that archive
```

To see the exact disc paths, open your disc in `pso-utils/gcrpy` (the GUI lists the
FST), or extract the file tree and copy the layout.

Rules:

- A file here must correspond to an **existing** disc file — this overlay overwrites,
  it does not add new entries. Anything with no match is reported and skipped.
- Put the **final, game-ready** file here (already in the format the game loads). If
  you build archives from raw assets, pack them first with the matching `pso-utils`
  tool (`gsl_util`, `bml_util`) and drop the packed result here.
- The disc's boot executable (`PsoV3.dol`) is handled by the DOL build, not here — do
  not put a DOL in `assets/`.
