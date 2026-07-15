"""Build the FastAPI service that connects QuickBooks Online and Voodoo.

This module is the composition root: it creates configuration, persistence,
OAuth/QBO clients, mapping, Voodoo clients, and the background worker, then
exposes them through approachable HTTP routes.  The lower-level modules remain
independent, so a customer can change mapping or replace one service boundary
without rewriting the web application.

The main request journeys are:

* an Intuit webhook is signature-checked by default, stored, and acknowledged quickly;
* the worker fetches current QBO data, maps it, and executes a Voodoo action;
* direct API callers can safely preview or send already-normalized work; and
* Voodoo callbacks are deduplicated, audited, and optionally forwarded.

Route docstrings are intentionally detailed because FastAPI also publishes them
in the interactive ``/docs`` OpenAPI interface.
"""

from __future__ import annotations

import json
import logging
from contextlib import asynccontextmanager, suppress
from datetime import UTC, datetime
from typing import Any

from fastapi import FastAPI, Header, HTTPException, Query, Request
from fastapi.responses import JSONResponse, RedirectResponse

from . import __version__
from .auth import authenticate_headers
from .clients import FeedbackClient, VoodooClient
from .config import Settings
from .errors import MappingError, OAuthError, RemoteAPIError, WebhookError
from .item_map import ItemLocationMap
from .logging_setup import configure_logging
from .models import (
    CDCRequest,
    CommandBatchRequest,
    DeviceCommand,
    OrderActionRequest,
    OrderSyncRequest,
    QBOEntityRequest,
)
from .qbo_client import QBOClient, canonical_entity_type
from .qbo_oauth import QBOOAuthManager
from .qbo_webhooks import parse_intuit_webhook, verify_intuit_signature
from .rules import RuleSet
from .state import EventStore, IdempotencyConflict, make_event_key, payload_hash
from .transactions import TransactionMapper
from .worker import QBOBackgroundWorker, QBOJobProcessor

logger = logging.getLogger(__name__)


def _utc_now() -> str:
    """Return a timezone-aware UTC timestamp for health/callback responses."""

    return datetime.now(UTC).isoformat()


def _claim_or_replay(
    store: EventStore,
    *,
    direction: str,
    event_key: str,
    kind: str,
    payload: Any,
) -> JSONResponse | None:
    """Claim an event, replay its completed result, or reject concurrent work.

    ``None`` means this caller owns a new/retryable claim and should execute it.
    A completed duplicate receives the original result with ``duplicate=true``.
    Concurrent use of the same key returns HTTP 409 rather than risking two
    physical effects.
    """

    claim = store.claim(
        direction=direction,
        event_key=event_key,
        kind=kind,
        payload=payload,
    )
    if claim.state == "succeeded":
        result = dict(claim.result or {})
        result["duplicate"] = True
        return JSONResponse(result)
    if claim.state == "processing":
        raise HTTPException(
            status_code=409,
            detail="an event with this idempotency key is already processing",
        )
    return None


def _extract_cdc_records(payload: dict[str, Any]) -> list[tuple[str, dict[str, Any]]]:
    """Flatten QBO's nested CDC response into supported entity/type pairs.

    Intuit may represent ``QueryResponse`` as one object or a list.  Unknown
    entity collections are ignored so adding fields to the remote response does
    not break reconciliation of the types this adapter understands.
    """

    records: list[tuple[str, dict[str, Any]]] = []
    for response in payload.get("CDCResponse") or []:
        if not isinstance(response, dict):
            continue
        query_responses = response.get("QueryResponse") or []
        if isinstance(query_responses, dict):
            query_responses = [query_responses]
        for query_response in query_responses:
            if not isinstance(query_response, dict):
                continue
            for key, value in query_response.items():
                try:
                    entity_type = canonical_entity_type(key)
                except ValueError:
                    continue
                if not isinstance(value, list):
                    continue
                for entity in value:
                    if isinstance(entity, dict):
                        records.append((entity_type, entity))
    return records


