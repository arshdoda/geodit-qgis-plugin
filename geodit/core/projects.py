"""Project list: what the plugin can open, and what the user may do there.

``GET projects/desktop/list`` returns the caller's map-based projects where
they are Owner, Admin or Editor — the only roles that can use the plugin.
Each row carries the owner-first ``role`` (int), a fresh ``is_expired`` (the
owner's plan, same predicate as the server's 402 gate) and the Map row of the
project's Web access (``web_access``):

* ``can_view``   — Map read. Off: listed only so the picker can say why it's hidden.
* ``can_edit``   — Map write: add and edit features.
* ``can_delete`` — Map delete: delete features.
* ``can_edit_areas`` — Survey area write (Web access → Map → Survey area):
  assign and upload survey areas; the plugin only says who can. A server that
  predates it doesn't send it: Map write stands in.

and whether a survey-area polygon is assigned to the caller
(``has_survey_area`` / ``has_assigned_area``). QGIS syncs only the assigned
polygons — owners included — so a project without one is listed but can't be
opened. A server that predates the two flags sends neither: nothing is blocked.

``can_sync_all_areas`` says the owner may sync every survey-area polygon of the
project instead (api-v2 ``scope=all``). The owner's choice is kept per project
(``Config.all_areas``) and applied by ``with_scope`` as ``all_areas``: then
every polygon syncs, and only a project with no survey area at all is blocked.
A server that predates the flag doesn't send it: no All areas.

The ``data`` block is what the web answer sheet lets the caller do — the Data
row of Web access plus the five answer-modal switches — and drives the
feature form exactly as it drives geodit-ui's map Data sheet (``DataCaps``). A
server that predates it sends none: the feature form is then view only.

The server answers 403 when the user holds none of the three roles anywhere.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Callable, Iterable, List, Mapping, Optional

ROLE_OWNER = 1
ROLE_ADMIN = 2
ROLE_EDITOR = 3
ROLE_CLIENT = 4
ROLE_SUPERVISOR = 6
ROLE_SURVEYOR = 7

ROLE_LABELS = {
    ROLE_OWNER: "Owner",
    ROLE_ADMIN: "Admin",
    ROLE_EDITOR: "Editor",
    ROLE_CLIENT: "Client",
    ROLE_SUPERVISOR: "Supervisor",
    ROLE_SURVEYOR: "Surveyor",
}
DESKTOP_ROLES = frozenset({ROLE_OWNER, ROLE_ADMIN, ROLE_EDITOR})
_LABEL_TO_ROLE = {label.casefold(): role for role, label in ROLE_LABELS.items()}

AREA_NO_SURVEY_AREA = "no_survey_area"
AREA_NOT_ASSIGNED = "not_assigned"
AREA_LABELS = {
    AREA_NO_SURVEY_AREA: "No survey area in this project yet",
    AREA_NOT_ASSIGNED: "No survey area assigned to you",
}


@dataclass(frozen=True)
class DataCaps:
    """The feature form's permissions (api-v2 ``web_access.data_caps``):
    ``can_view`` — the status / surveyor block; ``can_edit`` — edit, create and
    set a response's status; the rest are the Web access "Answer modal" switches."""

    can_view: bool = True
    can_edit: bool = False
    edit_read_only: bool = False
    duplicate_entry: bool = False
    remove_entry: bool = False
    show_hidden_pages: bool = False
    show_hidden_questions: bool = False

    @classmethod
    def parse(cls, raw) -> DataCaps:
        if not isinstance(raw, Mapping):
            return cls()  # an older server: view only

        def flag(key: str, default: bool) -> bool:
            value = raw.get(key)
            return default if value is None else bool(value)

        return cls(
            can_view=flag("can_view", True),
            can_edit=flag("can_edit", False),
            edit_read_only=flag("edit_read_only", False),
            duplicate_entry=flag("duplicate_entry", False),
            remove_entry=flag("remove_entry", False),
            show_hidden_pages=flag("show_hidden_pages", False),
            show_hidden_questions=flag("show_hidden_questions", False),
        )


