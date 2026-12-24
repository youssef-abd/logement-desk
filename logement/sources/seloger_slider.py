"""Automatic solver for SeLoger's DataDome slider puzzle (PC only: needs a real, visible Chrome and Pillow + numpy;
the cloud run never opens a browser for SeLoger).

Two variants exist. SEEN LIVE 2026-12-19: a plain bar ("Faites glisser vers la droite pour sécuriser votre accès":
.sliderContainer > .slider handle + .sliderTarget box at the right end): drag the handle onto the target.
NOT yet seen live, built from the markup of the page: the "jigsaw" kind: a background picture with a darkened piece-shaped gap, a piece canvas (class
"block") sitting at the left, and a slider handle that drags the piece sideways. The solver
  1. finds the challenge frame (geo.captcha-delivery.com) and, if the puzzle expired ("RÉESSAYER"), reloads it;
  2. photographs the puzzle twice (piece hidden / piece shown): the difference is the piece's exact shape;
  3. finds the gap: the x where a piece-shaped patch of the background is darkest compared with a thin ring around
     it (the gap is drawn as a dark silhouette);
  4. drags the handle like a hand would (eased, tremor, small corrections) and STEERS by watching how far the piece
     actually moved, so it does not need to know the slider-to-piece ratio;
  5. reads DataDome's own result flag (#analyticsCaptchaPassed) or the frame disappearing; retries with a fresh puzzle.

Verified only against a replica puzzle page (tests/test_seloger_slider.py) until a real one shows up: when a solve
fails it writes what it saw (screenshots, frame HTML) to slider_dump/ (gitignored: it contains the owner's IP) so
the selectors and the gap score can be tuned against the real thing instead of guessed again.
"""
import io
import pathlib
import random
import time

DUMP = pathlib.Path(__file__).resolve().parents[2] / "slider_dump"
FRAME_MARK = "captcha-delivery.com"
RETRY_SELECTORS = ("#captcha__reload__button", "text=/r[ée]essayer/i")
REGIONS = ("#captcha__puzzle", "#captcha__frame__bottom", "#captcha__element")


def challenge_frame(page):
    return next((f for f in page.frames if FRAME_MARK in f.url), None)


def _passed(page, frame):
    try:
        if challenge_frame(page) is None:
            return True
        flag = frame.locator("#analyticsCaptchaPassed").first
        return flag.count() > 0 and flag.get_attribute("data-analytics-captcha-passed") == "true"
    except Exception:
        return True  # the frame went away mid-check: the page moved on


def blocked(frame):
    """True when DataDome has answered the attempt with its "Vous avez été bloqué(e)" / "Accès temporairement restreint"
    page: seen live 2026-12-24 after a correct drag (221 of 222 px). Retrying then only burns the browser profile."""
    try:
        return bool(frame.evaluate("() => /bloqu|temporairement restreint/i.test(document.title + ' ' + (document.body ? document.body.innerText : ''))"))
    except Exception:
        return False


def _find_region(frame):
    for sel in REGIONS:
        loc = frame.locator(sel).first
        try:
            if loc.count() and loc.is_visible() and loc.locator("canvas").count() >= 2:
                return loc
        except Exception:
            continue
    return None


def _mark(frame, js, attr):
    """Tags the element picked by `js` (run in the frame) so it can be reached as a locator; False if none."""
    return frame.evaluate(
        "([js, attr]) => { document.querySelectorAll('[' + attr + ']').forEach(e => e.removeAttribute(attr));"
        " const el = (new Function(js))(); if (!el) return false; el.setAttribute(attr, '1'); return true; }", [js, attr])


