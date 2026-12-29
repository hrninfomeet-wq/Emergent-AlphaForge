"""Flattrade async client — satisfies the BrokerClient Protocol.

Transport: POST https://piconnect.flattrade.in/PiConnectAPI/<Route>
Body (form-encoded): jData=<json.dumps(jdata)>&jKey=<jKey>

All Noren responses carry a top-level "stat" field:
  "Ok"      → success; parse the response-specific fields
  otherwise → reject; "emsg" contains the reason

Order methods (place/cancel/modify) are implemented for Protocol conformance
but are host-tested only via request-building + response-parsing in this plan
(L0.4). Real-broker exercise deferred to L3.

WebSocket (order management stream):
  URL: wss://piconnect.flattrade.in/PiConnectWSAPI/
  On connect: send {"t": "c", "uid": uid, "actid": actid, "susertoken": jKey, "source": "API"}
  Messages: JSON with "t" field; "t"=="om" → dispatch to on_om callback.
"""
from __future__ import annotations

import json
import logging
import math
import socket
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Dict, List, Optional

import httpx

from app.live._net import force_ipv4, ipv4_transport
from app.live.broker_protocol import BrokerReadError, OrderIntent, OrderResult
from app.live.oco_verify import alert_triggers, matching_alert_ids
from app.live.order_budget import OrderRateBudget, budget_for

log = logging.getLogger(__name__)

_PICONNECT_BASE = "https://piconnect.flattrade.in/PiConnectAPI"
_PICONNECT_WS = "wss://piconnect.flattrade.in/PiConnectWSAPI/"

# Noren signals a genuinely EMPTY book (flat account / no orders) with a Not_Ok
# response whose emsg contains "no data" — e.g. a flat account's PositionBook
# returns {"stat":"Not_Ok","emsg":'Error Occurred : 5 "no data"'} (confirmed in
# docs/Resources/flattrade-pi-api/catalog.json). That is NOT an error and must
# stay an empty result. EVERY OTHER Not_Ok (Session Expired, Server Timeout,
# Invalid Input, …) is a real read failure and must raise BrokerReadError so no
# caller can mistake an unreadable book for a flat account. If a future book's
# empty-signal uses a different phrase, add it here (keep it conservative — a
# false "empty" re-introduces the swallow-error bug this guards against).
_NO_DATA_MARKERS = ("no data",)


def _is_no_data(emsg: Any) -> bool:
    """True when a Noren ``stat != "Ok"`` response denotes a genuinely EMPTY book
    rather than a read error (see ``_NO_DATA_MARKERS``)."""
    return isinstance(emsg, str) and any(m in emsg.lower() for m in _NO_DATA_MARKERS)


_IST = timezone(timedelta(hours=5, minutes=30))


