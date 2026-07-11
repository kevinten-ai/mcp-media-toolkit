from typing import Any
import asyncio
import base64
from datetime import datetime
from pathlib import Path
import httpx
from mcp.server.models import InitializationOptions
import mcp.types as types
from mcp.server import NotificationOptions, Server
import mcp.server.stdio
import os
from io import BytesIO
from PIL import Image

# ── Configuration ────────────────────────────────────────────────────────────
# Output directory for saved images
IMAGE_OUTPUT_DIR = os.getenv("IMAGE_OUTPUT_DIR", os.path.join(os.getcwd(), "output"))

# Pexels API key (free at https://www.pexels.com/api/)
PEXELS_API_KEY = os.getenv("PEXELS_API_KEY", "")

# ── Server ───────────────────────────────────────────────────────────────────
server = Server("media-toolkit")


def _get_output_dir() -> Path:
    """Ensure the output directory exists and return it."""
    output_dir = Path(IMAGE_OUTPUT_DIR)
    output_dir.mkdir(parents=True, exist_ok=True)
    return output_dir


def _timestamp() -> str:
    """Generate a timestamp string for filenames."""
    return datetime.now().strftime("%Y%m%d_%H%M%S")


def _resolve_output_path(output_path: str | None, tool_name: str, ext: str) -> Path:
    """Resolve the output path: use provided path or generate a timestamped one."""
    if output_path:
        p = Path(output_path)
        p.parent.mkdir(parents=True, exist_ok=True)
        return p
    return _get_output_dir() / f"{tool_name}_{_timestamp()}.{ext}"


def _load_image(image_path: str) -> Image.Image:
    """Load an image from a local file path."""
    path = Path(image_path)
    if not path.exists():
        raise FileNotFoundError(f"Image not found: {image_path}")
    return Image.open(path)


def _get_image_ext(image_path: str) -> str:
    """Get the file extension (without dot) from an image path."""
    ext = Path(image_path).suffix.lower().lstrip(".")
    return ext if ext else "png"


# ── Tools ────────────────────────────────────────────────────────────────────

