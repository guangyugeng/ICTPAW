"""Versioned OpenJudge text checks. No user regex, plugins or remote judges."""

from openjudge.graders.text.string_match import StringMatchGrader

ROLE = "judge"
RULES = {
    "exact": ("exact_match", True, False),
    "fold": ("exact_match", False, False),
    "space": ("exact_match", True, True),
    "contains": ("substring_match", True, False),
}


async def grade(actual, reference, rule="exact"):
    if (
        not isinstance(actual, str)
        or not isinstance(reference, str)
        or rule not in RULES
    ):
        raise ValueError("Invalid grade input")
    algorithm, case, whitespace = RULES[rule]
    result = await StringMatchGrader(
        case_sensitive=case,
        ignore_whitespace=whitespace,
        algorithm=algorithm,
    ).aevaluate(response=actual, reference_response=reference)
    if (result.metadata or {}).get("error"):
        raise ValueError("OpenJudge grader error")
    return {"score": float(result.score), "rule": rule + "-v1"}


METHODS = {"grade": grade}
