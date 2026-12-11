import os
import re
import secrets
from contextlib import ExitStack, suppress
from pathlib import Path

from app.config.settings import settings
from app.storage.models import StorageObject


class StorageService:
    def __init__(self):
        self.root = Path(settings.OBSIDIAN_VAULT)

    def save(
        self,
        obj: StorageObject,
    ) -> Path:
        folder = self.root / obj.folder
        folder.mkdir(parents=True, exist_ok=True)

        path = folder / obj.filename

        path.write_text(
            obj.content,
            encoding="utf-8",
        )

        return path

    def create_managed_note(self, obj: StorageObject) -> Path:
        """Publish a fully written JARVIS note without replacing any existing entry."""
        if (not re.fullmatch(r'jarvis/[a-z]{1,32}', obj.folder)
                or not re.fullmatch(r'[\w-]{1,80}\.md', obj.filename)):
            raise ValueError('Invalid managed note path')
        flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
        with ExitStack() as stack:
            parent = os.open(self.root, flags)
            stack.callback(os.close, parent)
            for part in obj.folder.split('/'):
                with suppress(FileExistsError):
                    os.mkdir(part, mode=0o700, dir_fd=parent)
                    os.fsync(parent)
                parent = os.open(part, flags, dir_fd=parent)
                stack.callback(os.close, parent)
                info = os.fstat(parent)
                if info.st_uid != os.getuid() or info.st_mode & 0o022:
                    raise PermissionError('Managed note directory is not owned')
            temp = '.draft-' + secrets.token_hex(12)
            fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=parent)
            try:
                with os.fdopen(fd, 'w', encoding='utf-8') as file:
                    file.write(obj.content)
                    file.flush()
                    os.fsync(file.fileno())
                os.link(temp, obj.filename, src_dir_fd=parent, dst_dir_fd=parent, follow_symlinks=False)
            finally:
                os.unlink(temp, dir_fd=parent)
                os.fsync(parent)
        return self.root / obj.folder / obj.filename

    def read(
        self,
        relative_path: str,
    ) -> str:
        path = self.root / relative_path

        return path.read_text(
            encoding="utf-8",
        )

    def append(
        self,
        relative_path: str,
        content: str,
    ) -> Path:
        path = self.root / relative_path

        path.parent.mkdir(
            parents=True,
            exist_ok=True,
        )

        with open(path, "a", encoding="utf-8") as file:
            file.write(content)

        return path


storage = StorageService()