@dataclass(frozen=True)
class ProjectInfo:
    id: int
    name: str
    role: int
    is_expired: bool = False
    can_view: bool = True
    can_edit: bool = True
    can_delete: bool = True
    can_edit_areas: bool = True  # assign and upload survey areas on the web
    owner_name: str = ""
    # ``None``: the server didn't say (it predates the flags) — not a blocker.
    has_survey_area: Optional[bool] = None
    has_assigned_area: Optional[bool] = None
    data: DataCaps = DataCaps()
    # The row carried ``data`` (the server resolved Web access). An older server
    # doesn't send it: the plugin then reads the settings itself (``web_access``).
    data_known: bool = False
    # The owner may sync every survey area (api-v2 ``scope=all``); never set
    # for an admin or editor.
    can_sync_all_areas: bool = False
    # Local, never from the server: the project syncs all its survey areas —
    # the owner chose it, and may (``with_scope``).
    all_areas: bool = False

    @property
    def role_label(self) -> str:
        return ROLE_LABELS.get(self.role, str(self.role))

    @property
    def is_owner(self) -> bool:
        return self.role == ROLE_OWNER

    @property
    def visible(self) -> bool:
        """Shown in the picker: Map access and a live plan."""
        return self.can_view and not self.is_expired

    @property
    def area_blocker(self) -> Optional[str]:
        """Why the project can't be opened for lack of a survey area, else
        ``None``. With all areas, only a project with none at all is blocked."""
        if self.has_survey_area is False:
            return AREA_NO_SURVEY_AREA
        if self.has_assigned_area is False and not self.all_areas:
            return AREA_NOT_ASSIGNED
        return None

    @property
    def may_sync_all_areas(self) -> bool:
        """The owner can switch this project to all its survey areas."""
        return self.is_owner and self.can_sync_all_areas

    @property
    def can_open_with_all_areas(self) -> bool:
        """Listed but blocked only because no area is assigned to the owner,
        which All areas would open."""
        return (
            self.may_sync_all_areas
            and not self.all_areas
            and self.visible
            and self.has_survey_area is not False
            and self.has_assigned_area is False
        )

    @property
    def area_label(self) -> str:
        return AREA_LABELS.get(self.area_blocker or "", "")

    def area_request(self, no_survey_area: bool) -> str:
        """How to get a survey area assigned, as the no-area hints say it.
        Uploading one and assigning areas both take Survey area write on the
        web (Web access → Map → Survey area). Syncing all areas, an uploaded
        one is enough."""
        if no_survey_area and self.all_areas:
            return "Upload one on the web Map page (Upload → As survey area)"
        if no_survey_area and self.can_edit_areas:
            return "Upload one on the web Map page (Upload → As survey area) and assign yourself an area (Assign area)"
        if no_survey_area:
            return "Ask the project owner, or anyone who can edit the survey area, to upload one and assign you an area"
        if self.can_edit_areas:
            return "Assign yourself an area on the web Map page (Assign area)"
        return (
            "Ask the project owner, or anyone who can edit the survey area, to assign you an area "
            "(web Map page → Assign area)"
        )

    @property
    def can_open(self) -> bool:
        """Shown and openable: visible, and a survey-area polygon is assigned to
        the user (any polygon, with all areas)."""
        return self.visible and self.area_blocker is None

    @property
    def access_label(self) -> str:
        if not self.can_view:
            return "No Map access"
        if not self.can_edit:
            return "View only"
        if not self.can_delete:
            return "Can edit · no delete"
        return "Full access"

    def same_access(self, other: ProjectInfo) -> bool:
        """The Map row is unchanged (the sync's concern; the feature form
        compares ``data`` itself)."""
        return (self.can_view, self.can_edit, self.can_delete) == (other.can_view, other.can_edit, other.can_delete)


@dataclass(frozen=True)
class HiddenCounts:
    expired: int = 0
    no_access: int = 0

    @property
    def total(self) -> int:
        return self.expired + self.no_access


def parse_role(value) -> Optional[int]:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    text = str(value).strip()
    if text.isdigit():
        return int(text)
    return _LABEL_TO_ROLE.get(text.casefold())


def _flag(item: Mapping, key: str, default: bool) -> bool:
    value = item.get(key, default)
    return default if value is None else bool(value)


def _opt_flag(item: Mapping, key: str) -> Optional[bool]:
    value = item.get(key)
    return None if value is None else bool(value)


def parse_desktop_projects(items: Iterable[Mapping]) -> List[ProjectInfo]:
    """Rows of ``projects/desktop/list``; malformed rows and roles the plugin
    doesn't serve are skipped (the server already filters — belt and braces)."""
    out: List[ProjectInfo] = []
    seen = set()
    for item in items or ():
        if not isinstance(item, Mapping):
            continue
        try:
            pid = int(item["id"])
        except (KeyError, TypeError, ValueError):
            continue
        role = parse_role(item.get("role"))
        if pid in seen or role not in DESKTOP_ROLES:
            continue
        seen.add(pid)
        can_edit = _flag(item, "can_edit", True)
        out.append(
            ProjectInfo(
                id=pid,
                name=str(item.get("name") or f"Project {pid}"),
                role=role,
                is_expired=_flag(item, "is_expired", False),
                can_view=_flag(item, "can_view", True),
                can_edit=can_edit,
                can_delete=_flag(item, "can_delete", True),
                can_edit_areas=_flag(item, "can_edit_areas", can_edit),
                owner_name=str(item.get("owner_name") or ""),
                has_survey_area=_opt_flag(item, "has_survey_area"),
                has_assigned_area=_opt_flag(item, "has_assigned_area"),
                data=DataCaps.parse(item.get("data")),
                data_known=isinstance(item.get("data"), Mapping),
                can_sync_all_areas=role == ROLE_OWNER and _flag(item, "can_sync_all_areas", False),
            )
        )
    out.sort(key=_list_order)
    return out


def _list_order(project: ProjectInfo):
    # Projects that can't be opened for lack of a survey area go last.
    return (project.area_blocker is not None, project.name.casefold(), project.id)


def with_scope(projects: Iterable[ProjectInfo], wanted: Callable[[int], bool]) -> List[ProjectInfo]:
    """``projects`` with ``all_areas`` set where the owner chose All areas
    (``wanted(project_id)``) and may sync them, in list order."""
    out = []
    for project in projects:
        all_areas = project.may_sync_all_areas and bool(wanted(project.id))
        out.append(project if project.all_areas == all_areas else replace(project, all_areas=all_areas))
    out.sort(key=_list_order)
    return out


def visible_projects(projects: Iterable[ProjectInfo]) -> List[ProjectInfo]:
    return [p for p in projects if p.visible]


def hidden_counts(projects: Iterable[ProjectInfo]) -> HiddenCounts:
    expired = no_access = 0
    for p in projects:
        if not p.can_view:
            no_access += 1
        elif p.is_expired:
            expired += 1
    return HiddenCounts(expired=expired, no_access=no_access)
