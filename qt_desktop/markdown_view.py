"""Zero-dependency Markdown-to-HTML renderer for the AI learning assistant."""
import html
import re

from ui import resolved_fonts

_INLINE_CODE_RE = re.compile(r"`([^`\n]+)`")
_LINK_RE = re.compile(r"\[([^\]]+)\]\((https?://[^)\s]+)\)")
_BOLD_ITALIC_RE = re.compile(r"\*\*\*([^\n*]+?)\*\*\*")
_BOLD_RE = re.compile(r"\*\*([^\n*]+?)\*\*|__([^\n_]+?)__")
_ITALIC_RE = re.compile(r"(?<!\*)\*([^\n*]+?)\*(?!\*)")
_ORDERED_RE = re.compile(r"^\s*(\d+)[.)]\s+(.*)$")
_UNORDERED_RE = re.compile(r"^\s*[-*•]\s+(.*)$")
_HEADING_RE = re.compile(r"^(#{1,4})\s+(.*)$")
_HR_RE = re.compile(r"^\s*(?:-{3,}|\*{3,}|_{3,})\s*$")
_TABLE_SEP_RE = re.compile(r"^\s*\|?(?:\s*:?-{2,}:?\s*\|)+\s*:?-{2,}:?\s*\|?\s*$")


def _split_table_row(line: str) -> list[str]:
    stripped = line.strip()
    if stripped.startswith("|"):
        stripped = stripped[1:]
    if stripped.endswith("|"):
        stripped = stripped[:-1]
    return [cell.strip() for cell in stripped.split("|")]


def _format_inline(text: str, colors: dict, mono_css: str) -> str:
    escaped = html.escape(text, quote=True)
    tokens: list[str] = []

    def stash(fragment: str) -> str:
        idx = len(tokens)
        tokens.append(fragment)
        return f"\x00TOK{idx}\x00"

    def replace_code(match: re.Match) -> str:
        code = match.group(1)
        style = (
            f"background-color:{colors['code_bg']}; color:{colors['ink']}; "
            f"font-family:{mono_css}; font-size:13px; "
            f"padding:1px 5px; border-radius:4px;"
        )
        return stash(f"<code style=\"{style}\">{code}</code>")

    def replace_link(match: re.Match) -> str:
        label_text, url = match.group(1), match.group(2)
        return stash(
            f"<a href=\"{url}\" style=\"color:{colors['accent']}; text-decoration:none; font-weight:600;\">{label_text}</a>"
        )

    escaped = _INLINE_CODE_RE.sub(replace_code, escaped)
    escaped = _LINK_RE.sub(replace_link, escaped)
    escaped = _BOLD_ITALIC_RE.sub(lambda m: f"<b><i>{m.group(1)}</i></b>", escaped)
    escaped = _BOLD_RE.sub(lambda m: f"<b>{m.group(1) or m.group(2)}</b>", escaped)
    escaped = _ITALIC_RE.sub(lambda m: f"<i>{m.group(1)}</i>", escaped)
    for idx, fragment in enumerate(tokens):
        escaped = escaped.replace(f"\x00TOK{idx}\x00", fragment)
    return escaped


