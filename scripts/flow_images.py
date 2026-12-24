"""Draw the images of the config flow: the progress line (per language and step) and the stop marker.

    python scripts/flow_images.py

Home Assistant shows them with <img> and drops width/height, so each file has the size it is shown at. An image
does not follow the theme of Home Assistant: the greys are chosen to be readable on both a light and a dark dialog.
"""
from __future__ import annotations

import base64
from pathlib import Path

STATIC = Path(__file__).resolve().parent.parent / "custom_components" / "ovapi_bus_departures" / "static"
STATIONS = {"nl": ("Setup", "Halte", "Instellingen", "Voltooien"), "en": ("Setup", "Stop", "Settings", "Finish")}
FINISHED = {"nl": "Voltooid", "en": "Finished"}  # the last station once everything is done
KINDS = "SddSSS"  # S = station, d = dot between the first two stations; the index is the position in flow_view.py
WIDTH, LEFT, RIGHT, Y = 532, 13, 519, 14
BLUE, BRIGHT, GREY, LINE = "#009ac7", "#18a9d6", "#7f7f7f", "#8c8c8c"
MARKER_SIZE = 64
REFRESH = {"nl": ("Pagina vernieuwen", 196), "en": ("Refresh the page", 186)}  # text and width of the button


def _positions() -> list[float]:
    stations = [i for i, kind in enumerate(KINDS) if kind == "S"]
    step = (RIGHT - LEFT) / (len(stations) - 1)
    x = {i: LEFT + step * n for n, i in enumerate(stations)}
    for a, b in zip(stations, stations[1:], strict=False):
        for i in range(a + 1, b):
            x[i] = x[a] + (x[b] - x[a]) * (i - a) / (b - a)
    return [x[i] for i in range(len(KINDS))]


def progress_line(labels: tuple[str, ...], current: int) -> str:
    x = _positions()
    stations = [i for i, kind in enumerate(KINDS) if kind == "S"]
    section = max(i for i in stations if i <= current)
    following = next((i for i in stations if i > section), None)
    last = current == len(KINDS) - 1
    shown = [
        i for i, kind in enumerate(KINDS) if kind == "S" or (following is not None and section < i < following)
    ]
    radius = {i: (9 if KINDS[i] == "S" else 5) for i in shown}
    out = []
    for a, b in zip(shown, shown[1:], strict=False):  # pieces between the circles, so nothing shows through them
        done = b <= current
        out.append(
            f'<path d="M{x[a] + radius[a]:.1f} {Y}H{x[b] - radius[b]:.1f}" stroke="{BLUE if done else LINE}" '
            f'stroke-width="{4 if done else 2}"/>'
        )
    for i in shown:
        cx = f"{x[i]:.1f}"
        if i == current and not last:
            r = 9 if KINDS[i] == "S" else 6
            out.append(f'<circle cx="{cx}" cy="{Y}" r="{r + 4}" fill="{BRIGHT}" fill-opacity=".25"/>')
            out.append(f'<circle cx="{cx}" cy="{Y}" r="{r}" fill="{BRIGHT}"/><circle cx="{cx}" cy="{Y}" r="{r / 2.5:.1f}" fill="#fff"/>')
        elif i <= current:
            out.append(f'<circle cx="{cx}" cy="{Y}" r="{radius[i]}" fill="{BLUE}"/>')
            if KINDS[i] == "S":
                out.append(
                    f'<path d="M{x[i] - 4:.1f} {Y}l3 3 5-6" fill="none" stroke="#fff" stroke-width="2" '
                    'stroke-linecap="round" stroke-linejoin="round"/>'
                )
        elif KINDS[i] == "S":
            out.append(f'<circle cx="{cx}" cy="{Y}" r="8" fill="none" stroke="{LINE}" stroke-width="2"/>')
        else:
            out.append(f'<circle cx="{cx}" cy="{Y}" r="4" fill="{LINE}"/>')
    for n, i in enumerate(stations):
        anchor, tx = ("start", 0.0) if n == 0 else ("end", float(WIDTH)) if i == stations[-1] else ("middle", x[i])
        weight, colour = (700, BLUE) if i == section else (400, GREY)
        out.append(
            f'<text x="{tx:.1f}" y="42" text-anchor="{anchor}" font-size="12" font-weight="{weight}" '
            f'fill="{colour}">{labels[n]}</text>'
        )
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{WIDTH}" height="48" viewBox="0 0 {WIDTH} 48" '
        f'font-family="Roboto,Noto,sans-serif">{"".join(out)}</svg>\n'
    )


def marker() -> str:
    """The marker of the map at the size of the summary (the map keeps using the PNG itself)."""
    from io import BytesIO  # noqa: PLC0415

    from PIL import Image  # noqa: PLC0415

    buffer = BytesIO()
    with Image.open(STATIC / "stop_timetable.png") as image:
        small = image.convert("RGB").resize((MARKER_SIZE * 2, MARKER_SIZE * 2), Image.Resampling.LANCZOS)
        small.quantize(64).save(buffer, "PNG", optimize=True)
    data = base64.b64encode(buffer.getvalue()).decode()
    s = MARKER_SIZE
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{s}" height="{s}" viewBox="0 0 {s} {s}">'
        f'<clipPath id="c"><rect width="{s}" height="{s}" rx="12"/></clipPath>'
        f'<image width="{s}" height="{s}" clip-path="url(#c)" href="data:image/png;base64,{data}"/></svg>\n'
    )


def refresh_button(label: str, width: int) -> str:
    """The button of the first screen after the installation, in the shape of the buttons of Home Assistant."""
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="40" viewBox="0 0 {width} 40">'
        f'<rect width="{width}" height="40" rx="20" fill="{BLUE}"/>'
        '<path transform="translate(18 10) scale(.8333)" fill="#fff" d="M17.65 6.35A7.96 7.96 0 0 0 12 4a8 8 0 0 0-8 8 8 8 0 0 0 8 8'
        'c3.73 0 6.84-2.55 7.73-6h-2.08A5.99 5.99 0 0 1 12 18a6 6 0 0 1-6-6 6 6 0 0 1 6-6c1.66 0 3.14.69 4.22 1.78L13 11h7V4z"/>'
        f'<text x="46" y="25" font-family="Roboto,Noto,sans-serif" font-size="14" font-weight="500" fill="#fff">{label}</text></svg>\n'
    )


def main() -> None:
    folder = STATIC / "flow"
    folder.mkdir(exist_ok=True)
    for language, labels in STATIONS.items():
        for position in range(len(KINDS)):
            names = (*labels[:-1], FINISHED[language]) if position == len(KINDS) - 1 else labels
            (folder / f"{language}_{position}.svg").write_text(progress_line(names, position), encoding="utf-8")
    # the screens that change something have no progress line; the script still has to know them (see flow_view.stepper)
    (folder / "blank.svg").write_text('<svg xmlns="http://www.w3.org/2000/svg" width="1" height="1"/>\n', encoding="utf-8")
    for language, (label, width) in REFRESH.items():
        (folder / f"refresh_{language}.svg").write_text(refresh_button(label, width), encoding="utf-8")
    (folder / "marker.svg").write_text(marker(), encoding="utf-8")


if __name__ == "__main__":
    main()
