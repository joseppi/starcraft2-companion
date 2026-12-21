"""Replay selection tracking shared by opponent preparation, motion and benchmarks."""

from sc2reader.engine.plugins.selection import SelectionTracker as BaseSelectionTracker


class SelectionTracker(BaseSelectionTracker):
    def handleDeleteControlGroupEvent(self, event, replay):
        event.player.selection[event.control_group] = []

    def _deselect(self, selection, mode, data):
        if mode != "OneIndices":
            return super()._deselect(selection, mode, data)

        # sc2reader 1.9 keeps every entry here. Indices refer to the group
        # before this event adds units. Report malformed masks to the caller.
        if not isinstance(data, (list, tuple)):
            return selection, True
        removed = set()
        error = False
        for index in data:
            if type(index) is int and 0 <= index < len(selection):
                removed.add(index)
            else:
                error = True
        return [unit for i, unit in enumerate(selection) if i not in removed], error
