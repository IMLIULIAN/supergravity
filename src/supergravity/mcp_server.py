"""Unified stdio MCP server exposing all Supergravity web subscription tools."""
from __future__ import annotations

from pathlib import Path
from typing import Annotated, Literal

try:
    from mcp.server.mcpserver import MCPServer as _MCPServer
except ImportError:  # mcp 1.x fallback
    from mcp.server.fastmcp import FastMCP as _MCPServer  # type: ignore[no-redef]
from mcp.types import ToolAnnotations
from pydantic import Field

from supergravity import __version__
from supergravity.config import load_config
from supergravity.core.browser_session import cdp_status
from supergravity.providers import (
    GeminiResearchProvider,
    GoogleColabProvider,
    GoogleFlowProvider,
    GoogleWhiskProvider,
    NotebookLMProvider,
)

_READONLY = ToolAnnotations(
    readOnlyHint=True,
    destructiveHint=False,
    idempotentHint=True,
    openWorldHint=True,
)
_ACTION = ToolAnnotations(
    readOnlyHint=False,
    destructiveHint=False,
    idempotentHint=False,
    openWorldHint=True,
)
_CLEANUP = ToolAnnotations(
    readOnlyHint=False,
    destructiveHint=True,
    idempotentHint=True,
    openWorldHint=True,
)

mcp = _MCPServer(
    "Supergravity (Web AI Subscription Perks)",
    instructions=(
        f"Supergravity v{__version__} unified MCP server for paid web AI subscription perks "
        "(Google AI Ultra: Colab Pro+, Google Flow, Flow Music, Whisk/Animate, NotebookLM, "
        "and Gemini Web Deep Research). Credit-consuming tools default to submit=False (dry-run). "
        "After using Colab Pro+, always call colab_disconnect_all so background runtimes do not burn compute units."
    ),
)


# ---------------------------------------------------------------------------
# Core Status & DOM Inspection
# ---------------------------------------------------------------------------


@mcp.tool(annotations=_READONLY)
async def supergravity_status() -> dict:
    """Inspect Supergravity config, isolated Chrome CDP status, and detected helper binaries."""
    cfg = load_config()
    return {
        "status": "ok",
        "version": __version__,
        "config": cfg.to_dict(),
        "cdp": cdp_status(cfg),
    }


@mcp.tool(annotations=_READONLY)
async def supergravity_inspect_ui(
    target: Annotated[
        Literal["flow", "flowmusic", "whisk", "gemini_research"],
        Field(description="Target web app UI to inspect."),
    ],
) -> dict:
    """Inspect live buttons, text inputs, file inputs, media, and credit indicators on a web subscription app."""
    cfg = load_config()
    if target in ("flow", "flowmusic"):
        return await GoogleFlowProvider(cfg).inspect(target)
    if target == "whisk":
        return await GoogleWhiskProvider(cfg).inspect()
    return await GeminiResearchProvider(cfg).inspect()


# ---------------------------------------------------------------------------
# Google Flow & Flow Music
# ---------------------------------------------------------------------------


@mcp.tool(annotations=_ACTION)
async def flow_generate_video(
    prompt: Annotated[str, Field(min_length=1, max_length=4000)],
    first_frame: str = "",
    last_frame: str = "",
    aspect_ratio: str = "16:9",
    submit: bool = False,
    output_path: str = "",
) -> dict:
    """Prepare or generate a video in Google Flow using Ultra web quota (submit=False prepares only)."""
    provider = GoogleFlowProvider(load_config())
    return await provider.generate_media(
        kind="video",
        prompt=prompt,
        first_frame=Path(first_frame) if first_frame else None,
        last_frame=Path(last_frame) if last_frame else None,
        aspect=aspect_ratio,
        submit=submit,
        out_path=Path(output_path) if output_path else None,
    )


@mcp.tool(annotations=_ACTION)
async def flow_generate_image(
    prompt: Annotated[str, Field(min_length=1, max_length=4000)],
    aspect_ratio: str = "16:9",
    submit: bool = False,
    output_path: str = "",
) -> dict:
    """Prepare or generate an image in Google Flow using Ultra web quota (submit=False prepares only)."""
    provider = GoogleFlowProvider(load_config())
    return await provider.generate_media(
        kind="image",
        prompt=prompt,
        aspect=aspect_ratio,
        submit=submit,
        out_path=Path(output_path) if output_path else None,
    )


