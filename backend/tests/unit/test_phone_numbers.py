"""Spoken mobile numbers: normalisation, validation and collection across pauses and turns (pure, no network).

The speech-to-text (Smallest Pulse) writes digits as the caller said them, so these inputs are what it produces:
English digit words, Hindi digit words, numerals with a Hindi full stop, and mixtures.
"""

import pytest

from app.voice_agent.phone_numbers import (
    PhoneCapture,
    capture_phone,
    extract_mobile,
    is_valid_indian_mobile,
    mask_digits,
    phone_prompt,
    redact_spoken_numbers,
    spoken_digits,
)


def _feed(*chunks: str, asked: bool = False) -> tuple[PhoneCapture, list]:
    cap = PhoneCapture()
    return cap, [capture_phone(cap, c, asked_for_number=asked) for c in chunks]


# -- Test 1, 2 and 3 of the brief: one go, in English, Hindi, numerals --------------------------------------------


def test_1_english_digit_words_become_digits():
    said = "My mobile number is one two three four five six seven eight nine zero."
    assert spoken_digits(said) == "1234567890"
    assert extract_mobile(said) == "1234567890"


def test_2_hindi_digit_words_become_digits():
    assert spoken_digits("एक दो तीन चार पाँच छह सात आठ नौ शून्य") == "1234567890"
    assert extract_mobile("मेरा नंबर एक दो तीन चार पाँच छह सात आठ नौ शून्य है") == "1234567890"


def test_3_numerals_are_taken_as_they_are_and_a_two_digit_number_is_valid():
    assert extract_mobile("My number is 9898989898.") == "9898989898"
    # It used to be refused (fewer than three different digits) and the caller was told it was not captured.
    assert is_valid_indian_mobile("9898989898")
    cap, (out,) = _feed("My number is 9898989898.")
    assert (out.kind, out.digits) == ("complete", "9898989898")


@pytest.mark.parametrize(
    ("said", "digits"),
    [
        ("मेरा number है 9876543210।", "9876543210"),  # Pulse in Hindi mode: numerals and a danda
        ("९८७६५४३२१०", "9876543210"),  # Devanagari numerals
        ("mera number hai nau aath saat chhe paanch chaar teen do ek shunya", "9876543210"),  # Hinglish
        ("nine eight 7 6 five 4 three 2 1 0", "9876543210"),  # mixed
        ("नाइन एट सेवन सिक्स फाइव फोर थ्री टू वन ज़ीरो", "9876543210"),  # English words in Devanagari
        ("call me on +91 98765-43210", "9876543210"),
        ("it's 0 98765 43210", "9876543210"),
        ("nine eight seven six five, four three two one zero", "9876543210"),
    ],
)
def test_every_way_of_saying_a_number_gives_the_same_digits(said: str, digits: str):
    assert extract_mobile(said) == digits


def test_number_words_that_need_a_read_back():
    # "nine hundred eighty nine", "double five", "ninety eight": understood, but always read back to the caller.
    assert spoken_digits("nine hundred eighty nine double five ninety eight seven six") == "989559876"
    cap, (out,) = _feed("my number is nine eight double five four three two one zero zero")
    assert (out.kind, out.digits) == ("confirm", "9855432100")
    # A digit heard through an everyday word ("do" is two in Hindi) is read back as well.
    cap, (out,) = _feed("mera number nau aath saat chhe paanch chaar teen do ek shunya")
    assert (out.kind, out.digits) == ("confirm", "9876543210")


def test_double_and_triple():
    assert spoken_digits("double nine triple eight") == "99888"


@pytest.mark.parametrize(
    "said",
    [
        "Can I come tomorrow at 10:30?",
        "I would like the 4 PM slot",
        "Is Dr. Sharma in room 204?",
        "Do you have anything at ten thirty",
        "I'm 45 years old",
        "do you have a slot",
        "I had fever for three days",
    ],
)
def test_times_rooms_ages_and_everyday_words_are_not_a_phone_number(said: str):
    assert extract_mobile(said) is None
    cap, (out,) = _feed(said)
    assert out.kind == "none" and not cap.buffer


# -- Test 4 and 5: in parts, and incomplete -------------------------------------------------------------------------


