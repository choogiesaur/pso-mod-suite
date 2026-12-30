#!/usr/bin/env python3
"""PSO mod suite — build orchestrator.

Composes an overlay build tree from a dropped-in decompilation plus this repo's
`overrides/`, builds the game executable (PsoV3.dol), and optionally rebuilds a
disc image with the new DOL and this repo's custom `assets/` overlaid on top of
the vanilla files.

    python build.py            # build the DOL only
    python build.py --iso      # build the DOL, then the .iso
    python build.py --iso --no-dol   # rebuild the .iso from the last DOL
    python build.py --clean    # discard the work tree, then build

Settings live in modsuite.json (see README.md). Nothing here is specific to a
single machine; paths come from that file.
"""
from __future__ import annotations
import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
CONFIG_PATH = ROOT / "modsuite.json"
LOCAL_CONFIG_PATH = ROOT / "modsuite.local.json"  # git-ignored per-machine overrides

DEFAULTS = {
    "game_id": "GPOE8P",
    "decomp_dir": "decomp",                 # dropped-in decomp (or e.g. "../pso-decomp")
    "disc_image": "",                       # your own dump: .iso/.gcm/.rvz/.wia/.gcz/.ciso
    "pso_utils_dir": "../pso-utils",        # for the .iso step (gcrpy)
    "work_dir": "work",                     # composed build tree (generated)
    "out_dir": "dist",                      # build outputs
    # directories mirrored decomp -> work (deletes in these track the decomp);
    # everything else in work (build/, orig/, generated ninja files) is left alone.
    "sync_dirs": ["src", "include", "libs", "middleware", "config", "tools"],
    "configure_args": [],                   # extra args for the decomp's configure.py
    # --- disc image step ---
    "dol_name": "PsoV3.dol",                # the game executable's name in the FST
    "movie_rel_name": "movie.rel",          # run-time code module linked against the DOL
    "patch_movie_rel": True,                # remap movie.rel's DOL relocations to the new DOL
    "symbols_path": "",                     # old DOL symbols.txt (default: decomp config)
    "pad_disc": False,                      # pad the output to the full 1.4 GB disc size
}


# --------------------------------------------------------------------------- #
# config / small helpers
# --------------------------------------------------------------------------- #
def load_config() -> dict:
    cfg = dict(DEFAULTS)
    if CONFIG_PATH.exists():
        cfg.update(json.loads(CONFIG_PATH.read_text(encoding="utf-8")))
    # modsuite.local.json (git-ignored) overrides the committed config, so
    # machine-specific paths like disc_image stay out of git.
    if LOCAL_CONFIG_PATH.exists():
        cfg.update(json.loads(LOCAL_CONFIG_PATH.read_text(encoding="utf-8")))
    return cfg


def resolve(base: Path, p: str) -> Path:
    q = Path(p)
    return q if q.is_absolute() else (base / q)


def die(msg: str) -> "NoReturn":
    print("error: " + msg, file=sys.stderr)
    sys.exit(1)


def say(msg: str) -> None:
    print("[build] " + msg, flush=True)


def newer_or_different(src: Path, dst: Path) -> bool:
    if not dst.exists():
        return True
    a, b = src.stat(), dst.stat()
    return a.st_size != b.st_size or int(a.st_mtime) > int(b.st_mtime)


# --------------------------------------------------------------------------- #
# overlay: mirror decomp -> work, then apply overrides
# --------------------------------------------------------------------------- #
def mirror_dir(src: Path, dst: Path) -> tuple[int, int]:
    """Make dst a copy of src: copy new/changed files, delete extraneous ones."""
    copied = deleted = 0
    dst.mkdir(parents=True, exist_ok=True)
    keep: set[Path] = set()
    for root, _dirs, files in os.walk(src):
        rel = Path(root).relative_to(src)
        (dst / rel).mkdir(parents=True, exist_ok=True)
        for name in files:
            s = Path(root) / name
            d = dst / rel / name
            keep.add(d)
            if newer_or_different(s, d):
                shutil.copy2(s, d)
                copied += 1
    # remove files in dst that no longer exist in src
    for root, _dirs, files in os.walk(dst):
        for name in files:
            d = Path(root) / name
            if d not in keep:
                d.unlink()
                deleted += 1
    # prune now-empty directories
    for root, dirs, files in os.walk(dst, topdown=False):
        p = Path(root)
        if p != dst and not any(p.iterdir()):
            p.rmdir()
    return copied, deleted


