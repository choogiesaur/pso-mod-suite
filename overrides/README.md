# overrides/

Modified copies of decomp source files. **Mirror the decomp's own layout** — the path
here under `overrides/` is the path the file has in the decomp.

```
overrides/
  src/pso/quest/QuestOpcodeHandlers.cpp     -> replaces decomp/src/pso/quest/QuestOpcodeHandlers.cpp
  include/pso/quest/QuestOpcodeTables.h     -> replaces decomp/include/pso/quest/QuestOpcodeTables.h
  config/GPOE8P/...                          -> replaces that config file
```

Rules:

- Put the **whole file** here, not a patch — the build copies it over the decomp's
  version wholesale.
- Only files under the decomp's `sync_dirs` (see `modsuite.json`: `src`, `include`,
  `libs`, `middleware`, `config`, `tools`) are overlaid. Add a folder there if you
  need to override something outside them.
- Remove a file here and the next build reverts it to the decomp's version.

Keeping full files (rather than diffs) means an override can drift from the decomp if
the decomp changes upstream. After a decomp update, re-diff your overrides against the
new decomp versions so you don't silently revert an upstream fix.

The two files seeded here are the custom full-item quest opcodes
(`item_get_full` / `item_create_full`); see the PSO-resilience quest notes and
`tools/dol-quest-opcodes/` in that repo for what they do.
