<!--
talk-sip-bridge - docs/CONFIG.md
Every configuration variable, one by one.

  Copyright (C) 2026 Thorsten Schnebeck <thorsten.schnebeck@gmx.net>
  Produced by Thorsten Schnebeck - the idea, the decisions, the testing.
  Written by Anthropic Claude Opus 5 - AI generated content.

  Free software under the GNU General Public License, version 3 or later.
  There is no warranty, to the extent permitted by law. The full text is
  in LICENSES/GPL-3.0-or-later.txt.

SPDX-FileCopyrightText: (C) 2026 Thorsten Schnebeck <thorsten.schnebeck@gmx.net>
SPDX-FileContributor: Anthropic Claude Opus 5 (AI generated content)
SPDX-License-Identifier: GPL-3.0-or-later
-->

# Configuration

All configuration is via environment variables (`bridge/config.py`), loaded
by `/etc/talk-sip-bridge/env` in a real deployment (see
`deploy/talk-sip-bridge.service`). No IPs, ports, or secrets are hardcoded
in code.

This is the reference, one variable at a time. Which of them to set in what
order, and which have consequences beyond themselves, is in
[`ADMIN.md`](./ADMIN.md).

## Single line vs. multiple lines

By default the bridge runs one line, configured with the flat `BRIDGE_*`
variables below (e.g. `BRIDGE_SIP_USER`). To run several lines side by side
- independent SIP accounts, even against entirely different
registrars/gateways (a FritzBox and an Asterisk box at once, say) - set:

```
BRIDGE_LINES=<id1>,<id2>,...
```

with `<id>` any identifier made of letters, digits and underscore. Every
per-line variable in the tables below (everything except
`BRIDGE_REGISTER_EXPIRES`, `BRIDGE_SIP_RESPONSE_TIMEOUT`,
`BRIDGE_OUTBOUND_CALL_TIMEOUT`, `BRIDGE_MAX_CALL_DURATION`,
`BRIDGE_AUTO_ANSWER`, `BRIDGE_AGC_*`, `BRIDGE_CONTACTS_REFRESH`, `BRIDGE_CONTROL_BIND`/`_PORT`,
`BRIDGE_WS_URL`, `BRIDGE_INTERNAL_SECRET`, `BRIDGE_BACKEND_URL`,
`BRIDGE_LOCAL_IP`, which stay global) is then
set per line as
`BRIDGE_LINE_<id>_<name>`, e.g. `BRIDGE_LINE_<id>_SIP_USER`,
`BRIDGE_LINE_<id>_LOCAL_SIP_PORT`. `LOCAL_SIP_PORT` and `LOCAL_RTP_PORT`
have no default in this form and must be set explicitly and distinctly per
line (unlike the flat single-line form, where they default to 5060/40000).

**Which line takes an incoming call is decided by that line's own
configuration; which line takes an outgoing one is not.** A line brings
an inbound call into Talk only if it has `DIALIN_NUMBERS`,
`CONFERENCE_NUMBERS`, a `DEFAULT_ROOM` or `AUTO_ANSWER` - leave all four
unset and calls arriving there are left ringing, which is how a line is
kept out of the inbound path. There is no equivalent for dialout: every
line opens a `start-dialout` connection unconditionally
(`talk_client.py`, `_serve_both`), so every line is a candidate and the
signaling server chooses. Setting `DIALOUT_NUMBER_ALLOWLIST` to
something that matches nothing does not redirect the request to another
line - it makes that request fail.

Beyond that, a dialout is not routable by number either: the request goes
to whichever line the server picked, and only that line's own
`DIALOUT_NUMBER_ALLOWLIST` decides whether it is accepted. A request
handed to a line that is already on a call is refused rather than passed
to a free one. Inbound has neither problem - a call lands on the line
whose registered number was actually dialled. The dialout request does
carry its `roomid`, but that is less useful than it looks. Talk's UI
dials a number without asking for a conversation: the dialog creates a
call room at that moment, and later calls are placed from inside it with
"call participant", including to further numbers. Observed here: one
such room carried calls to two different numbers, another eighteen calls
to one. So the room is neither the caller nor the callee, it is that
dialling session, and its token cannot be known in advance to be mapped
to anything. Routing on the conversation is only meaningful for a
dialout started inside a conversation that already existed. The
Nextcloud user who pressed the button is not in the request at all.