def create_app(
    settings: Settings | None = None,
    *,
    voodoo_client: VoodooClient | Any | None = None,
    feedback_client: FeedbackClient | Any | None = None,
    event_store: EventStore | None = None,
    oauth_manager: QBOOAuthManager | Any | None = None,
    qbo_client: QBOClient | Any | None = None,
    rule_set: RuleSet | None = None,
    item_map: ItemLocationMap | None = None,
    transaction_mapper: TransactionMapper | None = None,
) -> FastAPI:
    """Create and wire the complete web application.

    Passing no arguments builds normal production dependencies from ``Settings``.
    Every optional client/store/mapper argument is a deliberate customization
    seam and also keeps tests entirely local.  For example, a site can supply a
    database-backed item map or specialized feedback client while retaining the
    routes, authentication, and idempotency behavior.
    """

    settings = settings or Settings.from_env()
    configure_logging(settings.log_level, settings.log_file)

    store = event_store or EventStore(
        settings.state_db,
        processing_timeout_seconds=settings.idempotency_processing_timeout_seconds,
    )
    voodoo = voodoo_client or VoodooClient(settings)
    feedback = feedback_client or FeedbackClient(settings)
    oauth = oauth_manager or QBOOAuthManager(settings, store)
    qbo = qbo_client or QBOClient(settings, oauth)
    rules = rule_set or RuleSet(settings.rules_file)
    locations = item_map or ItemLocationMap(settings.item_map_file)
    mapper = transaction_mapper or TransactionMapper(rules, locations)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        """Start/stop the polling worker with the FastAPI process lifecycle."""

        worker = getattr(app.state, "worker", None)
        if worker is not None and settings.qbo_worker_enabled:
            worker.start()
        yield
        if worker is not None:
            worker.stop()

    app = FastAPI(
        title="Voodoo QuickBooks Online Adapter",
        version=__version__,
        description=(
            "QuickBooks Online Plus/Advanced webhooks and OAuth, direct Voodoo device "
            "lighting, optional Voodoo Orders, CDC reconciliation, and callbacks."
        ),
        lifespan=lifespan,
    )
    app.state.settings = settings
    app.state.store = store
    app.state.voodoo = voodoo
    app.state.feedback = feedback
    app.state.oauth = oauth
    app.state.qbo = qbo
    app.state.rules = rules
    app.state.locations = locations
    app.state.mapper = mapper

    @app.middleware("http")
    async def request_security(request: Request, call_next: Any) -> Any:
        """Apply size limits and authentication according to route trust boundary.

        Administrative ``/v1`` and OAuth-connect routes use inbound auth;
        Voodoo callbacks use their independent callback credential. Intuit's
        webhook uses its exact-body HMAC when signature enforcement is enabled,
        and the OAuth callback is protected by its one-time browser state.
        Public discovery/health routes intentionally remain unauthenticated.
        """

        content_length = request.headers.get("content-length")
        if content_length:
            # Rejecting a declared oversize body before parsing avoids needless
            # memory use.  This check trusts the declared length; production
            # reverse proxies should enforce their own body limit as well.
            try:
                if int(content_length) > settings.max_request_bytes:
                    return JSONResponse(
                        status_code=413, content={"detail": "request body is too large"}
                    )
            except ValueError:
                return JSONResponse(
                    status_code=400, content={"detail": "invalid Content-Length header"}
                )

        path = request.url.path
        auth = None
        # Authentication is grouped by trust boundary instead of repeated in
        # every endpoint.  New routes under a protected prefix inherit it.
        if path.startswith("/v1/callbacks/voodoo"):
            auth = authenticate_headers(
                request.headers,
                auth_type=settings.callback_auth_type,
                api_key=settings.callback_api_key,
                username=settings.callback_username,
                password=settings.callback_password,
                bearer_token=settings.callback_bearer_token,
            )
        elif path == "/v1/qbo/webhooks" or path == "/oauth/qbo/callback":
            # The route applies Intuit's HMAC itself when configured to require
            # signatures. OAuth callback integrity uses the one-time state value.
            auth = None
        elif path.startswith("/v1/") or path.startswith("/oauth/qbo/"):
            auth = authenticate_headers(
                request.headers,
                auth_type=settings.inbound_auth_type,
                api_key=settings.inbound_api_key,
                username=settings.inbound_username,
                password=settings.inbound_password,
                bearer_token=settings.inbound_bearer_token,
            )
        if auth is not None and not auth.allowed:
            headers = {"WWW-Authenticate": auth.challenge} if auth.challenge else None
            return JSONResponse(status_code=401, content={"detail": auth.detail}, headers=headers)
        return await call_next(request)

    @app.exception_handler(RemoteAPIError)
    def remote_error_handler(_request: Request, exc: RemoteAPIError) -> JSONResponse:
        """Expose an outbound service failure as HTTP 502 Bad Gateway."""

        logger.error("%s", exc)
        return JSONResponse(status_code=502, content={"detail": str(exc)})

    @app.exception_handler(MappingError)
    def mapping_error_handler(_request: Request, exc: MappingError) -> JSONResponse:
        """Return HTTP 422 when configured mapping cannot produce a safe action."""

        return JSONResponse(status_code=422, content={"detail": str(exc)})

    @app.exception_handler(OAuthError)
    def oauth_error_handler(_request: Request, exc: OAuthError) -> JSONResponse:
        """Return HTTP 400 for an invalid connection callback or token operation."""

        return JSONResponse(status_code=400, content={"detail": str(exc)})

    @app.exception_handler(WebhookError)
    def webhook_error_handler(_request: Request, exc: WebhookError) -> JSONResponse:
        """Return HTTP 400 when a verified webhook body cannot be normalized."""

        return JSONResponse(status_code=400, content={"detail": str(exc)})

    @app.exception_handler(IdempotencyConflict)
    def idempotency_error_handler(_request: Request, exc: IdempotencyConflict) -> JSONResponse:
        """Return HTTP 409 when one event key is reused for different content."""

        return JSONResponse(status_code=409, content={"detail": str(exc)})

    def execute_commands(commands: list[DeviceCommand], parent_event_key: str) -> dict[str, Any]:
        """Execute a batch while remembering every completed command separately.

        The child key includes batch identity, index, and content.  If command 3
        fails after commands 1 and 2 lit successfully, a retry replays those two
        stored results rather than lighting them again.  POST itself is not
        automatically retried by the HTTP client; this explicit ledger decides
        when a logical command is safe to attempt again.
        """

        results: list[dict[str, Any]] = []
        for index, command in enumerate(commands):
            command_payload = command.model_dump(mode="json", exclude_none=True)
            # A short hash distinguishes a changed command even if a caller
            # accidentally reuses the parent event identity.
            command_key = f"{parent_event_key}:command:{index}:{payload_hash(command_payload)[:20]}"
            claim = store.claim(
                direction="qbo_to_voodoo_command",
                event_key=command_key,
                kind="device_command",
                payload=command_payload,
            )
            if claim.state == "succeeded":
                replayed = dict(claim.result or {})
                replayed["duplicate"] = True
                results.append(replayed)
                continue
            if claim.state == "processing":
                raise HTTPException(409, f"device command {index} is already processing")
            target = command.device_id or command.location
            try:
                response = voodoo.send_command(command)
                item_result = {
                    "index": index,
                    "target": target,
                    "duplicate": False,
                    "response": response,
                }
                store.mark_success(
                    direction="qbo_to_voodoo_command",
                    event_key=command_key,
                    result=item_result,
                )
                results.append(item_result)
            except Exception as exc:
                store.mark_failure(
                    direction="qbo_to_voodoo_command",
                    event_key=command_key,
                    error=str(exc),
                )
                raise
        return {"mode": "direct", "command_count": len(commands), "results": results}

    def execute_order(request: OrderSyncRequest) -> dict[str, Any]:
        """Run a validated order sync and label its normalized action mode.

        Delete/create/launch steps do not have per-step event claims like direct
        commands.  A retry after partial failure repeats the configured sequence,
        relying on a stable order number and replacement behavior to converge.
        """

        result = voodoo.sync_order(
            request.order,
            replace_existing=request.replace_existing,
            launch=request.launch,
        )
        return {"mode": "order", "result": result}

    def execute_order_actions(order_number: str, actions: list[str]) -> dict[str, Any]:
        """Run launch/abort/delete actions in their configured order.

        Results show each completed step.  As with order sync, these steps are
        not independently claimed, so a later failure may cause earlier actions
        to be repeated by a job retry.
        """

        results = []
        for action in actions:
            if action == "launch":
                response = voodoo.launch_order(order_number)
            elif action == "abort":
                response = voodoo.abort_order(order_number)
            elif action == "delete":
                response = voodoo.delete_order(order_number, ignore_missing=True)
            else:
                raise ValueError(f"unsupported order action: {action}")
            results.append({"action": action, "response": response})
        return {"mode": "order_actions", "order_number": order_number, "results": results}

    def execute_mapped(mapped: dict[str, Any], event_key: str) -> dict[str, Any]:
        """Validate and execute the normalized output from ``TransactionMapper``.

        This is the execution-side extension point for mapping modes.  Mapping
        remains network-free; only after the returned shape is converted to
        Pydantic models does this function call Voodoo.
        """

        mode = mapped["mode"]
        if mode == "ignored":
            return mapped
        if mode == "direct":
            command_models = [DeviceCommand.model_validate(item) for item in mapped["commands"]]
            result = execute_commands(command_models, f"{event_key}:rule:{mapped.get('rule')}")
        elif mode == "order":
            request = OrderSyncRequest.model_validate(
                {
                    "event_id": mapped.get("event_id"),
                    "order": mapped["order"],
                    "replace_existing": mapped.get("replace_existing", True),
                    "launch": mapped.get("launch", False),
                }
            )
            result = execute_order(request)
        elif mode == "order_actions":
            result = execute_order_actions(mapped["order_number"], mapped["actions"])
        else:
            raise MappingError(f"unsupported mapped mode {mode!r}")
        result["mapping"] = {
            "rule": mapped.get("rule"),
            "skipped": mapped.get("skipped", []),
            "event_id": mapped.get("event_id"),
        }
        return result

    def process_with_idempotency(
        *,
        kind: str,
        explicit_id: str | None,
        idempotency_header: str | None,
        raw_payload: Any,
        execute: Any,
    ) -> JSONResponse:
        """Run one QBO-originated API action with retry-safe bookkeeping.

        ``X-Idempotency-Key`` wins over a body ``event_id``; otherwise a stable
        hash of the content is used.  Success stores the response for replay.
        Failure is recorded and re-raised so FastAPI can return the appropriate
        error while a deliberate repeat remains possible.
        """

        event_key = make_event_key(kind, idempotency_header or explicit_id, raw_payload)
        replay = _claim_or_replay(
            store,
            direction="qbo_to_voodoo",
            event_key=event_key,
            kind=kind,
            payload=raw_payload,
        )
        if replay is not None:
            return replay
        try:
            result = execute(event_key)
            result.update({"event_key": event_key, "duplicate": False})
            store.mark_success(direction="qbo_to_voodoo", event_key=event_key, result=result)
            return JSONResponse(result)
        except Exception as exc:
            store.mark_failure(direction="qbo_to_voodoo", event_key=event_key, error=str(exc))
            raise

    def process_callback(payload: dict[str, Any]) -> dict[str, Any]:
        """Classify, deduplicate, audit, and optionally forward one Voodoo callback.

        Orders callbacks use ``order_event`` and device callbacks commonly use
        ``acknack``.  The Voodoo nonce plus a payload fingerprint makes related
        but distinct callbacks traceable while exact redelivery replays the
        stored result.  Forwarding is optional because QBO has no universal
        pick-completion object or safe accounting write-back rule.
        """

        if "order_event" in payload:
            event_kind = "business"
            event_name = str(payload.get("order_event") or "unknown")
        elif "acknack" in payload:
            event_kind = "device"
            event_name = str(payload.get("acknack") or "unknown")
        else:
            event_kind = "unknown"
            event_name = "unknown"
        nonce = payload.get("voodoo_nonce") or payload.get("nonce") or "no-nonce"
        event_key = (
            f"voodoo_callback:{event_kind}:{event_name}:{nonce}:{payload_hash(payload)[:20]}"
        )
        replay = _claim_or_replay(
            store,
            direction="voodoo_to_customer",
            event_key=event_key,
            kind=f"callback:{event_kind}",
            payload=payload,
        )
        if replay is not None:
            return json.loads(replay.body.decode())
        envelope = {
            "source": "voodoo",
            "event_kind": event_kind,
            "event_name": event_name,
            "event_key": event_key,
            "received_at": _utc_now(),
            "payload": payload,
        }
        try:
            forward_result = feedback.forward(envelope, event_key)
            result = {
                "accepted": True,
                "duplicate": False,
                "event_key": event_key,
                "event_kind": event_kind,
                "forward": forward_result,
            }
            store.mark_success(direction="voodoo_to_customer", event_key=event_key, result=result)
            return result
        except Exception as exc:
            store.mark_failure(direction="voodoo_to_customer", event_key=event_key, error=str(exc))
            raise

    processor = QBOJobProcessor(settings, store, qbo, rules, mapper, execute_mapped)
    worker = QBOBackgroundWorker(processor, settings.qbo_worker_poll_seconds)
    app.state.processor = processor
    app.state.worker = worker

    @app.get("/")
    def root() -> dict[str, Any]:
        """Show the service identity and the two most useful discovery links."""

        return {
            "service": "Voodoo QuickBooks Online Adapter",
            "version": app.version,
            "docs": "/docs",
            "health": "/healthz",
        }

    @app.get("/healthz")
    def health() -> dict[str, Any]:
        """Confirm that the Python process can answer HTTP requests.

        This liveness check intentionally does not call QBO or Voodoo; a
        dependency outage should not cause a process supervisor to restart an
        otherwise healthy adapter repeatedly.
        """

        return {"status": "ok", "time": _utc_now()}

    @app.get("/readyz")
    def ready() -> JSONResponse:
        """Summarize configuration and basic local readiness.

        HTTP 200 currently requires a usable/simulated Voodoo client plus loaded
        rules and item-map rows.  OAuth and webhook checks are reported
        separately but do not make this route fail, because direct/offline API
        paths remain useful before Intuit connection is complete.
        """

        connections = store.list_qbo_connections()
        checks = {
            "voodoo_configured": settings.voodoo_ready,
            "qbo_oauth_configured": settings.qbo_oauth_ready,
            "qbo_webhook_configured": settings.qbo_webhook_ready,
            "connected_qbo_companies": len(connections),
            "enabled_rules": sum(1 for rule in rules.rules if rule.enabled),
            "item_map_rows": len(locations.rows),
            "worker_enabled": settings.qbo_worker_enabled,
            "dry_run": settings.dry_run,
        }
        ready_state = settings.voodoo_ready and bool(rules.rules) and bool(locations.rows)
        return JSONResponse(status_code=200 if ready_state else 503, content=checks)

    @app.get("/v1/config")
    def config_status(
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    ) -> dict[str, Any]:
        """List sanitized rule/map metadata and important non-secret modes.

        This is useful after restart to confirm which files and environment were
        actually loaded.  Credentials and OAuth tokens are never returned.
        """

        return {
            "rules": rules.describe(),
            "item_map": locations.describe(),
            "qbo_environment": settings.qbo_environment,
            "minor_version": settings.qbo_minor_version,
            "worker_enabled": settings.qbo_worker_enabled,
            "dry_run": settings.dry_run,
        }

    @app.post("/v1/commands")
    def commands(
        request: CommandBatchRequest,
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
        x_idempotency_key: str | None = Header(default=None, alias="X-Idempotency-Key"),
    ) -> JSONResponse:
        """Send one or more already-normalized commands to Voodoo.

        Use this route when upstream middleware already knows the target device
        or Location Alias.  Each command is tracked independently, so retrying a
        partially failed batch does not repeat commands already completed.
        ``DRY_RUN=true`` returns the proposed outbound requests without sending.
        """

        raw = request.model_dump(mode="json", exclude_none=True)
        return process_with_idempotency(
            kind="commands",
            explicit_id=request.event_id,
            idempotency_header=x_idempotency_key,
            raw_payload=raw,
            execute=lambda event_key: execute_commands(request.commands, event_key),
        )

    @app.post("/v1/orders/sync")
    def sync_order(
        request: OrderSyncRequest,
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
        x_idempotency_key: str | None = Header(default=None, alias="X-Idempotency-Key"),
    ) -> JSONResponse:
        """Create or replace a Voodoo Order and optionally launch it.

        ``replace_existing`` deletes the stable order number first; ``launch``
        begins picking after creation.  Unlike direct command items, these
        internal steps are not independently idempotency-tracked, so review
        stable order/replacement behavior before automatic retries in a custom
        workflow.
        """

        raw = request.model_dump(mode="json", by_alias=True, exclude_none=True)
        return process_with_idempotency(
            kind="order_sync",
            explicit_id=request.event_id,
            idempotency_header=x_idempotency_key,
            raw_payload=raw,
            execute=lambda _event_key: execute_order(request),
        )

    @app.post("/v1/orders/{order_number}/launch")
    def launch_order(
        order_number: str,
        request: OrderActionRequest | None = None,
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
        x_idempotency_key: str | None = Header(default=None, alias="X-Idempotency-Key"),
    ) -> JSONResponse:
        """Launch an existing Voodoo Order with event-level duplicate protection."""

        raw = {"order_number": order_number, "action": "launch"}
        return process_with_idempotency(
            kind="order_launch",
            explicit_id=request.event_id if request else None,
            idempotency_header=x_idempotency_key,
            raw_payload=raw,
            execute=lambda _event_key: execute_order_actions(order_number, ["launch"]),
        )

    @app.post("/v1/orders/{order_number}/abort")
    def abort_order(
        order_number: str,
        request: OrderActionRequest | None = None,
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
        x_idempotency_key: str | None = Header(default=None, alias="X-Idempotency-Key"),
    ) -> JSONResponse:
        """Abort an existing Voodoo Order with event-level duplicate protection."""

        raw = {"order_number": order_number, "action": "abort"}
        return process_with_idempotency(
            kind="order_abort",
            explicit_id=request.event_id if request else None,
            idempotency_header=x_idempotency_key,
            raw_payload=raw,
            execute=lambda _event_key: execute_order_actions(order_number, ["abort"]),
        )

    @app.delete("/v1/orders/{order_number}")
    def delete_order(
        order_number: str,
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
        x_idempotency_key: str | None = Header(default=None, alias="X-Idempotency-Key"),
    ) -> JSONResponse:
        """Delete a Voodoo Order; an already-absent order counts as complete."""

        raw = {"order_number": order_number, "action": "delete"}
        return process_with_idempotency(
            kind="order_delete",
            explicit_id=None,
            idempotency_header=x_idempotency_key,
            raw_payload=raw,
            execute=lambda _event_key: execute_order_actions(order_number, ["delete"]),
        )

    @app.get("/oauth/qbo/connect")
    def qbo_connect(
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    ) -> RedirectResponse:
        """Begin Intuit OAuth by redirecting an authenticated administrator.

        The caller must supply the configured inbound credential.  Intuit then
        presents consent and returns to the callback route with a short-lived
        authorization code and the one-time state created here.
        """

        return RedirectResponse(oauth.authorization_url(), status_code=307)

    @app.get("/oauth/qbo/callback")
    def qbo_oauth_callback(
        code: str = "",
        state: str = "",
        realm_id: str = Query(default="", alias="realmId"),
        error: str = "",
    ) -> dict[str, Any]:
        """Validate Intuit's browser callback and store an encrypted token pair.

        This route does not use the administrative API key because Intuit's
        browser redirect cannot provide it.  Integrity instead comes from the
        high-entropy, stored, single-use ``state`` value.
        """

        if error:
            raise OAuthError(f"Intuit authorization failed: {error}")
        oauth.validate_state(state)
        return {"connected": True, **oauth.exchange_code(code, realm_id)}

    @app.get("/v1/qbo/connections")
    def qbo_connections(
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    ) -> list[dict[str, Any]]:
        """List connected QBO realm IDs and expiry metadata, never token values."""

        return store.list_qbo_connections()

    @app.delete("/v1/qbo/connections/{realm_id}")
    def qbo_disconnect(
        realm_id: str,
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    ) -> dict[str, Any]:
        """Delete one local QBO token record without revoking Intuit consent.

        Use Intuit's application-management UI as well when the desired outcome
        is full authorization revocation rather than a local reconnect/reset.
        """

        return {
            "realm_id": realm_id,
            "deleted": store.delete_qbo_token(realm_id),
            "note": "This removes local tokens; disconnect the app in Intuit to revoke consent.",
        }

    @app.post("/v1/qbo/webhooks")
    async def qbo_webhook(request: Request) -> JSONResponse:
        """Accept an Intuit webhook, durably enqueue its changes, and answer 200.

        With ``QBO_WEBHOOK_REQUIRE_SIGNATURE=true`` (the safe default), signature
        verification uses the exact raw bytes and occurs before JSON parsing.
        Setting it false deliberately accepts unsigned JSON and is suitable only
        for an isolated local parser/intake exercise. This route makes no QBO or
        Voodoo network calls. Unexpected realms are counted as discarded and
        still acknowledged, because retrying cannot make a realm authorized.

        A committed pending row survives a normal restart.  The current local
        queue does not reclaim a row stranded as ``processing`` by a process
        crash; inspect jobs and use CDC/manual recovery when evaluating that
        operational case.
        """

        raw_body = await request.body()
        if settings.qbo_webhook_require_signature:
            # Never parse/re-serialize before this comparison: insignificant JSON
            # formatting changes would produce a different HMAC.
            signature = request.headers.get("intuit-signature", "")
            if not settings.qbo_webhook_verifier_token:
                return JSONResponse(
                    status_code=503,
                    content={"detail": "QBO webhook verifier token is not configured"},
                )
            if not verify_intuit_signature(
                raw_body, signature, settings.qbo_webhook_verifier_token
            ):
                return JSONResponse(
                    status_code=401, content={"detail": "invalid Intuit webhook signature"}
                )
        events = parse_intuit_webhook(raw_body)
        allowed = set(settings.qbo_allowed_realms)
        enqueued = duplicates = discarded = 0
        for event in events:
            if allowed and event.realm_id not in allowed:
                discarded += 1
                continue
            inserted = store.enqueue_qbo_job(
                event_key=event.event_key,
                realm_id=event.realm_id,
                entity_type=event.entity_type,
                entity_id=event.entity_id,
                operation=event.operation,
                event_time=event.event_time,
                payload=event.raw,
            )
            if inserted:
                enqueued += 1
            else:
                duplicates += 1
        # The endpoint only verifies and persistently queues.  It performs no QBO
        # or Voodoo network calls, keeping Intuit's acknowledgement path short.
        return JSONResponse(
            status_code=200,
            content={
                "accepted": True,
                "events": len(events),
                "enqueued": enqueued,
                "duplicates": duplicates,
                "discarded": discarded,
            },
        )

    @app.post("/v1/qbo/entities/{realm_id}/{entity_type}/{entity_id}/process")
    def process_qbo_entity(
        realm_id: str,
        entity_type: str,
        entity_id: str,
        request: QBOEntityRequest,
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
        x_idempotency_key: str | None = Header(default=None, alias="X-Idempotency-Key"),
    ) -> JSONResponse:
        """Fetch and process one QBO entity through matching configured rules.

        This authenticated operator route is useful for a controlled test or
        recovery.  Naming ``request.rule`` restricts the action to one rule;
        omitting it runs every enabled match.  It calls live QBO and may call
        live Voodoo unless ``DRY_RUN=true``.
        """

        canonical = canonical_entity_type(entity_type)
        entity = qbo.get_entity(realm_id, canonical, entity_id)
        matching = rules.matching(canonical, request.operation, entity, named_rule=request.rule)
        if not matching:
            raise MappingError("no enabled QBO rule matched this entity and operation")
        raw = {
            "realm_id": realm_id,
            "entity_type": canonical,
            "entity_id": entity_id,
            "operation": request.operation,
            "rule": request.rule,
            "sync_token": entity.get("SyncToken"),
        }

        def run(event_key: str) -> dict[str, Any]:
            """Map and execute every rule selected from the fetched entity."""

            results = []
            for rule in matching:
                mapped = mapper.map_rule(
                    rule,
                    realm_id=realm_id,
                    entity_type=canonical,
                    entity=entity,
                    operation=request.operation,
                    event_id=request.event_id or event_key,
                )
                results.append(execute_mapped(mapped, event_key))
            return {"realm_id": realm_id, "entity_type": canonical, "results": results}

        return process_with_idempotency(
            kind="qbo_manual",
            explicit_id=request.event_id,
            idempotency_header=x_idempotency_key,
            raw_payload=raw,
            execute=run,
        )

    @app.post("/v1/qbo/map/{entity_type}")
    def map_qbo_payload(
        entity_type: str,
        entity: dict[str, Any],
        realm_id: str = Query(default="SAMPLE_REALM"),
        rule: str = Query(...),
        operation: str = Query(default="Manual"),
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    ) -> dict[str, Any]:
        """Preview one named rule against supplied QBO JSON without side effects.

        This route does not fetch QBO or call Voodoo.  It is the safest way to
        iterate on YAML templates and CSV rows before enabling a webhook rule.
        The returned object is a mapping result; use its ``commands`` collection
        when constructing a separate ``/v1/commands`` request.
        """

        canonical = canonical_entity_type(entity_type)
        selected = rules.matching(canonical, operation, entity, named_rule=rule)
        if not selected:
            raise MappingError("the named rule is disabled or its conditions did not match")
        return mapper.map_rule(
            selected[0],
            realm_id=realm_id,
            entity_type=canonical,
            entity=entity,
            operation=operation,
            event_id="mapping-preview",
        )

    @app.post("/v1/qbo/cdc/{realm_id}")
    def qbo_cdc(
        realm_id: str,
        request: CDCRequest,
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    ) -> dict[str, Any]:
        """Run QBO Change Data Capture and optionally enqueue recognized records.

        ``changed_since`` is a caller-managed watermark inside Intuit's history
        window.  With ``process=false`` this is inspection-only.  With
        ``process=true``, deleted records become Delete jobs and every other
        record becomes Update—not Create—so Create-only rules will not recover a
        missed creation through this endpoint without adding Update behavior.
        """

        payload = qbo.cdc(realm_id, request.entities, request.changed_since)
        records = _extract_cdc_records(payload)
        enqueued = 0
        if request.process:
            for entity_type, entity in records:
                entity_id = str(entity.get("Id") or "")
                if not entity_id:
                    continue
                status = str(entity.get("status") or "")
                operation = "Delete" if status.casefold() == "deleted" else "Update"
                event_time = (
                    str((entity.get("MetaData") or {}).get("LastUpdatedTime") or "") or None
                )
                event_key = (
                    f"qbo-cdc:{realm_id}:{entity_type}:{entity_id}:"
                    f"{event_time or payload_hash(entity)[:16]}"
                )
                if store.enqueue_qbo_job(
                    event_key=event_key,
                    realm_id=realm_id,
                    entity_type=entity_type,
                    entity_id=entity_id,
                    operation=operation,
                    event_time=event_time,
                    payload={"source": "cdc", "entity": entity},
                ):
                    enqueued += 1
        return {
            "realm_id": realm_id,
            "changed_since": request.changed_since,
            "record_count": len(records),
            "enqueued": enqueued,
            "response": payload,
        }

    @app.post("/v1/callbacks/voodoo")
    def voodoo_callback_post(
        payload: dict[str, Any],
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    ) -> dict[str, Any]:
        """Accept a JSON Voodoo callback, audit it, and optionally forward it.

        Callback authentication reads configured HTTP headers; query-string API
        keys are not accepted.  Keep payload logging disabled in production
        unless transaction/device details are intentionally being diagnosed.
        """

        if settings.log_payloads:
            logger.info("Voodoo callback: %s", payload)
        return process_callback(payload)

    @app.get("/v1/callbacks/voodoo")
    def voodoo_callback_get(
        request: Request,
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    ) -> dict[str, Any]:
        """Accept a legacy query-string callback using header authentication.

        Query parameters begin as strings.  Known quantity fields are converted
        to integers when possible so GET and JSON POST callbacks produce similar
        forwarding envelopes; unfamiliar/non-numeric values remain unchanged.
        """

        payload: dict[str, Any] = dict(request.query_params)
        for key in (
            "qty",
            "quantity",
            "ordered_quantity",
            "quantity_fulfilled",
            "quantity_remaining",
        ):
            if key in payload:
                with suppress(ValueError):
                    payload[key] = int(payload[key])
        return process_callback(payload)

    @app.get("/v1/events/recent")
    def recent_events(
        limit: int = Query(default=50, ge=1, le=1000),
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    ) -> list[dict[str, Any]]:
        """Return recent idempotency/audit entries for setup and troubleshooting."""

        return store.recent(limit)

    @app.get("/v1/qbo/jobs/recent")
    def recent_qbo_jobs(
        limit: int = Query(default=50, ge=1, le=1000),
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    ) -> list[dict[str, Any]]:
        """Return recent webhook job states, attempts, results, and last errors."""

        return store.recent_qbo_jobs(limit)

    @app.post("/v1/qbo/jobs/process-one")
    def process_one_job(
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    ) -> dict[str, Any]:
        """Process at most one due job manually and report whether one was found.

        This is useful with the background worker disabled during commissioning.
        It does not reclaim a row already stranded in ``processing``.
        """

        return {"processed": processor.process_one()}

    return app