def render_markdown_html(text: str, colors: dict) -> str:
    """Convert Markdown text to clean, theme-aware HTML suitable for QTextEdit."""
    if not text:
        return ""
    fonts = resolved_fonts()
    mono_css = fonts["mono"]
    display_css = fonts["display"]
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    out: list[str] = []
    i = 0
    n = len(lines)

    while i < n:
        line = lines[i]
        stripped = line.strip()

        if not stripped:
            i += 1
            continue

        # Fenced code block
        if stripped.startswith("```"):
            lang = stripped[3:].strip()
            i += 1
            code_lines: list[str] = []
            while i < n and not lines[i].strip().startswith("```"):
                code_lines.append(html.escape(lines[i]))
                i += 1
            if i < n:
                i += 1
            code_html = "<br/>".join(line_html.replace("  ", "&nbsp;&nbsp;") for line_html in code_lines)
            lang_badge = (
                f"<div style=\"font-size:11px; color:{colors['mute']}; margin-bottom:4px;\">{html.escape(lang)}</div>"
                if lang else ""
            )
            out.append(
                f"<table width=\"100%\" cellspacing=\"0\" cellpadding=\"10\" "
                f"style=\"margin:6px 0 8px 0; background-color:{colors['code_bg']}; "
                f"border:1px solid {colors['border']}; border-radius:8px;\">"
                f"<tr><td style=\"font-family:{mono_css}; font-size:13px; "
                f"line-height:1.5; color:{colors['ink']};\">{lang_badge}{code_html}</td></tr></table>"
            )
            continue

        # Horizontal rule
        if _HR_RE.match(line):
            out.append(
                f"<hr style=\"border:0; border-top:1px solid {colors['border']}; margin:10px 0;\"/>"
            )
            i += 1
            continue

        # Heading
        heading = _HEADING_RE.match(stripped)
        if heading:
            level = len(heading.group(1))
            sizes = {1: "17px", 2: "15.5px", 3: "14.5px", 4: "14px"}
            top = "12px" if out else "4px"
            content = _format_inline(heading.group(2).strip(), colors, mono_css)
            out.append(
                f"<div style=\"font-family:{display_css}; "
                f"font-size:{sizes[level]}; font-weight:700; color:{colors['ink']}; "
                f"margin:{top} 0 5px 0; line-height:1.4;\">{content}</div>"
            )
            i += 1
            continue

        # GFM table
        if "|" in line and i + 1 < n and _TABLE_SEP_RE.match(lines[i + 1]):
            headers = _split_table_row(line)
            i += 2
            body_rows: list[list[str]] = []
            while i < n and "|" in lines[i] and lines[i].strip():
                body_rows.append(_split_table_row(lines[i]))
                i += 1
            col_count = max([len(headers), *(len(r) for r in body_rows)], default=1)
            th_cells = "".join(
                f"<th align=\"left\" style=\"background-color:{colors['sheet']}; color:{colors['ink']}; "
                f"font-weight:700; font-size:13px; padding:6px 10px; "
                f"border-bottom:1px solid {colors['border_strong']}; border-right:1px solid {colors['border']};\">"
                f"{_format_inline(headers[c] if c < len(headers) else '', colors, mono_css)}</th>"
                for c in range(col_count)
            )
            tr_html = [f"<tr>{th_cells}</tr>"]
            for row_idx, row in enumerate(body_rows):
                row_bg = colors["faint"] if row_idx % 2 else colors["sheet"]
                tds = "".join(
                    f"<td style=\"background-color:{row_bg}; color:{colors['ink_soft']}; "
                    f"font-size:13.5px; padding:6px 10px; line-height:1.5; "
                    f"border-top:1px solid {colors['border']}; border-right:1px solid {colors['border']};\">"
                    f"{_format_inline(row[c] if c < len(row) else '', colors, mono_css)}</td>"
                    for c in range(col_count)
                )
                tr_html.append(f"<tr>{tds}</tr>")
            out.append(
                f"<table width=\"100%\" cellspacing=\"0\" cellpadding=\"0\" "
                f"style=\"margin:6px 0 10px 0; border-collapse:collapse; border:1px solid {colors['border']};\">"
                f"{''.join(tr_html)}</table>"
            )
            continue

        # Blockquote
        if stripped.startswith(">"):
            quote_lines: list[str] = []
            while i < n and lines[i].strip().startswith(">"):
                quote_lines.append(_format_inline(lines[i].strip().lstrip(">").strip(), colors, mono_css))
                i += 1
            out.append(
                f"<table width=\"100%\" cellspacing=\"0\" cellpadding=\"0\" "
                f"style=\"margin:6px 0 8px 0; background-color:{colors['sheet']}; "
                f"border-left:3px solid {colors['accent']};\">"
                f"<tr><td style=\"padding:6px 12px; color:{colors['ink_soft']}; font-size:13.5px; line-height:1.6;\">"
                f"{'<br/>'.join(quote_lines)}</td></tr></table>"
            )
            continue

        # Unordered list
        if _UNORDERED_RE.match(line):
            items: list[str] = []
            while i < n:
                match = _UNORDERED_RE.match(lines[i])
                if not match:
                    break
                items.append(
                    f"<li style=\"margin:2px 0; line-height:1.6;\">{_format_inline(match.group(1), colors, mono_css)}</li>"
                )
                i += 1
            out.append(
                f"<ul style=\"margin:4px 0 8px 0; padding-left:20px; color:{colors['ink']};\">{''.join(items)}</ul>"
            )
            continue

        # Ordered list (render explicit item numbers so blank lines never reset to 1. 1. 1.)
        if _ORDERED_RE.match(line):
            rows: list[str] = []
            while i < n:
                match = _ORDERED_RE.match(lines[i])
                if match:
                    num, body = match.group(1), _format_inline(match.group(2), colors, mono_css)
                    rows.append(
                        f"<tr><td width=\"24\" valign=\"top\" style=\"padding:2px 4px 2px 2px; "
                        f"font-weight:700; color:{colors['accent']}; line-height:1.6;\">{num}.</td>"
                        f"<td valign=\"top\" style=\"padding:2px 0; color:{colors['ink']}; line-height:1.6;\">{body}</td></tr>"
                    )
                    i += 1
                elif not lines[i].strip() and i + 1 < n and _ORDERED_RE.match(lines[i + 1]):
                    i += 1
                else:
                    break
            out.append(
                f"<table width=\"100%\" cellspacing=\"0\" cellpadding=\"0\" style=\"margin:3px 0 7px 0;\">{''.join(rows)}</table>"
            )
            continue

        # Paragraph
        para_lines: list[str] = []
        while i < n:
            cur = lines[i]
            cur_stripped = cur.strip()
            if (
                not cur_stripped
                or cur_stripped.startswith("```")
                or cur_stripped.startswith(">")
                or _HEADING_RE.match(cur_stripped)
                or _HR_RE.match(cur)
                or _UNORDERED_RE.match(cur)
                or _ORDERED_RE.match(cur)
                or ("|" in cur and i + 1 < n and _TABLE_SEP_RE.match(lines[i + 1]))
            ):
                break
            para_lines.append(_format_inline(cur.lstrip(), colors, mono_css))
            i += 1
        if para_lines:
            out.append(
                f"<p style=\"margin:4px 0 8px 0; line-height:1.65; color:{colors['ink']};\">{'<br/>'.join(para_lines)}</p>"
            )

    return "".join(out)