def apply_overrides(overrides: Path, work: Path) -> int:
    if not overrides.exists():
        return 0
    n = 0
    for root, _dirs, files in os.walk(overrides):
        rel = Path(root).relative_to(overrides)
        for name in files:
            if name in (".gitkeep", "README.md") and rel == Path("."):
                continue
            s = Path(root) / name
            d = work / rel / name
            d.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(s, d)
            n += 1
    return n


def compose(cfg: dict) -> Path:
    decomp = resolve(ROOT, cfg["decomp_dir"])
    if not (decomp / "configure.py").exists():
        die("decomp not found at %s (no configure.py). Drop the decomp there or "
            "set decomp_dir in modsuite.json." % decomp)
    work = resolve(ROOT, cfg["work_dir"])
    overrides = ROOT / "overrides"

    say("syncing decomp -> work (%s)" % work)
    total_c = total_d = 0
    # top-level source files the build needs (e.g. configure.py) + the sync dirs
    for name in sorted(os.listdir(decomp)):
        s = decomp / name
        if s.is_file() and s.suffix == ".py":
            d = work / name
            d.parent.mkdir(parents=True, exist_ok=True)
            if newer_or_different(s, d):
                shutil.copy2(s, d)
                total_c += 1
    for rel in cfg["sync_dirs"]:
        s = decomp / rel
        if s.is_dir():
            c, dd = mirror_dir(s, work / rel)
            total_c += c
            total_d += dd
    say("  %d file(s) copied, %d removed" % (total_c, total_d))

    n = apply_overrides(overrides, work)
    say("applied %d override file(s)" % n)
    return work


# --------------------------------------------------------------------------- #
# disc staging + DOL build
# --------------------------------------------------------------------------- #
def stage_disc(cfg: dict, work: Path) -> None:
    disc = cfg.get("disc_image") or ""
    if not disc:
        die("disc_image is not set in modsuite.json (the decomp build needs your "
            "own disc dump to supply undecompiled code).")
    disc = resolve(ROOT, disc)
    if not disc.exists():
        die("disc_image not found: %s" % disc)
    dest_dir = work / "orig" / cfg["game_id"]
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / disc.name
    if newer_or_different(disc, dest):
        say("staging disc -> %s" % dest)
        shutil.copy2(disc, dest)


def find_ninja() -> str:
    exe = shutil.which("ninja") or shutil.which("ninja.exe")
    if not exe:
        die("ninja not found on PATH. Install Ninja (https://ninja-build.org/).")
    return exe


def build_dol(cfg: dict, work: Path, jobs: int | None, reconfigure: bool) -> Path:
    stage_disc(cfg, work)
    if reconfigure or not (work / "build.ninja").exists():
        say("running configure.py")
        subprocess.run([sys.executable, "configure.py"] + list(cfg["configure_args"]),
                       cwd=work, check=True)
    say("running ninja")
    cmd = [find_ninja()]
    if jobs:
        cmd += ["-j", str(jobs)]
    # Build the DOL target explicitly, not ninja's default target. The default
    # also runs the retail SHA-1 CHECK, which always fails for a gameplay mod and
    # would abort the build before the DOL is produced. Real compile/link errors
    # still fail this target, so they are not masked.
    cmd += ["build/%s/psov3.dol" % cfg["game_id"]]
    subprocess.run(cmd, cwd=work, check=True)

    # decomp-toolkit emits the executable lowercase (psov3.dol); the disc's FST
    # entry is PsoV3.dol, which is the name we copy to in dist/.
    dol = locate_build_output(work, cfg, "psov3.dol")
    if not dol:
        die("build finished but no psov3.dol was found under %s" % work)
    out_dir = resolve(ROOT, cfg["out_dir"])
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / "PsoV3.dol"
    shutil.copy2(dol, out)
    say("DOL -> %s (%d bytes)" % (out, out.stat().st_size))

    # Keep the matching ELF next to the DOL: the ISO step reads its symbol table
    # to remap movie.rel's relocations onto this exact build. Take it from the
    # same directory as the DOL so the two are always from one build.
    elf = dol.parent / "psov3.elf"
    if not elf.exists():
        elf = locate_build_output(work, cfg, "psov3.elf")
    if elf and elf.exists():
        shutil.copy2(elf, out_dir / "psov3.elf")
        say("ELF -> %s" % (out_dir / "psov3.elf"))
    else:
        say("WARNING: no psov3.elf found under %s; the --iso step cannot patch "
            "movie.rel without it." % work)
    return out


def locate_build_output(work: Path, cfg: dict, filename: str) -> Path | None:
    """Find a build artifact. Prefer the decomp's deterministic output path
    (work/build/<game_id>/<filename>); fall back to the newest match elsewhere."""
    known = work / "build" / cfg["game_id"] / filename
    if known.exists():
        return known
    return newest_matching(work, filename)


