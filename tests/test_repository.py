"""Bewaakt de HACS-/hassfest-vereisten van de repository (zonder Home Assistant te starten)."""
import hashlib
import json
import re
import struct
from pathlib import Path

import pytest

from custom_components.ovapi_bus_departures.const import DOMAIN, USER_AGENT

ROOT = Path(__file__).resolve().parent.parent
COMPONENTS = ROOT / "custom_components"
INTEGRATION = COMPONENTS / DOMAIN

# Sleutels die hacs.json volgens de HACS-documentatie mag bevatten
HACS_KEYS = {
    "name", "content_in_root", "zip_release", "filename", "hide_default_branch",
    "country", "homeassistant", "hacs", "persistent_directory",
}


def _load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def test_exactly_one_integration_in_repo():
    dirs = [p for p in COMPONENTS.iterdir() if p.is_dir() and p.name != "__pycache__"]
    assert [p.name for p in dirs] == [DOMAIN]


def test_manifest_required_keys():
    manifest = _load(INTEGRATION / "manifest.json")
    for key in ("domain", "documentation", "issue_tracker", "codeowners", "name", "version"):
        assert manifest.get(key), f"manifest.json mist '{key}'"
    assert manifest["domain"] == DOMAIN
    assert re.fullmatch(r"\d+\.\d+\.\d+", manifest["version"])
    assert manifest["codeowners"] and all(c.startswith("@") for c in manifest["codeowners"])
    assert re.fullmatch(r"https://github\.com/[^/]+/[^/]+", manifest["documentation"])
    assert re.fullmatch(r"https://github\.com/[^/]+/[^/]+/issues", manifest["issue_tracker"])
    assert "REPLACE_ME" not in json.dumps(manifest)
    assert manifest.get("categories") == ["vehicles_transport.public_transport"]


def test_manifest_keys_sorted_like_hassfest():
    keys = list(_load(INTEGRATION / "manifest.json"))
    assert keys[:2] == ["domain", "name"]
    assert keys[2:] == sorted(keys[2:])


def test_brand_icon_present_and_square():
    icon = INTEGRATION / "brand" / "icon.png"
    data = icon.read_bytes()
    assert data[:8] == b"\x89PNG\r\n\x1a\n"
    width, height = struct.unpack(">II", data[16:24])
    assert width == height


# The Marketplace serves these from raw.githubusercontent.com/<repo>/<release tag>/custom_components/<domain>/brand/
# (home-assistant/brands, netlify/lib/marketplace-icons.ts): fixed names, at most 2 MB each, no other files.
BRAND_NAMES = {f"{dark}{kind}{hd}.png" for dark in ("", "dark_") for kind in ("icon", "logo") for hd in ("", "@2x")}


def test_brand_folder_fits_the_marketplace_icon_service():
    brand = INTEGRATION / "brand"
    files = {f.name for f in brand.iterdir()}
    assert "icon.png" in files and files <= BRAND_NAMES, files - BRAND_NAMES
    for name in files:
        data = (brand / name).read_bytes()
        assert data[:8] == b"\x89PNG\r\n\x1a\n" and len(data) < 2 * 1024 * 1024, name
    sizes = {name: struct.unpack(">II", (brand / name).read_bytes()[16:24]) for name in ("icon.png", "icon@2x.png")}
    assert sizes == {"icon.png": (256, 256), "icon@2x.png": (512, 512)}


def test_hacs_json():
    hacs = _load(ROOT / "hacs.json")
    assert hacs.get("name")
    assert set(hacs) <= HACS_KEYS, f"onbekende sleutels: {set(hacs) - HACS_KEYS}"
    # de dienst is Nederlands: HACS vraagt dan om 'country'
    assert hacs.get("country") == "NL"


@pytest.mark.parametrize("name", ["README.md", "LICENSE", "hacs.json"])
def test_root_files_exist(name):
    assert (ROOT / name).is_file()


def test_no_cache_or_build_artifacts_in_integration():
    for bad in (".ruff_cache", ".pytest_cache", ".mypy_cache"):
        assert not (INTEGRATION / bad).exists()


def test_user_agent_matches_manifest_version():
    version = _load(INTEGRATION / "manifest.json")["version"]
    assert f"/{version} " in USER_AGENT


def _keys(data: dict, prefix: str = ""):
    for key, value in data.items():
        if isinstance(value, dict):
            yield from _keys(value, f"{prefix}{key}.")
        else:
            yield f"{prefix}{key}"


def test_translations_in_sync():
    en = set(_keys(_load(INTEGRATION / "translations" / "en.json")))
    nl = set(_keys(_load(INTEGRATION / "translations" / "nl.json")))
    assert en == nl


@pytest.mark.parametrize("status", ["live", "timetable", "no_info", "closed"])
def test_a_marker_per_status(status):
    from PIL import Image  # noqa: PLC0415
    im = Image.open(INTEGRATION / "static" / f"stop_{status}.png")
    assert im.size == (256, 256)


def _placeholders(text: str) -> set[str]:
    return set(re.findall(r"\{[a-z_0-9]+\}", text))


def _leaves(data: dict, prefix: str = ""):
    for key, value in data.items():
        if isinstance(value, dict):
            yield from _leaves(value, f"{prefix}{key}.")
        elif isinstance(value, str):
            yield f"{prefix}{key}", value


def test_translation_placeholders_match():
    en = dict(_leaves(_load(INTEGRATION / "translations" / "en.json")))
    nl = dict(_leaves(_load(INTEGRATION / "translations" / "nl.json")))
    for key, text in en.items():
        assert _placeholders(text) == _placeholders(nl[key]), key


