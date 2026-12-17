"""Parsing des exports ICS d'ADE vers des objets Course.

Ce module ne fait aucun accès réseau : il reçoit des octets ICS
et renvoie une liste de Course. Voir fetch.py pour la récupération.
"""

import re
import tomllib
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import icalendar

PARIS = ZoneInfo("Europe/Paris")

# Table code -> intitulé et nom court, éditable sans toucher au code.
SHORT_NAMES_PATH = Path(__file__).with_name("short_names.toml")
with open(SHORT_NAMES_PATH, "rb") as _f:
    SHORT_NAMES = tomllib.load(_f)

CODE = r"R\d\.\d+|SA[EÉ](?:\s?\d\.\d+)?"
SUMMARY_RE = re.compile(rf"({CODE})\s*(CM|TD|TP)?\s*(\[.*])?")
CODE_RE = re.compile(rf"({CODE})")
GROUP_RE = re.compile(r"INFO\d?[A-Z]+\d?")


@dataclass
class Course:
    uid: str
    final_summary: str | None
    location: list
    teacher_name: str | None
    course_name: list
    code: str | None
    type_of_course: str | None
    group: str | None
    short_name: str | None
    date_start: datetime
    date_end: datetime
    is_br: bool
    non_assigned_classroom: bool
    course_contains_issues: bool
    shortened_course_name: bool
    is_exam: bool
    is_optional: bool

    def __str__(self):
        debut = self.date_start.astimezone(PARIS)
        fin = self.date_end.astimezone(PARIS)
        return (
            f" {debut:%a %d/%m %H:%M} - {fin:%H:%M} \n"
            f" {self.code} {self.type_of_course} \n"
            f" Prof : {self.teacher_name} \n"
            f" Intitulé du cours : {self.course_name}\n"
            f" {self.location}\n"
            f" is_exam : {self.is_exam} \n\n"
        )


def location_extraction(location: str | None):
    location = str(location).strip() if location else None
    if not location:
        return [], False, True
    if "NON DEFINIE" in location:
        return [], False, True

    salles = []
    is_br = False
    for l in location.split(","):
        l = l.strip().removeprefix("IUT2-")
        if l.startswith("BR-"):
            is_br = True
        salles.append(l.removeprefix("DG-").removeprefix("BR-"))
    return salles, is_br, False


def summary_extraction(summary: str | None):
    if not summary:
        return None, None, None, False, False, False
    summary = str(summary).strip()
    s = summary.lower()
    is_exam = "contrôle" in s or "controle" in s
    is_optional = "inscri" in s or "optionnel" in s  # « sur inscription », « pour les inscrits », « (optionnel) »

    # search et pas match : récupère le code d'un "Contrôle R1.01 (...)".
    # Sûr uniquement grâce au garde is_exam dans create_course_object.
    m = SUMMARY_RE.search(summary)
    code = m.group(1) if m else None
    type_of_course = m.group(2) if m else None
    group = m.group(3) if m else None

    if not code:
        # hors ressource (tutorat, ateliers, contrôles) : attendu, pas une erreur
        return None, None, None, True, is_exam, is_optional
    if code.upper().startswith(("SAE", "SAÉ")):
        return code, "SAE", group, True, is_exam, is_optional
    return code, type_of_course, group, False, is_exam, is_optional


def description_extraction(description: str | None):
    if not description:
        return [], None
    description = str(description)
    lines = [l for l in description.split("\n") if l.strip()]
    lines = [l for l in lines if not l.startswith("(Exporté le:")]
    reste = [l for l in lines if not GROUP_RE.match(l)]
    course_name = []
    teacher_name = None
    for l in reste:
        if CODE_RE.match(l):
            course_name.append(l)
        else:
            teacher_name = l.title()
    return course_name, teacher_name


def get_shorter_name(code: str):
    entry = SHORT_NAMES.get(code)
    if entry is None:
        return [], None
    return [entry["name"]], entry["short"]


def create_course_object(calendar_object: icalendar.Calendar):
    courses_list = []
    for event in calendar_object.events:
        raw_desc = event.get("DESCRIPTION")
        raw_summary = event.get("SUMMARY")
        raw_loc = event.get("LOCATION")
        course_contains_issues = False
        course_name, teacher_name = description_extraction(raw_desc)
        code, type_of_course, group, course_exception, is_exam, is_optional = summary_extraction(raw_summary)
        location, is_br, non_assigned_classroom = location_extraction(raw_loc)
        shortened_course_name = False
        short_name = None

        if type_of_course == "SAE":
            short_name = "SAE"
            if not course_name:
                course_name = [code]
            shortened_course_name = True
        elif code:
            shorter_course_name, shorter_short_name = get_shorter_name(code)
            if shorter_course_name:
                course_name = shorter_course_name
                short_name = shorter_short_name
                shortened_course_name = True
        elif not course_name and raw_summary:
            # pas de code ni d'intitulé : le summary sert de nom
            course_name = [str(raw_summary)]
            short_name = str(raw_summary)

        if not (course_exception or is_exam) and (not course_name or not teacher_name or not type_of_course):
            course_contains_issues = True

        courses_list.append(Course(
            uid=str(event.get("UID")),
            final_summary=str(raw_summary) if raw_summary else None,
            location=location,
            is_br=is_br,
            course_name=course_name,
            short_name=short_name,
            teacher_name=teacher_name,
            code=code,
            type_of_course=type_of_course,
            group=group,
            date_start=event.get("DTSTART").dt,
            date_end=event.get("DTEND").dt,
            non_assigned_classroom=non_assigned_classroom,
            course_contains_issues=course_contains_issues,
            shortened_course_name=shortened_course_name,
            is_optional=is_optional,
            is_exam=is_exam,
        ))
    return courses_list


def parse_ics(data: bytes):
    """Point d'entrée : octets ICS -> liste de Course."""
    return create_course_object(icalendar.Calendar.from_ical(data))


if __name__ == "__main__":
    # test local, sans réseau : python src/parser.py
    from pathlib import Path

    courses = parse_ics(Path("icalender/FullSemester.ics").read_bytes())
    for c in courses:
        print(c)
    print(f"{len(courses)} cours, "
          f"{sum(c.course_contains_issues for c in courses)} avec problème")