# Apple Music MCP

[English](README.md)

这是一个面向 macOS 本机“音乐”应用的安全、结构化 Model Context Protocol 服务。
它允许 MCP 客户端读取曲库、分析与管理歌单、控制播放、修改允许的元数据，并保存
本地审计记录。它不调用 Apple Music 在线目录 API，也不会开放网络端口。

## 主要能力

- 使用 Music 稳定的 `persistent ID` 返回结构化 JSON
- 为大型曲库和歌单提供不透明游标分页
- 内置重复项、统计、喜爱、最近加入、长期未播和播放次数分析
- 管理歌单与文件夹，修改元数据，下载云端歌曲，导入本地文件并导出歌单
- 控制播放、音量、随机、循环、EQ 和 AirPlay
- 所有 Music 资料库写入必须先预览、后执行
- 10 分钟有效的一次性令牌和乐观并发校验
- 受管回收文件夹、SQLite 审计历史和尽力撤销
- 不拼接 shell 或 JXA 代码：Python 只向固定 bridge 传递有大小限制的 base64 JSON

## 环境要求

- macOS 13 或更高版本，并安装“音乐”应用
- Python 3.11 至 3.13
- 支持 stdio MCP server 的客户端
- 推荐使用 [`uv`](https://docs.astral.sh/uv/)

如未安装 `uv`：

```bash
brew install uv
```

## 安装与运行

在源码目录中：

```bash
uv sync
uv run apple-music-mcp
```

包发布后可以直接运行：

```bash
uvx apple-music-mcp
```

服务仅使用 stdio，不会监听 TCP 端口。

### Codex 配置

本地开发时，在 `~/.codex/config.toml` 中添加：

```toml
[mcp_servers.apple_music]
command = "/Users/kz/Documents/Codex/2026-08-03/mcp-applemusic-py-https-github-com/work/apple-music-mcp/.venv/bin/apple-music-mcp"
```

包发布后可改用：

```toml
[mcp_servers.apple_music]
command = "/opt/homebrew/bin/uvx"
args = ["apple-music-mcp"]
```

### Claude Desktop 配置

```json
{
  "mcpServers": {
    "apple_music": {
      "command": "/opt/homebrew/bin/uvx",
      "args": ["apple-music-mcp"]
    }
  }
}
```

首次调用时，macOS 可能询问是否允许 MCP 客户端控制“音乐”。请在
“系统设置 > 隐私与安全性 > 自动化”中授权。权限属于启动 MCP 的宿主应用，
并不单独属于这个 Python 包。

## 工具

### 曲库与歌单

| 工具 | 用途 |
| --- | --- |
| `music_health` | 检查 macOS、Music、JXA 及可写歌单类型 |
| `music_get_player_state` | 读取当前播放状态与歌曲 |
| `music_get_library_summary` | 读取曲库和歌单数量 |
| `music_list_playlists` | 分页读取歌单类型、父级与能力 |
| `music_get_playlist` | 根据 persistent ID 获取单个歌单 |
| `music_list_playlist_tracks` | 按当前顺序分页读取歌单曲目 |
| `music_search_tracks` | 搜索、筛选、排序和分页读取本地歌曲 |
| `music_get_tracks` | 按输入顺序解析一组歌曲 ID |
| `music_analyze_library` | 对整个曲库或指定歌单执行确定性分析 |

### 播放控制

| 工具 | 用途 |
| --- | --- |
| `music_list_playback_targets` | 查询 AirPlay 输出和 EQ 预设 |
| `music_control_playback` | 播放、暂停、停止、跳转与切歌 |
| `music_set_playback_options` | 设置音量、静音、随机、循环、EQ 和输出设备 |

### 安全变更

| 工具 | 用途 |
| --- | --- |
| `music_plan_changes` | 校验变更并返回预览和批准令牌 |
| `music_get_change_plan` | 查询计划状态，不泄露令牌哈希 |
| `music_cancel_change_plan` | 取消待执行计划 |
| `music_apply_changes` | 执行已明确批准且状态未漂移的计划 |
| `music_list_changes` | 分页读取经过脱敏的持久化审计历史 |
| `music_plan_undo` | 为历史变更中可逆的部分生成撤销计划 |

服务还提供 `organize_library`、`clean_playlist`、`build_playlist` prompts，
以及 `music://capabilities`、`music://safety` resources。

## 安全写入流程

所有资料库写入都分为两次调用。计划阶段读取目标状态、校验对象类型和路径，
然后返回短期令牌：

```json
{
  "operations": [
    {
      "type": "playlist.create",
      "name": "专注工作",
      "description": "从本机曲库挑选",
      "track_ids": ["A1B2C3D4", "E5F6A7B8"]
    }
  ]
}
```

客户端必须把预览展示给用户并获得明确批准，之后才能把返回的 `plan_id` 和
`approval_token` 传给 `music_apply_changes`。执行前会重新读取所有目标；如果 Music
在此期间发生变化，工具返回 `STALE_PLAN`，要求重新生成计划。

支持的操作类型：

- `playlist.create`、`playlist.update`、`playlist.add_tracks`、`playlist.remove_tracks`
- `playlist.rebuild`、`playlist.archive`、`playlist.restore`、`playlist.purge`
- `folder.create`、`track.update`、`track.download`、`file.import`、`playlist.export`

只有普通用户歌单和文件夹可写；资料库、智能、Genius、订阅及系统歌单只读。
重建已有歌单时会创建按目标顺序排列的新歌单并归档原歌单，因此 persistent ID 会变化。

归档会把歌单移动到服务管理的 `MCP Trash` 文件夹。永久清除只接受已位于该文件夹
中的对象，并且必须提供计划返回的第二确认短语。服务永远不会删除 Music 曲库歌曲或源文件。

## 元数据策略

`track.update` 支持常用标签、排序标签、评分/喜爱状态、播放偏好以及古典音乐作品和乐章字段。
它拒绝修改 ID、文件位置、封面、账户信息、播放/跳过历史、日期和 Music 只读字段。
过长或类型错误的值会在计划阶段被拒绝。默认歌曲结果不包含歌词；只有在 `fields` 中
显式请求 `lyrics` 时才会返回。

导入仅接受已存在的绝对普通文件路径。导出要求绝对路径、父目录已存在且可写，默认拒绝覆盖。
撤销导入时只会从目标歌单移除成员，不会删除已经加入 Music 曲库的项目。

## 审计与隐私

计划和变更状态保存在：

```text
~/Library/Application Support/apple-music-mcp/state.sqlite3
```

目录和数据库权限分别为 `0700`、`0600`。历史默认保留 30 天和最近 500 次变更。
日志只写 stderr，不记录完整歌曲列表、歌词或文件内容。为了支持撤销，数据库可能保存被修改字段的旧值；
请保护当前 macOS 账户，不再需要历史时可以删除该数据库。

撤销属于尽力恢复：曲目成员可以恢复，但 Music 可能把它们追加到不同顺序。
永久清除、下载和导出无法撤销；导入撤销不会删除曲库项目。

## 常见错误码

- `AUTOMATION_PERMISSION_DENIED`
- `UNSUPPORTED_PLATFORM`
- `NOT_FOUND`
- `READ_ONLY_PLAYLIST`
- `VALIDATION_ERROR`
- `PLAN_EXPIRED`、`PLAN_NOT_PENDING`、`INVALID_APPROVAL_TOKEN`
- `STALE_PLAN`
- `IRREVERSIBLE_CONFIRMATION_REQUIRED`、`PURGE_REQUIRES_TRASH`
- `MUSIC_TIMEOUT`、`MUSIC_ERROR`、`APPLY_FAILED`

预期错误仍使用统一结构化结果返回：`ok` 为 `false`，具体信息位于 `data.error`。

## 开发与验证

```bash
uv sync
uv run pytest
uv run ruff check .
uv run ruff format --check .
uv run pyright
uv build
```

只读真实测试使用 `integration` 标记；隔离写入测试使用 `integration_write` 标记。
写入测试只创建唯一命名的对象，记录其准确 persistent ID，并且只清理这些对象。
除非显式选择，否则这两类测试都不会运行。

## 明确限制

- 只操作本机 Music，不搜索 Apple Music 在线目录，也不接入 MusicKit
- 不提供 HTTP/SSE 服务模式
- 不删除曲库歌曲，不做转码、封面写入或窗口/选择自动化
- Music 没有安全的曲目原地重排接口；重建会改变歌单身份
- AirPlay 和订阅歌曲行为取决于当前 Music 状态与 Apple Music 账户

## 许可

MIT
