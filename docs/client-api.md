# Client API

Matinee exposes stateless HTTP operations for clients other than its website,
authorized by a profile's API key. They call the same engine and picker as the
website. They do not wait for browser animations and do not play films, change
profiles, or manage another application's conversation.
The website keeps its existing routes and behavior.

## Authorization and setup

1. Create or choose a dedicated profile in Matinee, and set its rating floor,
   languages and content exclusions there. The client acts as that profile.
2. Open the profile's page (My profile) and find **API keys**. Name the key
   after the client, such as "Voice assistant", and choose **Make a key**.
3. Copy the key, which starts `mat_`, straight into the client's secret store.
   Matinee shows it once and keeps only a digest of it, so it cannot show it
   again. A lost key is revoked and replaced, never recovered.

Send the key on every request as `Authorization: Bearer <key>`. The key selects
the profile; a request cannot name another one. A missing, unknown or revoked
key produces `401 unauthorized`.

The client API stands outside the door word: the key is its whole
authorization, so a client needs no admission cookie. The key admits nothing
else. It opens no website page or profile route, and a device token never
authorizes the client API. A key reads its profile's settings, ratings and
hidden films and never changes them.

The profile's page lists its keys by name, with when each was made and last
used. **Revoke** deletes a key at once, and the client's next request is
refused. Deleting the profile revokes all its keys. Keep keys out of chats,
URLs, source files and logs.

Keep the API on the installation's private network. No public endpoint is
required. Use HTTPS or a trusted encrypted transport when the key crosses a
network. Disable client redirects so the key cannot reach another host.

## Requests

Send JSON to `POST /api/client/choices`, `POST /api/client/films` or
`POST /api/client/pick`:

```json
{
  "source": "held",
  "tree": "horror",
  "answers": [{"question": "flavour", "option": "supernatural"}],
  "year_min": null,
  "year_max": null,
  "seen": []
}
```

The example choice is usable only when Matinee offers it for the current profile
and library. Start with `{}` to inspect doors or pick from the whole permitted
pool. Omit `tree` or use `null` before choosing a door. Send the entire constraint
set on each call. Matinee retains no client conversation state.

- `source` defaults to `held`. `new` means films not in the library, not newer
  releases. `all` explicitly requests both pools.
- `tree` is a door identifier returned by Matinee.
- `answers` contains up to twelve ordered choices. Each names the current
  question and a returned option identifier. A uniquely named flavour uses its
  canonical identifier, such as `supernatural`. Other choices use the tree's
  question-local `option_0`, `option_1`, etc. Clients must inspect current choices
  instead of maintaining their own mapping.
- `year_min` and `year_max` are inclusive release-year bounds. An explicit bound
  excludes unknown years. Bounds refine the engine's resulting pool, so adding a
  release bound does not invalidate earlier choices merely by making the pool
  small. No result ever silently drops a bound.
- `seen` contains up to 200 positive TMDB identifiers to avoid on a subsequent
  pick. A fully exhausted pool returns no film, rather than resetting this list.

The profile supplies the rating floor, languages, hidden films, previous ratings
and content exclusions. The client cannot override these settings. An early pick
needs no answers to remaining questions. To change direction, send the replacement
door and choices. To request another, retain constraints and add offered films to
`seen`. To request a newer film, retain constraints and increase `year_min` using
the selected film's known year.

Unknown fields, malformed bounds and invalid sources fail with `422`. An unknown,
stale, unavailable or out-of-order choice fails with `400`. The API never repairs
an invalid choice by widening the pool. A library that is absent or cannot be
read produces `503 library_unavailable` for `held` and `new`, even if the website
can continue with films outside the library.

## Responses

Every operation returns the supplied constraints plus:

- `profile`: its `id`, `name` and configured `floor`.
- `pool_count`: films matching the constraints before `seen` or content checks.
- `available_count`: those films less the supplied `seen` identifiers.
- `doors`: currently available `{id, label, count}` entries.
- `question`: the next `{id, options}` or `null`. Each option has `id`, `label`
  and `count`. Counts include release bounds. Labels use canonical filter terms
  where available instead of the website's theatrical prose.

### Films

`/api/client/films` lists every film a pick could draw from: the constraints
and the profile's settings applied, less `seen`, and, where the answers ask for
better-rated films, the better-rated half, as a pick draws. It takes the same
body plus `limit` (1 to 200, default 50) and `offset` (default 0), and returns
`total`, the count of every listed film, beside `limit`, `offset` and that page
of `films`, best regarded first: films with at least 200 TMDB votes by audience
rating, then the little-known ones by rating, then films with no rating. Page through with `offset` until it reaches `total`.

Each film is `{tmdb, title, year, runtime_min, synopsis, genres, tags,
in_library}`. `synopsis` is TMDB's, as the film table keeps it; the list reads
no media server. `tags` holds up to four genome words, strongest first, and is
empty for a film the genome does not cover. `in_library` is false for a film
from `source: "new"`, which a client may request elsewhere, such as in Seerr.

The list is never checked against the profile's content topics: those checks
look each film up and run only on a pick. Every list returns
`content_checked: false`, and `warnings` says so when the profile has topics.
A client that offers a listed film to a person with topics must say that it is
unchecked. `warnings` also notes a stale film table.

### Picks

A pick also returns `film`, shaped as a listed film, or `null` when nothing can be
selected. Its `synopsis` is the one the website shows: the library's own for a
film it holds, else TMDB's. It returns `warnings` and `excluded`, the identifiers rejected by the
profile's content checks during this pick. Preserve the title and year for any
separately authorized playback handoff. Counts are not promises that content
checks will allow a film: those checks run only at selection time.

Picks also return `credits` as `{text, url}` entries when content checks run.
Clients must retain the DoesTheDogDie attribution wherever those results appear,
including a link where the medium permits. Its checks are best effort, never a
guarantee. The installation and its clients remain subject to [data terms](data-terms.md).

Clients must surface warnings, including unchecked content or an exhausted pool.
A null film is not permission to invent a Matinee result. The Matinee website's
error envelope uses `error` and `message`; the API uses it for service and
authorization failures too. Responses are `Cache-Control: no-store` and contain
no credentials, media-server item identifiers or private service addresses.
