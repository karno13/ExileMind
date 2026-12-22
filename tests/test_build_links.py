import unittest
from unittest.mock import patch

from exilemind.characters.codec import MAX_CODE_CHARS, encode_pob2_code, load_import_payload


@patch("exilemind.characters.codec.HTTPSConnection")
class BuildLinks(unittest.TestCase):
    def test_routes(self, client):
        xml = "<PathOfBuilding2><Build/></PathOfBuilding2>"
        response = client.return_value.getresponse.return_value.__enter__.return_value
        response.status = 200
        response.read.return_value = encode_pob2_code(xml).encode()
        for url, host, path in (
            ("pobb.in/a-B_", "pobb.in", "/pob/a-B_"),
            ("poe.ninja/poe2/pob/123", "poe.ninja", "/poe2/pob/raw/123"),
            ("poe2.ninja/pob/123", "poe.ninja", "/poe2/pob/raw/123"),
            ("poe2db.tw/pob/xyz/", "poe2db.tw", "/pob/xyz/raw"),
        ):
            self.assertEqual(load_import_payload(" https://" + url + "\n"), (xml, "pob2_link"))
            client.assert_called_with(host, timeout=10)
            self.assertEqual(client.return_value.request.call_args.args, ("GET", path))

    def test_character_profile_guidance(self, client):
        with self.assertRaisesRegex(ValueError, "profilu poe.ninja.*kod PoB2"):
            load_import_payload("https://poe.ninja/poe2/profile/User-1234/league/character/Bow")
        client.assert_not_called()

    def test_invalid_links(self, client):
        for url in ("http://pobb.in/x", "https://pobb.in.evil/x", "https://pobb.in/../x",
                    "https://poe.ninja/poe2/builds/league/character/user/name"):
            with self.assertRaises(ValueError):
                load_import_payload(url)
        client.assert_not_called()

    def test_bad_responses(self, client):
        response = client.return_value.getresponse.return_value.__enter__.return_value
        for response.status, response.read.return_value in (
            (302, b""), (404, b""), (200, b"<html>"), (200, b"x" * (MAX_CODE_CHARS + 1)),
            (200, b"invalid"),
        ):
            with self.assertRaises(ValueError):
                load_import_payload("https://pobb.in/abc")
        client.return_value.request.side_effect = TimeoutError
        with self.assertRaises(ValueError):
            load_import_payload("https://pobb.in/abc")
