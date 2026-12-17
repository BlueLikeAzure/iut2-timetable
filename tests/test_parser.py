"""Vérifications de référence du parsing, sur les vrais exports ADE."""

from datetime import date

from parser import PARIS, location_extraction


def test_export_0914_counts(courses_0914):
    assert len(courses_0914) == 201
    assert sum(c.course_contains_issues for c in courses_0914) == 1


def test_export_0918_counts(courses_0918):
    assert len(courses_0918) == 203
    assert sum(c.is_exam for c in courses_0918) == 6
    assert sum(c.is_optional for c in courses_0918) == 11


def test_only_issue_is_r105_without_teacher(courses_0918):
    issues = [c for c in courses_0918 if c.course_contains_issues]
    assert len(issues) == 1
    c = issues[0]
    assert c.code == "R1.05"
    assert c.type_of_course == "TD"
    assert c.teacher_name is None
    assert c.date_start.astimezone(PARIS).date() == date(2026, 11, 10)


def test_uids_are_unique(any_export):
    assert len({c.uid for c in any_export}) == len(any_export)


def test_dates_are_utc(any_export):
    assert all(c.date_start.utcoffset().total_seconds() == 0 for c in any_export)


def test_never_two_courses_at_the_same_time(any_export):
    # diff.py apparie les cours par créneau et par heure de début : il compte là-dessus.
    assert len({c.date_start for c in any_export}) == len(any_export)


# --- Export du 18/11 --------------------------------------------------------

def test_export_1118_counts(courses_1118):
    assert len(courses_1118) == 252
    assert sum(c.is_exam for c in courses_1118) == 12
    assert sum(c.is_optional for c in courses_1118) == 9


def test_optional_wordings(courses_1118):
    # « (pour les inscrits) », « (sur inscription) » et « (optionnel) »
    optional = {c.final_summary for c in courses_1118 if c.is_optional}
    assert optional == {
        "Tutorat Info - Maths (pour les inscrits)",
        "Atelier LaTeX (sur inscription)",
        "Protocole PAEH composition sur ordinateur (sur inscription)",
        "Rencontre/Parrainage BDE (optionnel)",
        "Présentation BDE (optionnel)",
    }


def test_export_1118_only_issue_is_unknown_type(courses_1118):
    # « R1.05 AA » le 23/10 : type AA inconnu, le drapeau fait son travail.
    # Le R1.05 TD du 10/11, sans enseignant au 18/09, en a un maintenant.
    [c] = [c for c in courses_1118 if c.course_contains_issues]
    assert c.final_summary == "R1.05 AA [D2 Lnx]"
    assert c.type_of_course is None
    assert c.date_start.astimezone(PARIS).date() == date(2026, 10, 23)


def test_renamed_exam_week_is_still_exams(courses_1118):
    # « INFO : Contrôle BUT1 » est devenu « Contrôles BUT1 »
    exams = [c for c in courses_1118 if c.final_summary == "Contrôles BUT1"]
    assert len(exams) == 6
    assert all(c.is_exam for c in exams)


def test_welcome_week_workshops_have_a_name_but_no_short_name(courses_1118):
    # Pas de code dans le SUMMARY, un intitulé R1.xx dans la DESCRIPTION.
    # Le site affiche alors l'intitulé (short_name -> course_name -> summary).
    workshops = [c for c in courses_1118 if c.short_name is None]
    assert sorted(c.final_summary for c in workshops) == [
        "Atelier BUT", "Atelier ENT", "Atelier Linux", "Atelier Maths",
        "Atelier Méthodes de travail", "Fresque du numérique",
    ]
    assert all(c.course_name and c.course_name[0].startswith("R1.") for c in workshops)


# Les chaînes LOCATION ci-dessous sont recopiées du fichier du 18/09.

def test_location_single_room():
    assert location_extraction("IUT2-DG-115") == (["115"], False, False)


def test_location_two_rooms():
    assert location_extraction("IUT2-DG-037,IUT2-DG-039") == (["037", "039"], False, False)


def test_location_seven_room_exam():
    raw = "IUT2-DG-033,IUT2-DG-035,IUT2-DG-037,IUT2-DG-039,IUT2-DG-027,IUT2-DG-025,IUT2-DG-029"
    assert location_extraction(raw) == (["033", "035", "037", "039", "027", "025", "029"], False, False)


def test_location_not_defined():
    assert location_extraction("IUT2-DG-SALLE NON DEFINIE") == ([], False, True)


def test_location_empty():
    assert location_extraction("") == ([], False, True)
    assert location_extraction(None) == ([], False, True)


def test_location_cases_present_in_real_data(courses_0918, courses_1118):
    # 47 « SALLE NON DEFINIE » + 16 LOCATION vides au 18/09, 10 au 18/11
    assert sum(c.non_assigned_classroom for c in courses_0918) == 63
    assert sum(c.non_assigned_classroom for c in courses_1118) == 10
    assert max(len(c.location) for c in courses_0918) == 7
    assert max(len(c.location) for c in courses_1118) == 7
