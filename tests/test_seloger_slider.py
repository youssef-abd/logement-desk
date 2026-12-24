"""The slider solver against a replica of the jigsaw puzzle (textured picture, dark piece-shaped gap, piece canvas
"block", slider handle). The replica moves the piece at a ratio the solver is NOT told, and flips the same
#analyticsCaptchaPassed flag DataDome's page has when the piece lands within 4 px of the gap.
A real DataDome puzzle has not been seen yet, so this proves the geometry, the image measurement and the steering,
not DataDome's own checks."""
import pytest

pytest.importorskip("numpy")
pytest.importorskip("PIL")
sync_api = pytest.importorskip("playwright.sync_api")

from logement.sources import seloger_slider  # noqa: E402

PAGE = """<!doctype html><body style="margin:0;font:12px sans-serif">
<div id="analyticsCaptchaPassed" data-analytics-captcha-passed="false"></div>
<div id="captcha__puzzle" style="position:relative;width:310px;height:155px;margin:20px">
  <canvas id="bg" width="310" height="155"></canvas>
  <canvas class="block" width="310" height="155" style="position:absolute;left:0;top:0"></canvas>
</div>
<div class="sliderContainer" style="position:relative;width:310px;height:40px;margin:0 20px;background:#eee">
  <div class="sliderMask" style="position:absolute;left:0;top:0;height:40px;width:0;background:#cfe"></div>
  <div class="slider" style="position:absolute;left:0;top:0;width:40px;height:40px;background:#39f"></div>
</div>
<script>
const P = new URLSearchParams(location.search), seed = +P.get('seed'), RATIO = +P.get('ratio'), GAP = +P.get('gap');
let s = seed; const rnd = () => (s = (s * 1664525 + 1013904223) % 4294967296) / 4294967296;
const bg = document.getElementById('bg'), bx = bg.getContext('2d'), blk = document.querySelector('.block'), px = blk.getContext('2d');
const g = bx.createLinearGradient(0, 0, 310, 155); g.addColorStop(0, `hsl(${seed % 360},40%,60%)`); g.addColorStop(1, `hsl(${(seed * 7) % 360},50%,35%)`);
bx.fillStyle = g; bx.fillRect(0, 0, 310, 155);
for (let i = 0; i < 260; i++) { bx.fillStyle = `hsla(${rnd() * 360},50%,${20 + rnd() * 60}%,.55)`; bx.beginPath(); bx.arc(rnd() * 310, rnd() * 155, 3 + rnd() * 14, 0, 7); bx.fill(); }
const Y = 50, W = 42, H = 42;
function shape(c, x, y) { c.beginPath(); c.moveTo(x + 6, y); c.lineTo(x + W - 6, y); c.quadraticCurveTo(x + W, y, x + W, y + 6); c.lineTo(x + W, y + H - 6);
  c.quadraticCurveTo(x + W, y + H, x + W - 6, y + H); c.lineTo(x + 6, y + H); c.quadraticCurveTo(x, y + H, x, y + H - 6); c.lineTo(x, y + 6);
  c.quadraticCurveTo(x, y, x + 6, y); c.arc(x + W / 2, y, 6, Math.PI, 0); c.closePath(); }
// the piece: the picture clipped to the shape, drawn at x=10 on its own canvas (taken BEFORE the gap is darkened)
px.save(); shape(px, 10, Y); px.clip(); px.drawImage(bg, GAP - 10, 0, 310, 155, 0, 0, 310, 155); px.restore();
px.strokeStyle = 'rgba(255,255,255,.9)'; px.lineWidth = 1.5; shape(px, 10, Y); px.stroke();
// the gap: dark silhouette on the picture
shape(bx, GAP, Y); bx.fillStyle = 'rgba(0,0,0,.45)'; bx.fill(); bx.strokeStyle = 'rgba(255,255,255,.7)'; bx.stroke();
const sl = document.querySelector('.slider'), mask = document.querySelector('.sliderMask'); let down = null;
sl.addEventListener('mousedown', e => { down = e.clientX; });
addEventListener('mousemove', e => { if (down === null) return; const d = Math.max(0, Math.min(270, e.clientX - down)); sl.style.left = d + 'px'; mask.style.width = d + 'px'; blk.style.left = d * RATIO + 'px'; });
addEventListener('mouseup', () => { if (down === null) return; down = null; const landed = 10 + parseFloat(blk.style.left || 0);
  if (Math.abs(landed - GAP) <= 4) document.getElementById('analyticsCaptchaPassed').dataset.analyticsCaptchaPassed = 'true'; });
</script></body>"""


@pytest.fixture(scope="module")
def browser():
    with sync_api.sync_playwright() as p:
        try:
            b = p.chromium.launch(channel="chrome", headless=True)
        except Exception as e:  # no Chrome on this machine
            pytest.skip(f"no Chrome to run the replica puzzle: {e}")
        yield b
        b.close()


