# camoucat

The Node.js launcher for [Camoucat](https://camoufox.com), the anti-detect
Firefox build.

```sh
npm install camoucat playwright-core
npx camoucat fetch
```

```js
import { Camoucat } from "camoucat";
```

This package is the `camoucore/camoucat` launcher from
[camoucore](https://github.com/coffeegrind123/camoucore) under its own name, at
one exact camoucore version, plus the browser release it was tested with
(`camoucat/camoucat_pin/browser-pin.json`).

Camoucat was called Camoufox. `python3 -m ci.release alias --name camoufox`
writes a `camoufox` package that depends on this one at the same version and
exports the same launcher.

- Usage and launch options: [camoucore's camoucat docs](https://github.com/coffeegrind123/camoucore/blob/main/typescript/camoucat/docs/README.md)
- The browser: [coffeegrind123/camoufox-free](https://github.com/coffeegrind123/camoufox-free)

coffeegrind123/camoufox-free does not serve this npm wrapper outside its CI:
its driver, coffeegrind123/camoucore, publishes no npm package and npm cannot
install one from a git subdirectory, so the `camoucore` version pinned here
would resolve upstream's registry package. Use the Python wrapper, or install
coffeegrind123/camoucore's `typescript/` package yourself first.

Launcher bugs and pull requests go to camoucore; browser ones to
daijro/camoufox. This package is MIT licensed (LICENSE); the browser it
downloads is under the Mozilla Public License 2.0.
