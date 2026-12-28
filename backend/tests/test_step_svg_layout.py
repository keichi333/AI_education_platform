"""Offline P4-SVG layout tests in SVG user coordinates (not browser font metrics)."""

from pathlib import Path

import pytest
from test_closed_loop_api import FakeLLMClient

from app.domain.models import StepSvgPayload, VisualMode
from app.domain.visuals import validate_step_svg, validate_svg_markup
from app.engine.llm_client import StructuredOutputError
from app.engine.visual_generator import generate_visual


def diagram(body, box="0 0 680 320"):
    return StepSvgPayload(
        title="分步示意",
        alt="图例",
        steps=[{"step": k, "say": f"步骤{k}"} for k in range(1, 4)],
        svg=f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{box}">{body}</svg>',
    )


def test_bilingual_multiline_and_gap():
    validate_step_svg(
        diagram("""
        <g transform="translate(30, 20)" text-anchor="middle" font-size="18">
          <text x="100" y="40" data-say="1">输入 input
            <tspan x="100" dy="60">下一行 row 2</tspan></text>
          <text x="100" y="70" data-step="2-2">行间留白</text>
          <text x="270" y="40">同排另一栏</text>
        </g>""")
    )


def test_disjoint_steps_share_location():
    validate_step_svg(
        diagram("""
        <g data-step="1-2"><text x="100" y="50" data-step="1-1">暂时</text></g>
        <text x="100" y="50" data-step="2-2">互斥</text>
        <g data-step="1-1"><text data-say="2" x="10000" y="50">从不显示</text></g>
    """)
    )


def test_same_step_after_nested_translation_has_actionable_coordinates():
    with pytest.raises(ValueError) as error:
        validate_step_svg(
            diagram("""
            <g transform="translate(50)"><g transform="translate(0, 30)" data-step="2">
            <text x="50" y="20">输入矩阵</text></g></g>
            <text x="100" y="50">输出张量</text>""")
        )
    msg = str(error.value)
    assert all(
        part in msg
        for part in ("第 2 步", "重叠", "输入矩阵", "输出张量", "100.0", "Δx", "Δy")
    )


OVERLAP = '<text data-say="1" x="80" y="60">历史说明</text><g data-say="2"><text x="80" y="60">当前说明</text></g>'
CLEAR = OVERLAP.replace('y="60">当前说明', 'y="100">当前说明')


def test_say_does_not_disappear_after_its_step():
    with pytest.raises(ValueError, match="第 2 步文字重叠"):
        validate_step_svg(diagram(OVERLAP))


def test_long_chinese_text_overflows_while_ascii_fits_at_same_origin():
    validate_step_svg(diagram('<text x="592" y="80">ABCDEFGHIJ</text>'))
    with pytest.raises(ValueError, match=r"文字越界.*长中文.*725.0.*viewBox"):
        validate_step_svg(diagram('<text x="592" y="80">长中文长中文长中文字</text>'))


@pytest.mark.parametrize(
    ("x", "y", "valid"),
    [
        (-2, 100, True),
        (-2.1, 100, False),
        (683, 100, True),
        (683.1, 100, False),
        (80, 25, True),
        (80, 24.9, False),
        (80, 347, True),
        (80, 347.1, False),
    ],
)
def test_viewbox_nonzero_origin_and_all_four_tolerances(x, y, valid):
    payload = diagram(
        f'<text x="{x}" y="{y}" font-size="20">字</text>', "10 20 680 320"
    )
    if valid:
        validate_step_svg(payload)
    else:
        with pytest.raises(ValueError, match="越界"):
            validate_step_svg(payload)


@pytest.mark.parametrize(
    ("offset", "dy", "overlaps"),
    [
        (144, 0, False),
        (143.9, 0, False),  # horizontal 8 / 8.1 but too little area
        (0, 40, False),
        (0, 39.9, False),  # vertical 4 / 4.1 but too little area
        (114, 0, True),
        (114.1, 0, False),  # exactly 25% of the smaller area
    ],
)
def test_intersection_thresholds(offset, dy, overlaps):
    body = (
        f'<g font-size="40"><text x="100" y="80">四个汉字</text>'
        f'<text x="{100 + offset}" y="{80 + dy}">另一标签</text></g>'
    )
    if overlaps:
        with pytest.raises(ValueError, match="重叠"):
            validate_step_svg(diagram(body))
    else:
        validate_step_svg(diagram(body))


