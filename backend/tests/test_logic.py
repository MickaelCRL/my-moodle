"""Cours, types de fichiers, filtres, texte, planification, agenda."""
from datetime import date, datetime, timedelta

import pytest

from app.agenda import courses_today, events_on
from app.config import TZ
from app.courses import academic_year_start, clean_display_name, course_group, parse_shortname
from app.filetypes import extension, guess_category
from app.filters import Rule, course_ignore_reason, file_ignore_reason, keyword_matches, normalize_rule_value
from app.scheduler import in_sync_window, next_sync_time
from app.textutil import html_to_text, human_size, natural_key, safe_filename


# --- cours ---------------------------------------------------------------
@pytest.mark.parametrize("short,code,sem,y1", [
    ("ABC1234-2526", "ABC1234", 1, 2025),
    ("ALG3101-2627", "ALG3101", 3, 2026),
    ("ti603i-2425", "TI603I", 6, 2024),
    ("XYZ5000_2627", "XYZ5000", 5, 2026),
])
def test_parse_shortname(short, code, sem, y1):
    info = parse_shortname(short)
    assert (info.code, info.semester, info.year_start, info.year_end) == (code, sem, y1, y1 + 1)


@pytest.mark.parametrize("short", ["SPORT", "Anglais B2", "", None, "ABC1234-2530"])
def test_parse_shortname_no_semester(short):
    info = parse_shortname(short)
    assert info.semester is None and info.year_start is None


def test_parse_shortname_zero_digit_semester():
    assert parse_shortname("ABC0123-2526").semester is None
    assert parse_shortname("ABC0123-2526").year_start == 2025


@pytest.mark.parametrize("full,short,expected", [
    ("ALG3101-2627 - Algorithmique (Groupe A)", "ALG3101-2627", "Algorithmique"),
    ("ALG3101 : Algorithmique avancée (TD2) (S3)", "ALG3101-2627", "Algorithmique avancée"),
    ("ABC1234-2526 Bases de données [Promo 2028]", "ABC1234-2526", "Bases de données"),
    ("Sport (Tous groupes)", "SPORT", "Sport"),
    ("Mathématiques", "MAT1000-2627", "Mathématiques"),
    ("(Groupe A)", "X", "(Groupe A)"),
])
def test_clean_display_name(full, short, expected):
    assert clean_display_name(full, short) == expected


def test_academic_year():
    assert academic_year_start(date(2026, 12, 3)) == 2026
    assert academic_year_start(date(2027, 3, 1)) == 2026
    assert academic_year_start(date(2027, 8, 1)) == 2027


def test_course_group_order():
    t = date(2026, 12, 3)
    current_s3 = course_group(3, 2026, t)
    current_s4 = course_group(4, 2026, t)
    past = course_group(1, 2025, t)
    older = course_group(2, 2024, t)
    other = course_group(None, None, t)
    ordered = sorted([other, older, past, current_s4, current_s3], key=lambda g: g.order)
    assert ordered == [current_s3, current_s4, past, older, other]
    assert "année en cours" in current_s3.label
    assert other.label == "Autres cours"


# --- types de fichiers ------------------------------------------------------
@pytest.mark.parametrize("name,cat", [
    ("TP2_listes.pdf", "tp"),
    ("tp10.pdf", "tp"),
    ("Travaux pratiques 3.docx", "tp"),
    ("TD3 - Exercices.pdf", "td"),
    ("Feuille d'exercices 1.pdf", "td"),
    ("Corrigé TD3.pdf", "corrige"),
    ("TP4_correction.pdf", "corrige"),
    ("Solutions-TD1.pdf", "corrige"),
    ("Annales partiel 2024.pdf", "examen"),
    ("Examen_final_2025.pdf", "examen"),
    ("DS1.pdf", "examen"),
    ("Projet_final.pdf", "projet"),
    ("Cours 1 - Introduction.pdf", "cours"),
    ("Chapitre3.pptx", "cours"),
    ("CM2_slides.pdf", "cours"),
    ("Cours de maths.pdf", "cours"),
    ("planning.xlsx", "autre"),
    ("atpX.pdf", "autre"),
])
def test_guess_category(name, cat):
    assert guess_category(name) == cat


