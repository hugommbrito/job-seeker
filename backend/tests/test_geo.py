"""Map data: distances, the transit seed and its guard, placing offices, and the commute."""

from __future__ import annotations

import io
from datetime import timedelta

import httpx2
import pydantic
import pytest
from django.core.management import call_command
from django.core.management.base import CommandError
from django.utils import timezone

from apps.companies.models import Company, CompanyOffice, OfficeSearch
from apps.geo import transit
from apps.geo.commute import (
    StraightLine,
    commute_distance,
    days_on_site,
    linear_decay,
    office_transit,
    scaled_by_days,
)
from apps.geo.distance import Point, haversine_m, walking_m
from apps.geo.geocoding import Nominatim, Place, get_geocoder
from apps.geo.index import Stop, StopIndex, stop_index
from apps.geo.ladders import ladder_problems
from apps.geo.models import TransitStop
from apps.geo.offices import company_place, locate_offices, office_in, search_offices
from apps.geo.tasks import locate_company_offices
from apps.operations.models import TaskRun
from apps.profiles.settings import CommuteSettings, TransitTier
from apps.sources import breaker as breaker_module
from apps.sources.http import PoliteClient
from apps.sources.models import SourceState

pytestmark = pytest.mark.django_db

UNION = Point(43.6452, -79.3806)
BLOOR_YONGE = Point(43.6709, -79.3857)


@pytest.fixture(autouse=True)
def no_waiting(monkeypatch):
    monkeypatch.setattr(breaker_module, "wait_for", lambda _seconds: None)


def north(metres: float, origin: Point = UNION) -> Point:
    return Point(origin.latitude + metres / 111_195, origin.longitude)


# --- Distance and the index


def test_distances_on_the_ground():
    assert haversine_m(UNION, UNION) == 0
    assert 2850 < haversine_m(UNION, BLOOR_YONGE) < 2900
    assert haversine_m(UNION, BLOOR_YONGE) == pytest.approx(haversine_m(BLOOR_YONGE, UNION))
    assert walking_m(UNION, north(1000)) == pytest.approx(1300, rel=0.01)


def test_the_nearest_stop_of_a_mode_is_found_within_reach_only():
    index = StopIndex(
        [
            Stop("near bus", "bus", north(100)),
            Stop("far subway", "subway", north(2500)),
            Stop("nearer subway", "subway", north(600)),
        ]
    )
    assert index.size == 3
    stop, metres = index.nearest(UNION, ["subway", "light_rail"], 1000)
    assert stop.name == "nearer subway"
    assert metres == pytest.approx(600, rel=0.01)
    # Across the grid's cells, and not beyond the reach asked for.
    assert index.nearest(UNION, ["subway"], 3000)[0].name == "nearer subway"
    assert index.nearest(UNION, ["subway"], 500) is None
    assert index.nearest(UNION, ["streetcar"], 5000) is None
    assert index.nearest(UNION, ["bus", "subway"], 5000)[0].name == "near bus"


# --- The transit seed


def node(osm_id, lat, lon, **tags):
    return {"type": "node", "id": osm_id, "lat": lat, "lon": lon, "tags": tags}


def overpass(*, lines=None, streetcar=320, bus=5200, extra_stations=()):
    """Four answers shaped as Overpass gives them, with a sound number of everything."""
    lines = {"1": 32, "2": 27, "4": 5, "5": 17, "6": 13} if lines is None else lines
    stations, routes = [], []
    next_id = 1000
    for ref, count in lines.items():
        members = []
        for number in range(count):
            lat, lon = 43.60 + int(ref) * 0.02, -79.60 + number * 0.004
            kind = "light_rail" if ref in ("5", "6") else "subway"
            name = f"Line{ref} Stop{number}"
            stations.append(node(next_id, lat, lon, name=name, railway="station", station=kind))
            # The route lists a platform a few metres from the station node, by the same name.
            routes.append(node(next_id + 50_000, lat + 0.0001, lon, name=name))
            members.append({"type": "node", "ref": next_id + 50_000, "role": "stop"})
            next_id += 1
        routes.append(
            {"type": "relation", "id": 9000 + int(ref), "tags": {"ref": ref}, "members": members}
        )
    stations += list(extra_stations)
    return {
        "stations": {"elements": stations},
        "routes": {"elements": routes},
        "streetcar": {
            "elements": [node(200_000 + n, 43.65, -79.40 + n * 0.0001) for n in range(streetcar)]
        },
        "bus": {
            "elements": [
                node(300_000 + n, 43.70, -79.50 + n * 0.0001, name=f"Bus {n}") for n in range(bus)
            ]
        },
    }


