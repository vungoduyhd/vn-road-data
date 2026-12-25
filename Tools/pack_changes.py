#!/usr/bin/env python3
"""What differs between two data packs, as a small file.

A pack has more than four megabytes, and an hour changes only a few of its
lines. So the app does not fetch the new pack. It fetches this file, called
vn.wnchanges, and puts the new pack together from one that it already has.

Format (version 1)
------------------
UTF-8 text, "\\n" line ends, fields separated by exactly one space:

    WNCHANGES 1
    H osm_timestamp <the one of the new pack>
    H attribution (c) OpenStreetMap contributors, ODbL 1.0, openstreetmap.org/copyright
    H base <file name> <bytes> <crc32>
    H pack <file name> <bytes> <crc32>
    @ <line> <removed> <added>
    <the added lines, exactly as they stand in the new pack>
    @ <line> <removed> <added>
    ...

base is the pack that the changes belong to, pack the new one. Both lie beside
this file on the server, for an app that does not have the base yet or cannot
use the changes. The size and the checksum (eight hexadecimal digits) tell
whether a file is the right one, and whether the result is. A reader leaves
alone what else a later version may say in lines with H.

"@ 120 2 1" says: behind the first 120 lines of the base two lines are left out
and the one line that follows here takes their place. The numbers always count
the lines of the base, those of its header included. The changes come in the
order of the lines, and what none of them names stays as it is.

Python 3.12, standard library only.
"""

import collections
import re
import zlib

HEAD = b"WNCHANGES 1"
CREDIT = "(c) OpenStreetMap contributors, ODbL 1.0, openstreetmap.org/copyright"
NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,99}$")


class ChangesError(Exception):
    """The file is damaged, or it does not belong to this base."""


class Reference(collections.namedtuple("Reference", "name bytes crc32")):
    """A file on the server, and how to tell that another one is the same."""

    @classmethod
    def of(cls, name, blob):
        if not NAME_RE.match(name):
            raise ValueError("not a plain file name: %r" % name)
        return cls(name, len(blob), zlib.crc32(blob))

    def fits(self, blob):
        return len(blob) == self.bytes and zlib.crc32(blob) == self.crc32

    def __str__(self):
        return "%s %d %08x" % self


def _lines(blob):
    """The lines with their ends, so that joining them gives the blob back."""
    lines = blob.split(b"\n")
    if lines.pop():
        raise ValueError("the last line of the pack is not finished")
    return [line + b"\n" for line in lines]


def differences(old, new):
    """[(line, removed, added lines)] that turn one list into the other.

    One pass is enough: both packs are sorted in the same way, so the lines
    that they share come in the same order. Where they do not, the result is
    still right, only longer than necessary.
    """
    ahead_old = collections.Counter(old)
    ahead_new = collections.Counter(new)
    found = []
    i = j = 0
    while i < len(old) or j < len(new):
        start, added = i, []
        while i < len(old) or j < len(new):
            if i == len(old):
                is_new = True
            elif j == len(new):
                is_new = False
            elif old[i] == new[j]:
                break
            else:
                # The old line goes, unless it comes again further down and
                # the new one is really new.
                is_new = ahead_new[old[i]] > 0 and not ahead_old[new[j]]
            if is_new:
                ahead_new[new[j]] -= 1
                added.append(new[j])
                j += 1
            else:
                ahead_old[old[i]] -= 1
                i += 1
        if i > start or added:
            found.append((start, i - start, added))
        while i < len(old) and j < len(new) and old[i] == new[j]:
            ahead_old[old[i]] -= 1
            ahead_new[new[j]] -= 1
            i += 1
            j += 1
    return found


def timestamp_of(pack):
    """The value of "H osm_timestamp" in the head of a pack."""
    for line in pack[:4096].split(b"\n"):
        if line.startswith(b"H osm_timestamp "):
            return line.split(b" ", 2)[2].decode("ascii")
    raise ValueError("the pack does not say how old its data is")


def make(base, pack, base_name, pack_name="vn.wnpack"):
    """The changes that lead from one pack to the other, as bytes."""
    head = [HEAD.decode(), "H osm_timestamp " + timestamp_of(pack),
            "H attribution " + CREDIT,
            "H base " + str(Reference.of(base_name, base)),
            "H pack " + str(Reference.of(pack_name, pack))]
    parts = [("\n".join(head) + "\n").encode("ascii")]
    for line, removed, added in differences(_lines(base), _lines(pack)):
        parts.append(b"@ %d %d %d\n" % (line, removed, len(added)))
        parts.extend(added)
    blob = b"".join(parts)
    if Changes(blob).apply(base) != pack:
        raise AssertionError("the changes do not lead to the new pack")
    return blob


class Changes(object):
    """A file of this format, read."""

    def __init__(self, blob):
        try:
            lines = _lines(blob)
            if lines[0] != HEAD + b"\n":
                raise ValueError("it does not start with WNCHANGES 1")
            head = {}
            position = 1
            while position < len(lines) and lines[position].startswith(b"H "):
                _, key, value = lines[position].decode("utf-8").split(" ", 2)
                head[key] = value.rstrip("\n")
                position += 1
            self.timestamp = head["osm_timestamp"]
            self.base = self._reference(head["base"])
            self.pack = self._reference(head["pack"])
            self.hunks = []
            while position < len(lines):
                mark, line, removed, added = lines[position].split(b" ")
                if mark != b"@":
                    raise ValueError("line %d is out of place" % (position + 1))
                line, removed, added = int(line), int(removed), int(added)
                position += 1
                if min(line, removed, added) < 0 or position + added > len(lines):
                    raise ValueError("a change is cut off")
                self.hunks.append((line, removed, lines[position:position + added]))
                position += added
        except (LookupError, ValueError) as error:
            raise ChangesError("cannot use the changes: %s" % error)

    @staticmethod
    def _reference(text):
        name, size, crc32 = text.split(" ")
        if not NAME_RE.match(name):
            raise ValueError("not a plain file name")
        return Reference(name, int(size), int(crc32, 16))

    def apply(self, base):
        """The new pack. Raises ChangesError when it does not come out."""
        if not self.base.fits(base):
            raise ChangesError("this is not the pack that the changes belong to")
        lines = _lines(base)
        parts = []
        reached = 0
        for line, removed, added in self.hunks:
            if line < reached or line + removed > len(lines):
                raise ChangesError("a change is out of place")
            parts.extend(lines[reached:line])
            parts.extend(added)
            reached = line + removed
        parts.extend(lines[reached:])
        pack = b"".join(parts)
        if not self.pack.fits(pack):
            raise ChangesError("the result is not the announced pack")
        return pack
