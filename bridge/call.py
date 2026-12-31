# talk-sip-bridge - bridge/call.py
# One phone call, as the Talk side of the bridge sees it.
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

"""One phone call, as the Talk side of the bridge sees it.

A call is created when it starts - an inbound INVITE, or a dialout request
from Talk - and removed when it ends. Everything the Talk side accumulates
about it in between lives in these fields, which is what makes them
enumerable: a dict grown key by key across a dozen methods does not say
which of them exist when.

Fields are filled in by different parts at different moments and stay unset
until then, so `None` means "not yet" throughout. Every access happens
under the owning client's lock: the SIP side writes from worker threads,
the Talk side from its event loop.

The WebRTC of a call lives in its own object behind `media` - see
call_media.py.
"""
import dataclasses

INBOUND = "inbound"
DIALOUT = "dialout"


@dataclasses.dataclass
class Call:
    """The Talk-side state of one call on one line."""

    sip_call_id: str
    kind: str          # INBOUND or DIALOUT - a dialout reports status back
    roomid: str = ""   # dialout learns it from the request; inbound uses the line's default
    # Who the far end is to Nextcloud: a dial-in caller that reached a
    # conversation directly, or the phone attendee a dialout was placed
    # for. Without it the phone exists in the signaling server alone -
    # Nextcloud's backend understands only "auth", "room" and "ping", so
    # a virtual session that names no actor is never announced to it at
    # all, and can therefore never be disinvited (which is what ends a
    # call from Talk's side).
    actor: dict = None
    number: str = ""   # the far end, as it should appear in the room
    # Which of this line's numbers was called. One registration carries
    # several, and what a call may do depends on which was dialled.
    number_dialled: str = ""
    # A conference call knows no room when it is answered: the caller is
    # asked for one. Decided when the call arrives and kept here, because
    # answering reaches the connected callback before the decision could
    # be made a second time.
    awaits_meeting_id: bool = False
    # The dialogue itself while it runs - the keys arrive from the SIP
    # side and have to reach it.
    ivr: object = None

    # -- ringing in Talk, before anyone has answered ---------------------
    named_the_room: bool = False          # the room is called after this caller
    waiting_for_accept: bool = False
    talk_ring_opener: object = None       # cookie jar of the session that started the ring
    talk_ring_sessionid: str = None       # that session, to exclude it from "somebody answered"
    accepted_sessionid: str = None        # the session that did answer

    # -- the phone's name plate in the room ------------------------------
    virtual_sessionid: str = None         # chosen here, used to add and remove it
    virtual_room_sessionid: str = None    # assigned by the server, seen in room rosters

    # -- media -----------------------------------------------------------
    # A CallMedia once the call carries audio: the two peer connections and
    # what runs between them. Kept behind one field rather than spread over
    # six, because they are created together and die together.
    media: object = None
    # The negotiation for the other side's audio, as a state machine -
    # see subscription.py. One per call, because every repair has to know
    # what the others are doing.
    subscriptions: dict = dataclasses.field(default_factory=dict)

    @property
    def is_publishing(self) -> bool:
        """Whether this call reached the point of carrying audio. Distinguishes
        a call in progress from one still ringing."""
        return self.media is not None and self.media.is_publishing

    def own_session_ids(self) -> set:
        """The sessions in the room that belong to this bridge rather than to
        a person - the name plate, the server's id for it, and the session
        that started the ring. Mistaking one of these for somebody answering
        is what makes a call pick itself up."""
        return {s for s in (self.virtual_sessionid, self.virtual_room_sessionid,
                            self.talk_ring_sessionid) if s}
