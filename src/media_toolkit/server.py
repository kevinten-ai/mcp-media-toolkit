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

MAX_IMAGE_DIMENSION = 8192
MAX_COLLAGE_IMAGES = 50
MAX_COLLAGE_COLUMNS = 20
MAX_COLLAGE_SPACING = 512
MAX_COLLAGE_PIXELS = 40_000_000
MAX_INLINE_IMAGE_BYTES = 5 * 1024 * 1024

# ── Server ───────────────────────────────────────────────────────────────────
server = Server("media-toolkit")


def _get_output_dir() -> Path:
    """Ensure the output directory exists and return it."""
    output_dir = Path(IMAGE_OUTPUT_DIR)
    output_dir.mkdir(parents=True, exist_ok=True)
    return output_dir


def _timestamp() -> str:
    """Generate a timestamp string for filenames."""
    return datetime.now().strftime("%Y%m%d_%H%M%S_%f")


def _resolve_output_path(
    output_path: str | None,
    tool_name: str,
    ext: str,
    input_paths: list[str] | None = None,
) -> Path:
    """Resolve the output path: use provided path or generate a timestamped one."""
    if output_path:
        p = Path(output_path).expanduser()
        actual_ext = p.suffix.lower().lstrip(".")
        expected_exts = {ext.lower()}
        if ext.lower() in {"jpg", "jpeg"}:
            expected_exts = {"jpg", "jpeg"}
        if actual_ext not in expected_exts:
            expected_label = ".jpg or .jpeg" if len(expected_exts) > 1 else f".{ext.lower()}"
            raise ValueError(f"output_path must use {expected_label} extension")

        resolved_output = p.resolve(strict=False)
        for input_path in input_paths or []:
            resolved_input = Path(input_path).expanduser().resolve(strict=False)
            if resolved_output == resolved_input:
                raise ValueError(f"Refusing to overwrite input file: {input_path}")
        if p.exists():
            raise FileExistsError(f"Refusing to overwrite existing file: {p}")

        p.parent.mkdir(parents=True, exist_ok=True)
        return p
    return _get_output_dir() / f"{tool_name}_{_timestamp()}.{ext}"


def _is_bounded_integer(value: Any, minimum: int, maximum: int) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and minimum <= value <= maximum


