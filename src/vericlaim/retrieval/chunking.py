"""Cut a contract into one chunk per clause.

A generic chunker that cuts by size would put the whole synthetic contract in one
chunk, and every query would retrieve "the contract". Cutting at every clause heading
makes the clause the unit of retrieval, which is also the unit of citation.
"""

import re
from dataclasses import dataclass

_HEADING = re.compile(r"^#{1,6}\s+Clause\s+(C-\d{2})\s*[-:\u2013\u2014]?\s*(.*)$", re.M)


@dataclass(frozen=True)
class Clause:
    """One contract clause: the unit of retrieval and of citation."""

    clause_id: str
    title: str
    text: str
    position: int

    @property
    def indexed_text(self) -> str:
        """What the lexical index reads: title and body."""
        return f"{self.title}\n{self.text}"


class ClauseChunker:
    """Split a Markdown contract at its ``## Clause C-xx - Title`` headings."""

    def chunk(self, markdown: str) -> tuple[Clause, ...]:
        headings = list(_HEADING.finditer(markdown))
        clauses = []
        for position, heading in enumerate(headings):
            end = headings[position + 1].start() if position + 1 < len(headings) else None
            body = markdown[heading.end() : end].strip()
            clauses.append(
                Clause(
                    clause_id=heading.group(1),
                    title=heading.group(2).strip(),
                    text=" ".join(body.split()),
                    position=position,
                )
            )
        ids = [clause.clause_id for clause in clauses]
        if len(set(ids)) != len(ids):
            raise ValueError(f"Duplicate clause ids in contract: {ids}")
        return tuple(clauses)
