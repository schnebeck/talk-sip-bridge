# talk-sip-bridge - bridge/talk_ocs.py
# Talk's own OCS call API, for what the signaling protocol cannot express.
#
#   Copyright (C) 2026 Thorsten Schnebeck <thorsten.schnebeck@gmx.net>
#   Produced by Thorsten Schnebeck - the idea, the decisions, the testing.
#   Written by Anthropic Claude Opus 5 - AI generated content.
#
#   Free software under the GNU General Public License, version 3 or later.
#   There is no warranty, to the extent permitted by law. The full text is
#   in LICENSES/GPL-3.0-or-later.txt.
#
# SPDX-FileCopyrightText: (C) 2026 Thorsten Schnebeck <thorsten.schnebeck@gmx.net>
# SPDX-FileContributor: Anthropic Claude Opus 5 (AI generated content)
# SPDX-License-Identifier: GPL-3.0-or-later

"""Talk's own OCS call API, for what the signaling protocol cannot express.

There is no ringing or accept-decline exchange for an inbound call in the
signaling protocol, so making a person's devices ring means acting as a
Talk client would: establish a room session, join the call, ring the
attendees. Joining the call without a room session first fails with 404.

Every call here is blocking HTTP and belongs on a worker thread. The room
session lives in a cookie jar, so the opener returned by enter_room has to
be handed back to stop_ring for Talk to attribute the leave correctly.
"""
import base64
import http.cookiejar
import json
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor

from config import config

# Each is a PHP process on the server for as long as its push takes.
RINGS_AT_ONCE = 8

# As long as a caller may be expected to wait.
START_TIMEOUT = 30


def request(opener, base: str, auth_header: str, method: str, path: str, body: dict = None,
            timeout: float = 5):
    data = json.dumps(body).encode() if body is not None else None
    headers = {"OCS-APIREQUEST": "true", "Accept": "application/json", "Authorization": auth_header}
    if data is not None:
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(f"{base}{path}", data=data, method=method, headers=headers)
    with opener.open(req, timeout=timeout) as resp:
        return resp.read()


def enter_room(roomid: str, nc_user: str, nc_app_password: str):
    """Establishes the room session that start_ring needs: joining the call
    without one fails with 404 - confirmed live, Talk's RequireParticipant
    check rejects it. The session lives in cookies, like a browser's, so
    the returned opener has to be kept for start_ring and stop_ring -
    joining a fresh session there and leaving immediately would end the
    call before anyone had a chance to answer it.

    Returns (opener, session_id), or (None, None) if the feature isn't
    configured or it failed. The signaling server broadcasts this session
    joining the call to every room member including our own internal
    client, so it has to be recognized and excluded from "a human accepted"
    detection. That can happen long before start_ring returns, which is why
    this is a step of its own."""
    if not nc_user or not nc_app_password:
        return None, None
    base = config.backend_url.rstrip('/')
    auth_header = "Basic " + base64.b64encode(f"{nc_user}:{nc_app_password}".encode()).decode()
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
    try:
        joined = request(opener, base, auth_header, "POST",
                         f"/ocs/v2.php/apps/spreed/api/v4/room/{roomid}/participants/active", {}, timeout=15)
        return opener, json.loads(joined)["ocs"]["data"].get("sessionId")
    except (urllib.error.URLError, OSError, KeyError, ValueError) as e:
        print(f"[talk] Entering room {roomid} to ring it failed: {e!r}")
        return None, None


def start_ring(opener, roomid: str, nc_user: str, nc_app_password: str) -> bool:
    """Uses Talk's own OCS call-signaling API (POST .../call/{token}) to
    make the bridge's Nextcloud account one more device joining the room's
    call - confirmed live that this is what actually triggers real ringing
    (push notification, full-screen call UI) on every other device logged
    into that account or already in the room, not just a chat message or a
    custom notification.

    Returns whether the room may be ringing. Talk starts the call first and
    answers only once it has delivered the notifications, one device after
    another, so no answer in time does not mean no call: somebody picked up
    in Talk while the bridge had given up on them after five seconds."""
    base = config.backend_url.rstrip('/')
    auth_header = "Basic " + base64.b64encode(f"{nc_user}:{nc_app_password}".encode()).decode()
    started = time.monotonic()
    try:
        request(opener, base, auth_header, "POST", f"/ocs/v2.php/apps/spreed/api/v4/call/{roomid}",
                {"flags": 1}, timeout=START_TIMEOUT)
        # Talk clients have been showing an incoming call for about this
        # long. A caller waits about twenty seconds, so how much of that
        # it takes is worth knowing on every call.
        print(f"[talk] Talk is ringing for room {roomid} ({time.monotonic() - started:.1f}s to join the call)")
        return True
    except (urllib.error.URLError, OSError) as e:
        if (isinstance(e, TimeoutError) or isinstance(getattr(e, "reason", None), TimeoutError)
                or getattr(e, "code", None) == 504):
            print(f"[talk] Talk did not say within {time.monotonic() - started:.0f}s whether room {roomid} "
                  f"is ringing, waiting for somebody to answer anyway")
            return True
        print(f"[talk] Starting Talk call ring for room {roomid} failed: {e!r}")
        return False