Each line gets its own registration, its own `CallManager` (one call at a
time, per line), and its own dedicated connection to the Talk signaling
server - see `docs/CONCEPT.md` point 3 for why a shared connection across
lines wouldn't work (joining a room to publish one line's call audio makes
that connection ineligible for new dial-out requests on any other line for
as long as the connection stays open).

## Ring notification (a human "wins" an inbound call in Talk)

For a line whose gateway already rings several physical devices in parallel
for the same number (e.g. a FritzBox call-distribution group), setting
`NOTIFY_USER` and `NOTIFY_APP_PASSWORD` makes the bridge one more competing
device: an inbound call on that line (while `BRIDGE_AUTO_ANSWER` is off,
the default) signs into that Nextcloud account and uses Talk's own OCS call
API to join the call in the configured room - the same mechanism a real
Talk client uses to start a call, so it triggers real ringing (push,
full-screen call UI) on every other device logged into that account or
already in the room, not just a chat message. The bridge answers the SIP
side automatically the moment a different, real session joins that call -
racing whichever device (physical phone or Talk) answers first. If a
physical device wins, the gateway cancels the bridge's SIP leg as usual and
the bridge leaves the Talk call it triggered. See `docs/CONCEPT.md` point
12.

`NOTIFY_APP_PASSWORD` is an app password for `NOTIFY_USER`'s account
(Nextcloud Settings -> Security -> "Create new app password"), not that
account's real login password. That account must already be a member of
the line's `DEFAULT_ROOM`.

### Showing who is calling

Talk's call notification names the conversation, not the caller. With
`RING_ROOM_NAME` set, the bridge renames the room just before it rings:

```
BRIDGE_RING_ROOM_NAME=Call from {caller}
```

`{caller}` is the number as the gateway announced it, or `UNKNOWN_CALLER`
for a caller who withheld theirs. With `COUNTRY_CODE=55` a
Brazilian number is written the usual way, `(21) 91234-5678`. The new name stays until somebody else
calls. That leaves one line per caller in the conversation, which doubles
as its call log, and a missed call still says whose it was.

Everybody in the room sees the name. `NOTIFY_USER` needs moderator rights
in it (`occ talk:room:promote`). If renaming fails or takes longer than two
seconds the call rings anyway, under the name the room had. A room meant
for anything besides this line's calls is the wrong place for it.

### Naming the caller

With `CONTACTS=true` as well, `{caller}` becomes the name and organisation
from an address book, followed by the number: "Call from Maria (Example),
+4930123456".

The address books are those `NOTIFY_USER` can see: its own, those shared
with it, and the instance's list of accounts if that is enabled. So the way
to offer names is to share an address book with that account, read-only.
Because everybody in the room sees them, it should not be a private one.

They are read in the background every `BRIDGE_CONTACTS_REFRESH` seconds and
kept in memory; a caller never waits for them, and an outage leaves the
last names in place. A number that belongs to several people is announced
as the organisation they share, or as the number alone.

Address books hold numbers the way people write them. `COUNTRY_CODE`,
`AREA_CODE` and `TRUNK_PREFIX` say how to read one that is not
international: with `49` and `30`, all of `+49 30 123456`, `030 123456` and
`123456` are the same. Brazilian mobile numbers match with and without
their ninth digit.

## Required

| Variable | Meaning |
|---|---|
| `BRIDGE_SIP_USER` | SIP account username on the phone gateway. |
| `BRIDGE_SIP_PASS` | SIP account password. |
| `BRIDGE_GATEWAY_HOST` | The phone gateway's SIP registrar address (e.g. the FritzBox). |
| `BRIDGE_LOCAL_IP` | This host's address, used in SIP Via/Contact and RTP binding. |
| `BRIDGE_WS_URL` | The Talk standalone signaling server's WebSocket URL. |
| `BRIDGE_INTERNAL_SECRET` | The signaling server's `internalsecret` (from its `server.conf`). |
| `BRIDGE_BACKEND_URL` | The Nextcloud instance URL (sent as the internal-client `backend` hello param). |