def test_a_sound_seed_is_parsed_with_each_stations_lines_and_written():
    stops = transit.parse(overpass())
    assert transit.problems(stops) == []
    by_mode = {mode: sum(stop.mode == mode for stop in stops) for mode in ("subway", "light_rail")}
    assert by_mode == {"subway": 64, "light_rail": 30}
    first = next(stop for stop in stops if stop.name == "Line1 Stop0")
    assert first.lines == ("1",)

    TransitStop.objects.create(
        osm_id=1, name="Stale", mode="bus", latitude=0, longitude=0, seeded_at=timezone.now()
    )
    counts = transit.write(stops, timezone.now())
    assert counts == {"subway": 64, "light_rail": 30, "streetcar": 320, "bus": 5200}
    assert TransitStop.objects.count() == len(stops)
    assert not TransitStop.objects.filter(name="Stale").exists(), "a seed replaces, never adds to"
    assert TransitStop.objects.get(name="Line5 Stop3").lines == ["5"]


@pytest.mark.parametrize(
    ("answers", "complaint"),
    [
        (overpass(lines={"1": 32, "2": 27, "4": 5, "5": 3, "6": 13}), "Line 5: found 3 stations"),
        (overpass(lines={"1": 32, "2": 27, "4": 5, "6": 13}), "Line 5: found 0 stations"),
        (overpass(streetcar=40), "Streetcar: found 40 stops"),
        (overpass(bus=0), "Bus: found 0 stops"),
    ],
)
def test_a_thinned_out_seed_is_refused_and_what_is_stored_stays(answers, complaint):
    kept = TransitStop.objects.create(
        osm_id=1, name="Kept", mode="bus", latitude=0, longitude=0, seeded_at=timezone.now()
    )
    with pytest.raises(transit.SeedRefused, match=complaint):
        transit.write(transit.parse(answers), timezone.now())
    assert list(TransitStop.objects.all()) == [kept]


def test_a_namesake_far_away_does_not_borrow_a_line():
    # Another network's "Line1 Stop0", a hundred kilometres off: the same name is not enough.
    far = node(77, 44.9, -78.0, name="Line1 Stop0", railway="station", station="light_rail")
    stops = transit.parse(overpass(extra_stations=[far]))
    assert next(stop for stop in stops if stop.osm_id == 77).lines == ()
    with pytest.raises(transit.SeedRefused, match="no elements list"):
        transit.parse({**overpass(), "bus": {"remark": "runtime error"}})


def _serving(answers, seen=None):
    def handler(request):
        query = request.url.params["data"]
        if seen is not None:
            seen.append(request)
        name = next(name for name, text in transit.QUERIES.items() if text == query)
        answer = answers[name]
        return answer if isinstance(answer, httpx2.Response) else httpx2.Response(200, json=answer)

    return PoliteClient(transport=httpx2.MockTransport(handler), sleep=lambda _seconds: None)


def test_the_seed_command_asks_four_questions_and_writes_only_a_sound_answer(monkeypatch):
    path = "apps.geo.management.commands.seed_transit.PoliteClient"
    # No time passes in a test, so the four paced questions queue up behind one another.
    monkeypatch.setattr(breaker_module, "MAX_WAIT", timedelta(hours=1))
    seen = []
    monkeypatch.setattr(path, lambda: _serving(overpass(), seen))
    out = io.StringIO()
    call_command("seed_transit", "--dry-run", stdout=out)
    assert len(seen) == 4
    assert seen[0].url.host == "overpass-api.de"
    assert "Would write 5614 stops" in out.getvalue()
    assert "Line 5: 17" in out.getvalue()
    assert not TransitStop.objects.exists()

    call_command("seed_transit", stdout=out)
    assert TransitStop.objects.count() == 5614
    assert "OpenStreetMap contributors" in out.getvalue()
    # The questions were paced through the breaker, like every other outside request.
    assert SourceState.objects.filter(source="overpass").exists()

    monkeypatch.setattr(path, lambda: _serving(overpass(bus=10)))
    with pytest.raises(CommandError, match="thinned out"):
        call_command("seed_transit", stdout=io.StringIO())
    assert TransitStop.objects.count() == 5614, "the stops already there are kept"

    monkeypatch.setattr(path, lambda: _serving({**overpass(), "stations": httpx2.Response(429)}))
    with pytest.raises(CommandError, match="paused: http_429"):
        call_command("seed_transit", stdout=io.StringIO())


