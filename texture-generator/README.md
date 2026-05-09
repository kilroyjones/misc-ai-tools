# texture-generator

A desktop app that helps you generate and curate painterly game textures in a Hades-like style. You pick prompts from a built-in library, the app submits batches to fal.ai's fast SDXL endpoint, and finished images stream into a thumbnail grid as they arrive. You promote the ones you like into a curated set and tag each one with a role label such as `grass_base` or `stone_path`.

This is Phase 1 of a three-phase pipeline. Phase 2 (the PATINA CLI) pulls PBR maps out of the curated set, and Phase 3 brings the result into Godot. Only Phase 1 lives in this folder.

The whole project, including this README, was built with Claude Code.

## What it does

- Loads a prompt library from `prompts.yaml` at startup. The library covers terrain (grass, dirt, mud, sand, snow, ash, moss, lava), paths (flagstone, cobblestone, dirt, brick), and architecture (marble, obsidian, gold inlay, wood planks).
- Locks every generation to a painterly look by gluing a shared positive and negative style block onto each prompt. This block pushes the output toward flat, hand-painted swatches and away from photo-real cues like wispy grass strands.
- Lets you tick one or more prompts, set a per-prompt batch count, and hit Generate. Many prompts and iterations run at the same time against fal.ai without freezing the window.
- Streams new images into the center pane as each call finishes. No modal spinners and no waiting on a single big batch.
- Saves each project as a folder on disk. The folder is the unit of sharing and the input format for Phase 2.
- Supports img2img. Right-click any image to use it as the reference. New generations then use it as a style anchor while the prompt drives the content.
- Lets you promote, demote, and delete history items, and lets you fill in a role label on each curated item. That role becomes the material ID for Phase 2.

## What it doesn't do

- No PBR extraction. That is Phase 2's job.
- No Godot export. That is Phase 3's job.
- No tileset stitching or sprite work. Phase 3 blends terrain at runtime in shader.
- No write-back to the shipped `prompts.yaml`. In-app edits stay in the project's own copy of the library.
- No fix for seamless tiling. PATINA handles that during extraction.

## Requirements

- Python 3.11 or newer
- A fal.ai API key in a `.env` file, set as either `FAL_KEY` or `FAL_API_KEY`
- [uv](https://github.com/astral-sh/uv) for dependency management

The main packages (pulled in by uv) are PySide6, qasync, fal-client, pyyaml, pillow, httpx, pydantic, and python-dotenv.

## Usage

From the `texture-generator/` folder:

```bash
./run
```

That is a one-line wrapper around `uv run texgen-ui`. The first run installs everything. A Qt window opens with three panes:

- **Left:** the prompt list (multi-select), a batch count spinner, and the Generate button.
- **Center:** the history grid of every image you have made in the current project, newest on top.
- **Right:** the curated set, with a role text field and a remove button on each item.

Use **File → New Project** to pick a folder for your output. Generated images, the manifest, and the session copy of the prompt library all live in that folder.

## Project folder layout

```
my_project/
├── project.json      # manifest with style block, history, and curated set
├── prompts.yaml      # session copy of the prompt library
├── references/       # reference images used for img2img
├── history/          # every generated image, timestamp-named
└── set/              # curated picks, each with a role label
```

`project.json` is the handoff format for the next phase.