def test_4_a_number_in_chunks_is_combined():
    cap, outs = _feed("My number is one two three four.", "Five six seven eight.", "Nine zero.")
    assert [o.kind for o in outs[:2]] == ["partial", "partial"]
    assert outs[1].digits == "12345678"
    # All ten digits, in order. 1234567890 is then refused as a mobile (it starts with 1), and Vaani says why.
    assert (outs[2].kind, outs[2].digits, outs[2].reason) == ("invalid", "1234567890", "prefix")
    assert "start with 6, 7, 8 or 9" in phone_prompt(outs[2])


def test_4b_a_valid_number_in_chunks_is_read_back_then_confirmed():
    cap, outs = _feed("My number is nine eight seven six five.", "Four three two one zero.", "Yes, that's right")
    assert [o.kind for o in outs] == ["partial", "confirm", "confirmed"]
    assert outs[2].digits == "9876543210"
    assert phone_prompt(outs[1]) == "I heard 9 8 7 6 5, 4 3 2 1 0. Is that correct?"
    assert cap.status == "captured"


def test_4c_no_to_the_read_back_asks_again_and_keeps_collecting():
    cap, outs = _feed("my number is nine eight seven six five", "four three two one zero", "no")
    assert outs[2].kind == "rejected" and cap.collecting and not cap.buffer
    assert "one digit at a time" in phone_prompt(outs[2])


def test_5_seven_digits_are_kept_and_the_rest_asked_for_never_registered():
    cap, (out,) = _feed("My number is nine eight seven six five four three")
    assert (out.kind, out.digits) == ("partial", "9876543")
    assert phone_prompt(out) == "I have 7 digits so far: 9 8 7 6 5, 4 3. Please tell me the remaining 3 digits."
    assert phone_prompt(out, "hi").endswith("कृपया बाकी 3 अंक बताइए।")
    # The rest, on the next turn, completes it (read back, since it came in two parts).
    nine = capture_phone(PhoneCapture(), "my number is nine eight seven six five four three two one")
    assert phone_prompt(nine).endswith("Please tell me the last digit.")
    out2 = capture_phone(cap, "two one zero", asked_for_number=True)
    assert (out2.kind, out2.digits) == ("confirm", "9876543210")


def test_too_many_digits_are_never_trimmed_to_fit():
    cap, outs = _feed("my number is nine eight seven six five four", "three two one zero one two")
    assert outs[1].kind == "too_long" and not cap.buffer
    assert "more than 10 digits" in phone_prompt(outs[1])


def test_a_half_number_is_dropped_when_the_caller_moves_on():
    cap, outs = _feed("my number is nine eight seven", "Actually, what are the OPD timings on Sunday?")
    assert outs[1].kind == "none" and not cap.buffer


def test_asked_for_the_rest_a_short_sorry_keeps_the_digits():
    cap, _ = _feed("my number is nine eight seven six five")
    out = capture_phone(cap, "sorry?", asked_for_number=True)
    assert (out.kind, out.digits) == ("partial", "98765")


def test_after_vaani_asks_a_bare_answer_is_taken_as_the_number():
    cap, (out,) = _feed("nine eight seven six five four three two one zero", asked=True)
    assert (out.kind, out.digits) == ("complete", "9876543210")


def test_placeholders_are_never_valid():
    for digits in ("0000000000", "9999999999", "1234567890", "98765"):
        assert not is_valid_indian_mobile(digits), digits


# -- Privacy -----------------------------------------------------------------------------------------------------


def test_numbers_said_as_words_are_hidden_but_times_stay():
    out = redact_spoken_numbers("My number is nine eight seven six five four three two one zero, call me at 4 pm")
    assert out == "My number is [REDACTED_PHONE], call me at 4 pm"
    assert "eight" not in redact_spoken_numbers("मेरा नंबर नौ आठ सात छह पाँच चार है")
    assert redact_spoken_numbers("tomorrow at 10:30 with doctor 3") == "tomorrow at 10:30 with doctor 3"
    # While a number is being collected, its parts are hidden too.
    assert redact_spoken_numbers("nine eight", expecting=True) == "[REDACTED_PHONE]"


def test_logs_get_a_mask_never_the_number():
    assert mask_digits("9876543210") == "10 digits, ending 10"
    assert "98765" not in mask_digits("9876543210")


def test_confirm_asks_for_a_read_back_even_for_a_clear_number():
    cap, (out,) = _feed("My number is 9876543210.")
    assert out.kind == "complete"
    out = capture_phone(PhoneCapture(), "My number is 9876543210.", confirm=True)
    assert (out.kind, out.digits) == ("confirm", "9876543210")