def test_the_index_follows_the_seed():
    assert stop_index().size == 0
    now = timezone.now()
    TransitStop.objects.create(
        osm_id=1, mode="subway", latitude=43.6452, longitude=-79.3806, seeded_at=now
    )
    index = stop_index()
    assert index.size == 1
    assert stop_index() is index, "the same seed is not loaded twice"
    TransitStop.objects.create(
        osm_id=2, mode="bus", latitude=43.65, longitude=-79.38, seeded_at=now + timedelta(seconds=1)
    )
    assert stop_index().size == 2


# --- Placing offices


def geocoding(answer, seen=None) -> PoliteClient:
    def handler(request):
        if seen is not None:
            seen.append(request)
        return answer if isinstance(answer, httpx2.Response) else httpx2.Response(200, json=answer)

    return PoliteClient(transport=httpx2.MockTransport(handler), sleep=lambda _seconds: None)


STREET = [
    {
        "lat": "43.6480",
        "lon": "-79.3800",
        "category": "place",
        "address": {"house_number": "100", "road": "Example Street", "city": "Toronto"},
    }
]
BUILDING = [
    {
        "lat": "43.6481",
        "lon": "-79.3801",
        "category": "office",
        "address": {"road": "Example Street"},
    }
]
CITY = [
    {
        "lat": "43.6532",
        "lon": "-79.3832",
        "category": "boundary",
        "addresstype": "city",
        "address": {"city": "Toronto"},
    }
]


def test_only_a_place_on_a_street_is_an_answer(settings):
    seen = []
    point = Nominatim(geocoding(STREET, seen)).locate("100 Example Street, Toronto")
    assert point == Point(43.648, -79.38)
    sent = seen[0]
    assert sent.url.host == "nominatim.openstreetmap.org"
    assert dict(sent.url.params) == {
        "q": "100 Example Street, Toronto",
        "format": "jsonv2",
        "limit": "1",
        "addressdetails": "1",
        "countrycodes": "ca",
    }
    assert sent.headers["user-agent"].startswith("job-seeker/")
    assert Nominatim(geocoding(BUILDING)).locate("Example Tower") == Point(43.6481, -79.3801)
    # The middle of a city is what a geocoder says when it does not know the address.
    assert Nominatim(geocoding(CITY)).locate("Somewhere in Toronto") is None
    assert Nominatim(geocoding([])).locate("Nowhere") is None
    assert Nominatim(geocoding([{"category": "office"}])).locate("No coordinates") is None

    assert get_geocoder(geocoding([])) is None, "off unless configured"
    settings.GEOCODER = "nominatim"
    assert isinstance(get_geocoder(geocoding([])), Nominatim)


def _office(company, address="100 Example Street, Toronto", **fields):
    return CompanyOffice.objects.create(company=company, address=address, **fields)


def test_offices_with_an_address_are_placed_once(settings):
    company = Company.objects.create(name="Example Corp")
    known = _office(
        company, "1 Known Road", latitude=43.7, longitude=-79.4, geocode_source="manual"
    )
    found = _office(company)
    unknown = _office(company, "Somewhere vague")

    def answering(request):
        return httpx2.Response(
            200, json=STREET if "100 Example" in request.url.params["q"] else CITY
        )

    http = PoliteClient(transport=httpx2.MockTransport(answering), sleep=lambda _seconds: None)
    assert locate_offices(Nominatim(http)) == {"located": 1, "not_found": 1, "failed": 0}
    found.refresh_from_db()
    unknown.refresh_from_db()
    known.refresh_from_db()
    assert (str(found.latitude), found.geocode_source) == ("43.648000", "nominatim")
    assert (unknown.latitude, unknown.geocode_source) == (None, "not_found")
    assert known.geocode_source == "manual", "one a person placed is never asked about"
    # Asked once each: nothing is left to ask.
    assert locate_offices(Nominatim(http)) == {"located": 0, "not_found": 0, "failed": 0}

    # A refusal stops the run and leaves the office to be asked about later.
    later = _office(company, "200 Other Avenue")
    refusing = Nominatim(geocoding(httpx2.Response(429)))
    assert locate_offices(refusing) == {"located": 0, "not_found": 0, "failed": 0}
    later.refresh_from_db()
    assert later.geocode_source == ""
    assert SourceState.objects.get(source="nominatim").pause_reason == "http_429"


def test_the_task_does_nothing_until_a_geocoder_is_chosen():
    locate_company_offices()
    assert TaskRun.objects.get().counts == {"not_configured": 1}