def newest_matching(work: Path, filename: str) -> Path | None:
    orig = (work / "orig").resolve()
    best: Path | None = None
    for p in work.rglob(filename):
        try:
            if orig in p.resolve().parents:
                continue  # skip anything under the untouched disc-extracted tree
        except OSError:
            continue
        if best is None or p.stat().st_mtime > best.stat().st_mtime:
            best = p
    return best


# --------------------------------------------------------------------------- #
# ISO build (new DOL + asset overlay) via pso-utils/gcrpy
# --------------------------------------------------------------------------- #
def load_gcrpy(cfg: dict):
    pu = resolve(ROOT, cfg["pso_utils_dir"])
    gcrpy_dir = pu / "gcrpy"
    if not (gcrpy_dir / "gcrpy.py").exists():
        die("gcrpy not found at %s (needed for --iso). Set pso_utils_dir in "
            "modsuite.json to your pso-utils checkout." % gcrpy_dir)
    sys.path.insert(0, str(gcrpy_dir))
    import gcrpy  # type: ignore
    return gcrpy


def load_insert_dol(cfg: dict):
    """Load pso-utils/gcrpy/pso_insert_dol, the DOL-insert + movie.rel patcher."""
    pu = resolve(ROOT, cfg["pso_utils_dir"])
    gcrpy_dir = pu / "gcrpy"
    if not (gcrpy_dir / "pso_insert_dol.py").exists():
        die("pso_insert_dol.py not found at %s (needed for --iso). Update your "
            "pso-utils checkout." % gcrpy_dir)
    sys.path.insert(0, str(gcrpy_dir))
    import pso_insert_dol  # type: ignore
    return pso_insert_dol


def find_symbols_txt(cfg: dict) -> Path | None:
    """Locate the decomp's symbols.txt (old DOL addresses) for the movie.rel remap."""
    if cfg.get("symbols_path"):
        p = resolve(ROOT, cfg["symbols_path"])
        return p if p.exists() else None
    rel = Path("config") / cfg["game_id"] / "psov3" / "symbols.txt"
    for base in (resolve(ROOT, cfg["work_dir"]), resolve(ROOT, cfg["decomp_dir"])):
        p = base / rel
        if p.exists():
            return p
    return None


def collect_assets(assets: Path) -> dict[str, Path]:
    """Map disc path (as stored in the FST, '/'-joined) -> local file."""
    out: dict[str, Path] = {}
    if not assets.exists():
        return out
    for root, _dirs, files in os.walk(assets):
        rel = Path(root).relative_to(assets)
        for name in files:
            if name in (".gitkeep", "README.md") and rel == Path("."):
                continue
            disc_path = (rel / name).as_posix()
            out[disc_path.lstrip("./")] = Path(root) / name
    return out


def build_iso(cfg: dict, dol: Path) -> Path:
    gcrpy = load_gcrpy(cfg)
    disc = resolve(ROOT, cfg.get("disc_image") or "")
    if not disc.exists():
        die("disc_image not found: %s" % disc)
    if disc.suffix.lower() not in (".iso", ".gcm"):
        die("the .iso step needs an .iso/.gcm source (got %s). Convert your RVZ/WIA "
            "to ISO first (Dolphin: right-click > Convert File)." % disc.suffix)

    out_dir = resolve(ROOT, cfg["out_dir"])
    out_dir.mkdir(parents=True, exist_ok=True)
    final = out_dir / (disc.stem + ".mod" + disc.suffix)

    # PsoV3.dol is an ordinary file in the disc's file system (the disc's boot
    # DOL is only the small loader, sys/main.dol), so the new executable, the
    # patched movie.rel and the asset overlay all go in through one repack.
    img = gcrpy.GameCubeImage(str(disc))
    say("disc: %s [%s], %d files" % (img.title, img.game_code, len(img.files())))

    # FST index -> source: a path (str) or the file's bytes (gcrpy.repack takes either).
    replacements: dict[int, object] = {}

    # 1) the game executable
    dol_name = cfg["dol_name"]
    dol_entry = find_entry_by_name(img, dol_name)
    if dol_entry is None:
        die("%s not found in the disc's file system." % dol_name)
    replacements[dol_entry.index] = str(dol)
    say("  %s: %s -> %s" % (dol_name, gcrpy.human_size(dol_entry.size),
                            gcrpy.human_size(dol.stat().st_size)))

    # 2) movie.rel: remap its DOL relocations onto the new DOL, or the title
    #    movies black-screen and freeze.
    if cfg.get("patch_movie_rel", True):
        patch_movie_rel_into(cfg, img, dol, replacements)

    # 3) custom assets overlaid onto matching vanilla files
    assets = collect_assets(ROOT / "assets")
    by_path = {}
    for e in img.files():
        p = getattr(e, "path", None) or getattr(e, "name", None)
        if p:
            by_path[str(p).replace("\\", "/").lstrip("/")] = e
    missing = []
    for disc_path, local in sorted(assets.items()):
        e = by_path.get(disc_path) or by_path.get(disc_path.lower())
        if e is None:
            missing.append(disc_path)
            continue
        replacements[e.index] = str(local)
        say("  asset: %s (%d bytes)" % (disc_path, local.stat().st_size))
    if missing:
        say("WARNING: %d asset(s) have no matching vanilla file and were skipped:"
            % len(missing))
        for m in missing:
            say("    - " + m)

    say("repacking disc with %d replaced file(s) -> %s"
        % (len(replacements), final))
    img.repack(str(final), replacements=replacements,
               pad_to_disc=bool(cfg.get("pad_disc", False)))
    say("ISO -> %s (%d bytes)" % (final, final.stat().st_size))
    return final


