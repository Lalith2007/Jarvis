"""Ground repository questions in explicitly selected project documents."""

import os
import re
import stat
from pathlib import Path
from typing import Literal, get_args

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.capabilities.core.base import BaseCapability
from app.capabilities.core.models import (
    CapabilityCategory,
    CapabilityConfig,
    CapabilityContext,
    CapabilityDiagnostics,
    CapabilityManifest,
    CapabilityResult,
)
from app.config.settings import BASE_DIR
from app.security.permissions import permissions

_REPO_ROOT = BASE_DIR.parent
Document = Literal["readme", "license", "changelog", "architecture", "contributing"]
DOCUMENT_NAMES = get_args(Document)
_MAX_CHARS = 12_000
_SUFFIXES = ("", ".md", ".txt", ".rst")


class RepositoryReadInput(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    documents: list[Document] = Field(min_length=1, max_length=len(DOCUMENT_NAMES))
    max_chars: int = Field(default=_MAX_CHARS, ge=1, le=_MAX_CHARS)
    search: str | None = Field(default=None, min_length=1, max_length=80)

    @field_validator('search')
    @classmethod
    def literal_search(cls, value: str | None) -> str | None:
        if value is not None and (not value.strip() or any(not c.isprintable() for c in value)):
            raise ValueError('Search must be a printable literal')
        return value


class RepositoryReadCapability(BaseCapability):
    argument_model = RepositoryReadInput

    def __init__(self):
        manifest = CapabilityManifest(
            id="repository.read",
            name="Repository File Reader",
            version="1.0.0",
            author="System",
            description="Reads selected project documentation as authoritative grounding data.",
            category=CapabilityCategory.FILESYSTEM,
            permissions=["read:repository"],
        )
        super().__init__(manifest, CapabilityConfig())

    def initialize(self, context: CapabilityContext) -> None:
        pass

    def validate(self, context: CapabilityContext) -> None:
        RepositoryReadInput.model_validate(context.arguments)

    def execute(self, context: CapabilityContext, diagnostics: CapabilityDiagnostics) -> CapabilityResult:
        args = RepositoryReadInput.model_validate(context.arguments)
        try:
            root = os.open(_REPO_ROOT, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
            try:
                entries = self._read_selected(root, args, context)
            finally:
                os.close(root)
        except (OSError, UnicodeDecodeError):
            return CapabilityResult(success=False, status='unavailable', errors=['Requested documentation unavailable'])
        return CapabilityResult(success=True, status='completed', result={'files': entries, 'count': len(entries)})

    @classmethod
    def _read_selected(cls, root: int, args: RepositoryReadInput, context: CapabilityContext) -> list[dict]:
        candidates = sorted(os.listdir(root))
        entries = []
        for document in dict.fromkeys(args.documents):
            names = {document + suffix for suffix in _SUFFIXES}
            for name in candidates:
                if name.lower() not in names or not permissions.allowed(str(_REPO_ROOT / name)):
                    continue
                context.checkpoint()
                try:
                    content, size = cls._read_document(root, name, args.max_chars)
                except (OSError, UnicodeDecodeError):
                    continue
                truncated = len(content) > args.max_chars
                content = content[:args.max_chars]
                if args.search is not None:
                    content = cls._search(content, args.search, truncated, args.max_chars)
                entries.append({'path': name, 'name': name, 'content': content,
                                'truncated': truncated, 'bytes': size})
                break
            else:
                raise FileNotFoundError('Requested document did not pass the read policy')
        return entries

    @staticmethod
    def _search(content: str, literal: str, truncated: bool, limit: int) -> str:
        pattern = re.compile(re.escape(literal), re.IGNORECASE)
        lines = []
        for number, line in enumerate(content.splitlines(), 1):
            match = pattern.search(line)
            if match is None:
                continue
            if len(lines) == 8:
                lines.append('First 8 matches shown.')
                break
            start = max(0, match.start() - 40)
            end = min(len(line), start + 220)
            lines.append(f'{number}: {"…" if start else ""}{line[start:end]}{"…" if end < len(line) else ""}')
        if not lines:
            lines.append('No matches in scanned text.')
        if truncated:
            lines.append(f'First {limit} characters scanned.')
        return '\n'.join(lines)

    @staticmethod
    def _read_document(root: int, name: str, limit: int) -> tuple[str, int]:
        # Read relative to the opened directory; reject aliases and non-regular files.
        fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=root)
        with os.fdopen(fd, encoding='utf-8') as handle:
            info = os.fstat(handle.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                raise OSError('Not a single-link regular documentation file')
            return handle.read(limit + 1), info.st_size

    def cleanup(self, context: CapabilityContext) -> None:
        pass

    def health_check(self) -> str:
        return "healthy"

    def estimate_cost(self, context: CapabilityContext) -> float:
        return 0.0

    def estimate_latency(self, context: CapabilityContext) -> float:
        return 2.0
