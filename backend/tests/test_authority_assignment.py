from types import SimpleNamespace

from app.services.authority_assignment import assigned_user_may_act


def _user(user_id: int, role: str, department_id: int | None = None):
    return SimpleNamespace(
        id=user_id,
        department_id=department_id,
        role=SimpleNamespace(group_key=role, value=role, name=role),
    )


def test_assigned_authority_is_exactly_bound():
    assert assigned_user_may_act(_user(10, "director"), 10, "Director", None)
    assert not assigned_user_may_act(_user(11, "director"), 10, "Director", None)


def test_hod_assignment_is_department_scoped():
    assert assigned_user_may_act(_user(10, "hod", 4), None, "HOD", 4)
    assert not assigned_user_may_act(_user(10, "hod", 5), None, "HOD", 4)


def test_assigned_authority_cannot_be_claimed_by_role_group_only():
    assert not assigned_user_may_act(_user(10, "dean_approver"), 12, "Dean P&D", None)
