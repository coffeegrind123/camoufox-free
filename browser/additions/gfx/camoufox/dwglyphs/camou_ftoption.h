/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at http://mozilla.org/MPL/2.0/. */

/* FreeType options of the private copy in camou_dwglyphs.c: the tree's
 * ftoption.h minus everything that needs another module, a library or the
 * environment. Only TrueType outlines from sfnt data in memory are loaded. */
#ifndef CAMOU_FTOPTION_H
#define CAMOU_FTOPTION_H

#include <freetype/config/ftoption.h>

/* FREETYPE_PROPERTIES in the environment must not reach this copy: it
 * could change the interpreter that has to stay DirectWrite's. */
#undef FT_CONFIG_OPTION_ENVIRONMENT_PROPERTIES

#undef FT_CONFIG_OPTION_USE_LZW
#undef FT_CONFIG_OPTION_USE_ZLIB
#undef FT_CONFIG_OPTION_USE_BZIP2
#undef FT_CONFIG_OPTION_USE_PNG
#undef FT_CONFIG_OPTION_USE_HARFBUZZ
#undef FT_CONFIG_OPTION_USE_BROTLI
#undef FT_CONFIG_OPTION_POSTSCRIPT_NAMES
#undef FT_CONFIG_OPTION_ADOBE_GLYPH_LIST
#undef FT_CONFIG_OPTION_MAC_FONTS
#undef FT_CONFIG_OPTION_GUESSING_EMBEDDED_RFORK
#undef FT_CONFIG_OPTION_INCREMENTAL
#undef FT_CONFIG_OPTION_SVG
#undef FT_CONFIG_OPTION_ERROR_STRINGS
#undef FT_DEBUG_LEVEL_ERROR
#undef FT_DEBUG_LEVEL_TRACE
#undef FT_DEBUG_LOGGING
#undef FT_DEBUG_MEMORY

#undef TT_CONFIG_OPTION_EMBEDDED_BITMAPS
#undef TT_CONFIG_OPTION_COLOR_LAYERS
#undef TT_CONFIG_OPTION_POSTSCRIPT_NAMES
#undef TT_CONFIG_OPTION_BDF
#undef TT_CONFIG_OPTION_GPOS_KERNING

#endif
