"""Root-only, incremental daily snapshots of PostgreSQL and the media tree."""
import fcntl
import os
import re
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path("/var/backups/novateh")
MEDIA = Path("/var/www/django_shop/media")
RESERVE = 2 * 1024**3


def snapshot():
    if not MEDIA.is_dir() or not (MEDIA / "admin_uploads").is_dir():
        raise RuntimeError("Missing media mount")
    previous = sorted(p for p in ROOT.iterdir() if re.fullmatch(r"\d{8}T\d{6}Z", p.name)
                      and p.is_dir() and not p.is_symlink() and (p / "complete").is_file())
    target = ROOT / datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    staging = ROOT / ".incomplete"
    if staging.exists():
        shutil.rmtree(staging)
    staging.mkdir()
    if shutil.disk_usage(ROOT).free < RESERVE:
        raise RuntimeError("Insufficient disk space")
    dump = staging / "shop.dump"
    with dump.open("xb") as out:
        subprocess.run(["runuser", "-u", "postgres", "--", "pg_dump", "-Fc", "django_shop"],
                       stdout=out, check=True, cwd="/")
    subprocess.run(["pg_restore", "-f", "/dev/null", str(dump)], check=True)
    count = 0
    for folder, dirs, names in os.walk(MEDIA, onerror=fail):
        source = Path(folder)
        relative = source.relative_to(MEDIA)
        dest = staging / "media" / relative
        dest.mkdir()
        if any((source / entry).is_symlink() for entry in dirs + names):
            raise RuntimeError("Unexpected symlink in media")
        for name in names:
            src = source / name
            stat = src.stat()
            old = previous[-1] / "media" / relative / name if previous else None
            # Hard links are only between snapshots, never to the live tree.
            if old and old.is_file() and signature(old.stat()) == signature(stat):
                os.link(old, dest / name)
            else:
                if shutil.disk_usage(ROOT).free < RESERVE + stat.st_size:
                    raise RuntimeError("Insufficient disk space")
                shutil.copy2(src, dest / name)
                if signature(src.stat()) != signature(stat) or signature((dest / name).stat()) != signature(stat):
                    raise RuntimeError("Media changed during backup")
            count += 1
    if not count:
        raise RuntimeError("Empty media tree")
    (staging / "complete").write_text(f"{count} files\n")
    staging.rename(target)
    for expired in previous[:-6]:
        shutil.rmtree(expired)
    print(target.name, count, "files")


def fail(error):
    raise error


def signature(stat):
    return stat.st_size, stat.st_mtime_ns


if __name__ == "__main__":
    os.umask(0o077)
    ROOT.mkdir(mode=0o700, exist_ok=True)
    with (ROOT / ".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        snapshot()
