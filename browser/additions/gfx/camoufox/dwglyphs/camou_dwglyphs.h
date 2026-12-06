/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at http://mozilla.org/MPL/2.0/. */

/*
 * Glyph coverage as DirectWrite renders canvas text on Windows (grayscale,
 * NATURAL or NATURAL_SYMMETRIC), for a Windows identity on a FreeType host.
 *
 *   font data -> private FreeType (DirectWrite's TrueType interpreter rules,
 *   interpreter v35 + "camoufox-dwrite-flags") -> hinted outline shifted by
 *   the subpixel offset -> dwscan (DirectWrite's B/W scan converter, 8x1 or
 *   4x4 overscaled) -> samples per pixel -> the alpha DirectWrite's
 *   ALIASED_1x1 texture holds (what SkScalerContext_DW then preblends).
 *
 * The FreeType copy is compiled into camou_dwglyphs.c with every symbol
 * static, so it never collides with the system FreeType that the rest of
 * the process uses. Only these functions are visible.
 *
 * Plain C, no global state: every face is independent (its own FT_Library),
 * so faces can be used on different threads at once. One face is not
 * thread-safe by itself.
 */
#ifndef CAMOU_DWGLYPHS_H
#define CAMOU_DWGLYPHS_H

#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

typedef struct camou_dw_face camou_dw_face;

/* DirectWrite rasterizer flags as the interpreter sees them (rendering mode). */
enum {
  CAMOU_DW_NATURAL = 0xd1,           /* overscale 8x1 */
  CAMOU_DW_NATURAL_SYMMETRIC = 0xf1  /* overscale 4x4 */
};

/* A glyph's pixel box, y down as Skia's: top is minus the ascent. */
typedef struct camou_dw_box {
  int32_t left, top, width, height;
} camou_dw_box;

/*
 * Opens face `face_index` of `data` (sfnt or TrueType collection) at an em
 * size of `em_px` device pixels, choosing the rendering mode as
 * SkScalerContext_DW does for grayscale text. `data` must stay valid and
 * unchanged until camou_dw_close.
 *
 * Returns NULL where this path does not reproduce DirectWrite (not
 * TrueType outlines; a CJK font's embedded bitmap strike at this size;
 * color bitmaps, layers or SVG glyphs; a size outside 1..2048 px) or on
 * failure: the caller keeps its own rasterizer for that font.
 */
camou_dw_face* camou_dw_open(const void* data, size_t size, long face_index,
                             double em_px);

void camou_dw_close(camou_dw_face* face);

/* CAMOU_DW_NATURAL or CAMOU_DW_NATURAL_SYMMETRIC. */
int camou_dw_mode(const camou_dw_face* face);

/*
 * The box DirectWrite gives glyph `gid` drawn at a subpixel x offset of
 * `dx` (26.6, 0..63), and its advance (16.16 pixels, unhinted as
 * DirectWrite's natural measuring mode). An empty glyph has an empty box.
 * Returns 0, or non-zero when the glyph cannot be rendered this way.
 */
int camou_dw_glyph_box(camou_dw_face* face, uint32_t gid, int32_t dx,
                       camou_dw_box* box, int32_t* advance);

/*
 * The glyph's coverage (0..255, DirectWrite's alpha texture values before
 * any gamma) into `dst`, laid out over `box` (from camou_dw_glyph_box for
 * the same gid and dx) with `row_bytes` per row. Every byte of the box is
 * written. Returns 0, or non-zero (dst then untouched).
 */
int camou_dw_glyph_alpha(camou_dw_face* face, uint32_t gid, int32_t dx,
                         const camou_dw_box* box, uint8_t* dst,
                         size_t row_bytes);

#ifdef __cplusplus
}
#endif

#endif
