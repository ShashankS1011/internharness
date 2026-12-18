"""Shared geographic tables and place-name normalization."""

from __future__ import annotations

import json
import re
import unicodedata
from pathlib import Path

US_STATES = {
    "AL": "alabama", "AK": "alaska", "AZ": "arizona", "AR": "arkansas", "CA": "california",
    "CO": "colorado", "CT": "connecticut", "DE": "delaware", "FL": "florida", "GA": "georgia",
    "HI": "hawaii", "ID": "idaho", "IL": "illinois", "IN": "indiana", "IA": "iowa",
    "KS": "kansas", "KY": "kentucky", "LA": "louisiana", "ME": "maine", "MD": "maryland",
    "MA": "massachusetts", "MI": "michigan", "MN": "minnesota", "MS": "mississippi", "MO": "missouri",
    "MT": "montana", "NE": "nebraska", "NV": "nevada", "NH": "new hampshire", "NJ": "new jersey",
    "NM": "new mexico", "NY": "new york", "NC": "north carolina", "ND": "north dakota", "OH": "ohio",
    "OK": "oklahoma", "OR": "oregon", "PA": "pennsylvania", "RI": "rhode island", "SC": "south carolina",
    "SD": "south dakota", "TN": "tennessee", "TX": "texas", "UT": "utah", "VT": "vermont",
    "VA": "virginia", "WA": "washington", "WV": "west virginia", "WI": "wisconsin", "WY": "wyoming",
    "DC": "district of columbia",
}
US_TERRITORIES = {
    "PR": "puerto rico",
    "GU": "guam",
    "VI": "u.s. virgin islands",
    "AS": "american samoa",
    "MP": "northern mariana islands",
}
STATE_NAME_TO_CODE = {name: code for code, name in US_STATES.items()}
STATE_CODES_SET = frozenset(US_STATES)
US_TERRITORY_NAME_TO_CODE = {name: code for code, name in US_TERRITORIES.items()}
US_TERRITORY_CODES_SET = frozenset(US_TERRITORIES)

WORLD_CITIES: dict[str, str] = json.loads(
    (Path(__file__).parent / "agent" / "data" / "world_cities.json").read_text(encoding="utf-8")
)

STATE_PREFIX_CITY = re.compile(r"(?P<state>[A-Za-z]{2})\s*-\s*(?P<city>[A-Za-z][\w .'’-]*)")

