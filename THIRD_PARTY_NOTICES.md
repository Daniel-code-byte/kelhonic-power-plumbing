# Third-party software, fonts and images

Everything the website ships with that was not written for Kelhonic, with its licence. All of these
licences allow commercial use. The full licence text sits next to each component in `static/vendor/`.

| Component | Version | Used for | Licence | Licence file |
|---|---|---|---|---|
| Bootstrap | 5.3.3 | Layout and components | MIT, © 2011-2024 The Bootstrap Authors | `static/vendor/bootstrap/LICENSE.txt` |
| Bootstrap Icons | 1.11.3 | Icons | MIT, © 2019-2024 The Bootstrap Authors | `static/vendor/bootstrap-icons/LICENSE.txt` |
| Chart.js | 4.6.1 | Dashboard charts | MIT, © 2014-2024 Chart.js Contributors | `static/vendor/chartjs/LICENSE.md` |
| Leaflet | see file | Maps (technician finder, live tracking) | BSD 2-Clause | `static/vendor/leaflet/LICENSE.txt` |
| three.js | 0.187.0 | 3D scene in the home-page hero, bundled into `static/js/kp-hero3d.js` | MIT, © 2010-2026 three.js authors | `static/vendor/three/LICENSE.txt` |
| Motion (Framer Motion for vanilla JS) | 14.14.0 | Animations | MIT | `static/vendor/motion/LICENSE.md` |
| Barlow and Barlow Condensed fonts | Fontsource 5.x | Website typeface (self-hosted) | SIL Open Font License 1.1, © 2017 The Barlow Project Authors | `static/vendor/fonts/OFL-Barlow.txt`, `OFL-Barlow-Condensed.txt` |

## Development tools (not sent to visitors)

| Component | Version | Used for | Licence | Licence file |
|---|---|---|---|---|
| esbuild | 0.28.2 | Builds the 3D hero (`frontend/`) | MIT | — |
| axe-core | 4.11.0 | Accessibility checks in `tools/browser_audit.py` | MPL-2.0, © Deque Systems | `tools/vendor/axe-core-LICENSE.txt` |

## Services contacted from visitors' browsers

| Service | When | Disclosed in |
|---|---|---|
| OpenStreetMap map tiles | Only on pages with a map (projects, technician finder, live tracking) | Privacy policy, "Outside services on our website" |
| Google Maps | Only after the visitor taps "Show map" on an office card | Privacy policy and cookie notice on the map |
| Paystack | Only on the payment step | Privacy policy |
| WhatsApp | Only when the visitor taps a WhatsApp link | Privacy policy |

No analytics, advertising or tracking scripts are loaded. Visitor statistics are counted on the server
without cookies (see `apps/visitors`).

## Images

- Page-header illustrations (`static/images/hero/`), the logo, icons and favicon were created for Kelhonic
  for this website and belong to Kelhonic.
- The 3D installation in the home-page hero (pipes, valve, meter, gauge, distribution board, and their wall,
  gauge-face and label textures) is modelled in code in `frontend/hero3d/main.js`; there are no third-party models
  or textures.
- Photos uploaded through the dashboard (projects, team, services) must be your own or properly licensed.
  Use your own photos of your work, or keep the licence for any stock photo you upload.