def _inline_image_content(
    data: bytes,
    mime_type: str,
) -> types.ImageContent | types.TextContent:
    if len(data) > MAX_INLINE_IMAGE_BYTES:
        return types.TextContent(
            type="text",
            text=(
                "Inline preview omitted because the encoded image exceeds "
                f"{MAX_INLINE_IMAGE_BYTES // (1024 * 1024)} MiB. Use the saved file path above."
            ),
        )
    return types.ImageContent(
        type="image",
        data=base64.b64encode(data).decode(),
        mimeType=mime_type,
    )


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
                        "minimum": 1,
                        "maximum": 80,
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
                        "minimum": 1,
                        "maximum": MAX_IMAGE_DIMENSION,
                    },
                    "height": {
                        "type": "integer",
                        "description": "Target height in pixels",
                        "minimum": 1,
                        "maximum": MAX_IMAGE_DIMENSION,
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
                        "minItems": 1,
                        "maxItems": MAX_COLLAGE_IMAGES,
                    },
                    "columns": {
                        "type": "integer",
                        "description": "Number of columns in the grid (default: 2)",
                        "minimum": 1,
                        "maximum": MAX_COLLAGE_COLUMNS,
                        "default": 2,
                    },
                    "spacing": {
                        "type": "integer",
                        "description": "Spacing between images in pixels (default: 10)",
                        "minimum": 0,
                        "maximum": MAX_COLLAGE_SPACING,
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
        save_path = _resolve_output_path(
            output_path,
            "rembg",
            "png",
            input_paths=[image_path],
        )
        from rembg import remove as rembg_remove

        img = _load_image(image_path)
        # Run rembg in a thread to avoid blocking the event loop
        loop = asyncio.get_event_loop()
        result_img = await loop.run_in_executor(None, rembg_remove, img)

        result_img.save(str(save_path), "PNG")

        # Encode for inline display
        buf = BytesIO()
        result_img.save(buf, format="PNG")

        return [
            types.TextContent(type="text", text=f"Background removed. Saved: {save_path}"),
            _inline_image_content(buf.getvalue(), "image/png"),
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

    count = arguments.get("count", 5)
    if not _is_bounded_integer(count, 1, 80):
        return [types.TextContent(type="text", text="count must be an integer between 1 and 80")]
    orientation = arguments.get("orientation")
    if orientation is not None and orientation not in {"landscape", "portrait", "square"}:
        return [types.TextContent(
            type="text",
            text="orientation must be landscape, portrait, or square",
        )]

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
    if not _is_bounded_integer(width, 1, MAX_IMAGE_DIMENSION) or not _is_bounded_integer(
        height, 1, MAX_IMAGE_DIMENSION
    ):
        return [types.TextContent(
            type="text",
            text=f"width and height must be integers between 1 and {MAX_IMAGE_DIMENSION}",
        )]

    mode = arguments.get("mode", "fit")
    output_path = arguments.get("output_path")

    try:
        ext = _get_image_ext(image_path)
        save_path = _resolve_output_path(
            output_path,
            "resize",
            ext,
            input_paths=[image_path],
        )
        img = _load_image(image_path)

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

        result_img.save(str(save_path))

        # Encode for inline display
        buf = BytesIO()
        display_format = "JPEG" if ext in ("jpg", "jpeg") else "PNG"
        if result_img.mode == "RGBA" and display_format == "JPEG":
            result_img = result_img.convert("RGB")
        result_img.save(buf, format=display_format)
        mime = "image/jpeg" if display_format == "JPEG" else "image/png"

        return [
            types.TextContent(
                type="text",
                text=f"Resized ({mode}): {result_img.width}x{result_img.height}. Saved: {save_path}",
            ),
            _inline_image_content(buf.getvalue(), mime),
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

    if not isinstance(output_format, str):
        return [types.TextContent(type="text", text="output_format must be a string")]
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
        save_path = _resolve_output_path(
            output_path,
            "convert",
            ext,
            input_paths=[image_path],
        )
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

        save_kwargs: dict[str, Any] = {}
        if pillow_format == "JPEG":
            save_kwargs["quality"] = 95
        elif pillow_format == "WEBP":
            save_kwargs["quality"] = 90
        img.save(str(save_path), pillow_format, **save_kwargs)

        # Encode for inline display
        buf = BytesIO()
        img.save(buf, format=pillow_format, **save_kwargs)

        return [
            types.TextContent(
                type="text",
                text=f"Converted to {output_format.upper()}. Saved: {save_path}",
            ),
            _inline_image_content(buf.getvalue(), mime),
        ]
    except FileNotFoundError as e:
        return [types.TextContent(type="text", text=str(e))]
    except Exception as e:
        return [types.TextContent(type="text", text=f"Error converting format: {e}")]


async def _tool_create_collage(arguments: dict) -> list[types.TextContent | types.ImageContent]:
    """Arrange multiple images into a grid collage."""
    image_paths = arguments.get("image_paths")
    if (
        not isinstance(image_paths, list)
        or not 1 <= len(image_paths) <= MAX_COLLAGE_IMAGES
        or any(not isinstance(item, str) or not item for item in image_paths)
    ):
        return [types.TextContent(
            type="text",
            text=f"image_paths must contain between 1 and {MAX_COLLAGE_IMAGES} files",
        )]

    columns = arguments.get("columns", 2)
    spacing = arguments.get("spacing", 10)
    output_path = arguments.get("output_path")

    if not _is_bounded_integer(columns, 1, MAX_COLLAGE_COLUMNS):
        return [types.TextContent(
            type="text",
            text=f"columns must be an integer between 1 and {MAX_COLLAGE_COLUMNS}",
        )]
    if not _is_bounded_integer(spacing, 0, MAX_COLLAGE_SPACING):
        return [types.TextContent(
            type="text",
            text=f"spacing must be an integer between 0 and {MAX_COLLAGE_SPACING}",
        )]

    try:
        save_path = _resolve_output_path(
            output_path,
            "collage",
            "png",
            input_paths=image_paths,
        )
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
        canvas_pixels = canvas_width * canvas_height
        if canvas_pixels > MAX_COLLAGE_PIXELS:
            return [types.TextContent(
                type="text",
                text=(
                    f"Collage output too large: {canvas_width}x{canvas_height} "
                    f"({canvas_pixels:,} pixels) exceeds the {MAX_COLLAGE_PIXELS:,}-pixel limit"
                ),
            )]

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

        collage.save(str(save_path), "PNG")

        # Encode for inline display
        buf = BytesIO()
        collage.save(buf, format="PNG")

        return [
            types.TextContent(
                type="text",
                text=f"Collage created: {n} images in {rows}x{columns} grid ({canvas_width}x{canvas_height}px). Saved: {save_path}",
            ),
            _inline_image_content(buf.getvalue(), "image/png"),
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