PIECE_JS = "const c=[...document.querySelectorAll('canvas')].filter(e=>e.offsetParent!==null); return c.find(e=>e.classList.contains('block'))||c[c.length-1]||null;"
BAR_HANDLE_JS = "const e=document.querySelector('.sliderContainer .slider'); return e&&e.offsetParent!==null?e:null;"
BAR_TARGET_JS = "const e=document.querySelector('.sliderContainer .sliderTarget'); return e&&e.offsetParent!==null?e:null;"
HANDLE_JS = (
    "const c=[...document.querySelectorAll('[class*=slider i]')].filter(e=>e.offsetParent!==null&&e.getBoundingClientRect().width>8"
    "&&!/container|mask/i.test(e.className));"
    "c.sort((a,b)=>a.getBoundingClientRect().width*a.getBoundingClientRect().height-b.getBoundingClientRect().width*b.getBoundingClientRect().height);"
    "return c[0]||null;")


def _png_array(png):
    import numpy as np
    from PIL import Image

    return np.asarray(Image.open(io.BytesIO(png)).convert("RGB"), dtype=float)


def _dilate(mask, r):
    import numpy as np

    out = mask.copy()
    for dy in range(-r, r + 1):
        for dx in range(-r, r + 1):
            out |= np.roll(np.roll(mask, dy, 0), dx, 1)
    return out


def measure(region, piece):
    """(background luminance array, piece mask bbox (x0, y0, x1, y1) and mask) from two photos of the puzzle."""
    import numpy as np

    piece.evaluate("e => { e.dataset.vis = e.style.visibility; e.style.visibility = 'hidden'; }")
    bg_png = region.screenshot(scale="css", animations="disabled")
    piece.evaluate("e => { e.style.visibility = e.dataset.vis || ''; }")
    time.sleep(0.15)
    with_png = region.screenshot(scale="css", animations="disabled")
    bg, with_piece = _png_array(bg_png), _png_array(with_png)
    if bg.shape != with_piece.shape:
        raise ValueError("photos differ in size")
    mask = np.abs(bg - with_piece).sum(axis=2) > 40
    ys, xs = np.where(mask)
    if xs.size < 80:
        raise ValueError("could not see the piece (difference too small)")
    box = (int(xs.min()), int(ys.min()), int(xs.max()), int(ys.max()))
    return bg, with_png, bg_png, box, mask[box[1]:box[3] + 1, box[0]:box[2] + 1]


def find_gap(bg, box, mask):
    """x (left edge of the piece-shaped gap) that is darkest compared with a thin ring just outside the shape."""
    import numpy as np

    lum = bg @ np.array([0.299, 0.587, 0.114])
    x0, y0, x1, y1 = box
    h, w = mask.shape
    pad = 3
    padded = np.pad(lum, pad, mode="edge")
    big = np.zeros((h + 2 * pad, w + 2 * pad), dtype=bool)
    big[pad:pad + h, pad:pad + w] = mask
    ring = _dilate(big, pad) & ~big
    inner = big
    best, best_x = -1e9, None
    for x in range(x1 + 2, lum.shape[1] - w + 1):
        patch = padded[y0:y0 + h + 2 * pad, x:x + w + 2 * pad]  # padded coords: shifted by `pad` on both axes, so this is the shape plus its ring
        if patch.shape != big.shape:
            continue
        score = patch[ring].mean() - patch[inner].mean()
        if score > best:
            best, best_x = score, x
    if best_x is None:
        raise ValueError("no room to the right of the piece")
    return best_x, best


def _pull(page, x0, y0, x1, seconds, rng, sleep, wobble=1.6, y1=None):
    """Moves the pressed mouse from x0 to x1 in `seconds`, one move per display frame (~60 per second, the cadence of a
    real hand), speeding up then slowing down, with a slow vertical drift and a little speed noise."""
    start = time.perf_counter()
    phase = rng.uniform(0, 6.28)
    y1 = y0 if y1 is None else y1
    while True:
        t = (time.perf_counter() - start) / seconds
        if t >= 1:
            break
        e = t * t * (3 - 2 * t)
        y = y0 + (y1 - y0) * e + wobble * (0.6 * __import__("math").sin(phase + t * 5) + rng.uniform(-0.3, 0.3)) * (1 - abs(2 * t - 1))
        page.mouse.move(x0 + (x1 - x0) * e + rng.uniform(-0.4, 0.4), y)
        sleep(rng.uniform(0.012, 0.022))
    page.mouse.move(x1, y1 + rng.uniform(-0.5, 0.5))


