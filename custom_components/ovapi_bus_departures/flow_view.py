"""What the config flow shows besides fields: the progress line and the summary of a stop.

Home Assistant renders flow descriptions as Markdown with a short list of allowed HTML tags. Translations may not
contain HTML, so these pieces go in through placeholders. Names come from OVapi, NDOV or the user: always escaped.
"""
from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from html import escape

from .const import DOMAIN, INTEGRATION_VERSION, STATIC_URL
from .parser import sorted_lines

# Positions on the progress line (static/flow/<language>_<position>.svg, made by scripts/flow_images.py).
# Always the same four stations; the dots between the first two only show while the first one is active.
# The questions before the very first stop are the first station itself, so looking for a stop is always the first dot.
# The last station has two pictures: while the summary is shown, and once the stop is added.
SETUP, SEARCH, WHICH, STOP, SETTINGS, FINISH, DONE = range(7)
MODE_ICONS = {"bus": "🚌", "tram": "🚋", "metro": "🚇", "boat": "⛴️"}
MUTED, RED, GREEN = "#8c8c8c", "#db4437", "#43a047"
SPACE = '<font size="1"><br></font>'  # a little air: margins cannot be set
EMPTY_ROW = '<tr><td colspan="2"><font size="1">&nbsp;</font></td></tr>'  # the same between the rows of a table
LINE_ROW = '<tr><td colspan="2"><hr></td></tr>'

PICTURES = "1205ad9e"  # changes with the pictures, so a browser never keeps old ones (checked by the tests)

Translate = Callable[..., str]


def _image(name: str, extra: str = "") -> str:
    return f'<img src="{STATIC_URL}/flow/{name}.svg?v={INTEGRATION_VERSION}-{PICTURES}{extra}">'


def stepper(language: str, position: int, flow_id: str = "", back: bool = False, line: bool = True) -> str:
    """The progress line, as an image because Home Assistant has nothing of its own for this.

    With the id of the flow in the address our script knows which flow to take back when a step is clicked; with
    ``back`` it also adds a button for that. Without ``line`` nothing is seen, only the script finds the same address:
    a browser shows nothing of a sound without controls, so an image inside it takes no room at all. That one goes in
    front of the first text of a screen, as a paragraph of its own would still leave a gap.
    """
    name, step = (f"{language}_{position}", "") if line else ("blank", f"&amp;step={language}_{position}")
    image = _image(name, f"{step}&amp;flow={flow_id}{'&amp;back=1' if back else ''}" if flow_id else step)
    return image if line else f"<audio>{image}</audio>"


def line_label(line: str, mode: str | None) -> str:
    """'🚌 74': the icon follows the type of transport."""
    return f"{MODE_ICONS.get(mode or 'bus', MODE_ICONS['bus'])}\u00a0{line}"


def assigned(modes: Mapping[str, str], t: Translate) -> str:
    """'🚌 toegewezen buslijnen 56, 350 · 🚇 toegewezen metrolijnen 54': the lines of a stop where nothing departs now."""
    return " · ".join(
        f"{icon} {t(f'flow_assigned_{mode}')} {', '.join(sorted_lines(lines))}"
        for mode, icon in MODE_ICONS.items()
        if (lines := [line for line, kind in modes.items() if kind == mode])
    )


def muted(html: str) -> str:
    """Grey text or icon, readable on both a light and a dark dialog; the value next to it stands out."""
    return f'<font color="{MUTED}">{html}</font>'


def _checked(names: Iterable[str]) -> str:
    """One name per row, with a green check mark in front."""
    mark = f'<font color="{GREEN}"><ha-icon icon="mdi:check"></ha-icon></font>'
    rows = "".join(f'<tr><td width="36">{mark}</td><td>{escape(name)}</td></tr>' for name in names)
    return f'<table role="presentation" border="0">{rows}</table>'


def removed(title: str, names: Iterable[str]) -> str:
    """An orange notice with a red cross per stop that is gone (no table: Markdown would move it out of the notice)."""
    mark = f'<font color="{RED}"><ha-icon icon="mdi:close"></ha-icon></font>'
    lines = "<br>".join(f"{mark}&ensp;{escape(name)}" for name in names)
    return f'<ha-alert alert-type="warning" title="{escape(title)}">{lines}</ha-alert>'