@server.list_tools()
async def handle_list_tools() -> list[types.Tool]:
    tools = [
        types.Tool(
            name="remove_background",
            description=(
                "Remove the background from an image using AI (rembg). "
                "Works locally — no cloud API needed. "
                "The model (~170MB) is downloaded automatically on first use."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "image_path": {
                        "type": "string",
                        "description": "Path to the input image file",
                    },
                    "output_path": {
                        "type": "string",
                        "description": "Path to save the output image (optional, auto-generated if omitted)",
                    },
                },
                "required": ["image_path"],
            },
        ),
        types.Tool(
            name="search_stock_media",
            description=(
                "Search free stock photos via the Pexels API. "
                "Returns image URLs with photographer credits. "
                "Requires PEXELS_API_KEY env var (free at pexels.com/api)."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "query": {
                        "type": "string",
                        "description": "Search query (e.g. 'sunset beach', 'office workspace')",
                    },
                    "count": {
                        "type": "integer",
                        "description": "Number of results to return (default: 5, max: 80)",
                        "default": 5,
                    },
                    "orientation": {
                        "type": "string",
                        "description": "Photo orientation filter",
                        "enum": ["landscape", "portrait", "square"],
                    },
                },
                "required": ["query"],
            },
        ),
        types.Tool(
            name="resize_image",
            description=(
                "Resize or crop an image to specific dimensions. "
                "Supports three modes: fit (preserve aspect ratio, fit within bounds), "
                "fill (preserve aspect ratio, cover bounds), crop (center crop to exact size). "
                "Works locally with Pillow."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "image_path": {
                        "type": "string",
                        "description": "Path to the input image file",
                    },
                    "width": {
                        "type": "integer",
                        "description": "Target width in pixels",
                    },
                    "height": {
                        "type": "integer",
                        "description": "Target height in pixels",
                    },
                    "mode": {
                        "type": "string",
                        "description": "Resize mode: 'fit' (contain within bounds, default), 'fill' (cover bounds), 'crop' (center crop to exact size)",
                        "enum": ["fit", "fill", "crop"],
                        "default": "fit",
                    },
                    "output_path": {
                        "type": "string",
                        "description": "Path to save the output image (optional, auto-generated if omitted)",
                    },
                },
                "required": ["image_path", "width", "height"],
            },
        ),
        types.Tool(
            name="convert_format",
            description=(
                "Convert an image between formats: PNG, JPG, WebP, or SVG to PNG. "
                "Works locally with Pillow. "
                "Note: SVG input is rasterized to PNG via cairosvg if available, otherwise Pillow."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "image_path": {
                        "type": "string",
                        "description": "Path to the input image file",
                    },
                    "output_format": {
                        "type": "string",
                        "description": "Target format",
                        "enum": ["png", "jpg", "webp"],
                    },
                    "output_path": {
                        "type": "string",
                        "description": "Path to save the output image (optional, auto-generated if omitted)",
                    },
                },
                "required": ["image_path", "output_format"],
            },
        ),
        types.Tool(
            name="create_collage",
            description=(
                "Arrange multiple images into a grid collage. "
                "Images are resized to fit uniformly. "
                "Works locally with Pillow."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "image_paths": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "List of image file paths to include in the collage",
                    },
                    "columns": {
                        "type": "integer",
                        "description": "Number of columns in the grid (default: 2)",
                        "default": 2,
                    },
                    "spacing": {
                        "type": "integer",
                        "description": "Spacing between images in pixels (default: 10)",
                        "default": 10,
                    },
                    "output_path": {
                        "type": "string",
                        "description": "Path to save the output collage (optional, auto-generated if omitted)",
                    },
                },
                "required": ["image_paths"],
            },
        ),
    ]
    return tools


@server.call_tool()
async def handle_call_tool(
    name: str, arguments: dict | None
) -> list[types.TextContent | types.ImageContent | types.EmbeddedResource]:
    if not arguments:
        return [types.TextContent(type="text", text="Missing arguments")]

    if name == "remove_background":
        return await _tool_remove_background(arguments)
    elif name == "search_stock_media":
        return await _tool_search_stock_media(arguments)
    elif name == "resize_image":
        return await _tool_resize_image(arguments)
    elif name == "convert_format":
        return await _tool_convert_format(arguments)
    elif name == "create_collage":
        return await _tool_create_collage(arguments)

    return [types.TextContent(type="text", text=f"Unknown tool: {name}")]


# ── Tool Implementations ─────────────────────────────────────────────────────

async def _tool_remove_background(arguments: dict) -> list[types.TextContent | types.ImageContent]:
    """Remove image background using rembg."""
    image_path = arguments.get("image_path")
    if not image_path:
        return [types.TextContent(type="text", text="Missing image_path")]

    output_path = arguments.get("output_path")

    try:
        from rembg import remove as rembg_remove

        img = _load_image(image_path)
        # Run rembg in a thread to avoid blocking the event loop
        loop = asyncio.get_event_loop()
        result_img = await loop.run_in_executor(None, rembg_remove, img)

        save_path = _resolve_output_path(output_path, "rembg", "png")
        result_img.save(str(save_path), "PNG")

        # Encode for inline display
        buf = BytesIO()
        result_img.save(buf, format="PNG")
        img_b64 = base64.b64encode(buf.getvalue()).decode()

        return [
            types.TextContent(type="text", text=f"Background removed. Saved: {save_path}"),
            types.ImageContent(type="image", data=img_b64, mimeType="image/png"),
        ]
    except FileNotFoundError as e:
        return [types.TextContent(type="text", text=str(e))]
    except ImportError:
        return [
            types.TextContent(
                type="text",
                text="rembg is not installed. Run: uv sync --extra background-removal",
            )
        ]
    except Exception as e:
        return [types.TextContent(type="text", text=f"Error removing background: {e}")]


