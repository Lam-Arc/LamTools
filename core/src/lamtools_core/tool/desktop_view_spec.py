"""Portable model-facing schema for the Windows-only read tool."""

TOOL_NAME = "desktop_view"
MAX_WINDOW_TITLE = 180

TOOL_SPEC = {
    "name": TOOL_NAME,
    "description": (
        "只查看本机 Windows 的一个窗口，适合看布局、图标、位置或变化。"
        "省略 window_title 查看此刻前台；否则按标题匹配，找不到或不唯一会说明。"
        "无需先开 computer_use，不切前台、不点击、不启动 OCR。"
        "支持图片的模型会直接看到图，无需重新读文件；图像不可用时按正常图片降级路径返回文字与路径。"
        "要在该窗口内画标注，使用返回的 view_id；已看到所需内容时不要重复截图。"
        "如果用户明确要求给前台正在播放的视频做实时旁白，可传 follow_playback=true；会给 follow_id，每次 desktop_subtitle 带回它即可播放一句并拿下一帧，三句后自动结束。"
    ),
    "input_schema": {
        "type": "object", "additionalProperties": False,
        "properties": {
            "follow_playback": {
                "type": "boolean",
                "description": "只在用户要求为此刻正在播放的前台视频实时旁白时用 true；其它任务留空。",
            },
            "window_title": {
                "type": "string", "minLength": 1, "maxLength": MAX_WINDOW_TITLE,
                "description": "可省略或传 null（当前前台）；否则给已有窗口标题或唯一片段，不区分大小写，精确标题优先。",
            },
        },
        "required": [],
    },
}