# --- Searching for a company by its name


def named(name, city="Toronto", **changes):
    """A place on the map as Nominatim describes it, with a name, on a street, in a city."""
    return {
        "lat": "43.6455",
        "lon": "-79.3810",
        "category": "office",
        "type": "company",
        "name": name,
        "osm_type": "node",
        "osm_id": 123,
        "display_name": f"{name}, 100 Example Street, {city}, Canada",
        "address": {
            "office": name,
            "house_number": "100",
            "road": "Example Street",
            "city": city,
            "country": "Canada",
        },
        **changes,
    }


def test_a_search_by_name_returns_only_named_places_on_a_street(settings):
    seen = []
    answer = [named("Example"), *CITY, named(""), named("Elsewhere", lat=None)]
    (place,) = Nominatim(geocoding(answer, seen)).places("Example Corp, Toronto")
    assert (place.name, place.address, place.point, place.reference) == (
        "Example",
        "100 Example Street",
        Point(43.6455, -79.381),
        "node/123",
    )
    assert "Toronto" in place.where
    params = dict(seen[0].url.params)
    assert (params["q"], params["limit"]) == ("Example Corp, Toronto", "5")
    # Only a reference of OpenStreetMap's own form is kept: it becomes a link on the page.
    (odd,) = Nominatim(geocoding([named("Example", osm_type="javascript")])).places("Example")
    assert odd.reference == ""


def _place(name, where="Example, 100 Example Street, Toronto, Canada"):
    return Place(name, "100 Example Street", where, Point(43.6455, -79.381), "node/123")


def test_the_place_kept_begins_with_the_companys_name_and_is_in_its_city():
    def kept(*places, company="Example Corp"):
        candidates = [_place(place) if isinstance(place, str) else place for place in places]
        found = company_place(candidates, company, "Toronto")
        return found.name if found else None

    assert kept("Example") == "Example", "the legal suffix is left out"
    assert kept("Example Canada") == "Example Canada"
    assert kept("EXAMPLE Inc.") == "EXAMPLE Inc."
    # A name that only contains the company's, or starts with it inside a word, is another's.
    assert kept("Cafe Example") is None
    assert kept("Examples Bakery") is None
    assert kept(_place("Example", where="1 Rue Exemple, Montreal, Canada")) is None
    assert kept("Cafe Example", "Example") == "Example", "the first that matches"
    assert kept("Example Corp", company="Example Corporation Ltd") == "Example Corp"


def test_a_company_is_searched_for_once_per_city_and_the_answer_is_kept(settings):
    company = Company.objects.create(name="Example Corp")
    other = Company.objects.create(name="Other Co")
    asked = []

    def answering(request):
        asked.append(request.url.params["q"])
        found = named("Example") if "Example" in request.url.params["q"] else named("Somebody")
        return httpx2.Response(200, json=[found])

    http = PoliteClient(transport=httpx2.MockTransport(answering), sleep=lambda _seconds: None)
    wanted = [(company, "Toronto"), (other, "Toronto")]
    assert search_offices(Nominatim(http), wanted) == {
        "suggested": 1,
        "nothing_suggested": 1,
        "search_failed": 0,
    }
    found = OfficeSearch.objects.get(company=company)
    assert (found.name, found.address, str(found.latitude), found.reference, found.source) == (
        "Example",
        "100 Example Street",
        "43.645500",
        "node/123",
        "nominatim",
    )
    nothing = OfficeSearch.objects.get(company=other)
    assert (nothing.name, nothing.latitude, nothing.reference) == ("", None, "")
    assert not CompanyOffice.objects.exists(), "what is found is a suggestion, not an office"

    # Asked once each, whatever the answer, however the city is written.
    again = search_offices(Nominatim(http), [(company, "toronto"), (other, "Toronto")])
    assert again == {"suggested": 0, "nothing_suggested": 0, "search_failed": 0}
    assert asked == ["Example Corp, Toronto", "Other Co, Toronto"]

    # A refusal stops the run and leaves the company to be searched for later.
    refusing = Nominatim(geocoding(httpx2.Response(429)))
    assert search_offices(refusing, [(company, "Vancouver")]) == {
        "suggested": 0,
        "nothing_suggested": 0,
        "search_failed": 0,
    }
    assert not OfficeSearch.objects.filter(city="Vancouver").exists()


