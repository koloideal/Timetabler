import re

import pytest

from timetabler.application.models import DeliveryKind, DeliveryStatus
from timetabler.domain.recipients import ChannelStatus, GroupChatStatus
from timetabler.domain.revisions import RevisionKind, RevisionStatus
from timetabler.infrastructure.database.models import Base

ENUM_CONSTRAINTS = {
    "ck_channels_status": ChannelStatus,
    "ck_group_chats_status": GroupChatStatus,
    "ck_deliveries_kind": DeliveryKind,
    "ck_deliveries_status": DeliveryStatus,
    "ck_sent_messages_kind": DeliveryKind,
    "ck_timetable_revisions_kind": RevisionKind,
    "ck_timetable_revisions_status": RevisionStatus,
}


def _constraint_literals(sql_text: str) -> set[str]:
    return set(re.findall(r"'([^']+)'", sql_text))


def test_check_constraints_cover_exactly_enum_values() -> None:
    missing = []
    mismatched = []
    found = set()
    for table in Base.metadata.tables.values():
        for constraint in table.constraints:
            name = getattr(constraint, "name", None)
            if name not in ENUM_CONSTRAINTS:
                continue
            found.add(name)
            enum_cls = ENUM_CONSTRAINTS[name]
            literals = _constraint_literals(str(constraint.sqltext))
            expected = {member.value for member in enum_cls}
            if literals != expected:
                mismatched.append(
                    f"{name}: constraint {sorted(literals)} != enum {sorted(expected)}"
                )
    for name in ENUM_CONSTRAINTS:
        if name not in found:
            missing.append(name)
    assert missing == [], f"constraints missing in models: {missing}"
    assert mismatched == [], "\n".join(mismatched)


@pytest.mark.parametrize("name", sorted(ENUM_CONSTRAINTS))
def test_every_enum_member_represented_in_constraint(name: str) -> None:
    for table in Base.metadata.tables.values():
        for constraint in table.constraints:
            if getattr(constraint, "name", None) == name:
                literals = _constraint_literals(str(constraint.sqltext))
                enum_cls = ENUM_CONSTRAINTS[name]
                for member in enum_cls:
                    assert member.value in literals, f"{name}: {member.value} missing"
                return
    raise AssertionError(f"constraint {name} not found")
