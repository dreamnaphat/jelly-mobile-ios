from jelly_mobile.modes import MODES, messages_for
from jelly_mobile.mt_prompts import CLINIC, back_messages, clinic_terms, dialect_terms, hearing_warnings, is_question, misheard_terms


def system(mode, text):
    return messages_for(MODES[mode].steps[-1], text)[0]["content"]


def test_longest_term_wins():
    assert clinic_terms("ไอเป็นเลือดไหมคะ") == [("ไอเป็นเลือด", "咳血")]
    assert clinic_terms("สวัสดีครับ") == []


def test_only_page_a_gets_the_clinic_prompt():
    text = "เจ็บคอมานานหรือยังครับ"
    a = system("A.2.2", text)
    assert CLINIC in a and "เจ็บคอ→嗓子疼" in a and "ตัดไหม" not in a
    for mode in ("B.2.2", "B.3.1"):
        assert CLINIC not in system(mode, text) and "嗓子疼" not in system(mode, text)
    assert CLINIC in system("A.2.1", "我咳嗽三天了")
    assert CLINIC not in system("A.1", "我咳嗽三天了")


def test_back_translation_targets_the_speaker():
    m = back_messages("头痛几天了？", "zh", "th")
    assert "Thai" in m[0]["content"] and m[-1] == {"role": "user", "content": "头痛几天了？"}
    assert "Mandarin" in back_messages("ปวดหัว", "th", "zh")[0]["content"]


def test_question_or_statement():
    for zh in ("头痛几天了", "是左胸疼还是右胸疼", "您对青霉素过敏吗", "什么时候开始的", "哪只手发麻"):
        assert is_question(zh), zh
    for zh in ("头痛已经好几天了", "左胸或右胸疼痛", "没有什么可担心的。", "没什么问题", "十几天前开始的", "我这几天咳血了", "前几天来过", "我几乎没睡", "几天没大便了"):
        assert not is_question(zh), zh


def norm(text, mode="A.1"):
    return messages_for(MODES[mode].steps[0], text)[0]["content"]


def test_dialect_words_reach_both_kaifeng_modes_only():
    for mode in ("A.1", "A.2.1"):
        assert "冒肚＝拉肚子" in norm("俺夜儿个开始冒肚", mode) and "夜儿个＝昨天" in norm("俺夜儿个开始冒肚", mode)
    assert "冒肚" not in norm("俺夜儿个开始冒肚", "B.1")
    assert dialect_terms("俺大前儿个来过") == [("大前儿个", "大前天")]          # not 前儿个 as well


def test_dialect_words_inside_ordinary_words_are_left_alone():
    for text in ("我没有喜欢吃的", "我恶心口干", "吃了三年时间", "我前几年时常头疼", "坐在黑地方", "里头年纪最大", "这个小产品"):
        assert dialect_terms(text) == [], text


def test_same_sound_different_characters():
    assert misheard_terms("第二天就毛堵了") == [("毛堵", "冒肚", "拉肚子")]
    assert misheard_terms("哥老指底下长个疙瘩")[0][1:] == ("胳老肢", "腋窝")
    assert misheard_terms("俺冒肚了") == []                                     # written correctly: nothing to guess
    for text in ("我上午来过", "叶哥陪我来的", "几两锅贴", "我也个别时候头晕", "大白字", "我挤了一路", "今年是第二次"):
        assert misheard_terms(text) == [], text


def test_days_are_fixed_in_thai():
    thai = system("A.2.1", "我大前天开始疼")
    assert "大前天→เมื่อสามวันก่อน" in thai and "เมื่อวานซืน" not in thai
    assert "เมื่อวานนี้" not in system("B.2.1", "我昨天来的")
    assert "吐血→อาเจียนเป็นเลือด" in system("A.2.1", "我这两天吐血")


def test_words_that_are_heard_as_another_real_word():
    for text, say in (("俺这两天呕血，可吓人。", "大便带血"), ("俺这两天，我血可吓人。", "大便带血"), ("俺上午吃罢饭，胃就疼。", "中午"),
                      ("俺童年住过院。", "去年"), ("俺干一点儿活就心慌。", "很累"), ("俺孩夜里老是发急症。", "说梦话"), ("俺三天没喝了。", "没有大便")):
        [warning] = hearing_warnings(text)
        assert f"改说“{say}”" in warning, text
        assert hearing_warnings(f"俺{say}。") == []           # saying it the suggested way ends the warning
    for text in ("我昨天呕血了，吐了半碗。", "我血压高", "我血糖高", "上午十点来抽血", "上午9点", "医生说这是急症", "三天没喝水了", "我胸口疼，心慌", "我头疼"):
        assert hearing_warnings(text) == [], text
