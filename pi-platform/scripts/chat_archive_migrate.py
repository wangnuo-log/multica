"""Copy one stopped, private legacy archive to a fresh staging directory.

Run with the worker environment and pass the new directory as the argument.
Never change or replace the source. Switch mounts only after verification.
"""
import json
import os
from pathlib import Path
import shutil
import stat
import sys
from uuid import UUID

from chat_archive import digest, folder, index_key, read_index, verify_path, write_index
from chat_archive_sync import SESSIONS, locate


def copy_verified(src, dst):
    if dst.exists() or dst.is_symlink():
        raise FileExistsError('destination occupied')
    info = src.lstat()
    if stat.S_ISDIR(info.st_mode):
        dst.mkdir(mode=0o700)
        for entry in src.iterdir():
            copy_verified(entry, dst / entry.name)
    elif stat.S_ISREG(info.st_mode) and info.st_nlink == 1:
        with src.open('rb') as source, dst.open('xb') as output:
            sha = digest(source, output)
        with dst.open('rb') as saved:
            if digest(saved) != sha:
                raise ValueError('copy verification failed')
        shutil.copystat(src, dst)
    else:
        raise ValueError('unexpected file type')


def migrate(source, target, workspace, rows):
    if source.resolve() in target.resolve().parents:
        raise ValueError('staging must be outside source')
    target.mkdir(mode=0o700)
    keys = {entry.name for entry in source.glob('.chat-*')}
    moved = set()
    parents = {}
    names = set()
    with folder(source) as old, folder(target) as new:
        for row in sorted(rows, key=lambda r: (r[2], r[0])):
            sid, uid = row[:2]
            key = index_key(workspace, uid, sid)
            if key not in keys:
                continue
            idx = read_index(old, key)
            if not idx:
                continue
            user, session = idx.pop('path')
            if not user.endswith('-' + str(uid)) or not session.endswith('-' + str(sid)):
                raise ValueError('legacy identity mismatch')
            with folder(old, [user, session]):
                pass
            new_user, new_session = locate(new, workspace, row, key, idx)
            if user in parents and parents[user] != new_user:
                raise ValueError('inconsistent owner')
            parents[user] = new_user
            src = source / user / session
            dst = target / new_user / new_session
            for child in src.iterdir():
                copy_verified(child, dst / child.name)
            write_index(new, key, idx)
            verify_path(new, key, read_index(new, key))
            moved.add(key)
            names.add(src)
        for user, new_user in parents.items():
            for entry in (source / user).iterdir():
                if entry not in names:
                    if entry.is_dir():
                        raise ValueError('unmapped session')
                    copy_verified(entry, target / new_user / entry.name)
        for entry in source.iterdir():
            if entry.name in moved or entry.name in parents:
                continue
            if entry.is_dir() or (entry.name in keys and read_index(old, entry.name)):
                raise ValueError('unmapped legacy data')
            copy_verified(entry, target / entry.name)
    return len(parents), len(moved)


if __name__ == '__main__':
    import psycopg

    os.umask(0o077)
    workspace = UUID(os.environ['PI_CHAT_WORKSPACE_ID'])
    source = Path(os.environ['PI_CHAT_ARCHIVE_ROOT'])
    ids = [UUID(p.name[-36:]) for p in source.glob('.chat-*')]
    with psycopg.connect(Path(os.environ['PI_CHAT_DSN_FILE']).read_text().strip(),
                         options='-c default_transaction_read_only=on') as db:
        rows = db.execute(SESSIONS, (workspace, 'infinity', ids)).fetchall()
    users, sessions = migrate(source, Path(sys.argv[1]), workspace, rows)
    print(json.dumps(dict(users=users, sessions=sessions)))
