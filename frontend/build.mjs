// Builds the 3D hero: frontend/hero3d/main.js (+ the parts of three.js it uses) -> static/js/kp-hero3d.js
//
//   cd frontend && npm ci && npm run build
//
// The output is committed, so the server never needs Node.js.
import { build } from "esbuild";
import { fileURLToPath } from "node:url";
import path from "node:path";

const here = path.dirname(fileURLToPath(import.meta.url));
await build({
  entryPoints: [path.join(here, "hero3d/main.js")],
  outfile: path.join(here, "../static/js/kp-hero3d.js"),
  bundle: true, minify: true, format: "iife", target: ["es2019"], legalComments: "eof",
  nodePaths: [process.env.HERO3D_NODE_MODULES || path.join(here, "node_modules")],
  banner: { js: "/* Kelhonic 3D hero. Includes three.js (MIT, (c) 2010-2026 three.js authors), see THIRD_PARTY_NOTICES.md */" },
  logLevel: "info",
});
