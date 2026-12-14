import unittest

from comdirect_api.types import AccountTransaction, parse_remittance_info


def booked(*contents):
    """Build a remittanceInfo string from 35-character content chunks."""
    blocks = []
    for index, content in enumerate(contents, 1):
        if len(content) > 35:
            raise ValueError("chunk content must not exceed 35 characters")
        blocks.append("{:02d}{:<35}".format(index, content))
    return "".join(blocks)


def notbooked(*contents):
    """Build an unmarked remittanceInfo string from 35-character chunks."""
    blocks = []
    for content in contents:
        if len(content) > 35:
            raise ValueError("chunk content must not exceed 35 characters")
        blocks.append("{:<35}".format(content))
    return "".join(blocks)


def transaction_json(remittance_info, booking_status="BOOKED"):
    return {
        "amount": {"unit": "EUR", "value": "-1.00"},
        "bookingDate": "2024-01-02" if booking_status == "BOOKED" else None,
        "bookingStatus": booking_status,
        "creditor": None,
        "deptor": None,
        "directDebitCreditorId": None,
        "directDebitMandateId": None,
        "endToEndReference": None,
        "newTransaction": True,
        "reference": "reference",
        "remittanceInfo": remittance_info,
        "remitter": None,
        "transactionType": {"key": "TRANSFER", "text": "Transfer"},
        "valutaDate": "2024-01-02",
    }


class ParseRemittanceInfoTest(unittest.TestCase):

    def test_extracts_sepa_labels(self):
        remittance_info = booked(
            "SAMPLE DIRECT DEBIT",
            "End-to-End-Ref.:",
            "E2E-REF-123",
            "CORE / Mandatsref.:",
            "MANDATE-1",
            "Gläubiger-ID:",
            "DE00ZZZ00000000001",
        )

        result = parse_remittance_info(remittance_info, "BOOKED")

        self.assertEqual(result["lines"], ["SAMPLE DIRECT DEBIT"])
        self.assertEqual(result["end_to_end_reference"], "E2E-REF-123")
        self.assertEqual(result["mandate_reference"], "MANDATE-1")
        self.assertEqual(result["creditor_id"], "DE00ZZZ00000000001")

    def test_keeps_wrapped_chunks_as_separate_lines(self):
        remittance_info = booked(
            "ACME Mktp DE*AB12C3DE4, ACME.COM BI",
            "LL  LU",
            "Karte Nr. 4000 00XX XXXX 0001",
            "Kartenzahlung",
            "comdirect Visa-Debitkarte",
            "2026-04-07 00:00:00",
        )

        result = parse_remittance_info(remittance_info, "BOOKED")

        self.assertEqual(result["lines"], [
            "ACME Mktp DE*AB12C3DE4, ACME.COM BI",
            "LL LU",
            "Karte Nr. 4000 00XX XXXX 0001",
            "Kartenzahlung",
            "comdirect Visa-Debitkarte",
            "2026-04-07 00:00:00",
        ])
        self.assertEqual(
            result["text"],
            "ACME Mktp DE*AB12C3DE4, ACME.COM BILL LU "
            "Karte Nr. 4000 00XX XXXX 0001 Kartenzahlung "
            "comdirect Visa-Debitkarte 2026-04-07 00:00:00",
        )

    def test_joins_hard_wrapped_text_without_space(self):
        remittance_info = booked(
            "Anonymized sample text for parser t",
            "esting purposes",
            "End-to-End-Ref.:",
            "E2E-REF-123",
            "CORE / Mandatsref.:",
            "MANDATE-1",
            "Gläubiger-ID:",
            "DE00ZZZ00000000001",
        )

        result = parse_remittance_info(remittance_info, "BOOKED")

        self.assertEqual(result["lines"], [
            "Anonymized sample text for parser t",
            "esting purposes",
        ])
        self.assertEqual(
            result["text"],
            "Anonymized sample text for parser testing purposes",
        )
        self.assertEqual(result["end_to_end_reference"], "E2E-REF-123")

    def test_keeps_metadata_after_full_width_chunk_separate(self):
        remittance_info = booked(
            "Example Merchant GmbH//Sampletown/D",
            "2024-01-02T03:04:05 KFN 0  VJ 1234",
        )

        result = parse_remittance_info(remittance_info, "BOOKED")

        self.assertEqual(result["lines"], [
            "Example Merchant GmbH//Sampletown/D",
            "2024-01-02T03:04:05 KFN 0 VJ 1234",
        ])
        self.assertEqual(
            result["text"],
            "Example Merchant GmbH//Sampletown/D "
            "2024-01-02T03:04:05 KFN 0 VJ 1234",
        )

    def test_parses_unbooked_without_markers(self):
        remittance_info = notbooked(
            "Sample Fuel Station, Sampletown",
            "2024-01-02T03:04:05",
        )

        result = parse_remittance_info(remittance_info, "NOTBOOKED")

        self.assertEqual(result["lines"], [
            "Sample Fuel Station, Sampletown",
            "2024-01-02T03:04:05",
        ])
        self.assertEqual(
            result["text"],
            "Sample Fuel Station, Sampletown 2024-01-02T03:04:05",
        )
        self.assertIsNone(result["end_to_end_reference"])

    def test_empty_input(self):
        expected = {
            "lines": [],
            "text": "",
            "end_to_end_reference": None,
            "mandate_reference": None,
            "creditor_id": None,
        }

        self.assertEqual(parse_remittance_info(None, "BOOKED"), expected)
        self.assertEqual(parse_remittance_info("", "BOOKED"), expected)


class AccountTransactionRemittanceTest(unittest.TestCase):

    def test_populates_remittance_attributes(self):
        remittance_info = booked(
            "SAMPLE DIRECT DEBIT",
            "End-to-End-Ref.:",
            "E2E-REF-123",
            "CORE / Mandatsref.:",
            "MANDATE-1",
            "Gläubiger-ID:",
            "DE00ZZZ00000000001",
        )

        transaction = AccountTransaction(
            transaction_json(remittance_info)
        )

        self.assertEqual(transaction.bookingTextLines, ["SAMPLE DIRECT DEBIT"])
        self.assertEqual(transaction.bookingText, "SAMPLE DIRECT DEBIT")
        self.assertEqual(transaction.bookingEndToEndRef, "E2E-REF-123")
        self.assertEqual(transaction.bookingMandateRef, "MANDATE-1")
        self.assertEqual(transaction.bookingCreditorId, "DE00ZZZ00000000001")


if __name__ == "__main__":
    unittest.main()