# Major foreign cities that are absent from world_cities.json because small US towns share the name
# (e.g. Paris TX, Dublin OH, Milan OH, Geneva IL) or due to alternate spellings (Bangalore/Milano).
# Checked only when no US state or explicit US country marker qualifies the city.
MAJOR_FOREIGN_CITIES: dict[str, str] = {
    "abu dhabi": "AE", "amsterdam": "NL", "ankara": "TR", "antwerp": "BE", "apodaca": "MX",
    "athens": "GR", "auckland": "NZ", "bangalore": "IN", "bangkok": "TH", "barcelona": "ES",
    "basel": "CH", "beijing": "CN", "belfast": "GB", "belgrade": "RS", "bengaluru": "IN",
    "berlin": "DE", "bern": "CH", "birmingham": "GB", "bogota": "CO", "bologna": "IT",
    "bordeaux": "FR", "bratislava": "SK", "brisbane": "AU", "bristol": "GB", "brno": "CZ",
    "brussels": "BE", "bucharest": "RO", "budapest": "HU", "buenos aires": "AR", "burnaby": "CA",
    "cadiz": "ES", "cairo": "EG", "calgary": "CA", "cape town": "ZA", "cardiff": "GB",
    "casablanca": "MA", "cebu": "PH", "celle": "DE", "chengdu": "CN", "chennai": "IN",
    "cologne": "DE", "copenhagen": "DK", "delhi": "IN", "dubai": "AE", "dublin": "IE",
    "dusseldorf": "DE", "edinburgh": "GB", "edmonton": "CA", "eindhoven": "NL", "espoo": "FI",
    "frankfurt": "DE", "frankfurt am main": "DE", "gdansk": "PL", "geneva": "CH", "getafe": "ES",
    "glasgow": "GB", "gothenburg": "SE", "guadalajara": "MX", "guangzhou": "CN", "gurgaon": "IN",
    "gurugram": "IN", "haifa": "IL", "halifax": "CA", "hamburg": "DE", "hangzhou": "CN",
    "hanoi": "VN", "helsinki": "FI", "ho chi minh": "VN", "hong kong": "HK", "hsinchu": "TW",
    "hyderabad": "IN", "istanbul": "TR", "jakarta": "ID", "jena": "DE", "jerusalem": "IL",
    "johannesburg": "ZA", "kanata": "CA", "karlsruhe": "DE", "kolkata": "IN", "krakow": "PL",
    "kuala lumpur": "MY", "kyiv": "UA", "lausanne": "CH", "leeds": "GB", "lille": "FR",
    "lima": "PE", "linz": "AT", "lisbon": "PT", "lodz": "PL", "london": "GB", "lyon": "FR",
    "madrid": "ES", "makati": "PH", "mallorca": "ES", "manchester": "GB", "manila": "PH",
    "markham": "CA", "marseille": "FR", "martos": "ES", "medellin": "CO", "melbourne": "AU",
    "mexico city": "MX", "meyrin": "CH", "milan": "IT", "milano": "IT", "minsk": "BY",
    "mississauga": "CA", "monterrey": "MX", "montreal": "CA", "mumbai": "IN", "munich": "DE",
    "nantes": "FR", "new delhi": "IN", "nice": "FR", "nijmegen": "NL", "noida": "IN",
    "oberkochen": "DE", "osaka": "JP", "oslo": "NO", "ottawa": "CA", "oxford": "GB",
    "paris": "FR", "penang": "MY", "perth": "AU", "petah tikva": "IL", "plan-les-ouates": "CH",
    "porto": "PT", "prague": "CZ", "pune": "IN", "rio de janeiro": "BR", "riyadh": "SA",
    "roma": "IT", "rome": "IT", "rotterdam": "NL", "santiago": "CL", "sao paulo": "BR",
    "schaffhausen": "CH", "seoul": "KR", "seville": "ES", "shanghai": "CN", "shenzhen": "CN",
    "singapore": "SG", "sofia": "BG", "stockholm": "SE", "stuttgart": "DE", "suzhou": "CN",
    "sydney": "AU", "taguig": "PH", "taipei": "TW", "tel aviv": "IL", "the hague": "NL",
    "tianjin": "CN", "tokyo": "JP", "toronto": "CA", "toulouse": "FR", "turin": "IT",
    "utrecht": "NL", "valencia": "ES", "vancouver": "CA", "vienna": "AT", "warsaw": "PL",
    "winnipeg": "CA", "wroclaw": "PL", "zagreb": "HR", "zurich": "CH",
}

