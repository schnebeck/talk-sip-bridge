# talk-sip-bridge - tests/test_messages.py
# What the message helpers compute.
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

"""What the message helpers compute."""
import unittest

from sip_messages import (VALID_NUMBER, announced_number, dialled_number, digest_response, readable_number,
                          extract_contact_uri, md5hex, number_forms, parse_auth_challenge,
                          parse_sip_headers)


class ParseHeadersTest(unittest.TestCase):
    def test_headers_are_lowercased_and_stripped(self):
        headers = parse_sip_headers("SIP/2.0 200 OK\r\nCall-ID:  abc \r\nCSeq: 1 REGISTER\r\n\r\n")
        self.assertEqual(headers["call-id"], "abc")
        self.assertEqual(headers["cseq"], "1 REGISTER")

    def test_every_via_is_kept_in_order(self):
        """A request through a relay carries several; a response has to
        repeat all of them or it cannot find its way back."""
        headers = parse_sip_headers(
            "INVITE sip:x SIP/2.0\r\n"
            "Via: SIP/2.0/UDP first;branch=z9hG4bK1\r\n"
            "Via: SIP/2.0/TCP second;branch=z9hG4bK2\r\n"
            "Via: SIP/2.0/TCP third;branch=z9hG4bK3\r\n\r\n")
        self.assertEqual(headers["via"],
                         ["SIP/2.0/UDP first;branch=z9hG4bK1",
                          "SIP/2.0/TCP second;branch=z9hG4bK2",
                          "SIP/2.0/TCP third;branch=z9hG4bK3"])

    def test_short_form_via_counts_as_via(self):
        headers = parse_sip_headers("INVITE sip:x SIP/2.0\r\nv: SIP/2.0/UDP short\r\n\r\n")
        self.assertEqual(headers["via"], ["SIP/2.0/UDP short"])

    def test_parsing_stops_at_the_body(self):
        headers = parse_sip_headers(
            "INVITE sip:x SIP/2.0\r\nCall-ID: abc\r\n\r\nv=0\r\no=- 0 0 IN IP4 192.0.2.1\r\n")
        self.assertNotIn("o=-", headers)
        self.assertNotIn("v", headers)

    def test_a_value_containing_a_colon_survives(self):
        headers = parse_sip_headers("INVITE sip:x SIP/2.0\r\nContact: <sip:a@b:5060>\r\n\r\n")
        self.assertEqual(headers["contact"], "<sip:a@b:5060>")


class DigestTest(unittest.TestCase):
    def test_known_value(self):
        """Pinned, not recomputed: the order of the fields and the colons
        between them are the part that breaks."""
        self.assertEqual(
            digest_response("sip-phone", "fritz.box", "secret", "REGISTER", "sip:192.0.2.1", "deadbeef"),
            "d7d1aec415abacb9171fa74ebe3f73a0")

    def test_composition(self):
        ha1 = md5hex("u:r:p")
        ha2 = md5hex("INVITE:sip:h")
        self.assertEqual(digest_response("u", "r", "p", "INVITE", "sip:h", "n"),
                         md5hex(f"{ha1}:n:{ha2}"))

    def test_a_different_nonce_gives_a_different_response(self):
        first = digest_response("u", "r", "p", "REGISTER", "sip:h", "nonce-1")
        second = digest_response("u", "r", "p", "REGISTER", "sip:h", "nonce-2")
        self.assertNotEqual(first, second)


class AuthChallengeTest(unittest.TestCase):
    def test_realm_and_nonce_are_unquoted(self):
        parsed = parse_auth_challenge('Digest realm="fritz.box", nonce="abc123", algorithm=MD5')
        self.assertEqual(parsed["realm"], "fritz.box")
        self.assertEqual(parsed["nonce"], "abc123")
        self.assertEqual(parsed["algorithm"], "MD5")

    def test_scheme_prefix_is_optional_and_case_insensitive(self):
        self.assertEqual(parse_auth_challenge('digest realm="r"')["realm"], "r")
        self.assertEqual(parse_auth_challenge('realm="r"')["realm"], "r")

    def test_empty_challenge_yields_nothing(self):
        self.assertEqual(parse_auth_challenge(""), {})


class ContactUriTest(unittest.TestCase):
    def test_angle_brackets(self):
        self.assertEqual(extract_contact_uri("<sip:621@192.0.2.1:5060>"), "sip:621@192.0.2.1:5060")

    def test_bare_uri_with_parameters(self):
        self.assertEqual(extract_contact_uri("sip:621@192.0.2.1;transport=tcp"), "sip:621@192.0.2.1")

    def test_display_name_and_parameters_outside_the_brackets(self):
        self.assertEqual(extract_contact_uri('"Phone" <sip:a@b>;expires=600'), "sip:a@b")


