#!/usr/bin/env node
// camoucat exports its package.json but not its command, which sits beside it.
await import(new URL("cli.js", import.meta.resolve("camoucat/package.json")));
