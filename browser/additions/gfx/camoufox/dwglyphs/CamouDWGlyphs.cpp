/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at http://mozilla.org/MPL/2.0/. */

#include "MaskConfig.hpp"

// Whether this process renders canvas glyphs as DirectWrite does (a Windows
// identity on a FreeType host): fonts:raster is "windows". CAMOU_CONFIG is
// fixed for the process and every process reads the same one, so the content
// process and the GPU process (remote canvas) agree.
extern "C" bool camou_dw_glyphs_enabled() {
  static const bool sEnabled =
      MaskConfig::GetString("fonts:raster").value_or("") == "windows";
  return sEnabled;
}
