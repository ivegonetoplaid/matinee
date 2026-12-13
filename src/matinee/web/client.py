"""Authenticated, stateless HTTP choices, film lists and picks for clients other than the website.

A profile's API key (`matinee.keys`) authorizes these routes and stands in for
door admission on them alone; a device token never does. The API reads the
key's profile and never changes it, and never substitutes another source when a
library fails. A film list is the pool a pick would draw from, unchecked
against DoesTheDogDie: content checks run per film and only on a pick.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from pydantic import Field

from matinee.engine import VOTE_FLOOR, Catalog, Viewer, gentlest
from matinee.pick import Pick, Picker, candidates
from matinee.recommendations import ChoiceOut, ClosedModel, QuestionOut, Selection, SelectionIn, select
from matinee.records import Records
from matinee.store import KeyPass, Profile, Store, key_digest
from matinee.tags import Tags
from matinee.web.common import optional_int, problem
from matinee.web.theatre import Theatre
from matinee.web.viewing import DTDD_CREDIT, DTDD_LINK, Seating, pick_out

MAX_FILMS = 200  # films in one page of a list
UNCHECKED_LIST = "These films are not checked against this profile's content topics. Only a pick checks a film."


class ProfileOut(ClosedModel):
    id: int
    name: str
    floor: str


class SelectionOut(SelectionIn):
    profile: ProfileOut
    pool_count: int
    available_count: int
    doors: list[ChoiceOut]
    question: QuestionOut | None


class Credit(ClosedModel):
    text: str
    url: str


class ClientFilm(ClosedModel):
    """A film as a client reads it: what a person needs to choose it, and whether the library holds it."""

    tmdb: int
    title: str
    year: int | None
    runtime_min: int | None
    synopsis: str | None
    genres: list[str]
    tags: list[str]  # up to four genome words, strongest first; none for a film the genome does not cover
    in_library: bool


class PickOut(SelectionOut):
    film: ClientFilm | None
    warnings: list[str]
    excluded: list[int]
    credits: list[Credit]


class FilmsIn(SelectionIn):
    limit: int = Field(default=50, ge=1, le=MAX_FILMS)
    offset: int = Field(default=0, ge=0)


class FilmsOut(SelectionOut):
    """One page of the films a pick would draw from, best regarded first; `total` counts every page."""

    limit: int
    offset: int
    total: int
    films: list[ClientFilm]
    content_checked: bool  # always False: DoesTheDogDie checks run only on a pick
    warnings: list[str]


@dataclass(frozen=True)
class ClientContext:
    profile: Profile
    key: KeyPass


def authenticated(request: Request, store: Store) -> ClientContext | None:
    """The profile whose API key the request bears as `Authorization: Bearer <key>`; None for any other header."""
    scheme, _, secret = request.headers.get("Authorization", "").partition(" ")
    if scheme.lower() != "bearer":
        return None
    key = KeyPass(secret)
    profile = store.use_key(key)
    if profile is None:
        return None
    return ClientContext(profile, key)


def viewer_for(ctx: ClientContext, seating: Seating, body: SelectionIn, topics_on: bool) -> Viewer:
    p = ctx.profile
    return Viewer(
        source=body.source,
        topics=p.topics if topics_on else frozenset(),
        allowed=seating.allowed(p, ctx.key),
        floor=p.floor,
        languages=p.languages,
    )


def output(body: SelectionIn, ctx: ClientContext, selection: Selection) -> SelectionOut:
    return SelectionOut(
        **body.model_dump(),
        profile=ProfileOut(id=ctx.profile.id, name=ctx.profile.name, floor=ctx.profile.floor),
        pool_count=len(selection.pool),
        available_count=len(set(selection.pool) - set(body.seen)),
        doors=selection.doors,
        question=selection.question,
    )


def client_film(films: Any, tags: Tags, tmdb: int, synopsis: str | None) -> ClientFilm:
    row = films.loc[tmdb]
    return ClientFilm(
        tmdb=tmdb,
        title=str(row["name"]),
        year=optional_int(row.year),
        runtime_min=optional_int(row.runtime_min),
        synopsis=synopsis,
        genres=sorted(row.genres),
        tags=tags.of(tmdb),
        in_library=isinstance(row.item_id, str),
    )


def table_synopsis(films: Any, tmdb: int) -> str | None:
    """TMDB's synopsis as the film table keeps it; the list reads no media server."""
    text = films.synopsis.get(tmdb)
    return text if isinstance(text, str) and text else None


