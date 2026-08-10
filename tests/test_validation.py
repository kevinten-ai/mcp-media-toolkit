import asyncio

from PIL import Image

from media_toolkit import server


def _text(result):
    return result[0].text


def _write_png(path, size=(12, 12)):
    Image.new("RGB", size, (30, 60, 90)).save(path, "PNG")


def test_tool_schemas_expose_resource_bounds():
    tools = asyncio.run(server.handle_list_tools())
    by_name = {tool.name: tool for tool in tools}

    search = by_name["search_stock_media"].inputSchema["properties"]
    assert search["count"]["minimum"] == 1
    assert search["count"]["maximum"] == 80

    resize = by_name["resize_image"].inputSchema["properties"]
    assert resize["width"]["minimum"] == 1
    assert resize["width"]["maximum"] == 8192
    assert resize["height"]["minimum"] == 1
    assert resize["height"]["maximum"] == 8192

    collage = by_name["create_collage"].inputSchema["properties"]
    assert collage["image_paths"]["minItems"] == 1
    assert collage["image_paths"]["maxItems"] == 50
    assert collage["columns"]["minimum"] == 1
    assert collage["columns"]["maximum"] == 20
    assert collage["spacing"]["minimum"] == 0
    assert collage["spacing"]["maximum"] == 512


def test_resize_rejects_input_overwrite(tmp_path):
    image_path = tmp_path / "source.png"
    _write_png(image_path)
    original = image_path.read_bytes()

    result = asyncio.run(
        server._tool_resize_image(
            {
                "image_path": str(image_path),
                "width": 6,
                "height": 6,
                "output_path": str(image_path),
            }
        )
    )

    assert "Refusing to overwrite input file" in _text(result)
    assert image_path.read_bytes() == original


def test_resize_writes_new_output_and_returns_small_preview(tmp_path):
    image_path = tmp_path / "source.png"
    output_path = tmp_path / "resized.png"
    _write_png(image_path)

    result = asyncio.run(
        server._tool_resize_image(
            {
                "image_path": str(image_path),
                "width": 6,
                "height": 6,
                "output_path": str(output_path),
            }
        )
    )

    assert "Resized (fit): 6x6" in _text(result)
    assert result[1].type == "image"
    with Image.open(output_path) as output:
        assert output.size == (6, 6)


def test_convert_rejects_existing_output(tmp_path):
    image_path = tmp_path / "source.png"
    output_path = tmp_path / "result.webp"
    _write_png(image_path)
    output_path.write_bytes(b"keep me")

    result = asyncio.run(
        server._tool_convert_format(
            {
                "image_path": str(image_path),
                "output_format": "webp",
                "output_path": str(output_path),
            }
        )
    )

    assert "Refusing to overwrite existing file" in _text(result)
    assert output_path.read_bytes() == b"keep me"


def test_convert_rejects_mismatched_output_extension(tmp_path):
    image_path = tmp_path / "source.png"
    output_path = tmp_path / "result.jpg"
    _write_png(image_path)

    result = asyncio.run(
        server._tool_convert_format(
            {
                "image_path": str(image_path),
                "output_format": "png",
                "output_path": str(output_path),
            }
        )
    )

    assert "output_path must use .png extension" in _text(result)
    assert not output_path.exists()


def test_resize_rejects_oversized_dimensions_before_loading():
    result = asyncio.run(
        server._tool_resize_image(
            {
                "image_path": "/missing.png",
                "width": 8193,
                "height": 10,
            }
        )
    )

    assert "width and height must be integers between 1 and 8192" in _text(result)


def test_collage_rejects_too_many_images_before_loading():
    result = asyncio.run(
        server._tool_create_collage(
            {
                "image_paths": [f"/missing-{index}.png" for index in range(51)],
                "columns": 2,
                "spacing": 10,
            }
        )
    )

    assert "image_paths must contain between 1 and 50 files" in _text(result)


def test_search_rejects_out_of_range_count(monkeypatch):
    monkeypatch.setattr(server, "PEXELS_API_KEY", "configured")

    result = asyncio.run(
        server._tool_search_stock_media(
            {
                "query": "landscape",
                "count": 0,
            }
        )
    )

    assert "count must be an integer between 1 and 80" in _text(result)


def test_collage_rejects_out_of_range_layout_before_loading():
    columns_result = asyncio.run(
        server._tool_create_collage(
            {
                "image_paths": ["/missing.png"],
                "columns": 21,
                "spacing": 10,
            }
        )
    )
    spacing_result = asyncio.run(
        server._tool_create_collage(
            {
                "image_paths": ["/missing.png"],
                "columns": 2,
                "spacing": 513,
            }
        )
    )

    assert "columns must be an integer between 1 and 20" in _text(columns_result)
    assert "spacing must be an integer between 0 and 512" in _text(spacing_result)


def test_inline_preview_is_omitted_above_limit(monkeypatch):
    monkeypatch.setattr(server, "MAX_INLINE_IMAGE_BYTES", 4)

    result = server._inline_image_content(b"12345", "image/png")

    assert result.type == "text"
    assert "Inline preview omitted" in result.text


def test_collage_rejects_excessive_canvas_before_allocation(monkeypatch, tmp_path):
    first = tmp_path / "first.png"
    second = tmp_path / "second.png"
    _write_png(first, size=(100, 100))
    _write_png(second, size=(100, 100))
    monkeypatch.setattr(server, "MAX_COLLAGE_PIXELS", 1_000)

    result = asyncio.run(
        server._tool_create_collage(
            {
                "image_paths": [str(first), str(second)],
                "columns": 2,
                "spacing": 0,
            }
        )
    )

    assert "Collage output too large" in _text(result)
