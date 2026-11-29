"""Menu navigation model — pure state machine, no rendering.

Layout:
- Top level: sections (tabs) — Favorites / Categories / Roms / Games / Web.
- A *grouped* section (Roms) has a folder level: one folder per console. The user
  browses folders, enters one, then browses its games, and backs out again.
- Categories is grouped too, but by genre folders built by the caller.
- A *flat* section (Favorites, Games, Web) shows its items directly.
- Favorites and Categories are *mixed* (games from many consoles), so the list
  shows a console badge. They point at the same ContentItems as Roms — no copies.

Within an item list the user can type-to-search (filter) or press a letter to
jump to the first matching title. All of this is driven by tests; the front-end
only renders it.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from ..common.models import ContentItem
from ..hw.controls import Action


@dataclass
class Group:
    key: str
    name: str
    items: list[ContentItem] = field(default_factory=list)
    art: str = ""      # path to the console/section logo, or "" if none


@dataclass
class Section:
    name: str
    groups: list[Group] = field(default_factory=list)
    grouped: bool = False
    by_console: bool = False   # folders are consoles (Roms) — used for art fetch
    mixed: bool = False        # items from several consoles -> show a badge


def _group_by_console(items: list[ContentItem]) -> list[Group]:
    buckets: dict[str, Group] = {}
    order: list[str] = []
    for it in items:
        key = it.console or "other"
        if key not in buckets:
            meta = it.metadata or {}
            title = meta.get("console_title") or key
            buckets[key] = Group(key=key, name=title, art=meta.get("console_art", ""))
            order.append(key)
        buckets[key].items.append(it)
    groups = [buckets[k] for k in order]
    groups.sort(key=lambda g: g.name.lower())
    return groups


class MenuModel:
    def __init__(self, sections: dict[str, list],
                 grouped_sections: tuple[str, ...] = ("Roms",),
                 mixed_sections: tuple[str, ...] = ()):
        self.grouped_sections = grouped_sections
        self.mixed_sections = mixed_sections
        self.sections: list[Section] = [self._build_section(name, items)
                                        for name, items in sections.items()]
        self.marks: set[str] = set()   # ids shown with a heart (favorites)
        self.section_idx = 0
        self.group_idx = 0
        self.item_idx = 0
        self.in_group = False
        self.searching = False
        self.query = ""
        self._scroll_start = 0

    def _build_section(self, name: str, items: list) -> Section:
        """``items`` is a list of ContentItems, or (for a grouped section) a
        prebuilt list of Groups (e.g. category folders)."""
        mixed = name in self.mixed_sections
        if name in self.grouped_sections:
            items = list(items)
            if items and all(isinstance(g, Group) for g in items):
                return Section(name, items, grouped=True, mixed=mixed)
            if not items and mixed:
                return Section(name, [], grouped=True, mixed=mixed)
            return Section(name, _group_by_console(items), grouped=True,
                           by_console=True, mixed=mixed)
        return Section(name, [Group(name, name, list(items))], grouped=False,
                       mixed=mixed)

    def replace_section(self, name: str, items: list) -> None:
        """Rebuild one section (e.g. after a heart or category change), keeping
        the cursor in range if it is the section on screen."""
        for i, sec in enumerate(self.sections):
            if sec.name != name:
                continue
            self.sections[i] = self._build_section(name, items)
            if i == self.section_idx:
                groups = self.sections[i].groups
                if not groups:
                    self.group_idx, self.item_idx, self.in_group = 0, 0, False
                else:
                    self.group_idx = min(self.group_idx, len(groups) - 1)
                    n = len(self.current_group.items) if self.current_group else 0
                    self.item_idx = min(self.item_idx, max(0, n - 1))
            return

    def select_section(self, name: str) -> bool:
        for i, sec in enumerate(self.sections):
            if sec.name == name:
                self.section_idx = i
                self._reset_section()
                return True
        return False

    def all_items(self, section: str = "Roms") -> list[ContentItem]:
        for sec in self.sections:
            if sec.name == section:
                return [it for g in sec.groups for it in g.items]
        return []

    # -- lookups (used for live artwork updates) -------------------------
    def find_item(self, item_id: str) -> ContentItem | None:
        for section in self.sections:
            for group in section.groups:
                for item in group.items:
                    if item.id == item_id:
                        return item
        return None

    def find_group(self, console_key: str) -> Group | None:
        for section in self.sections:
            if not section.by_console:
                continue
            for group in section.groups:
                if group.key == console_key:
                    return group
        return None

    def console_groups(self) -> list[Group]:
        """Console folders (for the artwork fetch picker)."""
        for section in self.sections:
            if section.by_console:
                return section.groups
        return []

    # -- queries ----------------------------------------------------------
    @property
    def current_section(self) -> Section:
        return self.sections[self.section_idx]

    def browsing_groups(self) -> bool:
        """True when the cursor is on the folder list of a grouped section."""
        return self.current_section.grouped and not self.in_group

    def showing_items(self) -> bool:
        return not self.browsing_groups()

    @property
    def current_group(self) -> Group | None:
        groups = self.current_section.groups
        if not groups:
            return None
        return groups[min(self.group_idx, len(groups) - 1)]

    @property
    def active_items(self) -> list[ContentItem]:
        """Items currently shown (empty while browsing folders); search-filtered."""
        if not self.showing_items():
            return []
        group = self.current_group
        items = group.items if group else []
        if self.searching and self.query:
            q = self.query.lower()
            items = [it for it in items if q in it.title.lower()]
        return items

    @property
    def current_item(self) -> ContentItem | None:
        items = self.active_items
        if not items:
            return None
        return items[min(self.item_idx, len(items) - 1)]

    def breadcrumb(self) -> list[str]:
        parts = [self.current_section.name]
        if self.current_section.grouped and self.in_group and self.current_group:
            parts.append(self.current_group.name)
        return parts

    # -- navigation internals --------------------------------------------
    def _nav_len(self) -> int:
        if self.browsing_groups():
            return len(self.current_section.groups)
        return len(self.active_items)

    def _nav_idx(self) -> int:
        if self.browsing_groups():
            return self.group_idx
        return min(self.item_idx, max(0, len(self.active_items) - 1))

    def _set_nav_idx(self, value: int) -> None:
        if self.browsing_groups():
            self.group_idx = value
        else:
            self.item_idx = value

    def _reset_section(self) -> None:
        self.group_idx = 0
        self.item_idx = 0
        self.in_group = False
        self.searching = False
        self.query = ""
        self._scroll_start = 0

    # -- navigation -------------------------------------------------------
    def next_section(self) -> None:
        self.section_idx = (self.section_idx + 1) % len(self.sections)
        self._reset_section()

    def prev_section(self) -> None:
        self.section_idx = (self.section_idx - 1) % len(self.sections)
        self._reset_section()

    def _move(self, delta: int) -> None:
        n = self._nav_len()
        if n == 0:
            return
        self._set_nav_idx((self._nav_idx() + delta) % n)

    def _select(self) -> ContentItem | None:
        if self.browsing_groups():
            if self.current_section.groups:
                self.in_group = True
                self.item_idx = 0
                self._scroll_start = 0
                self._clear_search()
            return None
        return self.current_item

    def _back(self) -> None:
        if self.searching:
            self.clear_search()
            return
        if self.current_section.grouped and self.in_group:
            self.in_group = False
            self.item_idx = 0
            self._scroll_start = 0
            self._clear_search()

    def handle(self, action: Action) -> ContentItem | None:
        """Apply a navigation action. Returns a ContentItem on launch-select."""
        if action == Action.RIGHT:
            self.next_section()
        elif action == Action.LEFT:
            self.prev_section()
        elif action == Action.DOWN:
            self._move(1)
        elif action == Action.UP:
            self._move(-1)
        elif action == Action.SELECT:
            return self._select()
        elif action == Action.BACK:
            self._back()
        return None

    # -- search / jump ----------------------------------------------------
    def start_search(self) -> None:
        if self.showing_items():
            self.searching = True
            self.query = ""
            self.item_idx = 0
            self._scroll_start = 0

    def append_query(self, ch: str) -> None:
        if self.searching:
            self.query += ch
            self.item_idx = 0
            self._scroll_start = 0

    def backspace(self) -> None:
        if self.searching:
            self.query = self.query[:-1]
            self.item_idx = 0
            self._scroll_start = 0

    def clear_search(self) -> None:
        self._clear_search()
        self._scroll_start = 0

    def _clear_search(self) -> None:
        self.searching = False
        self.query = ""

    def jump_to_letter(self, ch: str) -> None:
        """Move the cursor to the first item whose title starts with ``ch``."""
        if not self.showing_items():
            return
        ch = ch.lower()
        for i, it in enumerate(self.active_items):
            if it.title.lower().startswith(ch):
                self.item_idx = i
                return

    # -- scrolling viewport ----------------------------------------------
    def visible_range(self, max_visible: int) -> tuple[int, int]:
        """(start, end) window over the active list (folders or items) that
        contains the cursor; updates internal scroll state."""
        n = self._nav_len()
        idx = self._nav_idx()
        if max_visible <= 0 or n == 0:
            self._scroll_start = 0
            return 0, 0
        if n <= max_visible:
            self._scroll_start = 0
            return 0, n
        start = self._scroll_start
        if idx < start:
            start = idx
        elif idx >= start + max_visible:
            start = idx - max_visible + 1
        start = max(0, min(start, n - max_visible))
        self._scroll_start = start
        return start, start + max_visible
