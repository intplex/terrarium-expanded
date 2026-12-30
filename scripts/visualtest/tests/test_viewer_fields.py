"""Inspector acceleration preserves validity masking and completed stream checks."""

import unittest
from types import SimpleNamespace

from visualtest.maps.viewer_fields import fields_for_viewer


def tile(planes, settings=None):
    return SimpleNamespace(
        receipt={"grid": {"width": 3, "height": 1}}, planes=planes, settings=settings
    )


def plane(values, **metadata):
    return SimpleNamespace(
        metadata={"type": "int32", **metadata}, iter_values=lambda: iter(values)
    )


class ViewerFieldTests(unittest.TestCase):
    def test_unobserved_payloads_and_unsigned_ids_keep_exact_values(self):
        fields = fields_for_viewer(
            tile(
                {
                    "columnValid": plane([1, 0, 2]),
                    "terrainY": plane([30, 987654, 987654]),
                    "effectiveSolidTopY": plane([29, 987654, 987654]),
                    "biomeId": plane([4294967295, 1234, 1234], type="uint32"),
                }
            )
        )
        self.assertEqual([4294967295, 0, 0], fields["biomeId"]["values"])
        self.assertEqual([1, 0, 2], fields["biomeId"]["validity"])
        self.assertEqual([1, 2, 3], fields["sourceSupport"]["values"])
        self.assertNotIn("mappedWaterType", fields)

    def test_late_stream_integrity_failure_is_not_hidden_by_known_shape(self):
        def corrupt():
            yield from [1, 1, 1]
            raise ValueError("Compressed plane SHA-256 mismatch")

        with self.assertRaisesRegex(ValueError, "SHA-256 mismatch"):
            fields_for_viewer(
                tile(
                    {
                        "columnValid": SimpleNamespace(
                            metadata={"type": "uint8"}, iter_values=corrupt
                        )
                    }
                )
            )

    def test_missing_or_invalid_validity_still_rejects(self):
        for columns, metadata, message in (
            ([1, 3, 1], {}, "invalid validity code"),
            ([1, 1, 1], {"validity": "absentValid"}, "requires retained absentValid"),
        ):
            with (
                self.subTest(message=message),
                self.assertRaisesRegex(ValueError, message),
            ):
                fields_for_viewer(
                    tile(
                        {
                            "columnValid": plane(columns),
                            "terrainY": plane([1, 2, 3], **metadata),
                        }
                    )
                )