class DialledNumberTest(unittest.TestCase):
    """Which number a call came in on - what decides whether it is the
    bridge's own call or a person's, so a wrong answer here either takes
    someone's call away or refuses one meant for the bridge."""

    def test_the_header_meant_for_it_wins(self):
        """A gateway that fills in P-Called-Party-ID means it: this one
        addresses the INVITE to the account's own contact and puts the
        dialled extension only here."""
        self.assertEqual(
            dialled_number("INVITE sip:sip-phone@192.168.1.10:5070;transport=tcp SIP/2.0",
                           {"to": "<sip:sip-phone@192.168.1.10:5070>",
                            "p-called-party-id": "<sip:**621@fritz.box>"}),
            "**621")

    def test_the_request_uri_says_it(self):
        headers = {"to": "<sip:**622@fritz.box>"}
        self.assertEqual(
            dialled_number("INVITE sip:**622@10.1.1.1:5091;transport=tcp SIP/2.0", headers),
            "**622")

    def test_a_full_number_survives_intact(self):
        self.assertEqual(
            dialled_number("INVITE sip:+493012345@provider.example SIP/2.0", {}),
            "+493012345")

    def test_to_answers_when_the_request_uri_names_no_user(self):
        """A relay may rewrite the Request-URI down to the host it is
        forwarding to; what was dialled is then only in To."""
        self.assertEqual(dialled_number("INVITE sip:10.1.1.1:5091 SIP/2.0",
                                        {"to": '"Lobby" <sip:**622@fritz.box>;tag=x'}),
                         "**622")

    def test_nothing_to_go_on_is_empty_not_a_guess(self):
        self.assertEqual(dialled_number("INVITE sip:10.1.1.1 SIP/2.0", {}), "")
        self.assertEqual(dialled_number("", {}), "")


class AnnouncedNumberTest(unittest.TestCase):
    def test_a_number_is_what_the_gateway_sent(self):
        for header, number in (('"Somebody" <sip:+4930123@192.0.2.1>;tag=1', "+4930123"),
                               ("<sip:030123@192.0.2.1;user=phone>", "030123"),
                               ('"Kitchen" <sip:**611@192.0.2.1>', "**611")):
            with self.subTest(header=header):
                self.assertEqual(announced_number(header), number)

    def test_a_withheld_number_is_no_number(self):
        """Providers write a word there, and it would otherwise be shown
        and looked up as if it were one."""
        for header in ('"Anonymous" <sip:anonymous@anonymous.invalid>;tag=1',
                       "<sip:unavailable@192.0.2.1>", ""):
            with self.subTest(header=header):
                self.assertEqual(announced_number(header), "")


class NumberFormsTest(unittest.TestCase):
    def test_a_brazilian_number_is_shown_the_way_it_is_written(self):
        for announced, shown in (("+5521912345678", "(21) 91234-5678"), ("5521912345678", "(21) 91234-5678"),
                                 ("021912345678", "(21) 91234-5678"), ("2131234567", "(21) 3123-4567"),
                                 ("+4930123456", "+4930123456"), ("190", "190"), ("**620", "**620"), ("", "")):
            with self.subTest(announced):
                self.assertEqual(readable_number(announced, "55"), shown)
        self.assertEqual(readable_number("+5521912345678", "49"), "+5521912345678")

    def same(self, one, other, **reading):
        return bool(number_forms(one, **reading) & number_forms(other, **reading))

    def test_one_number_written_six_ways(self):
        for written in ("+49 30 123456", "0049 30 123456", "030/123456", "(030) 12 34 56",
                        "+49 (0)30 123456", "tel:+49-30-123456;ext=7", "123456"):
            with self.subTest(written=written):
                self.assertTrue(self.same("+4930123456", written, country_code="49", area_code="30"))

    def test_a_gateway_that_leaves_out_the_plus_is_understood(self):
        self.assertTrue(self.same("4930123456", "030 123456", country_code="49"))

    def test_other_numbers_stay_other_numbers(self):
        for other in ("+4930123457", "+4330123456", "040 123456", "3012345", ""):
            with self.subTest(other=other):
                self.assertFalse(self.same("+4930123456", other, country_code="49", area_code="30"))

    def test_an_explicit_country_code_is_never_read_as_an_area(self):
        self.assertEqual(number_forms("+30123456", country_code="49", area_code="30"), {"30123456"})

    def test_the_trunk_prefix_is_a_setting(self):
        """Italy keeps its zero when dialled from abroad."""
        self.assertTrue(self.same("+390612345678", "06 12345678", country_code="39", trunk_prefix=""))

    def test_a_brazilian_mobile_is_the_same_with_and_without_its_ninth_digit(self):
        reading = {"country_code": "55", "area_code": "21"}
        for written in ("+55 21 98888-0000", "+55 21 8888-0000", "(21) 98888-0000", "021 8888-0000",
                        "98888-0000", "8888-0000"):
            with self.subTest(written=written):
                self.assertTrue(self.same("21988880000", written, **reading))
        self.assertFalse(self.same("+552122220000", "+5521922220000", **reading))   # a landline has none

    def test_an_internal_phone_is_nobodys_number(self):
        """`**611` without its stars is a number somebody may well have."""
        self.assertEqual(number_forms("**611"), set())


class NumberAllowlistTest(unittest.TestCase):
    """The last line of defence against injecting headers through a
    dialled number."""

    def test_ordinary_numbers_pass(self):
        for number in ("621", "+4930123456", "**621", "*99#", "0711-12345"):
            with self.subTest(number=number):
                self.assertTrue(VALID_NUMBER.fullmatch(number))

    def test_anything_that_could_break_out_of_a_header_is_rejected(self):
        for number in ("621\r\nTo: <sip:evil@host>", "6 21", "621@host", "a" * 33, "",
                       "621\n", "<621>", "621;tag=x"):
            with self.subTest(number=number):
                self.assertIsNone(VALID_NUMBER.fullmatch(number))


if __name__ == "__main__":
    unittest.main()
