# Media Toolkit MCP Server

<p align="center">
  <!-- Banner placeholder -->
  <strong>AI 助手本地图片处理工具箱</strong>
</p>

<p align="center">
  <a href="https://opensource.org/licenses/MIT"><img src="https://img.shields.io/badge/License-MIT-yellow.svg" alt="License: MIT"></a>
  <a href="https://www.python.org/downloads/"><img src="https://img.shields.io/badge/python-3.10+-blue.svg" alt="Python 3.10+"></a>
  <a href="https://modelcontextprotocol.io/"><img src="https://img.shields.io/badge/MCP-compatible-green.svg" alt="MCP"></a>
  <img src="https://img.shields.io/badge/version-1.0.0-blue.svg" alt="Version 1.0.0">
</p>

<p align="center">
  抠图、素材搜索、缩放、格式转换、拼图 — 五大图片处理工具。<br>
  全部免费且本地运行，无需付费云 API（仅素材搜索需要免费的 Pexels Key）。<br>
  支持 Claude Code、Claude Desktop、Cursor 及所有 MCP 兼容客户端。
</p>

<p align="center">
  <a href="README.md">English</a>
</p>

## 特性

- **5 个工具** — `remove_background`（抠图）、`search_stock_media`（素材搜索）、`resize_image`（缩放）、`convert_format`（格式转换）、`create_collage`（拼图）
- **免费且本地** — 图片处理无需付费云 API
- **AI 抠图** — 基于 rembg（U2Net 模型），完全在本地运行
- **素材搜索** — 通过 Pexels 搜索百万级免费图片（免费 API Key）
- **智能缩放** — 支持适应、填充、裁剪三种模式
- **格式转换** — PNG、JPG、WebP 互转，SVG 转 PNG
- **拼图** — 将多张图片排列成可自定义的网格
- 输出图片自动保存到磁盘，带时间戳命名

## 架构

```
用户提示词 → AI 助手（Claude / Cursor）→ MCP Server → 本地处理（Pillow / rembg）
                                            ↓
                                      保存到磁盘 + 展示图片
```

### 工作原理

所有图片处理均在本地使用 Python 库完成：

| 工具 | 使用库 | 云 API？ | 说明 |
|---|---|---|---|
| `remove_background` | rembg（U2Net） | 否 | 首次使用自动下载模型（~170MB） |
| `search_stock_media` | httpx | Pexels API（免费） | 需要免费 API Key |
| `resize_image` | Pillow | 否 | 适应、填充、裁剪模式 |
| `convert_format` | Pillow | 否 | PNG/JPG/WebP/SVG 转 PNG |
| `create_collage` | Pillow | 否 | 网格布局，可调间距 |

## 快速开始

**1. 克隆并安装**

```bash
git clone https://github.com/kevinten-ai/mcp-media-toolkit.git
cd mcp-media-toolkit
uv sync
```

抠图功能是可选依赖，因为它使用的机器学习依赖明显大于核心服务：

```bash
uv sync --extra background-removal
```

**2.（可选）获取免费 Pexels API Key** — 访问 https://www.pexels.com/api/ → 注册 → 复制 Key

**3. 配置 MCP**

<details>
<summary><b>Claude Code（命令行）</b></summary>

```bash
# 不配置 Pexels（所有本地工具无需任何 API Key 即可使用）
claude mcp add --transport stdio mcp-media-toolkit \
  -- uv --directory /path/to/mcp-media-toolkit run media-toolkit

# 配置 Pexels 素材搜索
claude mcp add --transport stdio mcp-media-toolkit \
  --env PEXELS_API_KEY=你的pexels_key \
  -- uv --directory /path/to/mcp-media-toolkit run media-toolkit
```
</details>

<details>
<summary><b>Claude Desktop / Cursor（JSON 配置）</b></summary>

```json
{
  "mcpServers": {
    "mcp-media-toolkit": {
      "command": "uv",
      "args": ["--directory", "/path/to/mcp-media-toolkit", "run", "media-toolkit"],
      "env": {
        "PEXELS_API_KEY": "你的pexels_key"
      }
    }
  }
}
```
</details>

