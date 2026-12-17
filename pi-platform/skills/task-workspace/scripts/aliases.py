"""Manage Finder shortcuts inside a single project mount."""
import os
import re
import unicodedata
from uuid import UUID

from records import redact
from task_archive import DIRECTORY_FLAGS, validate_name


def display_name(identifier, title):
    if not re.fullmatch(r'[A-Za-z0-9_-]+-\d+', identifier):
        raise ValueError("无效任务编号")
    title = unicodedata.normalize("NFC", redact(title))
    title = re.sub(r'[\s\x00-\x1f\x7f\u202a-\u202e\u2066-\u2069]+', '', title)
    title = re.sub(r'[/\\:*?"<>|]+', '_', title).strip('._') or "未命名"
    name = (identifier + "_" + title).encode()[:220].decode(errors="ignore")
    validate_name(name)
    return name


def refresh(root, folder, workspace, desired):
    """Only clean managed relative links, never descend into their targets."""
    validate_name(folder)
    workspace = str(UUID(workspace))
    root_fd = os.open(root, DIRECTORY_FLAGS)
    try:
        try:
            os.mkdir(folder, 0o750, dir_fd=root_fd)
        except FileExistsError:
            pass
        fd = os.open(folder, DIRECTORY_FLAGS, dir_fd=root_fd)
    finally:
        os.close(root_fd)
    try:
        existing = {}
        for name in os.listdir(fd):
            if not re.fullmatch(r'[A-Za-z0-9_-]+-\d+_.+', name):
                continue
            try:
                target = os.readlink(name, dir_fd=fd)
            except OSError:
                continue
            prefix = "../" + workspace + "/"
            if target.startswith(prefix) and re.fullmatch(r'[a-f0-9-]{36}',target[len(prefix):]):
                existing[name] = target
        for name, uid in desired.items():
            validate_name(name)
            target = "../" + workspace + "/" + str(UUID(uid))
            if existing.get(name) == target:
                continue
            os.symlink(target, name, dir_fd=fd)
        for name in existing.keys() - desired.keys():
            if os.readlink(name, dir_fd=fd) == existing[name]:
                os.unlink(name, dir_fd=fd)
    finally:
        os.close(fd)