## Optional

| Variable | Default | Meaning |
|---|---|---|
| `BRIDGE_PROXY_HOST` / `BRIDGE_PROXY_PORT` | gateway host / 5060 | Where SIP requests are actually sent - a relay if one is needed (see "Media relay" below), otherwise the gateway itself. |
| `BRIDGE_SIP_TRANSPORT` | `udp` | `udp` or `tcp`: which transport this line's SIP runs over. Registrars differ, and a wrong choice is silent - a FritzBox drops UDP without a word, and TCP-only providers are common. With `tcp` the bridge keeps one outgoing connection for its own requests and listens for the ones the gateway opens to its Contact, because a registrar delivers a call by connecting to that address rather than answering on the registration's connection. |
| `BRIDGE_CONTACT_TRANSPORT` | follows `BRIDGE_SIP_TRANSPORT` | Which transport the gateway is told to use towards the Contact. Only differs when a relay changes transport on the way: with the bridge speaking UDP to a relay that speaks TCP onwards, this is `tcp` while `BRIDGE_SIP_TRANSPORT` stays `udp`. Getting it wrong costs inbound calls only - registration still succeeds. |
| `BRIDGE_LOCAL_SIP_PORT` | 5060 | Local port for SIP signaling - bound as a UDP socket, or as a listener the gateway connects to, depending on `BRIDGE_SIP_TRANSPORT`. |
| `BRIDGE_CONTACT_HOST` / `BRIDGE_CONTACT_PORT` | `BRIDGE_LOCAL_IP` / `BRIDGE_LOCAL_SIP_PORT` | Address advertised in the SIP Contact header - where the gateway sends calls for this registration. Only needs to differ from the defaults when a SIP proxy/relay sits between this host and the gateway; it is then that relay's address, not this host's or the media relay's. |
| `BRIDGE_LOCAL_RTP_PORT` | 40000 | Local UDP port for RTP media. |
| `BRIDGE_REGISTER_EXPIRES` | 600 | SIP registration lifetime in seconds. |
| `BRIDGE_SIP_RESPONSE_TIMEOUT` | 6 | How long to wait for a SIP response before giving up. |
| `BRIDGE_OUTBOUND_CALL_TIMEOUT` | 30 | How long an outbound call may ring before giving up. |
| `BRIDGE_MAX_CALL_DURATION` | 14400 (4h) | Safety net: a connected call is hung up after this many seconds even without a BYE, so a stuck call (e.g. the gateway silently drops it) can't block every other call indefinitely - only one is ever handled at a time. |
| `BRIDGE_DEFAULT_ROOM` | (empty) | Talk room token that inbound/outbound calls are bridged into. |
| `BRIDGE_CONTROL_BIND` / `BRIDGE_CONTROL_PORT` | `127.0.0.1` / `8765` | Local HTTP control API (`GET /status`, `POST /toggle`) for the Nextcloud app. Not authenticated - bind only to an address reachable from the Nextcloud container/host (e.g. the Docker bridge gateway), never a public interface. |
| `BRIDGE_STATE_DIR` | `/var/lib/talk-sip-bridge` | Directory for small per-line state files (currently just whether a line's registration should be on), so a crash-triggered restart resumes automatically instead of silently leaving the line deregistered until someone notices. `deploy/talk-sip-bridge.service` provisions this path via systemd's `StateDirectory=`. Empty disables persistence (registration always starts off, as before this existed). |
| `BRIDGE_MIX_PARTICIPANTS` | `false` | Whether a caller hears everybody in the conversation or one person. A telephone call carries one audio stream, so hearing several means summing them (`bridge/mixer.py`): one subscription per participant, mixed to a single stream, with the caller's own audio never added rather than subtracted afterwards. Off by default because one subscription is what every call this bridge has carried, and the summing path has not run against a real telephone - only against `tests/hardware/test_two_publishers.py`, where two participants playing 440 Hz and 1150 Hz both arrive at the caller (-0.3 dB and 0.0 dB; with this off, the second is 57 dB down). It does **not** cancel acoustic echo: what a caller's loudspeaker emits and their microphone picks up again comes back as a new signal. |
| `BRIDGE_MAX_MIXED_SOURCES` | 6 | How many participants at once, when mixing is on. Each is its own subscription and its own decoder. A larger room is carried by those whose flags say they are speaking, then the rest in a fixed order. Never fewer than one, whatever this says. |
| `BRIDGE_AUTO_ANSWER` | `false` | Whether an incoming call is answered automatically. When `false` (the default), incoming calls just keep ringing - there is no native ringing/accept-decline exchange in the signaling protocol to gate this on, so answering must be opted into explicitly. |
| `BRIDGE_DIALOUT_NUMBER_ALLOWLIST` | (empty) | Optional regex a dialout number must fully match, in addition to the fixed character allowlist in `sip_messages.py` (always enforced, rejects anything that isn't digits/`+*#.-`). Applied after `BRIDGE_DIALOUT_STRIP_PREFIX`. Empty means no additional restriction. |
| `BRIDGE_DIALOUT_STRIP_PREFIX` | (empty) | Prefix stripped from the start of a dialout number before dialing - the gateway's dial plan expects short internal extensions bare, without it. Nextcloud validates any number entered in its call-a-number UI as a real phone number (`libphonenumber`, not configurable) before it ever reaches this bridge, so a bare 3-digit extension is rejected by Nextcloud itself; a real, syntactically valid area code prefix like `+4930` (Berlin) followed by any 3-digit extension passes that validation while never being an assigned, reachable number - safe to use here since this bridge intercepts and redirects it to the internal extension before anything would reach a real trunk line. |
| `BRIDGE_SIP_SHARED_SECRET` | (empty) | Talk's own `sip_bridge_shared_secret` (`occ config:app:get spreed sip_bridge_shared_secret`). With it the bridge can ask Nextcloud to create a conversation for an incoming call, in which the caller is a real participant - see `docs/SIGNALING-API.md`, "Direct dial-in". Needs a line's `DIALIN_NUMBERS` as well; without either, every inbound call goes to the room its line names. |
| `BRIDGE_DIALIN_NUMBERS` | (empty) | Per-line. Which numbers reaching this line are the bridge's own, as `<what the INVITE says>=<the number Nextcloud has>`, comma separated - e.g. `**622=4930622,**623=4930623`. Both halves are needed because a gateway announces an internal extension, which is a phone number to nobody but itself, while Nextcloud matches `talk_phone_numbers` (`occ talk:phone-number:add`) as an exact string. A call to a mapped number is answered by the bridge into the conversation Nextcloud creates for it; a call to any other number rings as usual, so one line carries both and a line sharing its number with a person's phone simply maps nothing. |
| `BRIDGE_CONFERENCE_NUMBERS` | (empty) | Per-line. Numbers on this line that are a conference line rather than one person's, comma separated, as the INVITE announces them - e.g. `**900`. A call to one is answered and asked which conversation it wants: the caller keys in the meeting id (the conversation's token, all digits wherever SIP is configured) and a PIN if that conversation wants one. A number here must not also be in `BRIDGE_DIALIN_NUMBERS`, which is the other thing a number can be. |
| `BRIDGE_CONFERENCE_CALLERS` | (empty) | Per-line. Who may reach those numbers: a regular expression the caller's own number has to match **in full** (`re.fullmatch`). Empty admits everybody, which on a line that also rings a person's phone means every caller in the world reaches the dial-in prompt - so this is the safety property, not a refinement. `[*][*][0-9]+` admits the gateway's own extensions and leaves every external call ringing as before. An invalid expression stops the daemon at startup rather than admitting anyone. |
| `BRIDGE_IVR_PROMPT_WAV` | (empty) | Recording(s) asking for the meeting id, comma separated and played in turn - the second only reached by a caller who has keyed nothing in after five seconds, which is how a second language is offered. 16-bit WAV, any sample rate, mono or stereo. Empty plays two rising beeps instead, which nobody can act on without being told what they mean. `deploy/make-ivr-prompts.sh` builds a set from text. |
| `BRIDGE_IVR_PIN_PROMPT_WAV` | (empty) | The same for the PIN question, reached only for a conversation that wants one. Empty plays three short beeps. |
| `BRIDGE_IVR_FIRST_DIGIT_TIMEOUT` | 25 | Seconds a caller gets before their first key. They are reading a number off an email, and on a mobile client they first have to switch the speaker on and open the keypad - which is most of half a minute before a key can be pressed at all. |
| `BRIDGE_IVR_NEXT_DIGIT_TIMEOUT` | 6 | Seconds between keys before the entry counts as finished. Long enough to look back at the email mid-number, short enough that a caller who is done is not left listening to silence. Ending with `#` skips the wait. |
| `BRIDGE_DTMF_DEBUG` | `false` | Logs every key press at the point it is read - which of the three roads (RTP event, tone in the audio, SIP INFO) carried it, the RTP timestamp that decides whether it is a new press, and every press dropped as a repeat - and writes everything the far end sent to `<BRIDGE_STATE_DIR>/dtmf-<call id>.wav` when the call ends. The only way to tell "the detector missed it" from "it was never sent"; off in normal operation, since it records call audio. |
| `BRIDGE_AUDIO_REPORT_INTERVAL` | 15 | Seconds between the two lines that say how a call's audio is doing - packets, silence-filled, dropped and peak in one direction, frames and peak in the other. Per second they were four fifths of everything the daemon ever logged and buried the lines that say what happened; the numbers are added up rather than dropped, because "is anything arriving, and is any of it being thrown away" is the first question about a call that sounds wrong. 0 turns them off. |
| `BRIDGE_EMPTY_ROOM_GRACE` | 30 | Seconds a room that looks empty is given to fill up again before the phone call is ended. Saving a new microphone in Talk *leaves* the call and rejoins - measured on this deployment: the audio flag dropped, the client left twelve seconds later, and was back after another 7.1. Ending the call on the first empty room therefore cuts a live conversation. Too long only costs a caller some silence on a line that is busy anyway, and they can hang up; too short costs the call. An explicit end - "end meeting for everyone", or the phone participant hung up in Talk - does not wait. |
| `BRIDGE_SIGNALING_DEBUG` | `false` | Logs every signaling message this bridge does not act on, and the whole payload of every room event. A room in a call produces a steady stream of them - mute, unmute and nick changes from every client, each addressed to the phone - so this buries the journal and is off in normal operation. On when the question is which message did *not* arrive. |
| `BRIDGE_IVR_PROMPT_GAP` | 5 | Seconds a prompt is given to work before the next one in `BRIDGE_IVR_PROMPT_WAV` is played, i.e. before the next language. |
| `BRIDGE_PHONE_PARTICIPANT` | `phone` | How the caller appears in the room. `phone`: a virtual session flagged as a phone, showing the number. `audio`: the same session flagged as carrying audio - which a virtual session never can, so Talk's clients build a peer for it and wait forever, showing an hourglass on the tile for the whole call. `none`: no virtual session at all, **measured not to work** with Talk 24/25 clients - without it there is nothing to answer, the client refuses with "a call to yourself cannot be answered", and the caller rings until the gateway gives up. The phone participant is what makes a call answerable, not decoration. `audio` was once preferred because `phone` was thought to leave Talk's "waiting for someone" sound repeating for the length of the call; measured again, it does not. That sound is capped at four plays, starts only for somebody who joins an empty call, and is stopped by any arrival - including a phone that carries no audio. |
| `BRIDGE_INBAND_DTMF` | `true` | Also read key presses out of the audio. Needed on a gateway that agrees to RFC 4733 events and then plays the tones instead, which this deployment's does; harmless elsewhere, since a press reported twice is collapsed. |
| `BRIDGE_DIALOUT_INTERNAL_DIAL_PREFIX` | (empty) | Prepended to a number that matched `BRIDGE_DIALOUT_NUMBER_ALLOWLIST` (i.e. was recognized as an internal extension) before dialing - the gateway's own notation for reaching a physical device by extension, e.g. `**` on a FritzBox. A bare extension may be accepted at the SIP signaling level without this but never actually alert the device. |
| `BRIDGE_AGC_ENABLED` | `true` | Automatic gain control on audio coming from the phone side before it's published into Talk (see `agc.py`). Some handsets (e.g. a DECT cordless) have a much quieter microphone than a laptop/headset, with no way to adjust that from this end of the call, and how quiet it sounds also varies with distance to the handset - AGC adapts continuously rather than needing one fixed multiplier. |
| `BRIDGE_AGC_TARGET_PEAK` | 10000 | Peak amplitude (out of a max of 32767) the AGC aims for. |
| `BRIDGE_AGC_MAX_GAIN` | 8.0 | Upper bound on how far the AGC will amplify a quiet signal. Measured on a DECT handset, speech peaks at 2000-4000 need a gain of 2.5-5 to reach the target, so this leaves headroom without letting quiet passages run away. |
| `BRIDGE_AGC_SILENCE_THRESHOLD` | 500 | Peak below which the AGC stops adapting. It has to clear the line's own noise floor - measured at 150-250 on the same handset - or the gain rides the noise up between words and drops again on the next syllable, heard as a bubbling background. |
| `BRIDGE_NOTIFY_USER` | (empty) | Per-line. Nextcloud account the bridge signs into to ring a call on this line's behalf, via Talk's own OCS call API - see "Ring notification" above. Empty leaves the line ringing with no Talk-side signal, as before this existed. |
| `BRIDGE_NOTIFY_APP_PASSWORD` | (empty) | Per-line. App password for `BRIDGE_NOTIFY_USER`'s account. |
| `BRIDGE_RING_ROOM_NAME` | (empty) | Per-line. What the room is called from the moment a call rings in it; must contain `{caller}` - see "Showing who is calling" above. Empty leaves its name alone. |
| `BRIDGE_UNKNOWN_CALLER` | `unknown number` | Per-line. What `{caller}` says for a caller who withheld their number. |
| `BRIDGE_CONTACTS` | `false` | Per-line. Whether `{caller}` gives the name from the address books `BRIDGE_NOTIFY_USER` can see - see "Naming the caller" above. Needs `BRIDGE_RING_ROOM_NAME`. |
| `BRIDGE_COUNTRY_CODE` / `BRIDGE_AREA_CODE` | (empty) | Per-line. Where numbers written without them belong, digits only, e.g. `49` and `30`. |
| `BRIDGE_TRUNK_PREFIX` | `0` | Per-line. What precedes a national number when dialled at home and is dropped from abroad. Empty where nothing is dropped. |
| `BRIDGE_CONTACTS_REFRESH` | 300 | Seconds between two readings of the address books. |

## Media relay (only if the gateway can't reach this host directly)

Leave unset if the phone gateway can deliver SIP and RTP directly to
`BRIDGE_LOCAL_IP`. Set all four if a relay is needed - e.g. a FritzBox
reachable only through a VPN, with a relay host on its LAN forwarding
SIP/RTP to this host over the tunnel:

| Variable | Meaning |
|---|---|
| `BRIDGE_RELAY_LAN_HOST` / `BRIDGE_RELAY_LAN_PORT` | The relay's address reachable from the gateway's own LAN - advertised in our SIP Contact header and SDP. |
| `BRIDGE_RELAY_OVERLAY_HOST` / `BRIDGE_RELAY_OVERLAY_PORT` | The relay's address reachable from this host - where our own SIP/RTP sockets actually send to. |
