"""Bounded CPU repair of old graphics before any new branding is composited.

Deep cleanup repairs a small contextual patch with FFmpeg's bitmap remover.
Only that repaired region is composited back; the surrounding video is never
downscaled. This avoids both a second full-size video file and unbounded bitmap
kernel costs on hour-long, high-resolution footage.
"""
import math
from pathlib import Path

from PIL import Image, ImageDraw

from overlay_cleanup import delogo_filters, mask_enable, merge_cleanup_regions, normalize_masks


CLEANUP_MODES = ("deep", "standard")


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
        factor = min(1.0, 48 / min(w, h), 320 / max(w, h))
        pw = max(4, int(cw * factor) // 2 * 2)
        ph = max(4, int(ch * factor) // 2 * 2)
        touches_edge = x == 0 or y == 0 or x + w >= width - width % 2 or y + h >= height - height % 2
        border = 8 if touches_edge else 0
        bitmap = Image.new("L", (pw + 2 * border, ph + 2 * border), 0)
        mask_left = math.floor((x - cx) * pw / cw)
        mask_top = math.floor((y - cy) * ph / ch)
        mask_right = min(pw - 1, math.ceil((x - cx + w) * pw / cw) - 1)
        mask_bottom = min(ph - 1, math.ceil((y - cy + h) * ph / ch) - 1)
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
                f"crop={pw}:{ph}:{border}:{border},"
                f"scale={cw}:{ch}:flags=bicubic,crop={w}:{h}:{x-cx}:{y-cy}[{label}_patch]",
            ])
        else:
            graph.append(prepare + f",removelogo=filename={mask_path}" + mask_enable(region) + ","
                         f"scale={cw}:{ch}:flags=bicubic,crop={w}:{h}:{x-cx}:{y-cy}[{label}_patch]")
        graph.append(f"[{label}_base][{label}_patch]overlay={x}:{y}:shortest=1:format=auto"
                     + mask_enable(region) + f"[{final}]")
        current = final
    return graph
