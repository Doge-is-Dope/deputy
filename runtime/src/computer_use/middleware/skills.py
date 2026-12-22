"""Skills: know-how an agent reads only when needed. Each is a folder in computer_use/skills/<agent> with a SKILL.md
(frontmatter: name, description) and any files it points to. The system prompt lists them; read_skill reads one."""

import re
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Annotated

import yaml
from langchain.agents.middleware import AgentMiddleware
from langchain_core.tools import BaseTool, ToolException, tool
from pydantic import Field

from computer_use.middleware.common import with_section
from computer_use.prompts.skills import section

SKILLS = Path(__file__).parent.parent / "skills"
FRONTMATTER = re.compile(r"^---\s*\n(.*?)\n---\s*\n", re.DOTALL)


@dataclass(frozen=True)
class Skill:
    name: str
    description: str  # when to use it
    folder: Path
    os: str | None = None  # the only OS it applies to, if any


def parse(path: Path) -> tuple[dict, str]:
    text = path.read_text(encoding="utf-8")
    match = FRONTMATTER.match(text)
    meta = yaml.safe_load(match.group(1)) if match else None
    if not isinstance(meta, dict):
        raise ValueError(f"{path}: no frontmatter")
    return meta, text[match.end():].strip()


@cache
def catalog(folder: Path) -> tuple[Skill, ...]:
    """Read once, since skills ship with the runtime."""
    skills = []
    for path in sorted(folder.glob("*/SKILL.md")):
        meta, _ = parse(path)
        name, description = str(meta.get("name", "")).strip(), " ".join(str(meta.get("description", "")).split())
        if name != path.parent.name or not description:
            raise ValueError(f"{path}: the frontmatter needs the folder's name as name, and a description")
        skills.append(Skill(name, description, path.parent, meta.get("os")))
    return tuple(skills)


def read_skill_tool(skills: tuple[Skill, ...]) -> BaseTool:
    folders = {skill.name: skill.folder.resolve() for skill in skills}

    @tool
    def read_skill(
        name: Annotated[str, Field(description="The skill's name, as listed in your instructions")],
        file: Annotated[str | None, Field(description=(
            "A file in the skill's folder that its instructions point to, e.g. references/x.md; omit for the "
            "instructions"
        ))] = None,
    ) -> str:
        """Read a skill's instructions, or a file in its folder that they point to."""
        folder = folders.get(name)
        if folder is None:
            raise ToolException(f"No skill named {name!r}. Skills: {', '.join(folders)}.")
        if file is None:
            return parse(folder / "SKILL.md")[1]
        path = (folder / file).resolve()
        if not path.is_relative_to(folder) or not path.is_file():
            raise ToolException(f"{file!r} is not a file of skill {name!r}.")
        return path.read_text(encoding="utf-8")

    read_skill.handle_tool_error = True  # the agent is told about a wrong name or file
    return read_skill


class SkillsMiddleware(AgentMiddleware):
    """Lists an agent's skills at the end of its system prompt, the same on every call so the cache stays valid."""

    def __init__(self, agent: str, folder: Path = SKILLS, os: str | None = None):
        """`os` filters out skills meant for other systems."""
        super().__init__()
        skills = tuple(skill for skill in catalog(folder / agent) if os is None or skill.os in (None, os))
        self.section = section((skill.name, skill.description) for skill in skills) if skills else ""
        self.tools = [read_skill_tool(skills)] if skills else []

    async def awrap_model_call(self, request, handler):
        return await handler(with_section(request, self.section) if self.section else request)