def kept(title: str, names: list[str]) -> str:
    """Only a frame, no colour behind it: what stays asks for no attention."""
    body = f"<b>{escape(title)}</b>{SPACE}{_checked(names)}{SPACE}" if names else muted(escape(title))
    return f'<table width="100%"><tr><td>{SPACE}{body}</td></tr></table>'


def badges(names: Iterable[str], icon: str = "") -> str:
    """Round grey labels like those of the settings; without our script the frames that Home Assistant gives code."""
    before = f'<ha-icon icon="mdi:{icon}"></ha-icon>' if icon else ""
    return " ".join(f"<code>{before}{escape(name)}</code>" for name in names)


def warning(title: str, names: Iterable[str], text: str) -> str:
    """An orange notice about these stops."""
    lines = "<br>".join(f"• {escape(name)}" for name in names)
    return f'<ha-alert alert-type="warning" title="{escape(title)}">{lines}<br>{escape(text)}</ha-alert>'


def info(text: str) -> str:
    return f'<ha-alert alert-type="info">{escape(text)}</ha-alert>'


def success(title: str, text: str) -> str:
    return f'<ha-alert alert-type="success" title="{escape(title)}">{escape(text)}</ha-alert>'


def refresh_page(language: str, title: str, text: str, after: str) -> str:
    """Asks to refresh the page, with a button that does it.

    Home Assistant allows no real button in a text, so it is a picture in a link. The target makes the browser load the
    page again; without it Home Assistant only changes screens inside the page that is open.
    """
    link = f"/config/integrations/dashboard/add?domain={DOMAIN}"
    picture = _image(f"refresh_{'nl' if language == 'nl' else 'en'}")
    return (
        f"{success(title, text)}\n\n"
        f'<a href="{link}" target="_self">{picture}</a>\n\n'
        f'<font color="grey">{escape(after)}</font>'
    )


def rows(items: Iterable[tuple[str, str]]) -> str:
    """The summary: a grey label with its value(s) next to it (the values are HTML).

    All on one line: a blank line would end the HTML in Markdown. ``role`` keeps the frame of a table away.
    """
    cells = LINE_ROW.join(
        f'<tr><td width="140" valign="top">{muted(escape(label))}</td><td>{value}</td></tr>'
        for label, value in items
    )
    return f'<table role="presentation" border="0" width="100%">{cells}</table>' if cells else ""


def joined(items: list[str], word: str) -> str:
    """'a, b en c'."""
    return items[0] if len(items) == 1 else f"{', '.join(items[:-1])} {word} {items[-1]}" if items else ""


def stop_heading(names: Iterable[str], *details: str, below_line: bool = False) -> str:
    """The marker of the Home Assistant map next to the name(s); some room above it below the progress line."""
    title = "<br>".join(f'<font size="4"><b>{escape(name)}</b></font>' for name in names)
    more = "".join(f"<br>{muted(escape(d))}" for d in details)
    return (
        f'<table role="presentation" border="0">{EMPTY_ROW if below_line else ''}<tr><td width="84">{_image("marker")}</td>'
        f"<td>{title}{more}</td></tr></table>"
    )


def lines_text(t: Translate, stops: Iterable[Mapping[str, tuple[str, bool]]]) -> str:
    """The lines per stop, with '|' between the stops: '[🚌 65] [🚌 63] | [🚇 54]'.

    Our script gives them the colours of the found stops; in italics is for a line that is only in the timetable.
    """
    def label(line: str, mode: str, planned: bool) -> str:
        text = f"<code>{escape(line_label(line, mode))}</code>"
        return f"<em>{text}</em>" if planned else text

    return f" {muted('|')} ".join(
        " ".join(label(line, *kind) for line, kind in lines.items()) or escape(t("flow_all_lines")) for lines in stops
    )


def refresh_text(t: Translate, zone: bool, schedule: str = "", empty: bool = False) -> str:
    """Only what is on; nothing on is 'by hand only'. ``schedule`` is the name of the fixed schedule."""
    ticked = [f"✅ {escape(t('flow_zone'))}"] if zone else []
    if schedule:
        ticked.append(f"✅ {escape(schedule)}")
    if empty:
        ticked.append(f"✅ {escape(t('flow_when_empty'))}")
    return "<br>".join(ticked) if ticked else escape(t("flow_manual_only"))
