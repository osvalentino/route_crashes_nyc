# Canvas submission — MUSA 5500 final project

**Project:** How Crash-Prone Is My Commute?

**Team:** Osvaldo Aceves and Youni Chen

- **Website:** https://osvalentino.github.io/route_crashes_nyc/
- **GitHub repository:** https://github.com/osvalentino/route_crashes_nyc
- **Route app (Hugging Face Space):** https://huggingface.co/spaces/ovaceves/nyc_crashes

**Description.** How Crash-Prone Is My Commute? is a public tool for New York City that shows
how many police-reported motor-vehicle crashes were recorded along a walking, cycling or driving
route from 2021 to 2025. We cleaned 449,609 crashes with usable coordinates from NYC Open Data,
assigned them to an OpenStreetMap street network, added named-corridor crash rates for
expressways, bridges and tunnels (recovering 13,950 records that had no coordinates), and found
478 injury-crash hotspots with HDBSCAN. A user's route (from OpenRouteService) is matched to these
layers and summarized as crashes per km for its mode, injuries and deaths, the hours with the most
crashes, nearby hotspots, and a percentile against 600 reference routes (200 per mode) of similar
length. Sections without crash data, such as greenways and park paths, are marked as not covered
rather than counted as zero. The website explains the data, methods and limitations, and shows 12
preset commutes that work without the app. The tool describes how common recorded crashes are on a
route; it does not measure personal risk.