**4. 使用** — 直接用自然语言告诉 AI 助手：

```
"把这张图的背景去掉"
"搜索山景风光的素材图片"
"把图片缩放到 1920x1080，用填充模式"
"把 image.png 转成 WebP 格式"
"把这 6 张图拼成 3 列的拼图"
```

输出图片自动保存到 `output/` 目录。

## 工具

### remove_background — AI 抠图

使用 rembg 库（U2Net 模型）去除图片背景。完全在本地运行。

```
remove_background(image_path="/path/to/photo.png")
remove_background(image_path="photo.jpg", output_path="/custom/output/result.png")
```

| 参数 | 必填 | 说明 |
|---|---|---|
| `image_path` | 是 | 输入图片路径 |
| `output_path` | 否 | 自定义输出路径（省略则自动生成） |

> **提示：** 首次调用会下载 U2Net 模型（~170MB），后续调用很快。

### search_stock_media — 免费素材搜索

通过 Pexels API 搜索百万级免费图片素材。

```
search_stock_media(query="sunset beach")
search_stock_media(query="办公空间", count=10, orientation="landscape")
```

| 参数 | 必填 | 说明 |
|---|---|---|
| `query` | 是 | 搜索关键词（如 "sunset beach"） |
| `count` | 否 | 返回数量（默认 5，最大 80） |
| `orientation` | 否 | 方向过滤：`landscape`（横版）、`portrait`（竖版）、`square`（方形） |

返回图片 URL（原始、大、中等尺寸）及摄影师署名信息。

### resize_image — 缩放裁剪

三种缩放模式：

```
resize_image(image_path="photo.png", width=1920, height=1080)
resize_image(image_path="photo.png", width=800, height=800, mode="fill")
resize_image(image_path="photo.png", width=500, height=500, mode="crop")
```

| 参数 | 必填 | 说明 |
|---|---|---|
| `image_path` | 是 | 输入图片路径 |
| `width` | 是 | 目标宽度（像素） |
| `height` | 是 | 目标高度（像素） |
| `mode` | 否 | `fit`（默认，适应）、`fill`（填充+裁剪）、`crop`（居中裁剪） |
| `output_path` | 否 | 自定义输出路径 |

**模式说明：**
- **fit** — 缩放至目标范围内，保持比例。结果可能小于目标尺寸。
- **fill** — 缩放至覆盖目标范围，然后居中裁剪。结果正好是目标尺寸。
- **crop** — 直接从原图居中裁剪到目标尺寸（不缩放）。

### convert_format — 格式转换

PNG、JPG、WebP 互转，也支持 SVG 转 PNG（需要 cairosvg）。

```
convert_format(image_path="photo.png", output_format="webp")
convert_format(image_path="icon.svg", output_format="png")
convert_format(image_path="photo.webp", output_format="jpg")
```

| 参数 | 必填 | 说明 |
|---|---|---|
| `image_path` | 是 | 输入图片路径 |
| `output_format` | 是 | 目标格式：`png`、`jpg`、`webp` |
| `output_path` | 否 | 自定义输出路径 |

> **提示：** 将 RGBA 图片转为 JPEG 时，会自动将透明区域合成为白色背景。

### create_collage — 网格拼图

将多张图片排列成网格布局。

```
create_collage(image_paths=["a.png", "b.png", "c.png", "d.png"])
create_collage(image_paths=["a.png", "b.png", "c.png"], columns=3, spacing=20)
```

| 参数 | 必填 | 说明 |
|---|---|---|
| `image_paths` | 是 | 图片文件路径列表 |
| `columns` | 否 | 网格列数（默认 2） |
| `spacing` | 否 | 图片间距，像素（默认 10） |
| `output_path` | 否 | 自定义输出路径 |

图片自动缩放以适应网格中的统一单元格。

### 安全限制