# Unambiguous US cities/metros that often appear without a state in ATS location strings.
US_CITIES: dict[str, str] = {
    "akron": "OH", "albuquerque": "NM", "allentown": "PA", "anaheim": "CA", "anchorage": "AK",
    "ann arbor": "MI", "appleton": "WI", "asheville": "NC", "atlanta": "GA", "austin": "TX",
    "bakersfield": "CA", "baltimore": "MD", "baton rouge": "LA", "bay area": "CA", "beaverton": "OR",
    "bellevue": "WA", "berkeley": "CA", "bethesda": "MD", "billings": "MT", "binghamton": "NY",
    "boca raton": "FL", "boise": "ID", "boston": "MA", "bothell": "WA", "boulder": "CO",
    "brooklyn": "NY", "buffalo": "NY", "burbank": "CA", "cary": "NC", "champaign": "IL",
    "chapel hill": "NC", "charlotte": "NC", "charlottesville": "VA", "chattanooga": "TN",
    "cheyenne": "WY", "chicago": "IL", "cincinnati": "OH", "cleveland": "OH",
    "colorado springs": "CO", "columbus": "OH", "culver city": "CA", "cupertino": "CA",
    "dallas": "TX", "dayton": "OH", "dearborn": "MI", "denver": "CO", "des moines": "IA",
    "detroit": "MI", "draper": "UT", "durham": "NC", "el segundo": "CA", "eugene": "OR",
    "evanston": "IL", "fargo": "ND", "fort collins": "CO", "fort lauderdale": "FL",
    "fort wayne": "IN", "fort worth": "TX", "fremont": "CA", "fresno": "CA", "frisco": "TX",
    "gaithersburg": "MD", "grand rapids": "MI", "green bay": "WI", "greensboro": "NC",
    "harrisburg": "PA", "hartford": "CT", "herndon": "VA", "hillsboro": "OR", "hoboken": "NJ",
    "honolulu": "HI", "houston": "TX", "huntsville": "AL", "indianapolis": "IN", "irvine": "CA",
    "irving": "TX", "ithaca": "NY", "jacksonville": "FL", "jersey city": "NJ", "kalamazoo": "MI",
    "kansas city": "MO", "kirkland": "WA", "knoxville": "TN", "lansing": "MI", "las vegas": "NV",
    "lehi": "UT", "little rock": "AR", "long beach": "CA", "los angeles": "CA", "louisville": "KY",
    "madison": "WI", "manhattan": "NY", "mclean": "VA", "memphis": "TN", "menlo park": "CA",
    "mesa": "AZ", "miami": "FL", "milpitas": "CA", "milwaukee": "WI", "minneapolis": "MN",
    "mountain view": "CA", "naperville": "IL", "nashville": "TN", "new haven": "CT",
    "new orleans": "LA", "new york": "NY", "new york city": "NY", "niskayuna": "NY", "novi": "MI",
    "nyc": "NY", "oakland": "CA", "oklahoma city": "OK", "omaha": "NE", "orlando": "FL",
    "oshkosh": "WI", "palo alto": "CA", "parsippany": "NJ", "pasadena": "CA", "pensacola": "FL",
    "the woodlands": "TX", "camp hill": "PA", "los altos": "CA", "waukesha": "WI",
    "peoria": "IL", "philadelphia": "PA", "phoenix": "AZ", "pittsburgh": "PA", "plano": "TX",
    "poughkeepsie": "NY", "princeton": "NJ", "providence": "RI", "provo": "UT", "raleigh": "NC",
    "redmond": "WA", "redwood city": "CA", "reno": "NV", "reston": "VA", "richardson": "TX",
    "roanoke": "VA", "rockville": "MD", "sacramento": "CA", "saint louis": "MO", "saint paul": "MN",
    "salt lake city": "UT", "san antonio": "TX", "san diego": "CA", "san francisco": "CA",
    "san jose": "CA", "san mateo": "CA", "santa clara": "CA", "santa monica": "CA",
    "sarasota": "FL", "savannah": "GA", "schenectady": "NY", "scotts valley": "CA",
    "scottsdale": "AZ", "scranton": "PA", "seattle": "WA", "silicon valley": "CA",
    "silver spring": "MD", "sioux falls": "SD", "somerville": "MA", "south bend": "IN",
    "south san francisco": "CA", "spokane": "WA", "st louis": "MO", "st paul": "MN",
    "stamford": "CT", "sunnyvale": "CA", "syracuse": "NY", "tacoma": "WA", "tallahassee": "FL",
    "tampa": "FL", "tampa bay": "FL", "tarrytown": "NY", "tempe": "AZ", "toledo": "OH",
    "torrance": "CA", "tucson": "AZ", "tulsa": "OK", "tuscaloosa": "AL", "tysons": "VA",
    "urbana": "IL", "virginia beach": "VA", "waltham": "MA", "washington d c": "DC",
    "washington dc": "DC", "west lafayette": "IN", "wichita": "KS", "winston salem": "NC",
    "winston-salem": "NC",
}