@mcp.tool(annotations=_ACTION)
async def flowmusic_generate(
    prompt: Annotated[str, Field(min_length=1, max_length=4000)],
    lyrics: str = "",
    submit: bool = False,
    output_path: str = "",
) -> dict:
    """Prepare or generate a music track in Google Flow Music (submit=False prepares only)."""
    provider = GoogleFlowProvider(load_config())
    return await provider.generate_music(
        prompt=prompt,
        lyrics=lyrics,
        submit=submit,
        out_path=Path(output_path) if output_path else None,
    )


@mcp.tool(annotations=_READONLY)
async def flow_download_latest(
    target: Literal["flow", "flowmusic"] = "flow",
    output_dir: str = "",
    limit: Annotated[int, Field(ge=1, le=10)] = 1,
) -> dict:
    """Download the latest rendered media assets from Google Flow or Flow Music."""
    provider = GoogleFlowProvider(load_config())
    return await provider.download_latest(
        target=target,
        out_dir=Path(output_dir) if output_dir else None,
        limit=limit,
    )


# ---------------------------------------------------------------------------
# Google Whisk & Whisk Animate
# ---------------------------------------------------------------------------


@mcp.tool(annotations=_ACTION)
async def whisk_generate_image(
    prompt: Annotated[str, Field(min_length=1, max_length=4000)],
    subject_image: str = "",
    scene_image: str = "",
    style_image: str = "",
    aspect_ratio: str = "16:9",
    submit: bool = False,
    output_path: str = "",
) -> dict:
    """Prepare or generate a remixed image in Google Whisk with optional subject/scene/style refs (submit=False dry-runs)."""
    provider = GoogleWhiskProvider(load_config())
    return await provider.generate_image(
        prompt=prompt,
        subject_image=Path(subject_image) if subject_image else None,
        scene_image=Path(scene_image) if scene_image else None,
        style_image=Path(style_image) if style_image else None,
        aspect=aspect_ratio,
        submit=submit,
        out_path=Path(output_path) if output_path else None,
    )


@mcp.tool(annotations=_ACTION)
async def whisk_animate(
    prompt: Annotated[str, Field(min_length=1, max_length=2000)],
    image_path: str = "",
    submit: bool = False,
    output_path: str = "",
) -> dict:
    """Prepare or animate an image into an 8s video clip via Whisk Animate (submit=False dry-runs)."""
    provider = GoogleWhiskProvider(load_config())
    return await provider.animate(
        prompt=prompt,
        image_path=Path(image_path) if image_path else None,
        submit=submit,
        out_path=Path(output_path) if output_path else None,
    )


# ---------------------------------------------------------------------------
# Gemini Web Deep Research
# ---------------------------------------------------------------------------


@mcp.tool(annotations=_ACTION)
async def gemini_deep_research(
    query: Annotated[str, Field(max_length=4000)] = "",
    submit: bool = False,
    auto_start: bool = True,
    output_path: str = "",
    timeout_seconds: Annotated[int, Field(ge=60, le=3600)] = 1800,
    resume_url: str = "",
) -> dict:
    """Prepare, run, or resume a Gemini Web Deep Research report and save Markdown locally (submit=False dry-runs)."""
    provider = GeminiResearchProvider(load_config())
    return await provider.run_deep_research(
        query=query,
        submit=submit,
        auto_start=auto_start,
        out_path=Path(output_path) if output_path else None,
        timeout=timeout_seconds,
        resume_url=resume_url,
    )


# ---------------------------------------------------------------------------
# Google Colab Pro+
# ---------------------------------------------------------------------------


@mcp.tool(annotations=_ACTION)
async def colab_run_code(
    code: Annotated[str, Field(min_length=1, max_length=50000)],
    timeout_seconds: Annotated[float, Field(ge=15.0, le=600.0)] = 60.0,
    keep_alive: bool = False,
) -> dict:
    """Run Python code on Google Colab Pro+ via headless CDP + colab-mcp (auto-terminates temp session unless keep_alive=True)."""
    provider = GoogleColabProvider(load_config())
    return await provider.connect_and_run(code=code, timeout=timeout_seconds, keep_alive=keep_alive)


