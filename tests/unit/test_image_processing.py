from PIL import Image

from tbj_asset_factory.processors.image import compose_sheet, fingerprint, fit_to_box, hex_to_rgb
from tbj_asset_factory.providers.mock import draw_placeholder
from tbj_asset_factory.validators.image import check_sheet, check_views

VIEWS = ["front_ortho", "rear_ortho", "left_ortho", "right_ortho", "top_ortho", "perspective"]
BOX = (746, 692)
GREY = (128, 128, 128)


def test_fit_to_box_returns_exact_box_size() -> None:
    assert fit_to_box(Image.new("RGB", (1600, 1200), (255, 0, 0)), (300, 200), GREY).size == (300, 200)


def test_fit_keeps_aspect_and_shows_background_at_the_sides() -> None:
    tall = Image.new("RGB", (100, 400), (255, 0, 0))
    out = fit_to_box(tall, (300, 200), GREY)
    assert out.getpixel((0, 100)) == GREY  # left margin is background
    assert out.getpixel((150, 100)) == (255, 0, 0)  # centre is the image


def test_hex_to_rgb() -> None:
    assert hex_to_rgb("#808080") == (128, 128, 128)
    assert hex_to_rgb("#1A2B3C") == (26, 43, 60)


def test_mock_placeholder_views_are_all_distinct() -> None:
    fingerprints = {fingerprint(draw_placeholder(view, BOX)) for view in VIEWS}
    assert len(fingerprints) == len(VIEWS)


def test_composed_sheet_has_canvas_size() -> None:
    views = {view: draw_placeholder(view, BOX) for view in VIEWS}
    sheet = compose_sheet(
        views,
        VIEWS,
        canvas=(2400, 1600),
        margin=40,
        columns=3,
        rows=2,
        label_height=48,
        background=(128, 128, 128),
    )
    assert sheet.size == (2400, 1600)
    assert check_sheet(sheet, (2400, 1600)) == []


def test_good_placeholder_views_pass_checks() -> None:
    views = {view: draw_placeholder(view, BOX) for view in VIEWS}
    assert [f for f in check_views(views, BOX) if f.severity == "error"] == []


def test_duplicate_and_blank_views_are_flagged() -> None:
    views = {
        "left_ortho": draw_placeholder("left_ortho", BOX),
        "right_ortho": draw_placeholder("left_ortho", BOX),  # same picture under another name
        "top_ortho": Image.new("RGB", BOX, (90, 90, 90)),  # flat colour
    }
    findings = check_views(views, BOX)
    assert any(f.component == "right_ortho" and "identical to left_ortho" in f.issue for f in findings)
    assert any(f.component == "top_ortho" and "blank" in f.issue for f in findings)
    assert all(f.severity == "error" for f in findings)


def test_wrong_size_view_is_flagged() -> None:
    findings = check_views({"front_ortho": draw_placeholder("front_ortho", (300, 300))}, BOX)
    assert any("expected 746x692" in f.issue for f in findings)


def test_wrong_size_sheet_is_flagged() -> None:
    findings = check_sheet(Image.new("RGB", (100, 100)), (2400, 1600))
    assert findings and findings[0].severity == "error"
