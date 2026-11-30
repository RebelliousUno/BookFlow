# Running the scheduled worker

The worker is a one-shot container: it runs the ADK workflow once and exits.
It does not include a scheduler or an API server. ADK telemetry is disabled
in the image so the worker can run without an interactive consent prompt.

1. Install Podman and a Podman Compose provider on the Mac mini.
2. Create `goodreads_agent/.env` with the runtime configuration, including
   `HARDCOVER_APP_API_KEY`, `HARDCOVER_APP_API_URL`, `BUFFER_ACCESS_TOKEN`,
   and the Google authentication settings used by ADK. The worker's
   `NEO4J_URL` is set by Compose to the Neo4j service hostname. If
   `NEO4J_USERNAME`, `NEO4J_PASSWORD`, or `NEO4J_DATABASE` are set in this
   file, they must match the Neo4j service configuration.
3. From the project directory, start Neo4j and run the worker:

   ```sh
   podman compose up -d neo4j
   podman compose run --rm --build worker
   ```

The worker profile keeps it from starting during a normal `compose up`. The
Compose dependency waits for the Neo4j health check when supported by the
installed Compose provider. Neo4j data persists in the `neo4j_data` volume.
The environment file is supplied at runtime and excluded from the image.
If `BUFFER_ACCESS_TOKEN` is missing or `GOODREADS_BACKFILL` is set, the worker
uses stub mode; the stub output is lost when the `--rm` container is removed.

An hourly macOS LaunchAgent is provided in
[`launchd/com.goodreads.agent.plist`](./launchd/com.goodreads.agent.plist). It
starts Neo4j, runs the one-shot worker at the top of each hour, and also runs
once when loaded. Before enabling it, start the Podman machine, build the image,
and create the log directory:

```sh
podman machine start
cd /Users/matthewrobertson/BookFlow
podman compose build worker
mkdir -p "$HOME/Library/Logs/GoodReads"
mkdir -p "$HOME/Library/LaunchAgents"
cp launchd/com.goodreads.agent.plist "$HOME/Library/LaunchAgents/"
launchctl bootstrap "gui/$(id -u)" "$HOME/Library/LaunchAgents/com.goodreads.agent.plist"
```

The plist uses `/Users/matthewrobertson/BookFlow` as its working directory;
update that path and the log paths if your checkout or macOS account differs.
Its `PATH` includes `/opt/podman/bin`, `/opt/homebrew/bin`, and
`/usr/local/bin`; adjust it if Podman or its Compose provider is elsewhere.
The Podman machine must be running whenever the job fires. Review worker output
in `~/Library/Logs/GoodReads/worker.log` and errors in
`~/Library/Logs/GoodReads/worker-error.log`. To unload the job:

```sh
launchctl bootout "gui/$(id -u)" "$HOME/Library/LaunchAgents/com.goodreads.agent.plist"
```

The worker paginates Hardcover activity results and uses a fixed UTC run
boundary. It persists Buffer delivery progress per channel in Neo4j, retries
only channels not yet acknowledged, and advances the activity watermark in the
same transaction that saves the post and activities. Empty fetches do not move
the watermark.

There is an unavoidable small duplicate-delivery window if Buffer accepts a
post but the worker stops before recording that success in Neo4j; Buffer does
not provide an idempotency key in this integration. The Compose file uses a
development Neo4j password and is intended for local use; replace it and
restrict network exposure before deploying beyond a trusted local machine.