def test_guess_category_falls_back_to_module_name():
    assert guess_category("enonce.pdf", "TP 5 - Graphes") == "tp"


def test_extension():
    assert extension("a.B.PDF") == "pdf"
    assert extension("sans_extension") == ""


# --- tri naturel & texte -------------------------------------------------------
def test_natural_sort():
    names = ["TP10.pdf", "TP2.pdf", "tp1.pdf", "TD1.pdf", "TP2b.pdf"]
    assert sorted(names, key=natural_key) == ["TD1.pdf", "tp1.pdf", "TP2.pdf", "TP2b.pdf", "TP10.pdf"]


def test_html_to_text():
    html = "<p>Bonjour&nbsp;à tous,</p><ul><li>TP <b>noté</b></li><li>Rendu</li></ul><script>x()</script><br>Fin"
    assert html_to_text(html) == "Bonjour à tous,\n\n• TP noté\n• Rendu\n\nFin"
    assert html_to_text(None) == ""


def test_safe_filename():
    assert safe_filename('a:b*c?"d<e>|f.pdf') == "a_b_c_d_e_f.pdf"
    assert safe_filename("CON.txt") == "_CON.txt"
    assert safe_filename("  ..  ") == "sans_nom"
    long = safe_filename("x" * 300 + ".pdf", 50)
    assert len(long) <= 50 and long.endswith(".pdf")


def test_human_size():
    assert human_size(500) == "500 o"
    assert human_size(1536) == "1,5 Ko"


# --- filtres ----------------------------------------------------------------------
def f(**kw):
    base = {"course_id": 1, "key": "10:/a.pdf", "filename": "a.pdf", "module_name": "", "section_num": 1,
            "section_name": "TP"}
    base.update(kw)
    return base


def test_keyword_matching():
    assert keyword_matches("groupe B", "TD groupe B.pdf")
    assert keyword_matches("groupe B", "TD_Groupe_B.pdf")
    assert keyword_matches("groupe b", "TD-GROUPE-B-2.pdf")
    assert keyword_matches("Groupe é", "groupe E")
    assert not keyword_matches("groupe B", "TD groupe BC.pdf")
    assert not keyword_matches("groupe B", "TD groupe A.pdf")


def test_file_rules():
    rules = [
        Rule(1, "keyword", "groupe B", None),
        Rule(2, "extension", "zip", None),
        Rule(3, "section", "2", 1),
        Rule(4, "keyword", "anglais", 99),  # autre cours
        Rule(5, "file", "10:/keep.pdf", 1),
    ]
    assert file_ignore_reason(f(filename="TD groupe B.pdf"), rules) == "Mot-clé « groupe B »"
    assert file_ignore_reason(f(module_name="Rendu groupe B"), rules) == "Mot-clé « groupe B »"
    assert file_ignore_reason(f(filename="code.ZIP"), rules) == "Extension .zip"
    assert file_ignore_reason(f(section_num=2, section_name="Archives"), rules) == "Section « Archives »"
    assert file_ignore_reason(f(section_num=2, course_id=3), rules) is None
    assert file_ignore_reason(f(filename="anglais.pdf"), rules) is None
    assert file_ignore_reason(f(key="10:/keep.pdf"), rules) == "Fichier ignoré"
    assert file_ignore_reason(f(), rules) is None


def test_course_rules():
    rules = [Rule(1, "course", "5", None), Rule(2, "prefix", "SPORT", None)]
    assert course_ignore_reason({"id": 5, "shortname": "X"}, rules) == "Cours ignoré"
    assert course_ignore_reason({"id": 6, "shortname": "sport-2627"}, rules) == "Préfixe « SPORT »"
    assert course_ignore_reason({"id": 7, "shortname": "ALG1000"}, rules) is None