async def _tool_search_stock_media(arguments: dict) -> list[types.TextContent]:
    """Search free stock photos via Pexels API."""
    query = arguments.get("query")
    if not query:
        return [types.TextContent(type="text", text="Missing query")]

    if not PEXELS_API_KEY:
        return [types.TextContent(
            type="text",
            text="PEXELS_API_KEY is required. Get a free key at https://www.pexels.com/api/",
        )]

    count = min(arguments.get("count", 5), 80)
    orientation = arguments.get("orientation")

    params: dict[str, Any] = {
        "query": query,
        "per_page": count,
    }
    if orientation:
        params["orientation"] = orientation

    try:
        async with httpx.AsyncClient() as client:
            response = await client.get(
                "https://api.pexels.com/v1/search",
                params=params,
                headers={"Authorization": PEXELS_API_KEY},
                timeout=30.0,
            )

            if response.status_code != 200:
                return [types.TextContent(
                    type="text",
                    text=f"Pexels API error ({response.status_code}): {response.text}",
                )]

            data = response.json()
            photos = data.get("photos", [])

            if not photos:
                return [types.TextContent(type="text", text=f"No results found for '{query}'")]

            results: list[str] = [f"Found {len(photos)} photos for '{query}':\n"]
            for i, photo in enumerate(photos, 1):
                photographer = photo.get("photographer", "Unknown")
                photographer_url = photo.get("photographer_url", "")
                src = photo.get("src", {})
                original = src.get("original", "")
                large = src.get("large2x", "")
                medium = src.get("medium", "")
                alt = photo.get("alt", "No description")

                results.append(
                    f"{i}. **{alt}**\n"
                    f"   Photographer: [{photographer}]({photographer_url})\n"
                    f"   Original: {original}\n"
                    f"   Large: {large}\n"
                    f"   Medium: {medium}\n"
                )

            results.append(
                "\n*Photos provided by [Pexels](https://www.pexels.com). "
                "Please credit photographers when using their work.*"
            )

            return [types.TextContent(type="text", text="\n".join(results))]

    except httpx.TimeoutException:
        return [types.TextContent(type="text", text="Pexels API request timed out. Please try again.")]
    except Exception as e:
        return [types.TextContent(type="text", text=f"Error searching stock media: {e}")]


async def _tool_resize_image(arguments: dict) -> list[types.TextContent | types.ImageContent]:
    """Resize/crop image to specific dimensions."""
    image_path = arguments.get("image_path")
    width = arguments.get("width")
    height = arguments.get("height")

    if not image_path:
        return [types.TextContent(type="text", text="Missing image_path")]
    if not width or not height:
        return [types.TextContent(type="text", text="Missing width or height")]

    mode = arguments.get("mode", "fit")
    output_path = arguments.get("output_path")

    try:
        img = _load_image(image_path)
        ext = _get_image_ext(image_path)

        if mode == "fit":
            # Resize to fit within bounds, preserving aspect ratio
            img.thumbnail((width, height), Image.LANCZOS)
            result_img = img
        elif mode == "fill":
            # Resize to cover bounds, preserving aspect ratio, then center crop
            img_ratio = img.width / img.height
            target_ratio = width / height
            if img_ratio > target_ratio:
                # Image is wider — scale by height, crop width
                new_height = height
                new_width = int(height * img_ratio)
            else:
                # Image is taller — scale by width, crop height
                new_width = width
                new_height = int(width / img_ratio)
            img = img.resize((new_width, new_height), Image.LANCZOS)
            # Center crop
            left = (new_width - width) // 2
            top = (new_height - height) // 2
            result_img = img.crop((left, top, left + width, top + height))
        elif mode == "crop":
            # Center crop without resizing first
            left = (img.width - width) // 2
            top = (img.height - height) // 2
            # Clamp to image bounds
            left = max(0, left)
            top = max(0, top)
            right = min(img.width, left + width)
            bottom = min(img.height, top + height)
            result_img = img.crop((left, top, right, bottom))
        else:
            return [types.TextContent(type="text", text=f"Unknown mode: {mode}. Use 'fit', 'fill', or 'crop'.")]

        # Handle RGBA for JPEG output
        if ext in ("jpg", "jpeg") and result_img.mode == "RGBA":
            result_img = result_img.convert("RGB")

        save_path = _resolve_output_path(output_path, "resize", ext)
        result_img.save(str(save_path))

        # Encode for inline display
        buf = BytesIO()
        display_format = "JPEG" if ext in ("jpg", "jpeg") else "PNG"
        if result_img.mode == "RGBA" and display_format == "JPEG":
            result_img = result_img.convert("RGB")
        result_img.save(buf, format=display_format)
        img_b64 = base64.b64encode(buf.getvalue()).decode()
        mime = "image/jpeg" if display_format == "JPEG" else "image/png"

        return [
            types.TextContent(
                type="text",
                text=f"Resized ({mode}): {result_img.width}x{result_img.height}. Saved: {save_path}",
            ),
            types.ImageContent(type="image", data=img_b64, mimeType=mime),
        ]
    except FileNotFoundError as e:
        return [types.TextContent(type="text", text=str(e))]
    except Exception as e:
        return [types.TextContent(type="text", text=f"Error resizing image: {e}")]