@pytest.mark.parametrize("seed,ratio,gap", [(11, 1.0, 180), (23, 1.07, 235), (37, 0.93, 150), (51, 1.0, 262), (64, 1.12, 120)])
def test_solver_lands_the_piece_in_the_gap(browser, seed, ratio, gap):
    page = browser.new_page(viewport={"width": 420, "height": 300})
    page.goto(f"about:blank")
    page.set_content(PAGE.replace("location.search", f"'?seed={seed}&ratio={ratio}&gap={gap}'"))
    logs = []
    ok = seloger_slider.solve(page, frame=page.main_frame, attempts=1, sleep=lambda s: page.wait_for_timeout(min(s, 0.5) * 1000), log=logs.append)
    landed = page.evaluate("10 + parseFloat(document.querySelector('.block').style.left || 0)")
    assert ok, (logs, landed, gap)
    assert abs(landed - gap) <= 4, (logs, landed, gap)
    assert page.get_attribute("#analyticsCaptchaPassed", "data-analytics-captcha-passed") == "true", (logs, landed, gap)  # the replica's own verdict
    page.close()


def test_find_gap_picks_the_dark_silhouette_not_the_texture():
    import numpy as np

    rng = np.random.default_rng(3)
    bg = np.clip(rng.normal(120, 40, (60, 200, 1)), 0, 255).repeat(3, axis=2)
    mask = np.zeros((20, 20), dtype=bool)
    mask[3:17, 3:17] = True
    bg[20:40, 130:150][mask] *= 0.55  # the darkened gap, 20x20 box with the mask's shape, left edge at x=130
    x, score = seloger_slider.find_gap(bg, (10, 20, 29, 39), mask)
    assert abs(x - 130) <= 1 and score > 10


def test_solve_does_nothing_and_does_not_raise_when_there_is_no_challenge_page():
    class Fake:
        frames = []
    assert seloger_slider.solve(Fake(), log=lambda *_: None) is True  # no challenge frame: nothing to do


BAR_PAGE = """<!doctype html><body style="margin:0;font:12px sans-serif">
<div id="analyticsCaptchaPassed" data-analytics-captcha-passed="false"></div>
<div class="sliderText">Faites glisser vers la droite pour sécuriser votre accès</div>
<div class="sliderContainer" style="position:relative;width:280px;height:40px;margin:30px auto;background:#f7f9fa">
  <div class="sliderbg" style="position:absolute;left:0;right:0;top:0;height:40px;background:#fff;border:1px solid #dfdfdf"></div>
  <div class="sliderMask" style="position:absolute;left:1px;top:1px;height:40px;width:0;background:#d1e9fe"></div>
  <div class="sliderTarget" style="position:absolute;top:0;left:222px;width:63px;height:40px;border:1.5px solid #888"><i class="sliderTargetIcon" style="display:inline-block;width:12px;height:12px;background:#999"></i></div>
  <div class="slider" style="position:absolute;top:0;left:0;width:63px;height:40px;background:#f7f7f7;border:1.5px solid #45494c"><i class="sliderIcon" style="display:inline-block;width:12px;height:12px;background:#333"></i></div>
</div>
<script>
const sl = document.querySelector('.slider'), mask = document.querySelector('.sliderMask'); let down = null;
sl.addEventListener('mousedown', e => { down = e.clientX - sl.offsetLeft; });
addEventListener('mousemove', e => { if (down === null) return; const d = Math.max(0, Math.min(222, e.clientX - down)); sl.style.left = d + 'px'; mask.style.width = d + 'px'; });
addEventListener('mouseup', () => { if (down === null) return; down = null;
  if (parseFloat(sl.style.left) >= 218) document.getElementById('analyticsCaptchaPassed').dataset.analyticsCaptchaPassed = 'true'; else { sl.style.left = '0px'; mask.style.width = '0px'; } });
</script></body>"""


def test_solver_drags_the_plain_bar_onto_its_target_like_the_live_page(browser):
    """The structure of the challenge SeLoger really showed on 2026-12-19 (class names taken from its page)."""
    page = browser.new_page(viewport={"width": 420, "height": 200})
    page.set_content(BAR_PAGE)
    logs = []
    seloger_slider.solve(page, frame=page.main_frame, attempts=1, sleep=lambda s: page.wait_for_timeout(min(s, 0.5) * 1000), log=logs.append)
    assert page.get_attribute("#analyticsCaptchaPassed", "data-analytics-captcha-passed") == "true", logs
    assert float(page.evaluate("parseFloat(document.querySelector('.slider').style.left)")) >= 218, logs
    page.close()


def test_blocked_page_is_recognised(browser):
    page = browser.new_page()
    try:
        page.set_content("<title>Vous avez été bloqué(e)</title><body>Accès temporairement restreint</body>")
        assert seloger_slider.blocked(page.main_frame) is True
        page.set_content("<title>seloger</title><body>Faites glisser vers la droite</body>")
        assert seloger_slider.blocked(page.main_frame) is False
    finally:
        page.close()
