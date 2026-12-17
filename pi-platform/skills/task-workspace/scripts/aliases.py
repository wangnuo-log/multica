"""Manage physical task directories inside a single project mount."""
import os
import re
import unicodedata
from contextlib import contextmanager
import ctypes
import sys

from records import redact
from task_archive import DIRECTORY_FLAGS, validate_name, identity, named_tasks, IDENTITY


def display_name(identifier, title):
    if not re.fullmatch(r'[A-Za-z0-9_-]+-\d+', identifier):
        raise ValueError("无效任务编号")
    title = unicodedata.normalize("NFC", redact(title))
    title = re.sub(r'[\s\x00-\x1f\x7f\u202a-\u202e\u2066-\u2069]+', '', title)
    title = re.sub(r'[/\\:*?"<>|]+', '_', title).strip('._') or "未命名"
    name = (identifier + "_" + title).encode()[:220].decode(errors="ignore")
    validate_name(name)
    return name


@contextmanager
def project_folder(root, folder, workspace):
    if folder != ".":
        validate_name(folder)
    fd = os.open(root, DIRECTORY_FLAGS)
    try:
        if workspace in os.listdir(fd):
            raise FileExistsError("请先迁移旧归档")
        if folder == ".":
            yield fd
            return
        try:
            os.mkdir(folder, 0o750, dir_fd=fd)
        except FileExistsError:
            pass
        parent = os.open(folder, DIRECTORY_FLAGS, dir_fd=fd)
    finally:
        os.close(fd)
    try:
        yield parent
    finally:
        os.close(parent)


def move(parent, old, new):
    # A normal rename can overwrite a user's empty directory.
    lib = ctypes.CDLL(None, use_errno=True)
    if sys.platform == "darwin":
        rename, exclusive = lib.renameatx_np, 4
    else:
        rename, exclusive = lib.renameat2, 1
    if rename(parent, os.fsencode(old), parent, os.fsencode(new), exclusive):
        err = ctypes.get_errno()
        raise OSError(err, os.strerror(err))


def prepare(root, folder, workspace, uid, name):
    validate_name(name)
    marker = identity(workspace, uid)
    with project_folder(root, folder, workspace) as parent:
        old = named_tasks(parent).get(marker)
        if old:
            if old != name:
                move(parent, old, name)
            return
        os.mkdir(name, 0o750, dir_fd=parent)
        fd = os.open(name, DIRECTORY_FLAGS, dir_fd=parent)
        try:
            os.mkdir(marker, 0o750, dir_fd=fd)
        finally:
            os.close(fd)


def retire(root, folder, workspace, active):
    with project_folder(root, folder, workspace) as parent:
        prefix = IDENTITY + workspace + "-"
        for marker, name in named_tasks(parent).items():
            if marker.startswith(prefix) and marker[len(prefix):] not in active and not name.startswith("."):
                move(parent, name, ".inactive-" + marker[len(prefix):])