async def _tool_convert_format(arguments: dict) -> list[types.TextContent | types.ImageContent]:
    """Convert image between formats."""
    image_path = arguments.get("image_path")
    output_format = arguments.get("output_format")

    if not image_path:
        return [types.TextContent(type="text", text="Missing image_path")]
    if not output_format:
        return [types.TextContent(type="text", text="Missing output_format")]

    output_format = output_format.lower().strip(".")
    output_path = arguments.get("output_path")

    # Map format names to Pillow format strings
    format_map = {
        "png": ("PNG", "png", "image/png"),
        "jpg": ("JPEG", "jpg", "image/jpeg"),
        "jpeg": ("JPEG", "jpg", "image/jpeg"),
        "webp": ("WEBP", "webp", "image/webp"),
    }

    if output_format not in format_map:
        return [types.TextContent(
            type="text",
            text=f"Unsupported output format: {output_format}. Supported: png, jpg, webp",
        )]

    pillow_format, ext, mime = format_map[output_format]

    try:
        input_ext = Path(image_path).suffix.lower()

        # Handle SVG input specially
        if input_ext == ".svg":
            try:
                import cairosvg
                png_data = cairosvg.svg2png(url=str(Path(image_path).resolve()))
                img = Image.open(BytesIO(png_data))
            except ImportError:
                # Fallback: try opening with Pillow (limited SVG support)
                return [types.TextContent(
                    type="text",
                    text="SVG conversion requires cairosvg. Install: pip install cairosvg",
                )]
        else:
            img = _load_image(image_path)

        # Handle mode conversions
        if pillow_format == "JPEG" and img.mode in ("RGBA", "P", "LA"):
            # JPEG doesn't support transparency — composite onto white background
            background = Image.new("RGB", img.size, (255, 255, 255))
            if img.mode == "P":
                img = img.convert("RGBA")
            background.paste(img, mask=img.split()[-1] if "A" in img.mode else None)
            img = background
        elif pillow_format == "JPEG" and img.mode != "RGB":
            img = img.convert("RGB")

        save_path = _resolve_output_path(output_path, "convert", ext)
        save_kwargs: dict[str, Any] = {}
        if pillow_format == "JPEG":
            save_kwargs["quality"] = 95
        elif pillow_format == "WEBP":
            save_kwargs["quality"] = 90
        img.save(str(save_path), pillow_format, **save_kwargs)

        # Encode for inline display
        buf = BytesIO()
        img.save(buf, format=pillow_format, **save_kwargs)
        img_b64 = base64.b64encode(buf.getvalue()).decode()

        return [
            types.TextContent(
                type="text",
                text=f"Converted to {output_format.upper()}. Saved: {save_path}",
            ),
            types.ImageContent(type="image", data=img_b64, mimeType=mime),
        ]
    except FileNotFoundError as e:
        return [types.TextContent(type="text", text=str(e))]
    except Exception as e:
        return [types.TextContent(type="text", text=f"Error converting format: {e}")]


