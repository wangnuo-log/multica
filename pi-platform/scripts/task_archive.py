"""Open a task archive relative to its immutable Multica identifiers."""

from contextlib import contextmanager
import errno
import os
import stat
from uuid import UUID


class InvalidPath(ValueError):
    pass


class ArchiveUnavailable(OSError):
    pass


DIRECTORY_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
UPLOAD_DIRECTORY = "上传附件"
STAGING_PREFIX = ".multica-upload-"


def validate_name(name):
    if (not name or name in {".", ".."} or "/" in name or "\\" in name
            or any(ord(char) < 32 or ord(char) == 127 or 0xD800 <= ord(char) <= 0xDFFF
                   for char in name)):
        raise InvalidPath("归档路径无效。")


IDENTITY = ".multica-id-"


def identity(workspace, issue):
    return IDENTITY + str(UUID(workspace)) + "-" + str(UUID(issue))


def named_tasks(parent):
    tasks = {}
    for name in os.listdir(parent):
        if not stat.S_ISDIR(os.stat(name, dir_fd=parent, follow_symlinks=False).st_mode):
            continue
        fd = os.open(name, DIRECTORY_FLAGS, dir_fd=parent)
        try:
            markers = [n for n in os.listdir(fd) if n.startswith(IDENTITY)]
            if not markers:
                continue
            if len(markers) != 1 or markers[0] in tasks:
                raise InvalidPath("任务目录标识冲突")
            os.close(os.open(markers[0], DIRECTORY_FLAGS, dir_fd=fd))
            tasks[markers[0]] = name
        finally:
            os.close(fd)
    return tasks


@contextmanager
def archive_directory(root, workspace, issue, parts=(), *, create=False, use_finder=True):
    # The configured root is a trusted mount point. Issue-controlled names
    # stay relative to opened directory descriptors, including during renames.
    segments = (str(UUID(workspace)), str(UUID(issue)), *parts)
    for name in segments:
        validate_name(name)
        if name.startswith(IDENTITY):
            raise InvalidPath("内部目录")
    if len(parts) > 1 and parts[0] == UPLOAD_DIRECTORY and parts[1].startswith(STAGING_PREFIX):
        raise InvalidPath("归档路径无效。")
    try:
        fd = os.open(root, DIRECTORY_FLAGS)
    except OSError as exc:
        raise ArchiveUnavailable("任务归档根目录不可用。") from exc
    try:
        folder = os.environ.get("PI_TASK_FINDER_FOLDER") if use_finder else None
        if folder:
            # A dot selects the project mount itself, never a user path segment.
            if folder != ".":
                validate_name(folder)
                parent = os.open(folder, DIRECTORY_FLAGS, dir_fd=fd)
                os.close(fd)
                fd = parent
            marker = identity(workspace, issue)
            name = named_tasks(fd).get(marker)
            if not name or name.startswith("."):
                raise FileNotFoundError("任务目录尚未同步")
            child = os.open(name, DIRECTORY_FLAGS, dir_fd=fd)
            os.close(fd)
            fd = child
            os.close(os.open(marker, DIRECTORY_FLAGS, dir_fd=fd))
            segments = parts
        for name in segments:
            if create:
                try:
                    os.mkdir(name, mode=0o750, dir_fd=fd)
                except FileExistsError:
                    pass
            child = os.open(name, DIRECTORY_FLAGS, dir_fd=fd)
            os.close(fd)
            fd = child
        yield fd
    finally:
        os.close(fd)


def list_entries(fd):
    entries = []
    for name in os.listdir(fd):
        if name.startswith(IDENTITY):
            continue
        try:
            validate_name(name)
            info = os.stat(name, dir_fd=fd, follow_symlinks=False)
        except (InvalidPath, FileNotFoundError):
            continue
        folder = stat.S_ISDIR(info.st_mode)
        if folder or (stat.S_ISREG(info.st_mode) and info.st_nlink == 1):
            entries.append((name, folder))
    return sorted(entries, key=lambda entry: (not entry[1], entry[0].casefold()))


def archived_uploads(fd):
    try:
        uploads = os.open(UPLOAD_DIRECTORY, DIRECTORY_FLAGS, dir_fd=fd)
    except (FileNotFoundError, NotADirectoryError):
        return []
    result = []
    try:
        for entry, folder in list_entries(uploads):
            if not folder:
                continue
            try:
                if str(UUID(entry)) != entry:
                    continue
                child = os.open(entry, DIRECTORY_FLAGS, dir_fd=uploads)
            except (ValueError, FileNotFoundError, NotADirectoryError):
                continue
            try:
                result.extend((name, (UPLOAD_DIRECTORY, entry, name)) for name, nested in list_entries(child)
                              if not nested)
            finally:
                os.close(child)
    finally:
        os.close(uploads)
    return sorted(result, key=lambda item: (item[0].casefold(), item[1][1]))


@contextmanager
def archive_file(fd, name):
    validate_name(name)
    try:
        file_fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
    except OSError as exc:
        if exc.errno == errno.ELOOP:
            raise FileNotFoundError from exc
        raise
    with os.fdopen(file_fd, "rb") as stream:
        info = os.fstat(stream.fileno())
        # An archive writer can otherwise create a hard link to another task.
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise FileNotFoundError
        yield stream, info.st_size