FOREIGN_ISO2_CODES = frozenset(
    "AD AE AF AG AI AL AM AO AR AT AU AW AZ BA BB BD BE BF BG BH BI BJ BM BN BO BR BS BT BW BY BZ "
    "CA CD CF CG CH CI CK CL CM CN CO CR CU CV CW CY CZ DE DJ DK DM DO DZ EC EE EG ER ES ET FI FJ "
    "FK FM FO FR GA GB GD GE GF GG GH GI GL GM GN GP GQ GR GT GW GY HK HN HR HT HU ID IE IL IM IN "
    "IQ IR IS IT JE JM JO JP KE KG KH KI KM KN KP KR KW KY KZ LA LB LC LI LK LR LS LT LU LV LY MA "
    "MC MD ME MG MH MK ML MM MN MO MQ MR MS MT MU MV MW MX MY MZ NA NC NE NF NG NI NL NO NP NR NU "
    "NZ OM PA PE PF PG PH PK PL PM PT PW PY QA RE RO RS RU RW SA SB SC SD SE SG SI SK SL SM SN SO "
    "SR SS ST SV SX SY SZ TC TD TG TH TJ TL TM TN TO TR TT TV TW TZ UA UG UK UY UZ VA VC VE VG VN "
    "VU WF WS XK YE YT ZA ZM ZW".split()
)

FOREIGN_ISO3_CODES = frozenset(
    "ARE ARG AUS AUT BEL BGD BGR BHR BLR BRA CAN CHE CHL CHN COL CRI CYP CZE DEU DNK DOM ECU EGY "
    "ESP EST FIN FRA GBR GHA GRC GTM HKG HND HRV HUN IDN IND IRL ISL ISR ITA JOR JPN KAZ KEN KOR "
    "KWT LBN LKA LTU LUX LVA MAR MEX MLT MYS NGA NIC NLD NOR NPL NZL OMN PAK PAN PER PHL POL PRT "
    "PRY QAT ROU RUS SAU SGP SLV SRB SVK SVN SWE THA TUN TUR TWN UKR URY VEN VNM ZAF".split()
)

CANADIAN_PROVINCE_CODES = frozenset({"AB", "BC", "MB", "NB", "NL", "NS", "NT", "NU", "ON", "PE", "QC", "SK", "YT"})

CANADIAN_PROVINCE_NAMES = frozenset({
    "alberta", "british columbia", "manitoba", "new brunswick", "newfoundland",
    "newfoundland and labrador", "nova scotia", "nunavut", "northwest territories",
    "ontario", "prince edward island", "quebec", "saskatchewan", "yukon",
})

# Foreign state/province prefix codes commonly seen as "CC-SUB-CITY" in Workday.
INDIAN_STATE_CODES = frozenset({"AP", "DL", "GJ", "HR", "KA", "KL", "MH", "RJ", "TG", "TN", "UP", "WB"})
MEXICAN_STATE_PREFIXES = frozenset({"NLE", "CDMX", "JAL", "QRO", "BCN", "CHH", "COA", "GTO", "PUE", "SLP", "SON", "TAM", "VER", "YUC"})