def _human_drag(page, frame, handle_sel, piece, need, rng, sleep):
    """Press the handle and pull until the piece has moved `need` px, steering by the piece's real movement.
    Takes 2-3 seconds like a hand does: the first version (0.5 s, evenly stepped) was met with DataDome's
    "Vous avez été bloqué(e)" page when tried live on 2026-12-24."""
    box = frame.locator(handle_sel).first.bounding_box()
    if not box:
        raise ValueError("handle has no box")
    sx, sy = box["x"] + box["width"] / 2 + rng.uniform(-3, 3), box["y"] + box["height"] / 2 + rng.uniform(-3, 3)
    left0 = piece.evaluate("e => e.getBoundingClientRect().x")

    def shift():
        return piece.evaluate("e => e.getBoundingClientRect().x") - left0

    cx, cy = max(2.0, sx + rng.uniform(-220, -90)), max(2.0, sy + rng.uniform(-90, 90))  # arrive from somewhere else on the page
    page.mouse.move(cx, cy)
    sleep(rng.uniform(0.2, 0.5))
    _pull(page, cx, cy, sx, rng.uniform(0.5, 0.9), rng, sleep, wobble=0, y1=sy)
    sleep(rng.uniform(0.35, 0.8))  # looks at the handle before grabbing it
    page.mouse.down()
    sleep(rng.uniform(0.15, 0.4))
    first = need * rng.uniform(0.82, 0.9)
    _pull(page, sx, sy, sx + first, rng.uniform(1.0, 1.6), rng, sleep)
    mx = sx + first
    sleep(0.2)  # let the page draw the piece where the pointer is before reading it
    s = shift()
    if s < 3:
        page.mouse.up()
        raise ValueError("the piece did not follow the handle")
    ratio = (mx - sx) / s  # mouse px per piece px, measured
    sleep(rng.uniform(0.1, 0.25))
    for _ in range(40):  # small corrections, like a person lining it up
        remaining = need - shift()
        if abs(remaining) <= 1.0:
            break
        target = mx + remaining * ratio * rng.uniform(0.7, 1.0)
        _pull(page, mx, sy, target, rng.uniform(0.12, 0.3), rng, sleep, wobble=0.5)
        mx = target
        sleep(rng.uniform(0.05, 0.14))
    sleep(rng.uniform(0.25, 0.6))
    page.mouse.up()
    return shift()


def _solve_bar(page, frame, rng, sleep):
    """The plain bar: pull .slider onto .sliderTarget. Returns how far the handle moved."""
    if not (_mark(frame, BAR_HANDLE_JS, "data-solver-handle") and _mark(frame, BAR_TARGET_JS, "data-solver-target")):
        return None
    handle = frame.locator("[data-solver-handle]").first
    hb, tb = handle.bounding_box(), frame.locator("[data-solver-target]").first.bounding_box()
    if not hb or not tb:
        raise ValueError("bar handle or target has no box")
    need = tb["x"] - hb["x"]  # line the handle's left edge up with the target's
    return _human_drag(page, frame, "[data-solver-handle]", handle, need, rng, sleep), need


def _record(page, frame, region, why, extra=None):
    try:
        DUMP.mkdir(exist_ok=True)
        stamp = time.strftime("%H%M%S")
        (DUMP / f"frame_{stamp}.html").write_text(frame.content(), encoding="utf-8")
        if region is not None:
            (DUMP / f"puzzle_{stamp}.png").write_bytes(region.screenshot(scale="css", timeout=8000))
        (DUMP / f"why_{stamp}.txt").write_text(f"{why}\n{extra or ''}", encoding="utf-8")
    except Exception:
        pass


def _reload_puzzle(frame, sleep):
    for sel in RETRY_SELECTORS:
        try:
            loc = frame.locator(sel).first
            if loc.count() and loc.is_visible():
                loc.click(timeout=4000)
                sleep(2.5)
                return True
        except Exception:
            continue
    return False


