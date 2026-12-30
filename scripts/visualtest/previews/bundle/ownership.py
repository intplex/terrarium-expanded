"""Validate full rectangular tile coverage without a native-grid-sized bitmap."""


def validate_windows(grid, planned):
    events = {}
    width, height = grid["width"], grid["height"]
    for index, tile in enumerate(planned):
        window = tile["sampleWindow"]
        left, right = window["minColumn"], window["maxColumnExclusive"]
        top, bottom = window["minRow"], window["maxRowExclusive"]
        if not (0 <= left < right <= width and 0 <= top < bottom <= height):
            raise ValueError("Regional owner window is outside the native grid")
        events.setdefault(top, []).append((index, (left, right)))
        events.setdefault(bottom, []).append((index, None))
    active, previous = {}, 0
    for row, changes in sorted(events.items()):
        if row > previous:
            end = 0
            for left, right in sorted(active.values()):
                if left < end:
                    raise ValueError("Regional sample has multiple owners")
                if left != end:
                    raise ValueError("Regional plan leaves samples without owners")
                end = right
            if end != width:
                raise ValueError("Regional plan leaves samples without owners")
        for index, interval in changes:
            if interval is None:
                active.pop(index)
            else:
                active[index] = interval
        previous = row
    if previous != height or active:
        raise ValueError("Regional plan leaves samples without owners")