async def _tool_create_collage(arguments: dict) -> list[types.TextContent | types.ImageContent]:
    """Arrange multiple images into a grid collage."""
    image_paths = arguments.get("image_paths")
    if not image_paths or not isinstance(image_paths, list) or len(image_paths) == 0:
        return [types.TextContent(type="text", text="Missing or empty image_paths list")]

    columns = arguments.get("columns", 2)
    spacing = arguments.get("spacing", 10)
    output_path = arguments.get("output_path")

    if columns < 1:
        return [types.TextContent(type="text", text="columns must be at least 1")]

    try:
        # Load all images
        images: list[Image.Image] = []
        for p in image_paths:
            try:
                images.append(_load_image(p))
            except FileNotFoundError:
                return [types.TextContent(type="text", text=f"Image not found: {p}")]

        n = len(images)
        rows = (n + columns - 1) // columns  # ceiling division

        # Calculate uniform cell size based on the average image dimensions
        avg_width = sum(img.width for img in images) // n
        avg_height = sum(img.height for img in images) // n
        cell_width = avg_width
        cell_height = avg_height

        # Total canvas size
        canvas_width = columns * cell_width + (columns + 1) * spacing
        canvas_height = rows * cell_height + (rows + 1) * spacing

        # Create canvas with white background
        collage = Image.new("RGB", (canvas_width, canvas_height), (255, 255, 255))

        for idx, img in enumerate(images):
            row = idx // columns
            col = idx % columns

            # Resize image to fit cell (fit mode — preserve aspect ratio)
            img_copy = img.copy()
            img_copy.thumbnail((cell_width, cell_height), Image.LANCZOS)

            # Center the image within the cell
            x_offset = col * (cell_width + spacing) + spacing + (cell_width - img_copy.width) // 2
            y_offset = row * (cell_height + spacing) + spacing + (cell_height - img_copy.height) // 2

            # Handle transparency by converting to RGB
            if img_copy.mode == "RGBA":
                # Paste with alpha mask
                collage.paste(img_copy, (x_offset, y_offset), img_copy.split()[3])
            else:
                if img_copy.mode != "RGB":
                    img_copy = img_copy.convert("RGB")
                collage.paste(img_copy, (x_offset, y_offset))

        save_path = _resolve_output_path(output_path, "collage", "png")
        collage.save(str(save_path), "PNG")

        # Encode for inline display
        buf = BytesIO()
        collage.save(buf, format="PNG")
        img_b64 = base64.b64encode(buf.getvalue()).decode()

        return [
            types.TextContent(
                type="text",
                text=f"Collage created: {n} images in {rows}x{columns} grid ({canvas_width}x{canvas_height}px). Saved: {save_path}",
            ),
            types.ImageContent(type="image", data=img_b64, mimeType="image/png"),
        ]
    except Exception as e:
        return [types.TextContent(type="text", text=f"Error creating collage: {e}")]


# ── Server entry point ────────────────────────────────────────────────────────

async def main():
    async with mcp.server.stdio.stdio_server() as (read_stream, write_stream):
        await server.run(
            read_stream,
            write_stream,
            InitializationOptions(
                server_name="media-toolkit",
                server_version="1.0.0",
                capabilities=server.get_capabilities(
                    notification_options=NotificationOptions(),
                    experimental_capabilities={},
                ),
            ),
        )


if __name__ == "__main__":
    asyncio.run(main())
