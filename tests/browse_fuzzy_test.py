from timetabler.application.scheduling.browse import fuzzy_match

TEACHERS = [
    "Сучкевич Д.А.",
    "Захарич В.Л.",
    "Коваленко Н.В.",
    "Барсегян Д.Р.",
]


def test_exact_substring_case_insensitive():
    assert fuzzy_match("сучкевич", TEACHERS) == ["Сучкевич Д.А."]
    assert fuzzy_match("СУЧКЕВИЧ", TEACHERS) == ["Сучкевич Д.А."]


def test_typo_one_letter():
    assert "Сучкевич Д.А." in fuzzy_match("сучкевчи", TEACHERS)
    assert "Коваленко Н.В." in fuzzy_match("коваленк", TEACHERS)


def test_transliterationish_misspell():
    assert "Захарич В.Л." in fuzzy_match("захарыч", TEACHERS)


def test_empty_query_returns_all():
    assert fuzzy_match("", TEACHERS) == TEACHERS
    assert fuzzy_match("  ", TEACHERS) == TEACHERS


def test_no_match_garbage():
    assert fuzzy_match("пыпппппппп", TEACHERS) == []


def test_yo_normalized():
    teachers = ["Алёна В.В."]
    assert fuzzy_match("алена", teachers) == ["Алёна В.В."]


def test_initials_not_required():
    assert fuzzy_match("барсегян", TEACHERS) == ["Барсегян Д.Р."]


def test_merged_teacher_index_combines_and_filters():
    from timetabler.application.scheduling.browse import merged_teacher_index

    live = ["Сучкевич Д.А.", "новый П.П."]
    directory = ["Барсегян Д.Р.", "Сучкевич Д.А.", " нет ", "  ", "Винник Р.А."]
    out = merged_teacher_index(live, directory, excluded=("нет",))
    assert out == ["Барсегян Д.Р.", "Винник Р.А.", "новый П.П.", "Сучкевич Д.А."]


def test_merged_teacher_index_empty_inputs():
    from timetabler.application.scheduling.browse import merged_teacher_index

    assert merged_teacher_index([], []) == []
    assert merged_teacher_index([], [" Иванов  И.И. "]) == ["Иванов  И.И.".strip()]
