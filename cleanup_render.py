"""Bounded CPU repair of old graphics before any new branding is composited.

Deep cleanup repairs a small contextual patch with FFmpeg's bitmap remover,
then continues compatible edges across the selected area. Ambiguous context
keeps the bitmap estimate; missing original pixels cannot be recovered exactly.
Only that repaired region is composited back; the surrounding video is never
downscaled. This avoids both a second full-size video file and unbounded bitmap
kernel costs on hour-long, high-resolution footage.
"""
import math
from pathlib import Path

from PIL import Image, ImageDraw

from overlay_cleanup import delogo_filters, mask_enable, merge_cleanup_regions, normalize_masks


CLEANUP_MODES = ("deep", "standard")
CLEANUP_RENDER_REVISION = 4
_DIRECTIONAL_KERNEL = 48
_BITMAP_KERNEL = 48


def _boundary_variation(points):
    """Excess variation: zero for a flat or monotonic boundary, high for texture."""
    parts = []
    for plane in ("lum", "cb", "cr"):
        samples = [f"{plane}({x},{y})" for x, y in points]
        changes = "+".join(f"max(abs({second}-{first})-4,0)"
                           for first, second in zip(samples, samples[1:]))
        parts.append(f"max({changes}-max(abs({samples[-1]}-{samples[0]})-4,0),0)")
    return "+".join(parts)


def _constant_samples(points):
    changes = []
    for plane in ("lum", "cb", "cr"):
        samples = [f"{plane}({x},{y})" for x, y in points]
        changes.extend(f"max(abs({second}-{first})-4,0)"
                       for first, second in zip(samples, samples[1:]))
    return f"lte({'+'.join(changes)},8)"


