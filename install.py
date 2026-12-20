"""Install the skill from a downloaded checkout; no third-party dependencies."""
import argparse
import ast
from datetime import datetime, timezone
import sys
from pathlib import Path
import shutil
import uuid

FILES = ("SKILL.md", "agents/openai.yaml", "references/diagnosis.md",
         "scripts/compact_session.py", "scripts/test_compact_session.py")


def install(source, skills_dir):
    source = Path(source).resolve() / "skills" / "session-compact"
    parent = Path(skills_dir).expanduser().resolve()
    target = parent / "session-compact"
    # Resolve before any writes: never follow a preexisting target symlink.
    if target.is_symlink() or (target.exists() and not target.is_dir()):
        raise ValueError("Installation target must be a normal directory")
    for name in FILES:
        path = source / name
        if not path.is_file() or path.is_symlink() or source not in path.resolve().parents:
            raise ValueError("Missing or unsafe source file: " + name)
        if name.endswith(".py"):
            ast.parse(path.read_text(encoding="utf-8-sig"), filename=name)
    if "name: session-compact" not in (source / "SKILL.md").read_text(encoding="utf-8"):
        raise ValueError("Unexpected skill name")
    parent.mkdir(parents=True, exist_ok=True)
    stage = parent / (".session-compact-stage-" + uuid.uuid4().hex)
    stage.mkdir()
    for name in FILES:
        dest = stage / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source / name, dest)
    backup = None
    if target.exists():
        # Keep old versions outside the skills tree to avoid duplicate discovery.
        backup_root = parent.parent / ".session-compact-backups"
        backup_root.mkdir(exist_ok=True)
        if backup_root.is_symlink():
            raise ValueError("Backup directory must not be a symlink")
        backup = backup_root / (datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid.uuid4().hex[:8])
        target.rename(backup)
    try:
        stage.rename(target)
    except Exception:
        if backup and not target.exists():
            backup.rename(target)
        raise
    return target, backup


def main():
    # Avoid reporting failure after a successful install on limited consoles.
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="backslashreplace")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=Path(__file__).resolve().parent)
    parser.add_argument("--skills-dir", type=Path, default=Path.home() / ".agents" / "skills")
    args = parser.parse_args()
    target, backup = install(args.source, args.skills_dir)
    print("Installed / 已安装: " + str(target))
    if backup:
        print("Previous version backup / 旧版备份: " + str(backup))
    print("Invoke / 调用: $session-compact")
    print("Installation does not modify conversations / 安装不会修改会话。")


if __name__ == "__main__":
    main()