@pytest.mark.parametrize(
    ("dx", "dy", "overlaps"),
    [(11, 0, False), (10.9, 0, True), (0, 18, False), (0, 17.9, False)],
)
def test_thin_intersection_with_single_glyph(dx, dy, overlaps):
    # 19x22 one-glyph boxes; test the absolute 8px width threshold independently of area.
    body = (
        f'<g font-size="20"><text x="80" y="80">甲</text>'
        f'<text x="{80 + dx}" y="{80 + dy}">乙</text></g>'
    )
    if overlaps:
        with pytest.raises(ValueError, match="重叠"):
            validate_step_svg(diagram(body))
    else:
        validate_step_svg(diagram(body))


@pytest.mark.parametrize(("dy", "overlaps"), [(7, False), (6.9, True)])
def test_four_pixel_height_gate_independently_of_area(dy, overlaps):
    # 19 x 11: both intersections cover >25%, but exactly 4 px is allowed.
    body = (
        f'<g font-size="10"><text x="80" y="60">甲乙</text>'
        f'<text x="80" y="{60 + dy}">丙丁</text></g>'
    )
    if overlaps:
        with pytest.raises(ValueError, match="重叠"):
            validate_step_svg(diagram(body))
    else:
        validate_step_svg(diagram(body))


def test_inherited_font_end_anchor_and_root_translate():
    with pytest.raises(ValueError, match="文字越界"):
        validate_step_svg(
            diagram(
                '<g text-anchor="end" font-size="20"><text x="30" y="50">五个中文字</text></g>'
            )
        )
    validate_step_svg(
        diagram(
            '<g text-anchor="end" font-size="20" transform="translate(100)"><text x="30" y="50">五个中文字</text></g>'
        )
    )


def test_nested_inline_tspan_and_tail_are_included_in_width():
    with pytest.raises(ValueError, match="甲乙丙丁戊"):
        validate_step_svg(
            diagram(
                '<text x="640" y="100">甲<tspan>乙<tspan>丙</tspan></tspan>丁戊</text>'
            )
        )


def test_per_step_tspan_shaping_does_not_combine_exclusive_runs():
    validate_step_svg(
        diagram("""<text x="650" y="50">
      <tspan data-step="1-1">甲乙</tspan><tspan data-step="2-2">丙丁</tspan>
    </text>""")
    )
    with pytest.raises(ValueError, match="第 2 步文字越界"):
        validate_step_svg(
            diagram('<text x="650" y="50">甲乙<tspan data-say="2">丙丁</tspan></text>')
        )


@pytest.mark.parametrize(
    "unsupported",
    [
        '<g transform="rotate(90)"><text x="3000" y="50">旋转</text></g>',
        '<text x="3000" y="50" transform="matrix(1 0 0 1 -3000 0)">矩阵</text>',
        '<defs><text x="3000" y="50">不上屏</text></defs>',
        '<text x="50%" y="20">百分比</text>',
        '<text x="3000" y="20">   </text>',
    ],
)
def test_uncertain_or_nonrendered_geometry_does_not_reject(unsupported):
    validate_step_svg(diagram(unsupported))


def test_generic_markup_validation_scope_unchanged():
    validate_svg_markup(diagram(OVERLAP).svg)


@pytest.mark.parametrize("corrected", [True, False])
async def test_generator_uses_existing_single_correction(corrected):
    fake = FakeLLMClient(Path(":memory:"))
    fake.json_outputs = [
        diagram(OVERLAP).model_dump(),
        diagram(CLEAR if corrected else OVERLAP).model_dump(),
    ]
    call = generate_visual(fake, VisualMode.STEP_SVG, "b", {}, "说明", None)
    if corrected:
        assert (await call).payload["svg"] == diagram(CLEAR).svg
    else:
        with pytest.raises(StructuredOutputError) as exc:
            await call
        assert exc.value.metrics.retry_count == 1
    assert len(fake.json_calls) == 2
    correction = fake.json_calls[1]["messages"][-1]["content"]
    assert all(
        part in correction
        for part in ("第 2 步", "重叠", "历史说明", "当前说明", "Δx", "Δy")
    )