- 缩放宽高必须在 1–8192 像素之间。
- 拼图支持 1–50 张图片、1–20 列和 0–512 像素间距。
- Pexels 每次返回 1–80 条结果。
- 拼图画布上限为 4000 万像素。
- MCP 内联图片预览上限为 5 MiB；更大的结果仍可通过返回的文件路径访问。
- 自定义 `output_path` 必须使用目标格式对应的扩展名、不得等于任一输入路径，且目标文件不能已存在。工具不会覆盖源图片或已有输出。

## 环境变量

| 变量 | 必填 | 默认值 | 说明 |
|---|---|---|---|
| `PEXELS_API_KEY` | 否* | — | Pexels API Key，用于素材搜索。*仅 `search_stock_media` 工具需要。免费获取：[pexels.com/api](https://www.pexels.com/api/) |
| `IMAGE_OUTPUT_DIR` | 否 | `./output` | 输出图片保存目录 |

## 自定义输出目录

```bash
--env IMAGE_OUTPUT_DIR=/你的/图片/保存/路径
```

图片以微秒时间戳命名保存：`rembg_20260331_143022_123456.png`、`resize_20260331_143055_123456.jpg` 等。

## 常见问题排查

### 常见错误

| 错误 | 根因 | 解决方案 |
|---|---|---|
| `PEXELS_API_KEY is required` | 素材搜索缺少 API Key | 在 [pexels.com/api](https://www.pexels.com/api/) 免费获取并设置 `PEXELS_API_KEY` |
| `Image not found: /path/to/file` | 文件路径不存在 | 检查文件路径是否正确，文件是否存在 |
| `rembg is not installed` | 缺少可选依赖 | 运行 `uv sync --extra background-removal` |

### 抠图相关

| 问题 | 解决方案 |
|---|---|
| 首次调用非常慢（~30秒） | 正常现象 — rembg 首次使用会下载 U2Net 模型（~170MB），后续调用很快 |
| 抠图效果不理想 | 尝试前景与背景对比度较高的图片。rembg 在主体明确的图片上效果最好 |
| 内存不足 | 大图（>4000px）占用大量内存。先用 `resize_image` 缩小 |

### 格式转换相关

| 问题 | 解决方案 |
|---|---|
| SVG 转换失败 | 安装 cairosvg：`pip install cairosvg`（需要系统安装 Cairo 库） |
| JPEG 输出有黑色区域 | 源图片有透明区域。工具会自动合成白色背景 — 检查输入图片的 Alpha 通道 |
| 不支持 WebP | 确保 Pillow 编译时包含 WebP 支持（大多数安装默认包含） |

### Pexels API 相关

| 问题 | 解决方案 |
|---|---|
| 429 Too Many Requests | 免费版限制 200 次/小时、20,000 次/月。等待或升级 |
| 无搜索结果 | 尝试更宽泛的关键词。Pexels 搜索使用英文关键词效果最好 |

## 前置要求

- **Python 3.10+**
- **[uv](https://docs.astral.sh/uv/)** — 安装命令：`curl -LsSf https://astral.sh/uv/install.sh | sh`

## 本地开发

```bash
git clone https://github.com/kevinten-ai/mcp-media-toolkit.git
cd mcp-media-toolkit

# 安装依赖
uv sync

# 直接运行服务器
uv run media-toolkit
```

### 使用 MCP Inspector 调试

```bash
npx @modelcontextprotocol/inspector uv --directory /path/to/mcp-media-toolkit run media-toolkit
```

## 相关项目

- [mcp-image-gen](https://github.com/kevinten-ai/mcp-image-gen) — 基于 Google Gemini 和 Imagen 的 AI 图片生成 MCP 服务器
- [mcp-video-gen](https://github.com/kevinten-ai/mcp-video-gen) — 多平台 AI 视频生成 MCP 服务器
- [mcp-3d-gen](https://github.com/kevinten-ai/mcp-3d-gen) — AI 3D 模型生成 MCP 服务器

## 许可证

MIT — 详见 [LICENSE](LICENSE)。
