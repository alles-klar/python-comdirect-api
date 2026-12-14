import datetime
import re
import comdirect_api.utils
from decimal import Decimal


class DateString():
    """init from YYYY-MM-DD"""

    def __init__(self, s):
        self.date = datetime.datetime.strptime(s, "%Y-%m-%d").date()

    def __str__(self):
        return self.date.strftime("%Y-%m-%d")


# --------------------------- ACCOUNT -----------------------------------------

AccountType = {
    "FX": "Foreign Currency Account",
    "OF": "Options- & Futures Trading Account",
    "CA": "Checking Account",
    "DAS": "Direct Access Savings-Plus Account",
    "CFD": "Contract for Difference Account",
    "SA": "Settlement Account",
    "LLA": "Lombard Loan Account",
}

# TODO: This list is incomplete.
TransactionType = {
    "ATM_WITHDRAWAL": "ATM Withdrawal",
    "DIRECT_DEBIT": "Direct Debit",
    "SECURITIES": "Securities",
    "TRANSFER": "Transfer",
    "INTEREST_DIVIDENDS": "Interest Dividends",
    "UNKNOWN": "Unknown",  # this happens with unbooked transactions
    "BANK_FEES": "Bank fees",
    "CARD_TRANSACTION": "Card transaction",
    "XX1": "Saving Plan",
    "XX2": "Investment Saving",
    "XX3": "Bank fees",
    "XX4": "Miscellaneous",
    "XX5": "Cash",
    "XX6": "Interest / Dividends",
    "XX7": "Currency Exchange",
    "XX8": "Cancellation",
    "XX9": "Card Transaction",
    "XXA": "Foreign Currency exchange",
    "XXB": "ATM Withdrawal",
    "XXC": "Savings",
    "XXD": "Standing Order",
}


class AmountValue():
    """ create from JSON REST response

    Example input will look like the following:
    {'unit':'EUR', 'value': '123.45'}
    """

    def __init__(self, json):
        self.unit = json["unit"]
        self.value = Decimal(json["value"])

    def get_amount(self):
        return self.value

    def __str__(self):
        return f"{self.value} {self.unit}"


class Account():
    """ create from JSON REST response

    Example input will look like the following:
        {'accountDisplayId': '12345678901',
        'accountId': '148B8582CFB8F2C0CB8D3E56131891E8',
        'accountType': {'key': 'DAS', 'text': 'Tagesgeld PLUS-Konto'},
        'clientId': 'C87A5216C263B8367CAAE2622EB571F9',
        'creditLimit': {'unit': 'EUR', 'value': '0'},
        'currency': 'EUR',
        'iban': 'DE0820041112345678901'}
    """

    def __init__(self, json):
        self.accountDisplayId = json["accountDisplayId"]
        self.accountId = json["accountId"]
        self.accountType = json["accountType"]["key"]
        assert(self.accountType in AccountType)
        self.clientId = json["clientId"]
        self.creditLimit = AmountValue(json["creditLimit"])
        self.currency = json["currency"]
        self.iban = json["iban"]

    def get_accountId(self):
        return self.accountId

    def __str__(self):
        return f"{AccountType[self.accountType]} ({self.iban})"


class AccountBalance():
    """ create from JSON REST response """

    def __init__(self, json):
        if 'account' in json:
            self.account = Account(json["account"])
        self.accountId = json["accountId"]
        self.availableCashAmount = AmountValue(json["availableCashAmount"])
        self.availableCashAmountEUR = AmountValue(json["availableCashAmountEUR"])
        self.balance = AmountValue(json["balance"])
        self.balanceEUR = AmountValue(json["balanceEUR"])
        assert(self.balanceEUR.unit == "EUR")
        assert(self.availableCashAmountEUR.unit == "EUR")

    def __str__(self):
        return str(self.balance)


BOOKED_REMITTANCE_WINDOW = 37
NOTBOOKED_REMITTANCE_WINDOW = 35

REMITTANCE_LABELS = {
    "End-to-End-Ref.:": "end_to_end_reference",
    "CORE / Mandatsref.:": "mandate_reference",
    "COR1 / Mandatsref.:": "mandate_reference",
    "B2B / Mandatsref.:": "mandate_reference",
    "Gläubiger-ID:": "creditor_id",
}

