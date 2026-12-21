from backend import splitter

P = {"prompt": "Ethan steps closer to Marc", "motion": "Ethan steps closer", "seconds": 4, "must_show": "Ethan is close to Marc"}
P3 = dict(P, seconds=3)
A = {"prompt": "Ethan stands an arm's length from Marc, both facing each other"}


def test_validate_rejects_one_part(): assert splitter.validate({"parts": [P], "anchors": [A, A]}, 4) != []
def test_validate_rejects_anchor_count(): assert splitter.validate({"parts": [P3, P3], "anchors": [A, A]}, 6)
def test_validate_accepts_two_parts(): assert splitter.validate({"parts": [P3, P3], "anchors": [A, A, A]}, 6) == []


def test_validate_rejects_four_parts_and_bad_lengths():
    assert any("2 or 3 parts" in e for e in splitter.validate({"parts": [P3] * 4, "anchors": [A] * 5}, 12))
    assert any("each part must last 3 to 5 s" in e for e in splitter.validate({"parts": [dict(P, seconds=2), P], "anchors": [A] * 3}, 6))
    assert any("each part must last 3 to 5 s" in e for e in splitter.validate({"parts": [dict(P, seconds=6), P3], "anchors": [A] * 3}, 9))


def test_validate_parts_must_add_up_to_the_beat():
    assert splitter.validate({"parts": [P3, P3], "anchors": [A] * 3}, 7) == []          # within 1 s
    assert any("add up to 6 s" in e for e in splitter.validate({"parts": [P3, P3], "anchors": [A] * 3}, 8))


def test_validate_rejects_junk():
    assert splitter.validate(None, 6) and splitter.validate({"parts": "x", "anchors": []}, 6)
    assert any("has no prompt" in e for e in splitter.validate({"parts": [P3, dict(P3, prompt="")], "anchors": [A] * 3}, 6))
    assert any("anchor 2 has no prompt" in e for e in splitter.validate({"parts": [P3, P3], "anchors": [A, {}, A]}, 6))
    assert any("no seconds" in e for e in splitter.validate({"parts": [P3, dict(P3, seconds=True)], "anchors": [A] * 3}, 6))


def test_messages_keep_the_users_wording_and_ask_for_json():
    m = splitter.messages({"prompt": "Ethan pulls Marc into a hug", "motion": "they hug", "seconds": 6},
                          "Ethan and Marc hug", ["Ethan", "Marc"])
    assert [x["role"] for x in m] == ["system", "user"]
    assert "ONE contact or motion change" in m[0]["content"] and "3 to 5 seconds" in m[0]["content"]
    assert "Keep the user's own wording" in m[0]["content"] and '"anchors"' in m[0]["content"]
    u = m[1]["content"]
    assert "Ethan pulls Marc into a hug" in u and "they hug" in u and "Ethan and Marc hug" in u and "Ethan, Marc" in u and "6 seconds" in u
    assert splitter.messages({"prompt": "x"}, "", [], system="MINE")[0]["content"] == "MINE"


def test_with_errors_adds_the_problems_to_the_user_message_only():
    m = splitter.messages({"prompt": "x", "seconds": 6}, "", [])
    m2 = splitter.with_errors(m, ["give 2 or 3 parts, not 1"])
    assert m2[0] == m[0] and "give 2 or 3 parts, not 1" in m2[1]["content"] and "rejected" in m2[1]["content"]
    assert "rejected" not in m[1]["content"]          # the original is not changed


def test_clean_gives_the_stored_shape():
    s = splitter.clean({"parts": [P3, dict(P3, motion="")], "anchors": [A, A, A]})
    assert s["whole"] is False and len(s["parts"]) == 2 and len(s["anchors"]) == 3
    assert set(s["parts"][0]) == {"prompt", "motion", "seconds", "must_show", "video", "status", "sent_video", "checks"}
    assert set(s["anchors"][0]) == {"prompt", "image", "sent_image", "checks"}
    assert s["parts"][1]["motion"] == P3["prompt"] and s["parts"][0]["status"] == "pending" and s["parts"][0]["seconds"] == 3.0


def test_fallback_is_one_part_equal_to_the_beat_and_two_anchors():
    f = splitter.fallback({"prompt": "Ethan hugs Marc", "motion": "they hug", "seconds": 5})
    assert f["whole"] is True and len(f["parts"]) == 1 and len(f["anchors"]) == 2
    assert f["parts"][0]["prompt"] == "Ethan hugs Marc" and f["parts"][0]["seconds"] == 5.0 and f["parts"][0]["motion"] == "they hug"
    assert f["anchors"][0]["prompt"] == f["anchors"][1]["prompt"] == "Ethan hugs Marc"


def test_short_beats_cannot_be_split():
    assert splitter.can_split(5) and splitter.can_split(6) and not splitter.can_split(4.5)