def _format_user_text(text: str, colors: dict) -> str:
    raw = text.replace("\r\n", "\n").replace("\r", "\n")
    marker = "【原文材料】\n" if "【原文材料】\n" in raw else ("\n\n材料\n" if "\n\n材料\n" in raw else "")
    if not marker:
        escaped = html.escape(raw, quote=True).replace("\n", "<br/>")
        return f"<div style=\"line-height:1.6; color:{colors['ink']}; font-size:14px;\">{escaped}</div>"

    head, material = raw.split(marker, 1)
    head_html = re.sub(
        r"(【[^】\n]+】)",
        rf"<span style=\"color:{colors['accent']}; font-weight:700;\">\1</span>",
        html.escape(head.strip(), quote=True),
    ).replace("\n", "<br/>")
    mat_clean = material.strip()
    if len(mat_clean) > 360:
        preview = f"{mat_clean[:360].rstrip()}……（已附完整原文，共 {len(mat_clean)} 字）"
    else:
        preview = mat_clean
    mat_html = html.escape(preview, quote=True).replace("\n", "<br/>")
    return (
        f"<div style=\"line-height:1.6; color:{colors['ink']}; font-size:14px;\">{head_html}</div>"
        f"<table width=\"100%\" cellspacing=\"0\" cellpadding=\"0\" "
        f"style=\"margin-top:8px; background-color:{colors['sheet']}; border-left:2px solid {colors['border_strong']};\">"
        f"<tr><td style=\"padding:6px 10px; font-size:12.5px; line-height:1.5; color:{colors['mute']};\">"
        f"<span style=\"color:{colors['ink_soft']}; font-weight:700;\">所附原文材料</span><br/>{mat_html}"
        f"</td></tr></table>"
    )


