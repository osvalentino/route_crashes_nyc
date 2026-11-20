---
title: How crash-prone is my commute?
emoji: 🗽
colorFrom: green
colorTo: blue
sdk: docker
app_port: 7860
pinned: false
short_description: Recorded NYC crashes along a walk, bike or drive route
---

# How crash-prone is my commute?

Recorded crashes (NYPD, 2021–2025) along a walking, cycling or driving route in New York City:
crashes per covered km, injuries and deaths, the hours with the most crashes, nearby injury-crash
clusters, and how the route compares with reference routes of similar length. It describes how common
recorded crashes were along a route; it does not predict what will happen on your trip.

MUSA 5500 (University of Pennsylvania) final project by Osvaldo Aceves and Youni Chen.
Code, data and methods: https://github.com/osvalentino/route_crashes_nyc ·
website: https://osvalentino.github.io/route_crashes_nyc/

Routing: OpenRouteService (key in the `ORS_API_KEY` Space secret). Geocoding: NYC GeoSearch.
Basemap tiles © Esri (World Gray Canvas). Without a key, or when the daily routing allowance is
nearly used up, the app shows the twelve preset commutes only.
