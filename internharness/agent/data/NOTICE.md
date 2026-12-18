# Data notice

`world_cities.json` maps city names outside the United States to ISO country codes. It is derived from the
GeoNames `cities15000` dump (https://www.geonames.org/), licensed under Creative Commons Attribution 4.0
(https://creativecommons.org/licenses/by/4.0/). Changes: kept cities with population of at least 50,000, removed
names shared with any US city in the dump or shorter than four letters, and kept a shared name only when one
country's city is at least three times larger. Rebuild with `tools/build_world_cities.py`.