def ring_everyone(roomid: str, nc_user: str, nc_app_password: str, wanted=lambda: True):
    """Asks Talk to ring every real user in the room for the call that was
    just started. Joining the call alone does make Talk show an incoming
    call, but confirmed live: a client whose signaling session has gone
    stale still paints that screen and then does nothing when it is tapped -
    no session ever joins the call. This is Talk's own "ring a participant
    for the ongoing call" path and delivers a fresh call notification, which
    is what gets the app to open a live session again. Best effort: the
    join-driven ring stays in place regardless of what happens here.

    Everybody at once: Talk delivers the push notification before it
    answers, which took 2.5s a person on one server, and the last of four
    was rung when the caller had half given up. Without the cookies of the
    session that started the call, because requests sharing one may be made
    to wait for each other; Talk only asks that the account is in the call.

    `wanted` is asked before each ring, for a call that is over or answered
    by then. One that slips through is refused by Talk once this account
    has left the call."""
    base = config.backend_url.rstrip('/')
    auth_header = "Basic " + base64.b64encode(f"{nc_user}:{nc_app_password}".encode()).decode()
    try:
        raw = request(urllib.request.build_opener(), base, auth_header, "GET",
                      f"/ocs/v2.php/apps/spreed/api/v4/room/{roomid}/participants")
        participants = json.loads(raw)["ocs"]["data"]
    except (urllib.error.URLError, OSError, KeyError, ValueError) as e:
        print(f"[talk] Could not list participants of room {roomid} to ring them: {e!r}")
        return

    def ring(participant):
        if not wanted():
            return
        who = participant.get("actorId")
        try:
            request(urllib.request.build_opener(), base, auth_header, "POST",
                    f"/ocs/v2.php/apps/spreed/api/v4/call/{roomid}/ring/{participant['attendeeId']}", {})
            print(f"[talk] Rang {who} for the call in room {roomid}")
        except urllib.error.HTTPError as e:
            # Talk refuses with "status" for do-not-disturb and stays silent
            # for someone already in the call - neither is a bridge fault.
            print(f"[talk] Could not ring {who}: HTTP {e.code} {e.read()[:200]!r}")
        except (urllib.error.URLError, OSError) as e:
            print(f"[talk] Could not ring {who}: {e!r}")

    people = [p for p in participants if p.get("actorType") == "users"
              and p.get("actorId") != nc_user and p.get("attendeeId") is not None]
    with ThreadPoolExecutor(max_workers=RINGS_AT_ONCE) as pool:
        list(pool.map(ring, people))


def end_room_call(roomid: str, nc_user: str, nc_app_password: str):
    """Ends the room's call once the phone call behind it is over.

    The room's call only exists because this bridge started it for an
    inbound call, so it has to end with that call. Without this the person
    who answered is left alone in a call with nobody on the other end, and
    any call notification that went out for it stays alive with it.

    `all` goes in the body, which is where Talk's own client puts it and
    where its controller reads it from; as a query parameter it is ignored.

    Ending it for everyone also requires moderator rights in the room. An
    account without them is not refused - Talk's leaveCall falls through to
    disconnecting just this participant and answers 200, so the bridge's
    own participant leaves and the person who answered stays in a call
    with nobody on the other end. That is why the room is asked afterwards
    whether a call is still running rather than the 200 being believed."""
    base = config.backend_url.rstrip('/')
    auth_header = "Basic " + base64.b64encode(f"{nc_user}:{nc_app_password}".encode()).decode()
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
    try:
        request(opener, base, auth_header, "POST",
                          f"/ocs/v2.php/apps/spreed/api/v4/room/{roomid}/participants/active", {})
        request(opener, base, auth_header, "DELETE",
                          f"/ocs/v2.php/apps/spreed/api/v4/call/{roomid}", {"all": True})
        still_running = room_has_call(opener, base, auth_header, roomid)
        request(opener, base, auth_header, "DELETE",
                          f"/ocs/v2.php/apps/spreed/api/v4/room/{roomid}/participants/active")
        if still_running:
            print(f"[talk] Left the call in room {roomid}, but it is still running - "
                  f"ending it for everyone needs moderator rights for {nc_user} in that room "
                  f"(occ talk:room:promote)")
        else:
            print(f"[talk] Ended the call in room {roomid} - the phone call behind it is over")
    except urllib.error.HTTPError as e:
        print(f"[talk] Could not end the call in room {roomid}: HTTP {e.code} {e.read()[:200]!r}")
    except (urllib.error.URLError, OSError) as e:
        print(f"[talk] Could not end the call in room {roomid}: {e!r}")


def room_has_call(opener, base: str, auth_header: str, roomid: str):
    """Whether the room still has a call running, or None if the room did
    not say. Read back rather than assumed: the request to end the call
    answers 200 whether it ended it or only left it."""
    try:
        room = json.loads(request(opener, base, auth_header, "GET",
                                  f"/ocs/v2.php/apps/spreed/api/v4/room/{roomid}"))
        return room["ocs"]["data"].get("hasCall")
    except (urllib.error.URLError, OSError, ValueError, KeyError, TypeError):
        return None


def stop_ring(opener, roomid: str, nc_user: str, nc_app_password: str):
    """Ends what start_ring started - leaves the call, then the
    room, using the same session (opener) so Talk attributes it to the
    right participant. This one only ever leaves: the call belongs to
    whoever answered it, not to the account that made it ring."""
    base = config.backend_url.rstrip('/')
    auth_header = "Basic " + base64.b64encode(f"{nc_user}:{nc_app_password}".encode()).decode()
    # Leaving the room is worth trying even where leaving the call failed: a
    # session left behind stands in the call long after it.
    for path, body in ((f"/call/{roomid}", {"all": False}), (f"/room/{roomid}/participants/active", None)):
        try:
            request(opener, base, auth_header, "DELETE", f"/ocs/v2.php/apps/spreed/api/v4{path}", body, timeout=15)
        except (urllib.error.URLError, OSError) as e:
            print(f"[talk] Stopping Talk call ring for room {roomid} failed: {e!r}")
