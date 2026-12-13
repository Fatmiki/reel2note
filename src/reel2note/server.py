from dataclasses import asdict, replace
from pathlib import Path

from . import state
from .pipeline import Batch, add_result


class NoteTools:
    def __init__(self, config, config_file, model=None):
        self.config = config
        self.config_file = config_file
        self.model = model
        self.root = config.output_dir.resolve()

    def scoped(self, path):
        candidate = (self.root / path).resolve()
        if not candidate.is_relative_to(self.root):
            raise ValueError("path escapes output_dir")
        return candidate

    def add_link(self, url: str, output_dir: str | None = None) -> dict:
        """File a public link in the configured directory or one of its subdirectories."""
        directory = self.scoped(output_dir or ".")
        batch = Batch(replace(self.config, output_dir=directory), self.config_file,
                      str(directory), self.model)
        return asdict(add_result(batch, url))

    def notes(self):
        for path in self.root.rglob("*.md"):
            if path.is_file() and path.resolve().is_relative_to(self.root):
                yield path

    def search_notes(self, query: str, limit: int = 20) -> list[str]:
        """Find Markdown paths matching a case-insensitive substring in frontmatter or text."""
        if limit < 1:
            return []
        needle = query.casefold()
        matches = []
        for path in self.notes():
            if needle in self.get_note(str(path)).casefold():
                matches.append(str(path.relative_to(self.root)))
                if len(matches) >= limit:
                    break
        return matches

    def get_note(self, path: str) -> str:
        """Read a Markdown note inside the configured output directory."""
        target = self.scoped(path)
        if target.suffix.lower() != ".md" or not target.is_file():
            raise ValueError("expected a Markdown note")
        return target.read_text(encoding="utf-8")

    def status(self) -> dict:
        """Count local Markdown notes and keys in the configured seen state."""
        with state.locked(self.config.state_path):
            seen = state.read(self.config.state_path)
        return {"seen": len(seen), "notes": sum(1 for _ in self.notes())}


def serve(config, path, model):
    try:
        from mcp.server.fastmcp import FastMCP
    except ImportError:
        raise RuntimeError("install reel2note[mcp] to run the stdio server") from None
    server = FastMCP("reel2note")
    tools = NoteTools(config, path, model)
    for function in (tools.add_link, tools.search_notes, tools.get_note, tools.status):
        server.tool()(function)
    server.run(transport="stdio")