REMITTANCE_METADATA_PATTERNS = (
    re.compile(r"^\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}:\d{2}"),
)

REMITTANCE_METADATA_PREFIXES = (
    "Karte Nr.",
    "Kartenzahlung",
    "comdirect ",
)


def _normalize_remittance_chunk(chunk):
    """Strip a chunk and collapse internal whitespace like the web UI."""
    return " ".join(chunk.split())


def _looks_like_remittance_metadata(line):
    """Return True for structured blocks that are not wrapped booking text."""
    if any(pattern.match(line) for pattern in REMITTANCE_METADATA_PATTERNS):
        return True
    return line.startswith(REMITTANCE_METADATA_PREFIXES)


def _split_remittance_info(remittance_info, booking_status):
    width = (
        NOTBOOKED_REMITTANCE_WINDOW
        if booking_status == "NOTBOOKED"
        else BOOKED_REMITTANCE_WINDOW
    )
    chunks = []
    for i in range(0, len(remittance_info), width):
        window = remittance_info[i:i + width]
        if (
            booking_status != "NOTBOOKED"
            and len(window) >= 2
            and window[:2].isdigit()
        ):
            chunks.append(window[2:])
        else:
            chunks.append(window)
    return chunks


def parse_remittance_info(remittance_info, booking_status="BOOKED"):
    """Parse comdirect's fixed-width remittanceInfo into readable fields.

    BOOKED transactions use 37-character windows: a two-digit marker
    followed by 35 characters of content. NOTBOOKED transactions use
    35-character windows without markers.

    Returns a dict with:
        lines: normalized booking text lines in display order
        text: flattened booking text; hard-wrapped chunks are joined
            without a space, separate metadata blocks with one
        end_to_end_reference: value after the End-to-End-Ref.: label
        mandate_reference: value after a Mandatsref.: label
        creditor_id: value after the Gläubiger-ID: label
    """
    result = {
        "lines": [],
        "text": "",
        "end_to_end_reference": None,
        "mandate_reference": None,
        "creditor_id": None,
    }
    if not remittance_info:
        return result

    chunks = _split_remittance_info(remittance_info, booking_status)
    if booking_status == "NOTBOOKED":
        result["lines"] = [
            line for line in (
                _normalize_remittance_chunk(chunk) for chunk in chunks
            ) if line
        ]
        result["text"] = " ".join(result["lines"])
        return result

    parts = []
    previous_hard_wrapped = False
    index = 0
    while index < len(chunks):
        chunk = chunks[index]
        line = _normalize_remittance_chunk(chunk)
        label = REMITTANCE_LABELS.get(line)
        if label and index + 1 < len(chunks):
            result[label] = _normalize_remittance_chunk(chunks[index + 1])
            previous_hard_wrapped = False
            index += 2
            continue
        if line:
            result["lines"].append(line)
            if (
                parts
                and previous_hard_wrapped
                and not _looks_like_remittance_metadata(line)
            ):
                parts[-1] += line
            else:
                parts.append(line)
            previous_hard_wrapped = (
                len(chunk.rstrip()) == NOTBOOKED_REMITTANCE_WINDOW
            )
        index += 1
    result["text"] = " ".join(parts)
    return result


