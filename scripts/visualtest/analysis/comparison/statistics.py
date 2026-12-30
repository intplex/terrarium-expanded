"""Accumulate exact delta, transition and percentile summaries."""

from __future__ import annotations

import math
from array import array
from collections import Counter
from typing import Any


class _Accumulator:
    def __init__(self, name, numeric):
        self.name, self.numeric = name, numeric
        self.values = array("q" if numeric else "I")
        self.validity = bytearray()
        self.dictionary, self.lookup, self.unchanged = [], {}, set()
        self.counts = Counter()
        self.coverage = Counter()
        self.support = Counter()
        self.pairs = self.changed = self.total = self.absolute = 0
        self.minimum = self.maximum = self.peak = None

    def add(self, before, after, left, right, point):
        self.coverage.update(
            beforeMissing=int(left == 0),
            afterMissing=int(right == 0),
            bothMissing=int(left == 0 and right == 0),
            recovered=int(left == 0 and right == 1),
            lost=int(left == 1 and right == 0),
            beforeInapplicable=int(left == 2),
            afterInapplicable=int(right == 2),
        )
        valid = left == right == 1
        self.validity.append(1 if valid else 0 if 0 in (left, right) else 2)
        if not valid:
            self.values.append(0)
            return
        self.pairs += 1
        self.changed += before != after
        if self.numeric:
            value = after - before
            self.total += value
            self.absolute += abs(value)
            self.counts[abs(value)] += 1
            located = dict(value=value, **point)
            if self.minimum is None or value < self.minimum["value"]:
                self.minimum = located
            if self.maximum is None or value > self.maximum["value"]:
                self.maximum = located
            if self.peak is None or abs(value) > abs(self.peak["value"]):
                self.peak = located
        else:
            transition = (before, after)
            self.counts[transition] += 1
            if transition not in self.lookup:
                self.lookup[transition] = len(self.dictionary)
                self.dictionary.append(f"{before} → {after}")
            value = self.lookup[transition]
            if before == after:
                self.unchanged.add(value)
        self.values.append(value)

    def summary(self):
        planned = len(self.values)
        result: dict[str, Any] = dict(
            plannedSamples=planned,
            validPairs=self.pairs,
            changedSamples=self.changed,
            unchangedSamples=self.pairs - self.changed,
            excludedSamples=planned - self.pairs,
            changeFraction=self.changed / self.pairs if self.pairs else None,
            coverage=dict(self.coverage),
            pairedSourceSupport=dict(self.support),
        )
        if self.numeric:
            percentiles, cumulative = {}, 0
            for value, count in sorted(self.counts.items()):
                cumulative += count
                for percent in (50, 90, 95, 99):
                    if cumulative >= math.ceil(self.pairs * percent / 100):
                        percentiles.setdefault(f"p{percent}", value)
            result.update(
                signedMean=self.total / self.pairs if self.pairs else None,
                meanAbsoluteChange=self.absolute / self.pairs if self.pairs else None,
                absolutePercentiles={
                    f"p{p}": percentiles.get(f"p{p}") for p in (50, 90, 95, 99)
                },
                minimum=self.minimum,
                maximum=self.maximum,
                peak=self.peak,
            )
        else:
            result["transitions"] = [
                dict(before=a, after=b, count=count)
                for (a, b), count in sorted(self.counts.items())
            ]
            for name, a, b in (
                ("newWater", "dry", "wet"),
                ("lostWater", "wet", "dry"),
                ("newOcean", "land", "ocean"),
                ("lostOcean", "ocean", "land"),
            ):
                if (self.name == "waterPresence" and "Water" in name) or (
                    self.name == "oceanMask" and "Ocean" in name
                ):
                    result[name] = self.counts[(a, b)]
            if sum(self.counts.values()) != self.pairs:
                raise ValueError("Transition totals do not match valid pairs")
        if (
            result["unchangedSamples"] + self.changed + result["excludedSamples"]
            != planned
        ):
            raise ValueError("Comparison denominators do not balance")
        return result
