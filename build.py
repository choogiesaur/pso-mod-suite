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
}


# --------------------------------------------------------------------------- #
# config / small helpers
# --------------------------------------------------------------------------- #
def load_config() -> dict:
    cfg = dict(DEFAULTS)
    if CONFIG_PATH.exists():
        cfg.update(json.loads(CONFIG_PATH.read_text(encoding="utf-8")))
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
    subprocess.run(cmd, cwd=work, check=True)

    dol = newest_dol(work)
    if not dol:
        die("build finished but no PsoV3.dol was found under %s" % work)
    out_dir = resolve(ROOT, cfg["out_dir"])
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / "PsoV3.dol"
    shutil.copy2(dol, out)
    say("DOL -> %s (%d bytes)" % (out, out.stat().st_size))
    return out


def newest_dol(work: Path) -> Path | None:
    orig = (work / "orig").resolve()
    best: Path | None = None
    for p in work.rglob("PsoV3.dol"):
        try:
            if orig in p.resolve().parents:
                continue  # skip the untouched disc-extracted original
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
    tmp = out_dir / ("_" + disc.stem + ".dolswap" + disc.suffix)
    final = out_dir / (disc.stem + ".mod" + disc.suffix)

    say("copying disc -> %s" % tmp)
    shutil.copy2(disc, tmp)

    # 1) write the new boot DOL in place (PsoV3.dol is the disc's boot DOL)
    img = gcrpy.GameCubeImage(str(tmp))
    dol_off = img.dol_offset
    fst_off = getattr(img, "fst_offset", None)
    if fst_off is None:
        with open(tmp, "rb") as f:
            f.seek(0x424)
            fst_off = int.from_bytes(f.read(4), "big")
    # the DOL's on-disc slot runs until the next structure after it
    boundaries = [b for b in (fst_off,) if b > dol_off]
    for e in img.files():
        off = getattr(e, "offset", None)
        if isinstance(off, int) and off > dol_off:
            boundaries.append(off)
    slot = (min(boundaries) - dol_off) if boundaries else None
    new = dol.read_bytes()
    if slot is not None and len(new) > slot:
        die("new DOL is %d bytes but only %d fit before the next disc structure; "
            "an in-place swap isn't possible. Shrink the change or rebuild the disc "
            "with a DOL-aware tool." % (len(new), slot))
    say("writing new DOL in place at 0x%X (%d bytes)" % (dol_off, len(new)))
    with open(tmp, "r+b") as f:
        f.seek(dol_off)
        f.write(new)
        if slot:                       # pad the rest of the old DOL slot
            f.write(b"\x00" * (slot - len(new)))

    # 2) overlay custom assets onto matching vanilla files, then repack
    assets = collect_assets(ROOT / "assets")
    img = gcrpy.GameCubeImage(str(tmp))   # reopen (now carries the new DOL)
    by_path = {}
    for e in img.files():
        p = getattr(e, "path", None) or getattr(e, "name", None)
        if p:
            by_path[str(p).replace("\\", "/").lstrip("/")] = e
    replacements = {}
    missing = []
    for disc_path, local in sorted(assets.items()):
        e = by_path.get(disc_path) or by_path.get(disc_path.lower())
        if e is None:
            missing.append(disc_path)
            continue
        replacements[e.index] = local.read_bytes()
        say("  asset: %s (%d bytes)" % (disc_path, local.stat().st_size))
    if missing:
        say("WARNING: %d asset(s) have no matching vanilla file and were skipped:"
            % len(missing))
        for m in missing:
            say("    - " + m)

    if replacements:
        say("repacking disc with %d replaced file(s)" % len(replacements))
        img.repack(str(final), replacements=replacements)
        tmp.unlink(missing_ok=True)
    else:
        say("no asset replacements; using the DOL-swapped image as the output")
        if final.exists():
            final.unlink()
        tmp.rename(final)
    say("ISO -> %s (%d bytes)" % (final, final.stat().st_size))
    return final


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
