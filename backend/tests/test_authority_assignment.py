from types import SimpleNamespace

from app.services.authority_assignment import assigned_user_may_act, _role_matches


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


def test_exact_dean_and_registrar_matching():
    dean_pd = SimpleNamespace(group_key="dean_approver", value="dean_pd", name="Dean P&D")
    dean_rc = SimpleNamespace(group_key="dean_approver", value="dean_rc", name="Dean R&C")
    dean_sw = SimpleNamespace(group_key="dean_approver", value="dean_sw", name="Dean SW")
    registrar = SimpleNamespace(group_key="apex_approver", value="registrar", name="Registrar")
    director = SimpleNamespace(group_key="apex_approver", value="director", name="Director")

    assert _role_matches(dean_rc, "Dean R&C")
    assert not _role_matches(dean_pd, "Dean R&C")
    assert not _role_matches(dean_sw, "Dean R&C")
    assert not _role_matches(dean_rc, "Dean P&D")
    assert not _role_matches(dean_rc, "Dean SW")

    assert _role_matches(registrar, "Registrar")
    assert not _role_matches(director, "Registrar")
    assert _role_matches(director, "Director")
    assert not _role_matches(registrar, "Director")