@mcp.tool(annotations=_READONLY)
async def colab_list_sessions(
    timeout_seconds: Annotated[float, Field(ge=15.0, le=120.0)] = 35.0,
) -> dict:
    """Inspect active Google Colab backend sessions via Manage sessions."""
    provider = GoogleColabProvider(load_config())
    return await provider.sessions(timeout=timeout_seconds)


@mcp.tool(annotations=_CLEANUP)
async def colab_disconnect_all(
    close_colab_tabs: bool = True,
    timeout_seconds: Annotated[float, Field(ge=15.0, le=120.0)] = 45.0,
) -> dict:
    """Terminate all active Google Colab backend runtimes to prevent burning compute units."""
    provider = GoogleColabProvider(load_config())
    return await provider.disconnect_all(close_colab_tabs=close_colab_tabs, timeout=timeout_seconds)


# ---------------------------------------------------------------------------
# NotebookLM Ultra
# ---------------------------------------------------------------------------


@mcp.tool(annotations=_READONLY)
async def notebooklm_status() -> dict:
    """Check NotebookLM CLI availability and authentication status without triggering interactive login."""
    return await NotebookLMProvider(load_config()).auth_check()


@mcp.tool(annotations=_READONLY)
async def notebooklm_list() -> dict:
    """List notebooks in the signed-in NotebookLM Ultra account."""
    return await NotebookLMProvider(load_config()).list_notebooks()


@mcp.tool(annotations=_ACTION)
async def notebooklm_create(title: Annotated[str, Field(min_length=1, max_length=200)]) -> dict:
    """Create a new NotebookLM notebook."""
    return await NotebookLMProvider(load_config()).create_notebook(title)


@mcp.tool(annotations=_ACTION)
async def notebooklm_add_source(
    notebook_id: Annotated[str, Field(min_length=1)],
    url: str = "",
    file_path: str = "",
    text: str = "",
    wait: bool = True,
) -> dict:
    """Add a URL, local file, or raw text source into a NotebookLM notebook."""
    return await NotebookLMProvider(load_config()).add_source(
        notebook_id=notebook_id,
        url=url,
        file_path=file_path,
        text=text,
        wait=wait,
    )


@mcp.tool(annotations=_READONLY)
async def notebooklm_query(
    notebook_id: Annotated[str, Field(min_length=1)],
    question: Annotated[str, Field(min_length=1, max_length=4000)],
) -> dict:
    """Ask a strictly citation-grounded question against a NotebookLM notebook."""
    return await NotebookLMProvider(load_config()).query(notebook_id=notebook_id, question=question)


@mcp.tool(annotations=_ACTION)
async def notebooklm_research_start(
    notebook_id: Annotated[str, Field(min_length=1)],
    topic: Annotated[str, Field(min_length=1, max_length=1000)],
    mode: Literal["fast", "deep"] = "fast",
) -> dict:
    """Start a Fast or Deep Research run inside a NotebookLM notebook."""
    return await NotebookLMProvider(load_config()).research_start(
        notebook_id=notebook_id, topic=topic, mode=mode
    )


@mcp.tool(annotations=_READONLY)
async def notebooklm_studio_status(notebook_id: Annotated[str, Field(min_length=1)]) -> dict:
    """Check status of generated Studio artifacts (Audio/Video Overview, Report, Slides, Mind Map)."""
    return await NotebookLMProvider(load_config()).studio_status(notebook_id=notebook_id)


@mcp.tool(annotations=_ACTION)
async def notebooklm_download(
    notebook_id: Annotated[str, Field(min_length=1)],
    artifact_type: Annotated[str, Field(min_length=1, max_length=64)],
    output_path: str = "",
) -> dict:
    """Download a completed Studio artifact (e.g. report, audio, video, slides) from NotebookLM."""
    return await NotebookLMProvider(load_config()).download_artifact(
        notebook_id=notebook_id,
        artifact_type=artifact_type,
        output_path=output_path,
    )


@mcp.tool(annotations=_ACTION)
async def notebooklm_run_cli(
    args: Annotated[list[str], Field(min_length=1, max_length=20)],
) -> dict:
    """Run an advanced non-interactive `nlm` subcommand (blocks interactive `login` without `--check`)."""
    if args and args[0].lower() == "login" and "--check" not in args:
        return {
            "status": "blocked",
            "error": "Interactive `nlm login` is disabled over MCP. Ask the user to run `supergravity login`.",
        }
    return await NotebookLMProvider(load_config()).run_nlm(args)


def main() -> None:
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