def find_entry_by_name(img, name: str):
    low = name.lower()
    for e in img.files():
        if e.name.lower() == low or str(getattr(e, "path", "")).lower() == low:
            return e
    return None


def patch_movie_rel_into(cfg: dict, img, dol: Path,
                         replacements: dict[int, object]) -> None:
    """Patch movie.rel's DOL relocations for the new DOL and stage the patched
    bytes in `replacements` for the repack."""
    insert = load_insert_dol(cfg)
    out_dir = resolve(ROOT, cfg["out_dir"])

    movie_entry = find_entry_by_name(img, cfg["movie_rel_name"])
    if movie_entry is None:
        die("%s not found in the disc (set patch_movie_rel=false if this disc has "
            "no movie module)." % cfg["movie_rel_name"])

    symbols = find_symbols_txt(cfg)
    if symbols is None:
        die("symbols.txt not found for the movie.rel patch. Set symbols_path in "
            "modsuite.json, or ensure the decomp's config/%s/psov3/symbols.txt "
            "exists." % cfg["game_id"])
    elf = out_dir / "psov3.elf"
    if not elf.exists():
        die("%s not found; it is written beside the DOL during a full build. Run a "
            "build without --no-dol once so the movie.rel patch can read this "
            "build's symbol addresses." % elf)

    say("patching %s relocations for the new DOL" % cfg["movie_rel_name"])
    old = insert.load_old_symbols(str(symbols))
    new = insert.load_new_symbols_from_elf(str(elf))
    remap = insert.AddressRemapper(old, new)

    # Read the module straight out of the disc image.
    with open(img.path, "rb") as f:
        f.seek(movie_entry.offset)
        rel = bytearray(f.read(movie_entry.size))
    stats = insert.patch_movie_rel(rel, remap)
    say("  %d relocation(s) remapped, %d unchanged%s"
        % (stats["changed"], stats["unchanged"],
           (", %d outside any known symbol" % stats["uncovered"])
           if stats["uncovered"] else ""))

    # Hand the patched module to the repack as in-memory bytes (no temp file).
    replacements[movie_entry.index] = bytes(rel)


# --------------------------------------------------------------------------- #
# main
# --------------------------------------------------------------------------- #
def main() -> None:
    ap = argparse.ArgumentParser(description="PSO mod suite build orchestrator")
    ap.add_argument("--iso", action="store_true", help="also rebuild the disc image")
    ap.add_argument("--no-dol", action="store_true",
                    help="skip the DOL build (use the last dist/PsoV3.dol; implies --iso)")
    ap.add_argument("--clean", action="store_true", help="delete the work tree first")
    ap.add_argument("--configure", action="store_true",
                    help="force the decomp's configure.py to run")
    ap.add_argument("-j", "--jobs", type=int, default=None, help="ninja parallelism")
    args = ap.parse_args()

    cfg = load_config()
    t0 = time.time()

    if args.clean:
        work = resolve(ROOT, cfg["work_dir"])
        if work.exists():
            say("removing %s" % work)
            shutil.rmtree(work)

    if args.no_dol:
        args.iso = True
        dol = resolve(ROOT, cfg["out_dir"]) / "PsoV3.dol"
        if not dol.exists():
            die("--no-dol given but %s does not exist; build the DOL once first." % dol)
    else:
        work = compose(cfg)
        dol = build_dol(cfg, work, args.jobs, args.configure)

    if args.iso:
        build_iso(cfg, dol)

    say("done in %.1fs" % (time.time() - t0))


if __name__ == "__main__":
    main()
