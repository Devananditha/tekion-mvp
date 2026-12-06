# Third-party material and credits

PRAVEX's own code is released under the MIT licence (`LICENSE`). Everything below was made by others. It is credited here, and in the product where it appears on screen.

## 3D vehicle model

| | |
| --- | --- |
| Work | "Toyota Supra MK4 A80" by temich |
| Source | https://sketchfab.com/3d-models/toyota-supra-mk4-a80-61d402d6de904374bfe5a98907c85b1d |
| Licence | Creative Commons Attribution-NonCommercial 4.0 (CC BY-NC 4.0) |
| Changes | Split into one node per component and assembly, simplified geometry, brake pads added as simple authored geometry (the original has none), compressed (`tools/asset/build_asset.py`) |
| Credit in the product | On screen in the hub and the Cabin, and in the asset manifest served by the API |

The model stands in for the customer's vehicle in this prototype. Its licence does not allow commercial use, so a commercial deployment would replace it with OEM or licensed models. The asset pipeline takes any glTF model with the same manifest format. Toyota and Supra are trademarks of Toyota Motor Corporation. PRAVEX is not affiliated with or endorsed by Toyota.

## Fonts

All fonts are bundled with the app (no network needed at runtime), through the Fontsource packages, under the SIL Open Font License 1.1.

| Font | Designer | Use |
| --- | --- | --- |
| Atkinson Hyperlegible Next and Atkinson Hyperlegible Mono | Braille Institute of America | Body text, hashes |
| Barlow and Barlow Semi Condensed | Jeremy Tribby | Figures, headings, gauges |

## Public data used for evaluation

Neither dataset is in this repository or its release archive. `scripts/fetch_public_data.sh` downloads them into `data/external/`, which is git-ignored.

| Dataset | Source | Licence | How PRAVEX uses it |
| --- | --- | --- | --- |
| VW dealer service history, 2005–2013 | github.com/selmandikici/SampleCarServiceData | None published | Local evaluation only. PRAVEX reads only the service date, vehicle model and invoice amount. The files also contain personal data (dates of birth, plates, chassis numbers, customer ids), which PRAVEX never reads, stores or redistributes |
| JSPLIB job-shop benchmark instances | github.com/tamy0612/JSPLIB | None published in the repository; the instances are the classic academic benchmarks (Fisher and Thompson; Lawrence; Adams, Balas and Zawack; Taillard and others) | Measuring scheduling accuracy against proven optimal schedules |

## Published methods

- ATC (Apparent Tardiness Cost) dispatching rule: A. P. J. Vepsalainen and T. E. Morton, "Priority rules for job shops with weighted tardiness costs", *Management Science* 33(8), 1987. Used as a literature baseline.
- Split-conformal calibration, the idea behind Promise Quote calibration: V. Vovk, A. Gammerman and G. Shafer, *Algorithmic Learning in a Random World*, 2005; J. Lei et al., "Distribution-free predictive inference for regression", *JASA*, 2018.
- Market figures: NADA Data (franchised dealer counts, repair orders and average repair order values). Labour-rate ranges: published fixed-operations benchmarks. Both are cited in `docs/BUSINESS_MODEL.md` as planning inputs.

## Software

Runtime (Python): FastAPI (MIT), Uvicorn (BSD-3-Clause), Pydantic and pydantic-settings (MIT), SQLAlchemy (MIT), psycopg 3 (LGPL-3.0, used as an unmodified library), Alembic (MIT), Google OR-Tools (Apache-2.0), PyJWT (MIT), cryptography (Apache-2.0 or BSD-3-Clause), HTTPX (BSD-3-Clause), structlog (MIT or Apache-2.0), prometheus-client (Apache-2.0), NumPy (BSD-3-Clause), openpyxl (MIT, reads Excel exports in the repair-order importer).

Frontend: React and React DOM (MIT), three.js (MIT), Vite and @vitejs/plugin-react (MIT), TypeScript (Apache-2.0).

Asset pipeline (not shipped): trimesh (MIT), SciPy (BSD-3-Clause), glTF Transform (MIT) with meshoptimizer (MIT).

Development and testing: pytest (MIT), Hypothesis (MPL-2.0), Playwright (Apache-2.0), Ruff (MIT), mypy (MIT), import-linter (BSD-2-Clause).

Infrastructure: PostgreSQL (PostgreSQL Licence), nginx (BSD-2-Clause), Docker images from their official publishers.