def test_normalize_rule_value():
    assert normalize_rule_value("extension", " *.PDF ") == "pdf"
    assert normalize_rule_value("prefix", "sport") == "SPORT"
    assert normalize_rule_value("keyword", " groupe   B ") == "groupe B"
    with pytest.raises(ValueError):
        normalize_rule_value("extension", " . ")
    with pytest.raises(ValueError):
        normalize_rule_value("nope", "x")


# --- planification -------------------------------------------------------------------
def paris(*args):
    return datetime(*args, tzinfo=TZ)


@pytest.mark.parametrize("now,expected", [
    (paris(2026, 12, 3, 9, 15), paris(2026, 12, 3, 10, 0)),
    (paris(2026, 12, 3, 10, 0), paris(2026, 12, 3, 11, 0)),
    (paris(2026, 12, 3, 7, 59), paris(2026, 12, 3, 8, 0)),
    (paris(2026, 12, 3, 21, 30), paris(2026, 12, 3, 22, 0)),
    (paris(2026, 12, 3, 22, 0), paris(2026, 12, 4, 8, 0)),
    (paris(2026, 12, 3, 23, 45), paris(2026, 12, 4, 8, 0)),
    (paris(2026, 12, 4, 2, 0), paris(2026, 12, 4, 8, 0)),
])
def test_next_sync_time(now, expected):
    assert next_sync_time(now) == expected


def test_next_sync_time_dst():
    # Passage à l'heure d'été (29/03/2026 : 2 h -> 3 h) et à l'heure d'hiver (25/10/2026)
    assert next_sync_time(paris(2026, 3, 29, 1, 0)) == paris(2026, 3, 29, 8, 0)
    assert next_sync_time(paris(2026, 10, 25, 9, 30)) == paris(2026, 10, 25, 10, 0)


def test_next_sync_time_from_utc_input():
    from datetime import timezone
    now = datetime(2026, 12, 3, 8, 30, tzinfo=timezone.utc)  # 9 h 30 à Paris
    assert next_sync_time(now) == paris(2026, 12, 3, 10, 0)


def test_next_sync_never_at_night():
    t = paris(2026, 1, 1, 0, 0)
    for _ in range(200):
        t = next_sync_time(t)
        assert 8 <= t.hour <= 22 and t.minute == 0
        t = t + timedelta(minutes=1)


def test_naive_datetime_rejected():
    with pytest.raises(ValueError):
        next_sync_time(datetime(2026, 1, 1))


def test_in_sync_window():
    assert in_sync_window(paris(2026, 12, 3, 8, 0))
    assert in_sync_window(paris(2026, 12, 3, 22, 59))
    assert not in_sync_window(paris(2026, 12, 3, 23, 0))
    assert not in_sync_window(paris(2026, 12, 3, 7, 59))


# --- agenda -------------------------------------------------------------------------
ICS = """BEGIN:VCALENDAR
BEGIN:VEVENT
DTSTART:20261203T080000Z
SUMMARY:ALG3101 - Cours
END:VEVENT
BEGIN:VEVENT
DTSTART;TZID=Europe/Paris:20261203T140000
SUMMARY:TD Bases de
  données salle 12
END:VEVENT
BEGIN:VEVENT
DTSTART;VALUE=DATE:20261204
SUMMARY:Physique
END:VEVENT
END:VCALENDAR
"""


def test_agenda_events_and_matching():
    day = date(2026, 12, 3)
    assert events_on(ICS, day) == ["ALG3101 - Cours", "TD Bases de données salle 12"]
    courses = [
        {"id": 1, "code": "ALG3101", "display_name": "Algorithmique"},
        {"id": 2, "code": "BDD2000", "display_name": "Bases de données"},
        {"id": 3, "code": "PHY1000", "display_name": "Physique"},
        {"id": 4, "code": None, "display_name": "Art"},
    ]
    assert courses_today(ICS, courses, day) == {1, 2}
    assert courses_today(ICS, courses, date(2026, 12, 4)) == {3}
