"""Rank visible exercises by their names, then by muscle and equipment."""

import re
import unicodedata
from collections.abc import Iterable
from functools import lru_cache

from django.utils.translation import get_language

from .catalog import FOCUS_SEARCH
from .models import Exercise

# Index familiar written forms under the same tokens as their catalog names.
_WORDS = {
    "db": "dumbbell",
    "bb": "barbell",
    "kb": "kettlebell",
    "rdl": "romanian deadlift",
    "ohp": "overhead press",
    "pecs": "chest",
    "abs": "core",
    "abdominals": "core",
    "delts": "shoulders",
    "quads": "quadriceps",
    "hams": "hamstrings",
    "pressup": "pushup",
    "pullups": "pullup",
    "pushups": "pushup",
    "chinups": "chinup",
    "dumbbells": "dumbbell",
    "barbells": "barbell",
    "kettlebells": "kettlebell",
    "curls": "curl",
    "rows": "row",
    "squats": "squat",
    "raises": "raise",
    "presses": "press",
    "lunges": "lunge",
    "deadlifts": "deadlift",
}
_COMPOUNDS = re.compile(
    r"\b(push|pull|chin|sit|step)\s+ups?\b|\bpull\s+down\b|\bdead\s+lift\b"
)
_TRANSLATE = str.maketrans({"ي": "ی", "ى": "ی", "ك": "ک", "ـ": None, "\u200c": " "})


def _normalize(text: str) -> str:
    text = unicodedata.normalize("NFKD", text.casefold()).translate(_TRANSLATE)
    text = "".join(c for c in text if not unicodedata.combining(c))
    text = " ".join(re.findall(r"[^\W_]+", text, re.UNICODE))
    text = _COMPOUNDS.sub(lambda m: m[0].replace(" ", ""), text)
    return " ".join(_WORDS.get(word, word) for word in text.split())


def _one_edit(a: str, b: str) -> bool:
    """One replacement, adjacent transposition, omitted or extra letter."""
    if len(a) > len(b):
        a, b = b, a
    if len(b) - len(a) > 1:
        return False
    i = next((idx for idx, char in enumerate(a) if char != b[idx]), len(a))
    if len(a) != len(b):
        return a[i:] == b[i + 1 :]
    return a[i + 1 :] == b[i + 1 :] or (
        a[i : i + 2] == b[i : i + 2][::-1] and a[i + 2 :] == b[i + 2 :]
    )


def _fields(
    exercise: Exercise,
) -> tuple[tuple[str, ...], frozenset[str], frozenset[str]]:
    names = tuple(
        _normalize(name)
        for name in (exercise.name, exercise.name_fa, exercise.name_ka)
        if name
    )
    details = exercise.details
    focus = str(details.get("focus", ""))
    extras = (
        exercise.muscle,
        exercise.equipment,
        exercise.get_muscle_display(),
        exercise.get_equipment_display(),
        exercise.kind_label,
        exercise.focus_label,
        focus,
        FOCUS_SEARCH.get(focus, ""),
        str(details.get("kind", "")),
    )
    return (
        names,
        frozenset(" ".join(names).split()),
        frozenset(_normalize(" ".join(extras)).split()),
    )


@lru_cache(maxsize=2048)
def _builtin_fields(
    slug: str,
    name: str,
    name_fa: str,
    name_ka: str,
    muscle: str,
    equipment: str,
    language: str | None,
) -> tuple[tuple[str, ...], frozenset[str], frozenset[str]]:
    # Only public catalog data enters this cache, keyed by the actual row values and UI language.
    return _fields(
        Exercise(
            slug=slug,
            name=name,
            name_fa=name_fa,
            name_ka=name_ka,
            muscle=muscle,
            equipment=equipment,
        )
    )


def ranked_exercises(exercises: Iterable[Exercise], query: str) -> list[Exercise]:
    phrase = _normalize(query[:120])
    terms = tuple(dict.fromkeys(phrase.split()[:8]))
    ranked = []
    language = get_language()
    for exercise in exercises:
        if exercise.owner_id is None and exercise.slug:
            names, words, tags = _builtin_fields(
                exercise.slug,
                exercise.name,
                exercise.name_fa,
                exercise.name_ka,
                exercise.muscle,
                exercise.equipment,
                language,
            )
        else:
            names, words, tags = _fields(exercise)
        score = 0
        for term in terms:
            if term in words:
                score += 12
            elif any(word.startswith(term) for word in words):
                score += 8
            elif term in tags:
                score += 6
            elif len(term) >= 3 and any(word.startswith(term) for word in tags):
                score += 4
            elif len(term) >= 4 and any(_one_edit(term, word) for word in words):
                score += 1
            else:
                break
        else:
            exact = phrase in names
            adjacent = any(f" {phrase} " in f" {name} " for name in names)
            # Prefer the base lift over a longer variation when words otherwise match equally.
            ranked.append(
                (
                    not exact,
                    -score,
                    not adjacent,
                    len(names[0]),
                    exercise.name,
                    exercise.pk,
                    exercise,
                )
            )
    return [row[-1] for row in sorted(ranked)]
