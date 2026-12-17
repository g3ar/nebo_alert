"""Interactive choice of one settlement: live search over a tree.

A full-screen view in the spirit of mc: a search field on top, the
result tree below. The tree is rebuilt on every keystroke, so the user
narrows the choice by typing (as with "name, filter, ..." on the
command line) and walks the tree with the arrow keys.

cli.py calls pick() when a choice is needed and there is a terminal to
ask in; without a terminal the commands print the tree instead. The
tree itself is the same as the printed one (tree.py): same order, same
collapsed single-option chains, same labels.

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
from textual.app import App
from textual.binding import Binding
from textual.widgets import Input, Static, Tree

from app import search, tree
from app.search import Match

HELP = ("type to search (name, filter, ...)  [b]↑↓[/] move  "
        "[b]→[/] open  [b]←[/] close  [b]Enter[/] pick  "
        "[b]Esc[/] quit")

# Lines of the screen that are not the tree: the search field (three,
# with its border), the root line and the help line.
CHROME = 5


class AreaTree(Tree):
    """The result tree, with file-manager keys added.

    Textual's Tree already moves with up/down and toggles with Enter;
    left/right to close/open and typing that goes to the search field
    make it feel like mc or a shell's completion menu.
    """

    BINDINGS = [
        Binding("left", "close", "Close", show=False),
        Binding("right", "open", "Open", show=False),
    ]

    def action_cursor_up(self):
        """Up from the first line goes back to the search field."""
        if self.cursor_line <= 0:
            self.app.query_one(Input).focus()
        else:
            super().action_cursor_up()

    def action_close(self):
        """Close the branch under the cursor, or step to its parent."""
        node = self.cursor_node
        if node is None:
            return
        if node.is_expanded and node.children:
            node.collapse()
        elif node.parent is not None and not node.parent.is_root:
            self.move_cursor(node.parent)

    def action_open(self):
        """Open the branch under the cursor, or step into it."""
        node = self.cursor_node
        if node is None or not node.allow_expand:
            return
        if not node.is_expanded:
            node.expand()
        elif node.children:
            self.move_cursor(node.children[0])

    def on_key(self, event):
        """Typing in the tree edits the search instead of being lost."""
        field = self.app.query_one(Input)
        if event.is_printable and event.character:
            field.focus()
            field.insert_text_at_cursor(event.character)
        elif event.key == "backspace":
            field.focus()
            field.action_delete_left()
        else:
            return
        event.stop()


class Picker(App):
    """The full-screen search: a field on top, the tree of matches
    below, a help line. Typing searches anew on every keystroke;
    run() returns the picked settlement (a search.Match), or None if
    the user quit."""

    CSS = """
    AreaTree { height: 1fr; }
    #help { height: 1; color: $text-muted; }
    """
    BINDINGS = [
        Binding("escape", "exit_none", "Quit", show=False),
        # Textual only hints at Ctrl+Q on Ctrl+C; here it simply quits,
        # as in any other command-line tool.
        Binding("ctrl+c", "exit_none", "Quit", show=False, priority=True),
        Binding("down", "to_tree", "Tree", show=False),
    ]

    def __init__(self, conn, text):
        super().__init__()
        self.conn, self.text = conn, text
        self.matches = []

    def compose(self):
        """Textual builds the screen from these, top to bottom."""
        # No select-all on focus: a letter typed in the tree is sent
        # here and must extend the search, not replace it.
        yield Input(value=self.text, placeholder="settlement name",
                    select_on_focus=False)
        yield AreaTree("Ukraine")
        yield Static(HELP, id="help")

    def on_mount(self):
        """Show the first results; start in the tree if there are any."""
        self.refill(self.text)
        if self.matches:
            self.query_one(AreaTree).focus()

    def on_input_changed(self, event):
        """Every keystroke in the search field rebuilds the tree."""
        self.refill(event.value)

    def on_input_submitted(self):
        """Enter in the field: take the only match, else go to the tree."""
        if len(self.matches) == 1:
            self.exit(self.matches[0])
        else:
            self.action_to_tree()

    def refill(self, text):
        """Search for text ("name, filter, ...") and redraw the tree.

        The tree opens as deep as fits the screen, like the printed
        one; deeper branches are filled in only when opened, so even a
        one-letter query with thousands of matches redraws at once.
        """
        name, *filters = text.split(",")
        self.matches, areas = search.search(self.conn, name, filters)
        root = tree.build(self.matches, areas)
        widget = self.query_one(AreaTree)
        widget.clear()
        widget.root.set_label(f"Ukraine [dim]({root.count})[/]")
        fill(widget.root, root,
             tree.fit_depth(root, self.size.height - CHROME))
        widget.root.expand()

    def on_tree_node_expanded(self, event):
        """Fill a branch the first time it is opened."""
        node = event.node
        if isinstance(node.data, tree.Node) and not node.children:
            fill(node, node.data, 1)

    def on_tree_node_selected(self, event):
        """Enter on a settlement picks it (on a branch, Tree toggles)."""
        if isinstance(event.node.data, Match):
            self.exit(event.node.data)

    def action_to_tree(self):
        """Down from the search field moves into the tree."""
        self.query_one(AreaTree).focus()

    def action_exit_none(self):
        """Quit without a choice."""
        self.exit(None)


def fill(widget_node, node, depth):
    """Add node's areas and settlements under widget_node.

    Areas are opened depth levels down; deeper ones stay closed and
    empty until on_tree_node_expanded fills them.
    """
    for kid in tree.kids_sorted(node):
        label, end = tree.chain(kid)
        child = widget_node.add(f"{label} [dim]({end.count})[/]", data=end)
        if depth > 1:
            fill(child, end, depth - 1)
            child.expand()
    for m in tree.leaves_sorted(node):
        widget_node.add_leaf(tree.leaf_label(m), data=m)


def pick(conn, text=""):
    """Let the user find and pick one settlement; None if they quit.

    text is the initial search ("name, filter, ...").
    """
    return Picker(conn, text).run()
