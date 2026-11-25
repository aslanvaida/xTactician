import pytest
from tests.helpers.generation import AWAY, HOME, match, squad, state

from xtactician.generation.legality import check_substitution
from xtactician.generation.schema import SubstitutionSuggestion as Sub


def test_legal_substitution() -> None:
    assert (
        check_substitution(
            match(),
            state(),
            Sub(team="Arsenal", player_off="Nacho Monreal", player_on="Kieran Gibbs"),
        )
        is None
    )
    assert (
        check_substitution(
            match(), state(), Sub(team="Arsenal", player_off="Monreal", player_on="Gibbs")
        )
        is None
    )


@pytest.mark.parametrize(
    ("off", "on", "reason"),
    [
        ("Nacho Monreal", "Calum Chambers", "already been used"),  # already brought on
        ("Nacho Monreal", "Francis Coquelin", "already been substituted off"),
        ("Nacho Monreal", "Santiago Cazorla", "sent off"),
        ("Francis Coquelin", "Kieran Gibbs", "not on the pitch"),  # already off
        ("Nacho Monreal", "Mesut Özil", "already been used"),  # on the pitch
        ("Nacho Monreal", "Lionel Messi", "not in the Arsenal squad"),
    ],
)
def test_illegal_substitutions(off: str, on: str, reason: str) -> None:
    r = check_substitution(match(), state(), Sub(team="Arsenal", player_off=off, player_on=on))
    assert r is not None and reason in r


def test_fourth_substitution_rejected() -> None:
    full = squad(AWAY, on=(201, 202, 203, 204, 205, 209, 210, 211, 212, 213, 214), bench=(),
                 off=(206, 207, 208), subbed_on=(212, 213, 214))  # fmt: skip
    r = check_substitution(
        match(),
        state(away=full),
        Sub(team="Arsenal", player_off="Nacho Monreal", player_on="Kieran Gibbs"),
    )
    assert r is not None and "no substitutions remaining" in r


def test_unknown_team() -> None:
    assert "unknown team" in (
        check_substitution(match(), state(), Sub(team="Spurs", player_off="a", player_on="b")) or ""
    )
    assert HOME != AWAY