@dataclass(frozen=True)
class Drawable:
    """A request's profile, viewer and selection, and the films a pick may draw from, in no particular order."""

    ctx: ClientContext
    cat: Catalog
    viewer: Viewer
    selection: Selection
    result: SelectionOut
    pool: list[int]
    ratings: dict[int, float]


@dataclass(frozen=True)
class ClientService:
    theatre: Theatre
    store: Store
    records: Records
    picker: Picker
    topics_on: bool
    tags: Tags
    synopsis: Callable[[int], str | None]  # the website's synopsis for one film: the library's own, else TMDB's

    def drawable(self, body: SelectionIn, request: Request) -> Drawable | JSONResponse:
        ctx = authenticated(request, self.store)
        if ctx is None:
            return problem(401, "unauthorized", "A valid Matinee API key is required.")
        showing = self.theatre.showing()
        if body.source in ("held", "new") and showing.library != "usable":
            return problem(503, "library_unavailable", "The library cannot be verified. No film was selected.")
        cat = showing.catalog
        viewer = viewer_for(ctx, Seating(self.store, self.records, cat), body, self.topics_on)
        selection = select(cat, viewer, body)
        films = cat.table.films
        ratings = dict(zip(films.index.tolist(), films.rating.fillna(0.0).tolist(), strict=True))
        pool = candidates(selection.pool, body.seen, ratings, selection.prefer)
        return Drawable(ctx, cat, viewer, selection, output(body, ctx, selection), pool, ratings)

    def stale(self) -> list[str]:
        return ["The film table is stale and needs rebuilding."] if self.theatre.stale else []

    def choices(self, body: SelectionIn, request: Request) -> SelectionOut | JSONResponse:
        d = self.drawable(body, request)
        return d if isinstance(d, JSONResponse) else d.result

    def films(self, body: FilmsIn, request: Request) -> FilmsOut | JSONResponse:
        selection_in = SelectionIn.model_validate(body.model_dump(exclude={"limit", "offset"}))
        d = self.drawable(selection_in, request)
        if isinstance(d, JSONResponse):
            return d
        films = d.cat.table.films
        names = dict(zip(films.index.tolist(), films["name"].astype(str).tolist(), strict=True))
        votes = dict(zip(films.index.tolist(), films.vote_count.fillna(0).tolist(), strict=True))
        # As the website ranks: films with enough votes to count first, then the little-known, each by rating.
        ranked = sorted(d.pool, key=lambda t: (votes[t] < VOTE_FLOOR, -d.ratings.get(t, 0.0), names[t], t))
        page = ranked[body.offset : body.offset + body.limit]
        warnings = self.stale()
        if d.viewer.topics:
            warnings.append(UNCHECKED_LIST)
        return FilmsOut(
            **d.result.model_dump(),
            limit=body.limit,
            offset=body.offset,
            total=len(ranked),
            films=[client_film(films, self.tags, t, table_synopsis(films, t)) for t in page],
            content_checked=False,
            warnings=warnings,
        )

    def pick(self, body: SelectionIn, request: Request) -> PickOut | JSONResponse:
        d = self.drawable(body, request)
        if isinstance(d, JSONResponse):
            return d
        films = d.cat.table.films
        drawn = Pick(None, used_up=True)
        if d.pool:
            gentle = gentlest(d.cat, d.viewer, d.pool)
            drawn = self.picker.pick(d.pool, d.viewer.topics, key_digest(d.ctx.key.secret), gentle)
        rendered = pick_out(films, drawn, ticked=d.viewer.languages)
        warnings = [s for s in (rendered.unchecked, rendered.exhausted, rendered.tired) if s]
        if drawn.film is None and not warnings:
            warnings.append("No unoffered film matches these constraints.")
        film = None
        if drawn.film is not None:
            film = client_film(films, self.tags, drawn.film, self.synopsis(drawn.film))
        credits = []
        if d.viewer.topics and d.pool:
            credits.append(Credit(text=DTDD_CREDIT, url=DTDD_LINK))
        return PickOut(
            **d.result.model_dump(),
            film=film,
            warnings=warnings + self.stale(),
            excluded=list(drawn.turned),
            credits=credits,
        )


def add_client_routes(app: FastAPI, service: ClientService) -> None:
    @app.post("/api/client/choices", response_model=None)
    def choices(body: SelectionIn, request: Request) -> SelectionOut | JSONResponse:
        return service.choices(body, request)

    @app.post("/api/client/films", response_model=None)
    def films(body: FilmsIn, request: Request) -> FilmsOut | JSONResponse:
        return service.films(body, request)

    @app.post("/api/client/pick", response_model=None)
    def pick(body: SelectionIn, request: Request) -> PickOut | JSONResponse:
        return service.pick(body, request)