def _directional_filter(left, top, right, bottom, width, height, region):
    """Continue simple edges; keep the original bitmap for uncertain texture.

    Work only on the bounded patch, in 4:4:4 so the colour probes use identical
    coordinates in every plane. Compare all three channels to avoid choosing
    the wrong direction at a chroma-only edge. Matching distant endpoints alone
    is insufficient: repeated texture can match by chance. Require simple clean
    borders across the region and little local change along the chosen axis.
    """
    lx, ty, rx, by = left - 2, top - 2, right + 2, bottom + 2
    vertical = ty >= 3 and by + 3 < height
    horizontal = lx >= 3 and rx + 3 < width
    if not (vertical or horizontal):
        return ""
    # Unevenly spaced samples reduce aliasing against repeating brick/grain
    # patterns. A single sharp colour transition and a smooth gradient are
    # monotonic and pass; oscillating borders retain the whole bitmap estimate.
    fractions = (0, .13, .31, .53, .79, 1)
    xs = [left + round((right - left) * fraction) for fraction in fractions]
    ys = [top + round((bottom - top) * fraction) for fraction in fractions]
    boundaries = []
    if vertical:
        boundaries.extend([[(x, ty) for x in xs], [(x, by) for x in xs]])
    if horizontal:
        boundaries.extend([[(lx, y) for y in ys], [(rx, y) for y in ys]])
    boundary_variation = "+".join(_boundary_variation(points) for points in boundaries)
    # Multiple colour bands are not monotonic, but still support continuation
    # when a two-thirds majority of sampled lines is constant through BOTH
    # clean context strips. This tolerates a small unrelated corner graphic;
    # each repaired pixel must still pass its own local continuation check.
    # Repeating checker/wood/brick texture fails this wider check.
    # The per-channel dead zone ignores small codec/quantization noise instead
    # of allowing it to switch the whole patch between two repair methods.
    rows = (0, ty // 3, ty * 2 // 3, ty, by, by + (height - 1 - by) // 3,
            by + 2 * (height - 1 - by) // 3, height - 1)
    columns = (0, lx // 3, lx * 2 // 3, lx, rx, rx + (width - 1 - rx) // 3,
               rx + 2 * (width - 1 - rx) // 3, width - 1)
    constant_v = ("gte(" + "+".join(_constant_samples([(x, y) for y in rows]) for x in xs)
                  + ",4)") if vertical else "0"
    constant_h = ("gte(" + "+".join(_constant_samples([(x, y) for x in columns]) for y in ys)
                  + ",4)") if horizontal else "0"
    # Register value 1 allows vertical continuation, 2 horizontal, 3 both.
    context = f"if(lte({boundary_variation},8),3,({constant_v})+2*({constant_h}))"
    difference_v = "+".join(f"abs({plane}(X,{ty})-{plane}(X,{by}))"
                            for plane in ("lum", "cb", "cr"))
    difference_h = "+".join(f"abs({plane}({lx},Y)-{plane}({rx},Y))"
                            for plane in ("lum", "cb", "cr"))
    local_v = "+".join(f"max(abs({plane}(X,{ty})-{plane}(X,{ty-3}))-4,0)+"
                       f"max(abs({plane}(X,{by+3})-{plane}(X,{by}))-4,0)"
                       for plane in ("lum", "cb", "cr"))
    local_h = "+".join(f"max(abs({plane}({lx},Y)-{plane}({lx-3},Y))-4,0)+"
                       f"max(abs({plane}({rx+3},Y)-{plane}({rx},Y))-4,0)"
                       for plane in ("lum", "cb", "cr"))
    difference_v = f"if(eq(ld(9),1)+eq(ld(9),3),if(lte({local_v},12),{difference_v},766),766)"
    difference_h = f"if(gte(ld(9),2),if(lte({local_h},12),{difference_h},766),766)"
    fill_v = f"(p(X,{ty})*({by}-Y)+p(X,{by})*(Y-{ty}))/{by-ty}"
    fill_h = f"(p({lx},Y)*({rx}-X)+p({rx},Y)*(X-{lx}))/{rx-lx}"
    # A 40/765 combined colour difference allows gentle gradients while
    # rejecting strong conflicting boundaries and leaving the bitmap fallback.
    if vertical and horizontal:
        body = (f"st(0,{difference_v});if(eq(ld(0),0),{fill_v},"
                f"st(1,{difference_h});"
                f"if(lte(min(ld(0),ld(1)),40),"
                f"if(lte(ld(0),ld(1)),{fill_v},{fill_h}),p(X,Y)))")
    else:
        difference, fill = (difference_v, fill_v) if vertical else (difference_h, fill_h)
        body = f"if(lte({difference},40),{fill},p(X,Y))"
    # FFmpeg GEQ evaluates every row from X=0 and gives each plane/thread its
    # own expression state. Refresh register 9 at the start of EVERY row, even
    # outside the mask: no previous frame, slice or colour-plane state is used.
    # This avoids repeating the region-wide border check for every pixel.
    expression = (f"if(eq(X,0),st(9,{context}));"
                  f"if(gt(ld(9),0)*between(X,{left},{right})*between(Y,{top},{bottom}),"
                  f"{body},p(X,Y))")
    planes = ":".join(f"{name}='{expression}'" for name in ("lum", "cb", "cr"))
    # Returning to the source chroma format before overlay leaves every pixel
    # outside the selected patch on the untouched full-resolution base stream.
    return (f",scale=iw:ih:flags=neighbor,format=yuv444p,geq={planes}:interpolation=nearest"
            + mask_enable(region) + ",scale=iw:ih:flags=neighbor,format=yuv420p")


def validate_cleanup_mode(mode):
    if mode not in CLEANUP_MODES:
        raise ValueError("Choose Deep cleanup or Standard cleanup.")
    return mode


def _even_bounds(region, width, height):
    # Include antialiasing and shadow pixels just beyond a tightly drawn box.
    pad = max(2, min(8, round(min(width, height) * .003)))
    left = max(0, math.floor((width * region["x"] / 100 - pad) / 2) * 2)
    top = max(0, math.floor((height * region["y"] / 100 - pad) / 2) * 2)
    right = min(width - width % 2,
                math.ceil((width * (region["x"] + region["w"]) / 100 + pad) / 2) * 2)
    bottom = min(height - height % 2,
                 math.ceil((height * (region["y"] + region["h"]) / 100 + pad) / 2) * 2)
    if right - left < 4 or bottom - top < 4:
        raise ValueError("Cleanup area is too small for this video.")
    return left, top, right - left, bottom - top


def _patch_geometry(cw, ch, x, y, w, h, kernel):
    factor = min(1.0, kernel / min(w, h), 320 / max(w, h))
    pw = max(4, int(cw * factor) // 2 * 2)
    ph = max(4, int(ch * factor) // 2 * 2)
    left, top = math.floor(x * pw / cw), math.floor(y * ph / ch)
    right = min(pw - 1, math.ceil((x + w) * pw / cw) - 1)
    bottom = min(ph - 1, math.ceil((y + h) * ph / ch) - 1)
    return pw, ph, left, top, right, bottom


def cleanup_filter_graph(regions, width, height, directory, *, mode="deep",
                         input_label="0:v", output_label="cleaned_source"):
    """Return FFmpeg graph statements; all mask images live in caller scratch.

    The caller owns the directory until FFmpeg exits and removes it afterwards.
    Labels and paths are application generated, never accepted from a client.
    """
    validate_cleanup_mode(mode)
    masks = normalize_masks(regions)
    if not masks:
        return [f"[{input_label}]null[{output_label}]"]
    if mode == "standard":
        return [f"[{input_label}]" + ",".join(delogo_filters(masks, width, height))
                + f"[{output_label}]"]
    # Repair connected boxes together so one old graphic cannot contaminate
    # another box's context. Starting from all approved masks retains their
    # coverage if a union would exceed the permitted dimensions or area.
    masks = merge_cleanup_regions(masks, masks)

    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    # Restrict paths because FFmpeg filter strings have their own escaping.
    if any(character in str(directory) for character in "'[];,:\\"):
        raise ValueError("Invalid temporary cleanup directory.")
    graph = []
    current = input_label
    for index, region in enumerate(masks):
        x, y, w, h = _even_bounds(region, width, height)
        margin = max(8, min(48, round(max(w, h) * .16)))
        cx = max(0, (x - margin) // 2 * 2)
        cy = max(0, (y - margin) // 2 * 2)
        cr = min(width - width % 2, math.ceil((x + w + margin) / 2) * 2)
        cb = min(height - height % 2, math.ceil((y + h + margin) / 2) * 2)
        cw, ch = cr - cx, cb - cy
        # Bound the erased kernel, not the resolution of the finished video.
        # Directional rejection must retain the original bitmap resolution.
        # Keep both kernels at 48; reducing the fallback to 32 loses texture
        # even when a later confidence check correctly rejects interpolation.
        opposite_edges = ((x > 0 and x + w < width - width % 2)
                          or (y > 0 and y + h < height - height % 2))
        kernel = _DIRECTIONAL_KERNEL if opposite_edges else _BITMAP_KERNEL
        pw, ph, mask_left, mask_top, mask_right, mask_bottom = _patch_geometry(
            cw, ch, x-cx, y-cy, w, h, kernel)
        directional = _directional_filter(mask_left, mask_top, mask_right,
                                          mask_bottom, pw, ph, region)
        if not directional and kernel != _BITMAP_KERNEL:
            # Very high resolutions may compress the clean context to fewer
            # than two pixels. Keep the prior bitmap resolution in that case.
            pw, ph, mask_left, mask_top, mask_right, mask_bottom = _patch_geometry(
                cw, ch, x-cx, y-cy, w, h, _BITMAP_KERNEL)
        touches_edge = x == 0 or y == 0 or x + w >= width - width % 2 or y + h >= height - height % 2
        border = 8 if touches_edge else 0
        bitmap = Image.new("L", (pw + 2 * border, ph + 2 * border), 0)
        ImageDraw.Draw(bitmap).rectangle((
            mask_left + border, mask_top + border,
            mask_right + border, mask_bottom + border), fill=255)
        mask_path = directory / f"repair-{index:02d}.png"
        bitmap.save(mask_path)
        label = f"repair_{index}"
        final = output_label if index == len(masks) - 1 else f"clean_step_{index}"
        graph.append(f"[{current}]split=2[{label}_base][{label}_source]")
        prepare = (f"[{label}_source]crop={cw}:{ch}:{cx}:{cy},"
                   f"scale={pw}:{ph}:flags=area,format=yuv420p")
        if border:
            # Native removelogo produces invalid chroma when its white bitmap
            # reaches an image edge. Give it a real, unmasked border sourced
            # from nearby footage beyond the erased box. Mirroring the original
            # edge would mirror the unwanted logo into that border as well.
            above, below = mask_top, ph - mask_bottom - 1
            available = max(above, below)
            if available < 1:
                raise ValueError("Cleanup area needs some surrounding picture for edge repair.")
            strip_height = min(4, available)
            strip_y = mask_top - strip_height if above >= below else mask_bottom + 1
            graph.extend([
                prepare + f",split=2[{label}_small][{label}_context]",
                f"[{label}_context]crop={pw}:{strip_height}:0:{strip_y}:exact=1,"
                f"scale={pw+2*border}:{ph+2*border}:flags=bilinear[{label}_border]",
                f"[{label}_border][{label}_small]overlay={border}:{border}:shortest=1:format=auto,"
                f"format=yuv420p,removelogo=filename={mask_path}" + mask_enable(region) + ","
                f"crop={pw}:{ph}:{border}:{border}" + directional + ","
                f"scale={cw}:{ch}:flags=bicubic,crop={w}:{h}:{x-cx}:{y-cy}[{label}_patch]",
            ])
        else:
            graph.append(prepare + f",removelogo=filename={mask_path}" + mask_enable(region) + directional + ","
                         f"scale={cw}:{ch}:flags=bicubic,crop={w}:{h}:{x-cx}:{y-cy}[{label}_patch]")
        graph.append(f"[{label}_base][{label}_patch]overlay={x}:{y}:shortest=1:format=auto"
                     + mask_enable(region) + f"[{final}]")
        current = final
    return graph