def solve(page, frame=None, attempts=3, rng=None, sleep=time.sleep, log=print):
    """True when the challenge is gone afterwards. Never raises: a failure is recorded and returns False."""
    rng = rng or random.Random()
    try:
        frame = frame or challenge_frame(page)
        if frame is None:
            return True
        for attempt in range(1, attempts + 1):
            if not _mark(frame, BAR_HANDLE_JS, "data-solver-handle") and _find_region(frame) is None:
                _reload_puzzle(frame, sleep)  # nothing to drag: the widget is in its "RÉESSAYER" state
            try:
                bar = _solve_bar(page, frame, rng, sleep)
            except Exception as e:
                _record(page, frame, None, f"attempt {attempt}: bar: {type(e).__name__}: {e}")
                log(f"slider: bar attempt {attempt} failed: {type(e).__name__}: {e}")
                bar = False
            if bar:
                moved, need = bar
                sleep(3)
                if blocked(frame):
                    _record(page, frame, None, f"attempt {attempt}: bar dragged {moved:.1f} of {need:.1f}px, DataDome answered 'blocked'")
                    log(f"slider: dragged the bar ({moved:.1f} of {need:.1f}px) but DataDome answered 'blocked': not retrying")
                    return False
                if _passed(page, frame):
                    log(f"slider: solved the bar (handle moved {moved:.1f} of {need:.1f}px)")
                    return True
                _record(page, frame, None, f"attempt {attempt}: bar dragged {moved:.1f} of {need:.1f}px, still challenged")
            if bar is not None:  # a bar was on screen (solved, or failed): reload for the next try
                if not _reload_puzzle(frame, sleep):
                    sleep(1.5)
                if challenge_frame(page) is None:
                    return True
                frame = challenge_frame(page) or frame
                continue
            region = _find_region(frame)
            if region is None:  # no puzzle on screen: probably expired ("RÉESSAYER")
                _reload_puzzle(frame, sleep)
                region = _find_region(frame)
            if region is None:
                _record(page, frame, None, "no puzzle region found")
                log("slider: no puzzle on screen")
                return _passed(page, frame)
            try:
                if not (_mark(frame, PIECE_JS, "data-solver-piece") and _mark(frame, HANDLE_JS, "data-solver-handle")):
                    raise ValueError("piece or handle not found")
                piece = frame.locator("[data-solver-piece]").first
                bg, _, _, box, mask = measure(region, piece)
                gap_x, score = find_gap(bg, box, mask)
                need = gap_x - box[0]
                log(f"slider: attempt {attempt}: piece at x={box[0]}, gap at x={gap_x} (contrast {score:.1f}), moving {need}px")
                moved = _human_drag(page, frame, "[data-solver-handle]", piece, need, rng, sleep)
                sleep(3)
                if blocked(frame):
                    _record(page, frame, region, f"attempt {attempt}: dragged {moved:.1f}px of {need}, DataDome answered 'blocked'")
                    log(f"slider: dragged the piece ({moved:.1f}px) but DataDome answered 'blocked': not retrying")
                    return False
                if _passed(page, frame):
                    log(f"slider: solved (piece moved {moved:.1f}px)")
                    return True
                _record(page, frame, region, f"attempt {attempt}: dragged {moved:.1f}px of {need}, still challenged", f"gap={gap_x} score={score}")
            except Exception as e:
                _record(page, frame, region, f"attempt {attempt}: {type(e).__name__}: {e}")
                log(f"slider: attempt {attempt} failed: {type(e).__name__}: {e}")
            if not _reload_puzzle(frame, sleep):
                sleep(1.5)
            if challenge_frame(page) is None:
                return True
            frame = challenge_frame(page) or frame
        return _passed(page, frame)
    except Exception as e:  # never let the solver take the run down
        log(f"slider: gave up: {type(e).__name__}: {e}")
        return False