def test_manifest_import_executor_and_hacs_minimum():
    assert _load(INTEGRATION / "manifest.json").get("import_executor") is True
    assert _load(ROOT / "hacs.json")["homeassistant"] == "2026.3.0"


def test_services_use_entity_target_only():
    text = (INTEGRATION / "services.yaml").read_text(encoding="utf-8")
    assert "refresh:" in text
    assert "device:" not in text  # hassfest rejects device filters on targets


def test_no_deprecated_calls_or_removed_features():
    sources = "\n".join(p.read_text(encoding="utf-8") for p in INTEGRATION.glob("*.py"))
    for banned in (
        "helpers.service import async_extract_referenced_entity_ids",
        "remove_config_entry_id=",
        "DEVICE_TRACKER",
        "location_name",
    ):
        assert banned not in sources, banned


def _published_text_files():
    for pattern in ("*.md", "*.json", "*.py", "*.yaml", "*.yml", "*.txt", "*.toml"):
        for path in ROOT.rglob(pattern):
            if not any(part.startswith(".") and part not in (".github",) for part in path.relative_to(ROOT).parts):
                yield path


def _local_needles() -> list[str]:
    """Own words to guard (home town, street, coordinates), one per line in tests/personal_needles.txt.

    That file is in .gitignore, so the words themselves are never published.
    """
    path = ROOT / "tests" / "personal_needles.txt"
    if not path.is_file():
        return []
    lines = (line.strip() for line in path.read_text(encoding="utf-8").splitlines())
    return [line for line in lines if line and not line.startswith("#")]


def test_personal_needles_file_is_ignored():
    assert "tests/personal_needles.txt" in (ROOT / ".gitignore").read_text(encoding="utf-8")


def test_no_personal_data_in_repo():
    needles = _local_needles()
    email = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
    postcode = re.compile(r"\b[1-9]\d{3} ?(?!SS|SD|SA)[A-Z]{2}\b")
    for path in _published_text_files():
        if path.name == "personal_needles.txt":
            continue
        text = path.read_text(encoding="utf-8")
        for needle in needles:
            assert needle.lower() not in text.lower(), f"{path.relative_to(ROOT)} contains a personal word"
        for match in email.findall(text):
            assert match.endswith(("users.noreply.github.com", ".png")), f"{path.relative_to(ROOT)}: e-mail address"
        assert not postcode.search(text), f"{path.relative_to(ROOT)}: Dutch postcode"


def test_hacs_zip_release_matches_domain_and_workflow():
    hacs = _load(ROOT / "hacs.json")
    assert hacs.get("zip_release") is True
    assert hacs.get("filename") == f"{DOMAIN}.zip"
    workflow = (ROOT / ".github" / "workflows" / "make_release.yml").read_text(encoding="utf-8")
    assert f"DOMAIN: {DOMAIN}" in workflow


def test_changelog_has_section_for_manifest_version():
    version = _load(INTEGRATION / "manifest.json")["version"]
    assert f"## [{version}]" in (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")


def test_release_notes_include_versions_without_own_release():
    import importlib.util

    spec = importlib.util.spec_from_file_location("release_notes", ROOT / "scripts" / "release_notes.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    version = _load(INTEGRATION / "manifest.json")["version"]
    assert module.notes(version)  # the current version has its own section
    first = module.notes("0.8.3", "0")
    assert "## Also included: 0.2.0" in first and "## Also included: 0.6.x" in first
    assert "Also included" not in module.notes("0.10.1", "0.10.0")


def test_marker_address_changes_with_the_markers():
    """After changing a marker, put the new value in sensor.MARKERS and in the script of the card."""
    pictures = sorted((INTEGRATION / "static").glob("stop_*.png"))
    value = hashlib.sha256(b"".join(p.read_bytes() for p in pictures)).hexdigest()[:8]
    assert f'MARKERS = "{value}"' in (INTEGRATION / "sensor.py").read_text(encoding="utf-8")
    script = (INTEGRATION / "static" / "ovapi-departure-board.js").read_text(encoding="utf-8")
    assert f"stop_timetable.png?v={value}" in script


def test_readme_works_in_the_marketplace():
    """HACS and the Marketplace show the README without the repository around it, and links within it do nothing there."""
    base = "https://github.com/GruttePier013/OVapi-stops-and-timetables/blob/main/"
    raw = "https://raw.githubusercontent.com/GruttePier013/OVapi-stops-and-timetables/main/"
    text = (ROOT / "README.md").read_text(encoding="utf-8")
    assert "/prepare-1.3.0/" not in text, "drop the preview commit first: the pictures must come from main"
    links = re.findall(r"\]\(([^)\s]+)\)", text) + re.findall(r'(?:href|src|srcset)="([^"]+)"', text)
    assert links and all(link.startswith("https://") for link in links)
    for link in links:
        if link.startswith((base, raw)):
            path, _, anchor = link.removeprefix(base).removeprefix(raw).partition("#")
            assert (ROOT / path).is_file(), link
            headings = re.findall(r"^#+ (.+)$", (ROOT / path).read_text(encoding="utf-8"), re.M) if anchor else []
            slugs = {re.sub(r"[^\w\- ]", "", h.lower()).replace(" ", "-") for h in headings}
            assert not anchor or anchor in slugs, link
    assert text.count("ha-marketplace:exclude-start") == text.count("ha-marketplace:exclude-end") == 1