def test_a_posting_is_measured_only_to_the_office_in_its_own_city():
    company = Company.objects.create(name="Example Corp")
    toronto = _office(company, city="Toronto", latitude=43.648, longitude=-79.38)
    _office(company, "1 Burrard Street", city="Vancouver", latitude=49.28, longitude=-123.12)
    _office(company, "No coordinates yet", city="Montréal")

    assert office_in(company, ["Toronto, ON (Hybrid)"]) == toronto
    assert office_in(company, ["", "Remote - Canada", "TORONTO"]) == toronto
    # Another city, a city whose office has no coordinates, and no city at all: unknown.
    assert office_in(company, ["Ottawa, ON"]) is None
    assert office_in(company, ["Montreal, QC"]) is None
    assert office_in(company, []) is None
    assert office_in(company, ["Torontonian Suites"]) is None, "a whole word, not a fragment"
    # Two offices in one city: which one cannot be known, so neither is assumed.
    _office(company, "200 Other Avenue, Toronto", city="Toronto", latitude=43.70, longitude=-79.40)
    assert office_in(company, ["Toronto, ON"]) is None


# --- The commute


def test_decay_is_a_straight_line_between_full_and_nothing():
    assert linear_decay(0, 5, 30) == 1
    assert linear_decay(5, 5, 30) == 1
    assert linear_decay(17.5, 5, 30) == pytest.approx(0.5)
    assert linear_decay(30, 5, 30) == 0
    assert linear_decay(99, 5, 30) == 0


def test_the_two_components_and_the_days_on_site():
    settings = CommuteSettings()
    near = StraightLine().estimate(UNION, north(2000))
    far = StraightLine().estimate(UNION, north(17_500))
    assert near.distance_km == pytest.approx(2.0, rel=0.01)
    assert commute_distance(near, settings) == 1
    assert commute_distance(far, settings) == pytest.approx(0.5, abs=0.01)

    stops = StopIndex([Stop("subway", "subway", UNION), Stop("bus", "bus", north(700))])
    assert office_transit(UNION, stops, settings) == 1
    # 500 m in a straight line is a 650 m walk: half way between full and nothing.
    assert office_transit(north(500), stops, settings) == pytest.approx(0.5, abs=0.02)
    # Out of the subway's reach and at a bus stop's door: the bus's credit, whole.
    assert office_transit(north(700), stops, settings) == pytest.approx(0.3, abs=0.01)
    assert office_transit(north(5000), stops, settings) == 0
    assert office_transit(UNION, StopIndex([]), settings) == 0

    assert days_on_site("remote", 3, settings) == 0
    assert days_on_site("hybrid", None, settings) == 3
    assert days_on_site("onsite", None, settings) == 5
    assert days_on_site("hybrid", 2, settings) == 2
    assert days_on_site("unknown", None, settings) == 5, "not stated: the cautious reading"
    # Two days a week costs two fifths of what every day would; no days costs nothing.
    assert scaled_by_days(0.5, 5) == pytest.approx(0.5)
    assert scaled_by_days(0.5, 2) == pytest.approx(0.8)
    assert scaled_by_days(0.0, 0) == 1


def test_the_ladders_hold_and_a_broken_one_is_caught():
    assert ladder_problems() == []
    # A profile that values a bus above a streetcar: the order the plan promises is gone, and
    # the check says so instead of passing by construction.
    upside_down = CommuteSettings(
        transit_ladder=[
            TransitTier(modes=["subway", "light_rail"], credit=1.0),
            TransitTier(modes=["streetcar"], credit=0.2),
            TransitTier(modes=["bus"], credit=0.9),
        ]
    )
    assert any("out of order" in problem for problem in ladder_problems(upside_down))


def test_verify_runs_the_ladders():
    out = io.StringIO()
    call_command("verify", stdout=out)
    assert "commute ladders: 0 problem(s)" in out.getvalue()


@pytest.mark.parametrize(
    "fields",
    [
        {"full_credit_km": 30, "zero_at_km": 5},
        {"zero_at_km": 0},
        {"hybrid_days": 0},
        {"unknown_office_credit": 1.5},
        {"transit_ladder": [{"modes": [], "credit": 1}]},
        {"transit_ladder": [{"modes": ["ferry"], "credit": 1}]},
        {
            "transit_ladder": [
                {"modes": ["bus"], "credit": 0.3, "full_within_m": 900, "zero_at_m": 400}
            ]
        },
        {"invented": 1},
    ],
)
def test_commute_settings_that_make_no_sense_are_refused(fields):
    with pytest.raises(pydantic.ValidationError):
        CommuteSettings.model_validate(fields)
