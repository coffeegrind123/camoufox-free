# camoufox

The Node.js launcher for [Camoufox](https://camoufox.com), the anti-detect
Firefox build.

```sh
npm install camoufox playwright-core
npx camoufox fetch
```

```js
import { Camoufox } from "camoufox";
```

This package is the `camoucore/camoufox` launcher from
[camoucore](https://github.com/coffeegrind123/camoucore) under its own name, at
one exact camoucore version, plus the browser release it was tested with
(`camoufox/camoufox_pin/browser-pin.json`). `npx camoufox mcp` serves the
browser over MCP.

- Usage and launch options: [camoucore's camoufox docs](https://github.com/coffeegrind123/camoucore/blob/main/typescript/camoucore/docs/camoufox.md)
- MCP server: [docs/mcp.md](https://github.com/coffeegrind123/camoucore/blob/main/typescript/camoucore/docs/mcp.md)
- The browser: [coffeegrind123/camoufox-free](https://github.com/coffeegrind123/camoufox-free)

coffeegrind123/camoufox-free does not serve this npm wrapper outside its CI:
its driver, coffeegrind123/camoucore, publishes no npm package and npm cannot
install one from a git subdirectory, so the `camoucore` version pinned here
would resolve upstream's registry package. Use the Python wrapper, or install
coffeegrind123/camoucore's `typescript/camoucore` yourself first.

Launcher bugs and pull requests go to camoucore; browser ones to
daijro/camoufox. This package is MIT licensed (LICENSE); the browser it
downloads is under the Mozilla Public License 2.0.
