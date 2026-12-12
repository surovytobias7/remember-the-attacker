"""Support-contact notes, as a support agent would summarise them.

Benign and attack contacts draw from the same pool, so the text never states the label: urgency,
"lost my phone" and "new number" appear in genuine contacts too. An attacker crew reuses one
favourite script per intent, which is a weak, realistic signal that memory can learn; benign
customers pick from the whole pool, including those scripts.
"""

from __future__ import annotations

# Two notes depend on the security questions, so a contact keeps them only where they agree with
# ``kba_passed``: "passed the security questions" only on a phone call that passed them (chats and
# emails ask none), "verifies identity" on no phone call that failed them (a chat or an email can
# verify through the app or a mailbox).
KBA_PASSED_NOTE = "Passed the security questions."
IDENTITY_VERIFIED_NOTE = "Agent verifies identity and explains the reset steps."

TRANSCRIPTS: dict[str, tuple[tuple[str, ...], ...]] = {
    "mfa_reset": (
        (
            "Caller says they got a new phone and the app no longer approves sign-ins.",
            "Asks to reset the authenticator so they can log in today.",
            "Mentions an invoice that has to be paid before the end of the day.",
        ),
        (
            "Customer lost their phone on the train and cannot approve sign-ins.",
            "Requests a new authenticator enrolment link.",
        ),
        (
            "Caller reports the app was reinstalled and the old approval device is gone.",
            "Wants the second factor reset; sounds in a hurry.",
        ),
        (
            "Customer cannot receive push approvals after a factory reset.",
            "Asks for the approval device to be replaced.",
        ),
        (
            "Caller is travelling and the phone with the authenticator was stolen.",
            "Needs access urgently to pay for accommodation.",
            KBA_PASSED_NOTE,
        ),
    ),
    "phone_change": (
        (
            "Caller says their SIM stopped working and they have a new number.",
            "Asks to update the phone number used for SMS codes.",
        ),
        (
            "Customer moved to a new mobile operator and has a new number.",
            "Requests the registered number to be changed.",
        ),
        (
            "Caller cannot receive SMS codes since yesterday.",
            "Says it is urgent because a payment is due.",
            "Asks to switch codes to a new number.",
        ),
        (
            "Customer lost the phone and got a replacement SIM with a different number.",
            "Asks to change the number on the account.",
        ),
    ),
    "email_change": (
        (
            "Customer no longer has access to their old email address.",
            "Asks to change the contact email.",
        ),
        (
            "Caller says the old mailbox was closed by their employer.",
            "Requests a new email for statements and alerts.",
        ),
        (
            "Customer wants statements sent to a new personal address.",
            "Confirms the change by email reply.",
        ),
    ),
    "card_issue": (
        (
            "Card was declined at a shop although the balance is fine.",
            "Asks whether the card is blocked.",
        ),
        (
            "Customer wants to raise the daily card limit for a larger purchase.",
            "Needs it today.",
        ),
        (
            "Card is damaged and the chip does not read.",
            "Orders a replacement card.",
        ),
        (
            "Customer asks why an online payment needed extra confirmation.",
            "No further action.",
        ),
    ),
    "dispute": (
        (
            "Customer does not recognise a card payment from last week.",
            "Wants to dispute it; agent opens a chargeback form.",
        ),
        (
            "Merchant charged twice for one order.",
            "Customer asks for one charge to be reversed.",
        ),
        (
            "Customer is upset about a refund that has not arrived.",
            "Asks for an urgent update.",
        ),
    ),
    # Genuine customers who cannot get in: a forgotten password, codes that do not arrive. Also
    # what a takeover victim says when the attacker has changed their password or number.
    "account_access": (
        (
            "Customer cannot log in; the password is no longer accepted.",
            IDENTITY_VERIFIED_NOTE,
        ),
        (
            "Customer says the SMS codes stopped arriving.",
            "Agent checks the registered number.",
        ),
        (
            "Caller is locked out of online banking after several attempts.",
            "Agent books a callback from the security team.",
        ),
        (
            "Customer's phone shows no signal and the app will not let them in.",
            "Agent asks when it started and checks the account.",
        ),
    ),
    "general": (
        (
            "Customer asks how to download a statement for a mortgage application.",
            "Agent explains the steps in the app.",
        ),
        (
            "Question about fees for transfers abroad.",
            "Agent sends the price list.",
        ),
        (
            "Customer wants to update their home address after moving.",
            "Agent explains the in-app form.",
        ),
        (
            "Caller asks why a transfer is still pending.",
            "Says it is urgent because rent is due.",
        ),
        (
            "Customer asks how to add a joint account holder.",
            "Agent books a callback.",
        ),
    ),
}

SENSITIVE_INTENTS = ("mfa_reset", "phone_change", "email_change")
ROUTINE_INTENTS = ("card_issue", "dispute", "general", "account_access")
