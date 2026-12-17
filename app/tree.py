"""Showing search results as a tree: region > district > community.

Why a tree: Ukraine has dozens of settlements with the same name, and
a flat list does not say which one is which. In the tree each match
sits under its region, district and community, and identical names are
told apart by the first level where their branches split.

Two tricks keep the tree short:
- chains with a single option collapse into one line
  ("<region> > <district> > <community>");
- in a terminal the tree expands only as deep as fits the screen;
  deeper branches show a count instead, and browse() lets the user
  walk down by number.

Copyright (C) 2026 nebo_alert authors (see AUTHORS.md)

This program is free software: you can redistribute it and/or modify
it under the terms of the GNU General Public License as published by
the Free Software Foundation, either version 3 of the License, or
(at your option) any later version.

This program is distributed in the hope that it will be useful,
but WITHOUT ANY WARRANTY; without even the implied warranty of
MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
GNU General Public License for more details.

You should have received a copy of the GNU General Public License
along with this program.  If not, see <https://www.gnu.org/licenses/>.
"""
from rich import get_console
from rich.tree import Tree

from app.search import Match, path

FULL = 99  # an expansion depth deeper than any real tree: show it all
SEP = " \u203a "  # " > " as a single angle quote, between chain levels
# Python sorts by code point, but four Ukrainian letters sit outside the
# alphabet's order in Unicode. Give them a key just after their
# neighbour: ghe with upturn after ghe (U+0433), ukrainian ie after ie
# (U+0435), byelorussian-ukrainian i and yi after i (U+0438).
ABC_FIX = {"\u0491": 0x433 + .5, "\u0454": 0x435 + .5,
           "\u0456": 0x438 + .3, "\u0457": 0x438 + .6}

console = get_console()


class Node:  # pylint: disable=too-few-public-methods
    # Justification: a plain tree node; the tree is walked by functions.
    """One area in the result tree; settlements hang on it as leaves.

    count is the number of matches anywhere below, shown when the
    branch is collapsed.
    """

    def __init__(self, label, parent=None):
        self.label, self.parent = label, parent
        self.kids, self.leaves, self.count = {}, [], 0


def build(matches, areas):
    """Build the tree of areas that hold the matches; returns the root."""
    root = Node("")
    for m in matches:
        node = root
        node.count += 1
        for aid in path(areas, m.area_id):
            node = node.kids.setdefault(aid, Node(areas[aid][0], node))
            node.count += 1
        node.leaves.append(m)
    return root


def chain(node):
    """Follow single-child nodes down: returns (merged label, last node).

    A region with one district with one community is one line, not
    three: those levels don't help to choose anything.
    """
    labels = [node.label]
    while not node.leaves and len(node.kids) == 1:
        node = next(iter(node.kids.values()))
        labels.append(node.label)
    return SEP.join(labels), node


def abc(s):
    """Sort key in Ukrainian alphabetical order (see ABC_FIX)."""
    return [ABC_FIX.get(c, ord(c)) for c in s.lower()]


def kids_sorted(node):
    """Child areas in alphabetical order."""
    return sorted(node.kids.values(), key=lambda n: abc(n.label))


def leaves_sorted(node):
    """Settlements: official name matches first, then alphabetical."""
    return sorted(node.leaves,
                  key=lambda m: (m.alias is not None, abc(m.name)))


def count_lines(node, depth):
    """Lines node's subtree takes when expanded depth levels down."""
    n = len(node.leaves)
    for kid in node.kids.values():
        _, end = chain(kid)
        n += 1 + (count_lines(end, depth - 1) if depth > 1 else 0)
    return n


def fit_depth(node, limit):
    """The deepest expansion that fits into limit lines.

    limit None means no limit (output to a pipe or file): FULL. If not
    even one level fits, still show one level - the terminal scrolls.
    """
    if limit is None or count_lines(node, FULL) <= limit:
        return FULL
    depth = 1
    while count_lines(node, depth + 1) <= limit:
        depth += 1
    return depth


def leaf_label(m):
    """One settlement line: name, type, alias if any, coordinates."""
    alias = f" [dim](alias: {m.alias})[/]" if m.alias else ""
    return (f"[bold]{m.name}[/] [dim]{m.type}[/]{alias}  "
            f"{m.lat:.5f} {m.lon:.5f}")


def iter_up(node):
    """node and its ancestors, up to (not including) the root."""
    while node.parent is not None:
        yield node
        node = node.parent


def render(node, depth, numbered=None):
    """A Rich tree of node's subtree, expanded depth levels down.

    Collapsed branches show their match count. If numbered is a list,
    every visible item gets a number and is appended to it, so that
    browse() can map the number typed by the user back to the item.
    """
    def num(item):
        if numbered is None:
            return ""
        numbered.append(item)
        return f"[cyan]{len(numbered)}[/] "

    def add(tree, node, depth):
        for kid in kids_sorted(node):
            label, end = chain(kid)
            if depth > 1:
                add(tree.add(num(end) + label), end, depth - 1)
            else:
                tree.add(f"{num(end)}{label} [dim]({end.count})[/]")
        for m in leaves_sorted(node):
            tree.add(num(m) + leaf_label(m))

    # The title is where we are: "Ukraine" at the root, else the path.
    title = SEP.join(reversed([n.label for n in iter_up(node)]))
    tree = Tree(title or "[dim]Ukraine[/]", guide_style="dim")
    add(tree, node, depth)
    return tree


def browse(root):
    """Let the user walk the tree until they pick one settlement.

    A number goes down into that branch (or picks that settlement),
    Enter goes back up, q or Ctrl+D quits. Returns the picked Match,
    or None if the user quit.
    """
    stack = [root]  # the way down, to be able to go back up
    while True:
        node = stack[-1]
        numbered = []
        # Leave room for the prompt and the title below the tree.
        tree = render(node, fit_depth(node, console.height - 3), numbered)
        console.print(tree)
        try:
            ans = console.input("[dim]number = go down, Enter = back, "
                                "q = quit:[/] ").strip()
        except (EOFError, KeyboardInterrupt):
            return None
        if ans == "q":
            return None
        if not ans:
            if len(stack) > 1:
                stack.pop()
            continue
        if not ans.isdigit() or not 1 <= int(ans) <= len(numbered):
            console.print(f"[red]no item {ans}[/]")
            continue
        item = numbered[int(ans) - 1]
        if isinstance(item, Match):
            return item
        stack.append(item)