# Foreign country names (ASCII-folded lowercase). Excludes "jersey" and "georgia" to avoid
# colliding with New Jersey and Georgia (US); "malta" is handled with US-override protection.
FOREIGN_COUNTRY_NAMES = frozenset({
    "afghanistan", "albania", "algeria", "andorra", "angola", "argentina", "armenia", "australia",
    "austria", "azerbaijan", "bahamas", "bahrain", "bangladesh", "barbados", "belarus", "belgium",
    "belize", "benin", "bermuda", "bhutan", "bolivia", "bosnia", "bosnia and herzegovina",
    "botswana", "brazil", "brasil", "brunei", "bulgaria", "burkina faso", "burundi", "cambodia",
    "cameroon", "canada", "cayman islands", "chile", "china", "colombia", "costa rica", "croatia",
    "cuba", "cyprus", "czech republic", "czechia", "denmark", "deutschland", "dominican republic",
    "ecuador", "egypt", "el salvador", "england", "espana", "estonia", "ethiopia", "fiji",
    "finland", "france", "gabon", "gambia", "germany", "ghana", "gibraltar", "great britain",
    "greece", "guatemala", "guernsey", "guyana", "haiti", "honduras", "hong kong", "hungary",
    "iceland", "india", "indonesia", "iran", "iraq", "ireland", "isle of man", "israel", "italia",
    "italy", "ivory coast", "jamaica", "japan", "jordan", "kazakhstan", "kenya", "korea",
    "kosovo", "kuwait", "kyrgyzstan", "laos", "latvia", "lebanon", "lesotho", "liberia", "libya",
    "liechtenstein", "lithuania", "luxembourg", "macao", "macau", "madagascar", "malawi",
    "malaysia", "maldives", "mali", "mauritius", "mexico", "moldova", "monaco",
    "mongolia", "montenegro", "morocco", "mozambique", "myanmar", "namibia", "nederland", "nepal",
    "netherlands", "new zealand", "nicaragua", "niger", "nigeria", "north macedonia",
    "northern ireland", "norway", "oman", "osterreich", "pakistan", "palestine", "panama",
    "papua new guinea", "paraguay", "peru", "philippines", "poland", "polska", "portugal", "qatar",
    "republic of ireland", "republic of korea", "romania", "russia", "russian federation", "rwanda",
    "saudi arabia", "schweiz", "scotland", "senegal", "serbia", "seychelles", "singapore",
    "slovakia", "slovenia", "somalia", "south africa", "south korea", "spain", "sri lanka",
    "sudan", "suisse", "suriname", "sweden", "switzerland", "syria", "taiwan", "tajikistan",
    "tanzania", "thailand", "trinidad and tobago", "tunisia", "turkey", "turkiye", "turkmenistan",
    "uae", "uganda", "uk", "ukraine", "united arab emirates", "united kingdom", "uruguay",
    "uzbekistan", "venezuela", "viet nam", "vietnam", "wales", "yemen", "zambia", "zimbabwe",
})

FOREIGN_REGION_NAMES = frozenset({
    "andalucia", "andalusia", "antioquia", "bavaria", "bayern", "baden wurttemberg",
    "baden-wurttemberg", "catalonia", "cataluna", "cundinamarca", "greater london", "hessen",
    "ile de france", "ile-de-france", "jalisco", "karnataka", "kerala", "maharashtra",
    "new south wales", "noord brabant", "noord-brabant", "noord holland", "noord-holland",
    "north brabant", "north holland", "north rhine westphalia", "north rhine-westphalia",
    "nuevo leon", "queensland", "queretaro", "south holland", "tamil nadu", "telangana",
    "uttar pradesh", "vaud", "vojvodina", "west bengal", "west midlands", "zuid holland",
    "zuid-holland", "zurich",
})

FOREIGN_MACRO_REGIONS = frozenset({
    "emea", "apac", "latam", "europe", "asia", "european union", "latin america", "middle east",
    "southeast asia", "central america", "south america", "all asia",
})


def normalize_state(value: str | None) -> str | None:
    if not isinstance(value, str) or not value.strip():
        return None
    key = " ".join(value.lower().split())
    return key.upper() if key.upper() in STATE_CODES_SET else STATE_NAME_TO_CODE.get(key)


def city_key(value: str) -> str:
    value = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode().lower()
    return " ".join(value.replace(".", "").split())