class AccountTransaction():
    """ create from JSON REST response

    Example input will look like the following:
        {'amount': {'unit': 'EUR', 'value': '-12.34'},
        'bookingDate': '2020-01-01',
        'bookingStatus': 'BOOKED',
        'creditor': None,
        'deptor': None,
        'directDebitCreditorId': None,
        'directDebitMandateId': None,
        'endToEndReference': None,
        'newTransaction': True,
        'reference': '50C12345A1234567/12345',
        'remittanceInfo': '01Globus TS Forchheim//Forchheim/DE  '
                          '022020-01-01T20:07:16 KFN 0  VJ 1234',
        'remitter': {'holderName': 'Globus Handelshof'},
        'transactionType': {'key': 'DIRECT_DEBIT', 'text': 'Direct Debit'},
        'valutaDate': '2020-01-03'},

    """

    def __init__(self, json):
        self.amount = AmountValue(json["amount"])
        self.bookingDate = DateString(json["bookingDate"]) if json["bookingDate"] else None
        self.bookingStatus = json["bookingStatus"]
        assert(self.bookingStatus in ["BOOKED", "NOTBOOKED"])
        self.booked = (self.bookingStatus == "BOOKED")
        self.creditor = json["creditor"]
        self.deptor = json["deptor"]
        self.directDebitCreditorId = json["directDebitCreditorId"]
        self.directDebitMandateId = json["directDebitMandateId"]
        self.endToEndReference = json["endToEndReference"]
        self.newTransaction = json["newTransaction"]
        self.reference = json["reference"]
        self.remittanceInfo = json.get("remittanceInfo") or ""
        remittance = parse_remittance_info(
            self.remittanceInfo,
            self.bookingStatus
        )
        self.bookingTextLines = remittance["lines"]
        self.bookingText = remittance["text"]
        self.bookingEndToEndRef = remittance["end_to_end_reference"]
        self.bookingMandateRef = remittance["mandate_reference"]
        self.bookingCreditorId = remittance["creditor_id"]
        self.remitter = json["remitter"]
        self.transactionType = json["transactionType"]["key"]
        # TODO: This will break if you have other transaction types.
        # The problem is that comdirect didn't document the keys.
        # Please report, if you learn what keys there are!
        if not (self.transactionType in TransactionType):
            raise AssertionError(f"Transaction type {self.transactionType} with {json['transactionType']} is not suported yet. Please report it oder create a pull request.")
        self.valutaDate = json["valutaDate"]  # can be an invalid date!

    def __str__(self):
        return f"{self.bookingDate} {self.amount} {self.transactionType} {self.bookingText}"


# --------------------------- DEPOT ----------------------------------------


class Depot():
    def __init__(self, json):
        self.depotId = json["depotId"]
        self.depotDisplayId = json["depotDisplayId"]
        self.clientId = json["clientId"]
        self.depotType = json["depotType"]
        self.defaultSettlementAccountId = json["defaultSettlementAccountId"]
        self.settlementAccountIds = json["settlementAccountIds"]
        self.holderName = json["holderName"]

    def __str__(self):
        return str(self.depotId)


class DepotBalance():
    def __init__(self, json):
        self.depot = Depot(json['depot'])
        self.prevDayValue = json["prevDayValue"]['value']
        self.currentValue = json["currentValue"]['value']
        self.purchaseValue = json["purchaseValue"]['value']
        self.profitSincePurchase = json["profitLossPurchaseAbs"]['value']

    def __str__(self):
        return f'Depot ID: {self.depot.depotId}' \
            f'\nDepot Holder: {self.depot.holderName}' \
            f'\nPrevious Day Value: {self.prevDayValue}' \
            f'\nCurrent Value: {self.currentValue}' \


# --------------------------- DOCUMENT ----------------------------------------


class DocumentMetadata():
    """ create from JSON REST response

    Example input will look like the following:
    {'alreadyRead': True, 'archived': True, 'dateRead': '2001-12-31', 'predocumentExists': False},
    """

    def __init__(self, json):
        # print(json)
        self.alreadyRead = json["alreadyRead"]
        if self.alreadyRead:
            self.dateRead = DateString(json["dateRead"])
        self.archived = json["archived"]
        self.predocumentExists = json["predocumentExists"]


class Document():
    """ create from JSON REST response

    Example input will look like the following:
    {'advertisement': False,
    'dateCreation': '2001-12-31',
    'deletable': False,
    'documentId': '148B8582CFB8F2C0CB8D3E56131891E8',
    'documentMetaData': {'alreadyRead': True, 'archived': True, 'dateRead': '2001-12-31', 'predocumentExists': False},
    'mimeType': 'text/html',
    'name': 'Wertpapier-Basisinformationen bei Depoteröffnung'}
    """

    def __init__(self, json):
        # print(json)
        self.advertisment = json["advertisement"]
        self.dateCreation = DateString(json["dateCreation"])
        self.deletable = json["deletable"]
        self.documentId = json["documentId"]
        self.documentMetadata = DocumentMetadata(json["documentMetaData"])
        self.mimeType = json["mimeType"]
        self.name = json["name"]

    def get_filename(self):
        fileEnding = ".txt"
        if self.mimeType == "text/html":
            fileEnding = ".html"
        elif self.mimeType == "application/pdf":
            fileEnding = ".pdf"
        return str(self.dateCreation) + "_" + comdirect_api.utils.make_printable(self.name) + fileEnding