def _render_tool_trace(tools: list[dict], colors: dict) -> str:
    if not tools:
        return ""
    rows: list[str] = []
    for entry in tools:
        label = html.escape(str(entry.get("label") or entry.get("tool") or ""))
        detail = html.escape(str(entry.get("detail") or ""))
        running = entry.get("status") == "running"
        badge_color = colors["accent"] if running else colors["success"]
        glyph = "●" if running else "✓"
        suffix = "…" if running else ""
        detail_html = f" <span style=\"color:{colors['mute']};\">({detail})</span>" if detail else ""
        rows.append(
            f"<div style=\"margin:1px 0;\">"
            f"<span style=\"color:{badge_color}; font-weight:700;\">{glyph}</span> "
            f"<span style=\"color:{colors['ink_soft']};\">{label}{suffix}</span>{detail_html}</div>"
        )
    return (
        f"<table width=\"100%\" cellspacing=\"0\" cellpadding=\"0\" "
        f"style=\"margin:2px 0 8px 0; background-color:{colors['sheet']}; border:1px solid {colors['border']};\">"
        f"<tr><td style=\"padding:6px 10px; font-size:12px; line-height:1.5;\">"
        f"{''.join(rows)}</td></tr></table>"
    )


def render_chat_document(
    messages: list[dict],
    colors: dict,
    streaming: tuple | None = None,
) -> str:
    """Render full chat transcript HTML with user and assistant bubbles."""
    turns: list[tuple[str, str, bool, list[dict]]] = []
    for item in messages:
        is_user = item.get("role") == "user"
        title = item.get("title") or ("我" if is_user else "AI 学习助手")
        tools = [] if is_user else (item.get("tools") or [])
        turns.append((title, item.get("content", ""), is_user, tools))
    if streaming is not None:
        if isinstance(streaming, tuple):
            s_title = streaming[0]
            s_text = streaming[1]
            s_tools = streaming[2] if len(streaming) > 2 else []
        else:
            s_title, s_text, s_tools = "AI 学习助手", str(streaming), []
        turns.append((s_title, s_text, False, s_tools))

    blocks: list[str] = []
    for title, content, is_user, tools in turns:
        align = "right" if is_user else "left"
        width = "74%" if is_user else "90%"
        bg = colors["selected"] if is_user else colors["faint"]
        border = colors["selected_border"] if is_user else colors["border"]
        tool_html = "" if is_user else _render_tool_trace(tools, colors)
        body_html = _format_user_text(content, colors) if is_user else render_markdown_html(content, colors)
        if not body_html:
            body_html = f"<span style=\"color:{colors['mute']};\">…</span>"
        blocks.append(
            f"<table width=\"100%\" cellspacing=\"0\" cellpadding=\"0\" style=\"margin:0 0 12px 0;\">"
            f"<tr><td align=\"{align}\">"
            f"<table width=\"{width}\" cellspacing=\"0\" cellpadding=\"0\" "
            f"style=\"background-color:{bg}; border:1px solid {border}; border-radius:10px;\">"
            f"<tr><td style=\"padding:11px 15px;\">"
            f"<div style=\"font-size:12px; font-weight:700; color:{colors['accent']}; margin-bottom:5px;\">"
            f"{html.escape(title)}</div>"
            f"{tool_html}{body_html}"
            f"</td></tr></table>"
            f"</td></tr></table>"
        )

    ui_css = resolved_fonts()["ui"]
    return (
        f"<html><body style=\"margin:0; padding:0; font-family:{ui_css}; "
        f"font-size:14px; color:{colors['ink']};\">"
        f"{''.join(blocks)}</body></html>"
    )