def _parse_noren_time_ms(value: Any) -> Optional[int]:
    """Noren ``time`` -> epoch ms, FLOORED to the minute.

    The field table documents ``DD/MM/CCYY hh:mm:ss`` while the vendor sample
    shows ``02-06-2020 15:46:23`` — dashes, and seconds that are not on a minute
    boundary. Both separators are accepted and the value is floored, because an
    unaligned timestamp would write rows that never match the ``candles_1m``
    minute grid: the gap would stay open while appearing to have been filled.
    """
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip().replace("/", "-")
    for fmt in ("%d-%m-%Y %H:%M:%S", "%d-%m-%Y %H:%M"):
        try:
            dt = datetime.strptime(text, fmt).replace(tzinfo=_IST)
        except ValueError:
            continue
        return (int(dt.timestamp()) // 60) * 60_000
    return None


def _parse_book(route: str, data: Any) -> List[Dict[str, Any]]:
    """Parse a Noren list-returning book response (OrderBook/TradeBook/PositionBook).

    Success is a JSON list. A Not_Ok dict is either a genuinely-empty book
    (emsg ~ "no data" → []) or a real failure (→ raise ``BrokerReadError``). An
    unexpected shape cannot be CONFIRMED empty, so it also raises rather than
    silently returning [] (never infer "flat" from uncertainty)."""
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        if data.get("stat") == "Ok":
            return [data]  # defensive: a single-row dict where a list was expected
        emsg = data.get("emsg", "unknown error")
        if _is_no_data(emsg):
            return []
        raise BrokerReadError(str(emsg), route=route)
    raise BrokerReadError(f"unexpected {route} response shape: {type(data).__name__}", route=route)


# ---------------------------------------------------------------------------
# FlattradeClient
# ---------------------------------------------------------------------------

class FlattradeClient:
    """Async Flattrade (Noren) client implementing the BrokerClient Protocol.

    Parameters
    ----------
    jKey:   Session token from flattrade_token.exchange_code_for_token.
    uid:    Flattrade user ID (e.g. "FT1234").
    actid:  Account ID — usually same as uid for retail single-account users.
    """

    def __init__(self, jKey: str, uid: str, actid: str) -> None:
        if not jKey:
            raise ValueError("jKey is required")
        self._jKey = jKey
        self._uid = uid
        self._actid = actid

    def order_budget(self) -> "OrderRateBudget":
        """This account's key-wide ORDER-API budget (shared by every client
        instance for the same uid). The executor gates entries on it."""
        return budget_for(self._uid)

    # ------------------------------------------------------------------
    # Internal transport
    # ------------------------------------------------------------------

    def _make_body(self, jdata: Dict[str, Any]) -> str:
        """Build the body: ``jData=<json>&jKey=<token>``, with jData sent RAW.

        The server reads ``jData`` LITERALLY — it does not url-decode it. Verified
        against the live API on 2026-08-15 with a single SearchScrip call::

            percent-encoded jData -> HTTP 400 {"emsg":"jData is not valid json object"}
            raw JSON jData        -> HTTP 401 {"emsg":"Session Expired : Invalid User Id"}

        The 401 is the point: the raw form got PAST JSON parsing and was rejected
        only on the (deliberately bogus) uid, while the encoded form could not be
        parsed at all. Percent-encoding the document therefore breaks every call.

        This corrects my own regression. The decoded spec does say to url-encode
        "to avoid special char error for symbols like M&M" — but that means
        escaping special characters WITHIN a value, not percent-encoding the whole
        JSON document, and taking it literally broke the transport.

        The truncation hazard the encoding was meant to fix is real and is still
        handled: a literal ``&`` anywhere in the payload would end the body at that
        byte, so ``&`` is emitted as the JSON escape ``\\u0026``. That is valid JSON
        denoting the same string, it survives a literal read, and it contains no
        ``&`` to split on. Ordinary payloads are byte-identical to what shipped
        before the regression, because index tsyms and ``oco:<no>`` remarks contain
        no ``&`` at all.
        """
        payload = json.dumps(jdata).replace("&", "\\u0026")
        return f"jData={payload}&jKey={self._jKey}"

    async def _post(self, route: str, jdata: Dict[str, Any]) -> Dict[str, Any]:
        """POST to PiConnectAPI/<route>, parse JSON response.

        Returns the parsed dict. Raises RuntimeError if the HTTP call fails
        or stat != "Ok". Callers that need to inspect the raw response on
        "Not_Ok" should use _post_raw instead.
        """
        url = f"{_PICONNECT_BASE}/{route}"
        body = self._make_body(jdata)
        headers = {"Content-Type": "application/x-www-form-urlencoded"}

        # Every Flattrade REST call funnels through here, so this is the one place
        # that can honestly answer "did we spend more of the shared rate budget?".
        try:
            from app.live.broker_call_meter import record_broker_call
            record_broker_call(route)
        except Exception:  # metering must never break a broker call
            pass
        # ...and the same place counts the key-wide ORDER-API budget (10/s, 40/min)
        # that gates entries so exits/cancels always keep a reserve.
        try:
            self.order_budget().record(route)
        except Exception:  # counting must never break a broker call
            pass

        async with httpx.AsyncClient(timeout=20.0, transport=ipv4_transport()) as client:
            resp = await client.post(url, content=body, headers=headers)

        if resp.status_code != 200:
            raise RuntimeError(
                f"Flattrade {route} HTTP {resp.status_code}: {resp.text[:300]}"
            )

        data = resp.json()
        return data

    async def _post_ok(self, route: str, jdata: Dict[str, Any]) -> Dict[str, Any]:
        """Like _post but raises RuntimeError if stat != 'Ok'."""
        data = await self._post(route, jdata)
        if data.get("stat") != "Ok":
            emsg = data.get("emsg", "unknown error")
            raise RuntimeError(f"Flattrade {route} rejected: {emsg}")
        return data

    # ------------------------------------------------------------------
    # Read methods
    # ------------------------------------------------------------------

    async def order_book(self) -> List[Dict[str, Any]]:
        """Return the current order book as a list of order dicts.

        Returns [] for a genuinely-empty book; raises ``BrokerReadError`` on a
        real read failure (e.g. an expired daily token) — callers must NOT read
        that as "no working orders". See ``_parse_book``.
        """
        jdata: Dict[str, Any] = {"uid": self._uid, "actid": self._actid}
        data = await self._post("OrderBook", jdata)
        return _parse_book("OrderBook", data)

    async def trade_book(self) -> List[Dict[str, Any]]:
        """Return the current trade book (filled orders) as a list of dicts.

        Empty book → []; real read failure → ``BrokerReadError``."""
        jdata: Dict[str, Any] = {"uid": self._uid, "actid": self._actid}
        data = await self._post("TradeBook", jdata)
        return _parse_book("TradeBook", data)

    async def position_book(self) -> List[Dict[str, Any]]:
        """Return net positions as a list of position dicts.

        A flat account → [] (Noren emsg ~ "no data"); a real read failure (e.g.
        an expired daily token) → ``BrokerReadError``. This is the load-bearing
        distinction: a caller must NEVER conclude the account is flat from a
        failed read (that was the false-ALL-FLAT / false-squared bug)."""
        jdata: Dict[str, Any] = {"uid": self._uid, "actid": self._actid}
        data = await self._post("PositionBook", jdata)
        return _parse_book("PositionBook", data)

    async def holdings(self, prd: str = "C") -> List[Dict[str, Any]]:
        """Return DP/demat holdings for a product as a list of holding dicts.

        READ-ONLY. ``prd`` defaults to "C" (CNC/delivery), the product that
        carries long-term holdings. Empty demat → [] (Noren emsg ~ "no data");
        a real read failure (e.g. an expired daily token) → ``BrokerReadError``
        — the same never-infer-empty-from-a-failed-read rule the other books
        follow.
        """
        jdata: Dict[str, Any] = {"uid": self._uid, "actid": self._actid, "prd": str(prd or "C")}
        data = await self._post("Holdings", jdata)
        return _parse_book("Holdings", data)

    async def limits(self) -> Dict[str, Any]:
        """Return account limits/margin as a flat dict.

        Noren Limits response shape: {stat, cash, payin, marginused, ...}.
        Returns {} only for the (unusual) genuinely-empty response; raises
        ``BrokerReadError`` on a real read failure so the margin gate fails
        CLOSED against an unreadable account rather than an ambiguous {}.
        """
        jdata: Dict[str, Any] = {"uid": self._uid, "actid": self._actid}
        data = await self._post("Limits", jdata)
        if isinstance(data, dict) and data.get("stat") == "Ok":
            return data
        emsg = data.get("emsg", "unknown error") if isinstance(data, dict) else \
            f"unexpected Limits response shape: {type(data).__name__}"
        if _is_no_data(emsg):
            return {}
        raise BrokerReadError(str(emsg), route="Limits")

    async def time_price_series(
        self,
        *,
        exch: str,
        token: str,
        start_ms: int,
        end_ms: int,
        interval: str = "1",
    ) -> List[Dict[str, Any]]:
        """TPSeries (#29) — 1-minute chart candles for a Noren token over a window.

        The FALLBACK historical source when Upstox is unavailable. Unlike Upstox's
        intraday endpoint, which takes no date arguments and returns today
        wholesale, TPSeries accepts explicit ``st``/``et`` epoch-SECOND bounds, so a
        gap can be requested precisely.

        Returns rows normalised to ``{ts, open, high, low, close, volume}`` with
        ``ts`` as epoch MILLISECONDS, ascending — the shape the warehouse expects.
        Returns ``[]`` for a genuinely empty window; raises ``BrokerReadError`` on a
        real read failure, so an unreadable window is never mistaken for "no data".

        Two response details bite if ignored:

        * The vendor sample returns ``"time":"02-06-2020 15:46:23"`` — **not**
          minute-aligned, and using dashes where the field table says slashes. The
          timestamp is floored to the minute and both separators are accepted;
          storing an unaligned ts would write rows that never match the
          ``candles_1m`` minute grid, so the gap would stay open forever while
          appearing to have been filled.
        * Rows arrive NEWEST FIRST. They are sorted ascending here.
        """
        jdata: Dict[str, Any] = {
            "uid": self._uid,
            "exch": str(exch),
            "token": str(token),
            "st": str(int(start_ms) // 1000),
            "et": str(int(end_ms) // 1000),
            "intrv": str(interval),
        }
        data = await self._post("TPSeries", jdata)

        if isinstance(data, dict):
            emsg = data.get("emsg", "unknown error")
            if data.get("stat") == "Ok":
                data = [data]
            elif _is_no_data(emsg):
                return []
            else:
                raise BrokerReadError(str(emsg), route="TPSeries")
        if not isinstance(data, list):
            raise BrokerReadError(
                f"unexpected TPSeries response shape: {type(data).__name__}",
                route="TPSeries")

        rows: List[Dict[str, Any]] = []
        for item in data:
            if not isinstance(item, dict):
                continue
            if item.get("stat") not in (None, "Ok"):
                continue
            ts_ms = _parse_noren_time_ms(item.get("time"))
            if ts_ms is None:
                continue
            try:
                row = {
                    "ts": ts_ms,
                    "open": float(item["into"]),
                    "high": float(item["inth"]),
                    "low": float(item["intl"]),
                    "close": float(item["intc"]),
                    "volume": float(item.get("intv") or 0),
                }
            except (KeyError, TypeError, ValueError):
                continue
            if not all(math.isfinite(row[k]) for k in ("open", "high", "low", "close")):
                continue
            rows.append(row)

        rows.sort(key=lambda r: r["ts"])
        return rows

    async def search_scrip(self, exch: str, text: str) -> List[Dict[str, Any]]:
        """Search for scrips matching text on an exchange.

        Noren SearchScrip response: list of scrip dicts with fields:
            tsym, token, ls (lot_size), strprc (strike), optt (CE/PE), exd (expiry)

        Returns an empty list on failure / no match.
        """
        jdata: Dict[str, Any] = {
            "uid": self._uid,
            "stext": text,
            "exch": exch,
        }
        data = await self._post("SearchScrip", jdata)
        if isinstance(data, dict):
            if data.get("stat") != "Ok":
                return []
            # Noren returns values in a "values" key on some responses
            values = data.get("values")
            if isinstance(values, list):
                return values
            return []
        if isinstance(data, list):
            return data
        return []

    async def single_order_history(self, norenordno: str) -> List[Dict[str, Any]]:
        """Return the order history for a single order (audit trail of state changes)."""
        jdata: Dict[str, Any] = {"uid": self._uid, "norenordno": norenordno}
        data = await self._post("SingleOrdHist", jdata)
        if isinstance(data, list):
            return data
        return []

    async def order_margin(
        self,
        *,
        exch: str,
        tsym: str,
        qty: Any,
        prc: Any,
        prd: str,
        trantype: str,
        prctyp: str,
        trgprc: Optional[float] = None,
    ) -> Dict[str, Any]:
        """GetOrderMargin (#8): broker margin pre-check for a prospective order.

        Returns the RAW response dict (including ``stat:"Not_Ok"``) so the caller
        can fail-CLOSED on a broker reject — we deliberately do NOT swallow a
        reject into {}.
        """
        jdata: Dict[str, Any] = {
            "uid": self._uid, "actid": self._actid, "exch": exch, "tsym": tsym,
            "qty": str(int(qty)), "prc": f"{float(prc):.2f}", "prd": prd,
            "trantype": trantype, "prctyp": prctyp,
        }
        if trgprc is not None:
            jdata["trgprc"] = f"{float(trgprc):.2f}"
        data = await self._post("GetOrderMargin", jdata)
        return data if isinstance(data, dict) else {}

    async def get_quotes(self, exch: str, token: Any) -> Dict[str, Any]:
        """GetQuotes (#54): fresh LTP + depth read (uid mandatory).

        Pure price read → returns {} on a non-Ok response.
        """
        data = await self._post("GetQuotes", {"uid": self._uid, "exch": exch, "token": str(token)})
        return data if isinstance(data, dict) and data.get("stat") == "Ok" else {}

    # ------------------------------------------------------------------
    # Order methods (Protocol-required; host-tested on request/response only)
    # ------------------------------------------------------------------

    async def place_order(self, intent: OrderIntent) -> OrderResult:
        """Place a new order. Returns OrderResult.

        Builds jData from intent.to_jdata(uid, actid). Parses Noren response:
          success: {stat:"Ok", norenordno:<id>}
          failure: {stat:<other>, emsg:<reason>}

        A non-200 RAISES (``_post``'s RuntimeError is NOT converted into
        ``ok=False``). Only a 200 carrying stat!="Ok" is a known reject; a gateway
        5xx/429 can land after the OMS accepted the order, so its outcome is
        UNKNOWN — the same as an httpx timeout. Every caller already treats a
        raised place as a possible lost ACK (entry: halt + adopt by remarks==cid;
        exits: resolve against the order book before any retry). Swallowing it as
        a reject released the entry claim un-halted and let exits retry blind.
        """
        from app.live_marks import index_order_closed
        if index_order_closed({"tsym": intent.tsym, "expiry_date": intent.index_expiry}):
            return OrderResult(ok=False, rejreason="Index contract closed for trading", raw={})
        jdata = intent.to_jdata(uid=self._uid, actid=self._actid)
        data = await self._post("PlaceOrder", jdata)

        if data.get("stat") == "Ok":
            return OrderResult(
                ok=True,
                norenordno=data.get("norenordno"),
                raw=data,
            )
        return OrderResult(
            ok=False,
            rejreason=data.get("emsg", data.get("stat", "unknown")),
            raw=data,
        )

    async def cancel_order(self, norenordno: str) -> OrderResult:
        """Cancel a working order by norenordno."""
        jdata: Dict[str, Any] = {
            "uid": self._uid,
            "norenordno": norenordno,
        }
        try:
            data = await self._post("CancelOrder", jdata)
        except RuntimeError as exc:
            return OrderResult(ok=False, rejreason=str(exc), raw={})

        if data.get("stat") == "Ok":
            return OrderResult(ok=True, norenordno=norenordno, raw=data)
        return OrderResult(
            ok=False,
            rejreason=data.get("emsg", data.get("stat", "unknown")),
            raw=data,
        )

    async def modify_order(
        self,
        norenordno: str,
        *,
        prc: float,
        trgprc: Optional[float] = None,
    ) -> OrderResult:
        """Modify price (and optionally trigger price) of an existing order."""
        jdata: Dict[str, Any] = {
            "uid": self._uid,
            "norenordno": norenordno,
            "prc": str(int(prc)) if prc == int(prc) else str(prc),
        }
        if trgprc is not None:
            jdata["trgprc"] = str(int(trgprc)) if trgprc == int(trgprc) else str(trgprc)
        try:
            data = await self._post("ModifyOrder", jdata)
        except RuntimeError as exc:
            return OrderResult(ok=False, rejreason=str(exc), raw={})

        if data.get("stat") == "Ok":
            return OrderResult(ok=True, norenordno=norenordno, raw=data)
        return OrderResult(
            ok=False,
            rejreason=data.get("emsg", data.get("stat", "unknown")),
            raw=data,
        )

    # ------------------------------------------------------------------
    # GTT / OCO (the NRML PC-died disaster backstop)
    #
    # Schema confirmed against the PiConnect PDF (ch.1.13–1.20). The pure jdata
    # is built by app.live.gtt; this layer injects identity (uid/actid) and
    # parses the broker's response quirks (list-or-dict, Al_id/al_id casing,
    # "Oi created"/"OI created" success stats rather than "Ok").
    # ------------------------------------------------------------------

    def _inject_identity(self, intent: Dict[str, Any]) -> Dict[str, Any]:
        """Inject uid/actid at the top level AND into every place_order_params*
        leg block, working on a copy so the caller's intent is not mutated.

        Both the single GTT and the OCO are the WRAPPED form (place_order_params
        carries the order to fire), so the order identity must live inside each
        leg as well as at the top level.
        """
        jdata: Dict[str, Any] = {**intent, "uid": self._uid, "actid": self._actid}
        for leg_key in ("place_order_params", "place_order_params_leg2"):
            leg = jdata.get(leg_key)
            if isinstance(leg, dict):
                jdata[leg_key] = {**leg, "uid": self._uid, "actid": self._actid}
        return jdata

    async def place_gtt(self, intent: Dict[str, Any]) -> Dict[str, Any]:
        """Transmit a single-leg GTT (built by gtt.build_gtt_intent).

        Injects identity, POSTs PlaceGTTOrder, returns the parsed alert result
        {ok, al_id, stat, emsg, raw} — plus ``indeterminate`` on a lost ACK
        (see ``_post_alert``).
        """
        return await self._post_alert(
            "PlaceGTTOrder", self._inject_identity(intent), placement=True)

    async def place_oco(self, intent: Dict[str, Any]) -> Dict[str, Any]:
        """Transmit a two-leg OCO (built by gtt.build_oco_intent).

        Injects identity into the top level + both leg blocks, POSTs
        PlaceOCOOrder, returns the parsed alert result (``indeterminate`` on a
        lost ACK — see ``_post_alert``).
        """
        return await self._post_alert(
            "PlaceOCOOrder", self._inject_identity(intent), placement=True)

    async def cancel_gtt(self, al_id: Any) -> Dict[str, Any]:
        """Cancel a single-leg GTT by alert id (POST CancelGTTOrder)."""
        from app.live.gtt import cancel_gtt_jdata  # local import to avoid cycle
        jdata = {"uid": self._uid, **cancel_gtt_jdata(al_id)}
        return await self._post_alert("CancelGTTOrder", jdata)

    async def cancel_oco(self, al_id: Any) -> Dict[str, Any]:
        """Cancel a two-leg OCO by alert id (POST CancelOCOOrder)."""
        from app.live.gtt import cancel_gtt_jdata  # local import to avoid cycle
        jdata = {"uid": self._uid, **cancel_gtt_jdata(al_id)}
        return await self._post_alert("CancelOCOOrder", jdata)

    async def gtt_book(self) -> List[Dict[str, Any]]:
        """Return the pending GTT/OCO book (POST GetPendingGTTOrder).

        Returns a list of GTT rows on success, or an empty list on stat != Ok /
        any non-list payload.
        """
        data = await self._post("GetPendingGTTOrder", {"uid": self._uid})
        if isinstance(data, list):
            return data
        if isinstance(data, dict) and data.get("stat") == "Ok":
            return [data]
        return []

    async def enabled_gtts(self) -> List[str]:
        """Return the alert types this account supports (POST GetEnabledGTTs)."""
        data = await self._post("GetEnabledGTTs", {"uid": self._uid})
        if isinstance(data, dict) and data.get("stat") == "Ok":
            return [
                row.get("ai_t")
                for row in data.get("ai_ts", [])
                if isinstance(row, dict) and row.get("ai_t")
            ]
        return []

    async def _post_alert(
        self, route: str, jdata: Dict[str, Any], *, placement: bool = False,
    ) -> Dict[str, Any]:
        """POST a GTT/OCO place/cancel and parse the alert response.

        Handles the documented response quirks: success may be a single-element
        LIST or a DICT; the alert id is keyed ``al_id`` OR ``Al_id``; the success
        ``stat`` is "Oi created"/"OI created"/"Oi delete success" (NOT "Ok").
        Returns {ok, al_id, stat, emsg, raw}. ``ok`` requires a non-empty al_id
        and a stat that is not "Not_Ok".

        Only a 200 is an answer. A non-200 (or, for a placement, a timeout / an
        unparseable body) can land AFTER the broker acted, so the outcome is
        UNKNOWN — the same lost-ACK class as PlaceOrder (0068f4c):

        * PLACEMENT → resolved against the GTT book (``_resolve_lost_alert``).
          Reporting it "not placed" orphaned a possibly-resting alert: no al_id
          anywhere, nothing ever cancels it, and once its position closes the
          resting SELL legs can fire against a flat account (a naked short).
        * CANCEL → ``ok=False`` + ``indeterminate``: unknown is never cancelled.
          No book lookup — an absent row must not be read as a cancellation.
        """
        try:
            data = await self._post(route, jdata)
        except RuntimeError as exc:                    # non-200
            if placement:
                return await self._resolve_lost_alert(route, jdata, exc)
            return {"ok": False, "al_id": None, "stat": None, "emsg": str(exc),
                    "raw": {}, "indeterminate": True}
        except (httpx.HTTPError, ValueError) as exc:   # timeout / garbled 200
            if not placement:
                raise
            return await self._resolve_lost_alert(route, jdata, exc)
        return _parse_alert_response(data)

    async def _resolve_lost_alert(
        self, route: str, jdata: Dict[str, Any], exc: BaseException,
    ) -> Dict[str, Any]:
        """Find a placement whose ACK was lost in the GTT book.

        Exactly one row matching (tsym + remarks tag, else tsym + triggers) →
        that IS the alert: adopt its al_id (``ok=True``). Zero, several, or an
        unreadable book → ``indeterminate``. Zero is not proof of absence: a
        gateway timeout can answer before the OMS has persisted the alert, and
        ``gtt_book`` reads a Not_Ok (e.g. an expired session) as empty.
        """
        emsg = str(exc) or type(exc).__name__
        unknown: Dict[str, Any] = {"ok": False, "al_id": None, "stat": None,
                                   "emsg": emsg, "raw": {}, "indeterminate": True}
        try:
            book = await self.gtt_book()
        except Exception as read_exc:
            unknown["emsg"] = f"{emsg}; GTT book unreadable: {read_exc}"
            log.error("Flattrade %s outcome UNKNOWN (%s) and the GTT book could not "
                      "be read to resolve it: %s", route, emsg, read_exc)
            return unknown
        ids = matching_alert_ids(book, tsym=jdata.get("tsym"),
                                 remarks=jdata.get("remarks"),
                                 triggers=alert_triggers(jdata))
        if len(ids) == 1:
            log.warning("Flattrade %s failed (%s) but the alert IS resting — "
                        "adopted al_id %s from the GTT book", route, emsg, ids[0])
            return {"ok": True, "al_id": ids[0], "stat": None, "emsg": emsg,
                    "raw": {}, "indeterminate": False, "resolved_from": "gtt_book"}
        unknown["emsg"] = (f"{emsg}; {len(ids)} matching alert(s) in the GTT book "
                           "— outcome unknown")
        log.error("Flattrade %s outcome UNKNOWN (%s): %d matching GTT-book row(s); "
                  "an untracked alert may be resting", route, emsg, len(ids))
        return unknown

    # ------------------------------------------------------------------
    # WebSocket: order management stream
    # ------------------------------------------------------------------

    async def start_order_ws(
        self,
        on_om: Callable[[Dict[str, Any]], None],
        on_tick: Optional[Callable[[Dict[str, Any]], None]] = None,
    ) -> None:
        """Connect to the Flattrade order-management WebSocket and dispatch messages.

        On connect: send an auth packet with susertoken=jKey.
        On message: parse JSON; if "t"=="om" call on_om(msg); other types can
        optionally be routed via on_tick.

        NOTE: This is a long-running coroutine. In L0 the WS connect is an
        integration concern; host tests exercise _dispatch() only (pure function).
        """
        import websockets  # type: ignore  # noqa: F401 — only imported when WS is started

        auth_packet = json.dumps({
            "t": "c",
            "uid": self._uid,
            "actid": self._actid,
            "susertoken": self._jKey,
            "source": "API",
        })

        # Force IPv4: Flattrade whitelists a static IPv4 address; a dual-stack
        # host may resolve the hostname to an AAAA record and egress over IPv6,
        # causing 'Invalid Input : INVALID_IP'.  Passing family=AF_INET
        # restricts DNS resolution + socket creation to IPv4 only.
        ws_kwargs = {"family": socket.AF_INET} if force_ipv4() else {}
        async with websockets.connect(_PICONNECT_WS, **ws_kwargs) as ws:
            await ws.send(auth_packet)
            async for raw in ws:
                try:
                    msg = json.loads(raw)
                except json.JSONDecodeError:
                    log.warning(f"Flattrade WS: non-JSON message: {raw[:100]}")
                    continue
                _dispatch(msg, on_om=on_om, on_tick=on_tick)


# ---------------------------------------------------------------------------
# Pure GTT/OCO response parser — host-testable, no network
# ---------------------------------------------------------------------------

#: Documented success values for a GTT/OCO place or cancel, lower-cased.
#: Anything else — including an unknown future stat — is NOT a placed backstop.
_ALERT_OK_STATS = frozenset({"oi created", "oi delete success"})


def _parse_alert_response(data: Any) -> Dict[str, Any]:
    """Normalize a Noren GTT/OCO place/cancel response to a flat result dict.

    Accepts the documented shapes:
      success LIST: [{"stat":"Oi created","Al_id":"…"}]
      success DICT: {"stat":"OI created","al_id":"…"}
      failure DICT: {"stat":"Not_Ok","emsg":"…"}

    Returns {ok, al_id, stat, emsg, raw}. ``ok`` is True iff a non-empty alert id
    is present AND stat is not "Not_Ok".
    """
    rec = data[0] if isinstance(data, list) and data else data
    if not isinstance(rec, dict):
        return {"ok": False, "al_id": None, "stat": None,
                "emsg": "unexpected GTT response", "raw": data}
    stat = rec.get("stat") or rec.get("Stat")
    raw_alid = rec.get("al_id") or rec.get("Al_id") or rec.get("AL_id")
    al_id = str(raw_alid).strip() if raw_alid not in (None, "") else None
    emsg = rec.get("emsg")
    # POSITIVE allowlist. This was a NEGATIVE one (`stat != "not_ok"`), which
    # failed OPEN on everything unanticipated: `stat="Rejected"`, an absent stat,
    # and `stat=None` (note `str(None).lower()` is "none") all counted as a placed
    # GTT/OCO whenever an id was present. For a PROTECTIVE order the unknown must
    # fail CLOSED — reporting a backstop that does not exist is exactly how the
    # operator ends up believing a naked position is covered. The success values
    # are documented (endpoints/21-place-oco-order.md: "OI created / Not_Ok") and
    # this function's own docstring already named them.
    ok = al_id is not None and str(stat).strip().lower() in _ALERT_OK_STATS
    return {"ok": ok, "al_id": al_id, "stat": stat, "emsg": emsg, "raw": data}


# ---------------------------------------------------------------------------
# Pure dispatch helper — host-testable with no WS connection
# ---------------------------------------------------------------------------

def _dispatch(
    msg: Dict[str, Any],
    *,
    on_om: Callable[[Dict[str, Any]], None],
    on_tick: Optional[Callable[[Dict[str, Any]], None]] = None,
) -> None:
    """Route a parsed WS message to the appropriate callback.

    Noren "t" field values:
      "ck"  — connection acknowledgement (auth response)
      "om"  — order management update → on_om(msg)
      "dk"  — depth/quote tick → on_tick(msg) if provided
      "tf"  — touch-line feed tick → on_tick(msg) if provided

    Unknown types are logged and ignored.
    """
    t = msg.get("t")
    if t == "om":
        on_om(msg)
    elif t in ("dk", "tf"):
        if on_tick is not None:
            on_tick(msg)
    elif t == "ck":
        stat = msg.get("s", "")
        if stat == "OK":
            log.info("Flattrade WS: auth acknowledged")
        else:
            log.warning(f"Flattrade WS: auth response: {msg}")
    else:
        log.debug(f"Flattrade WS: unhandled message type {t!r}: {str(msg)[:120]}")
