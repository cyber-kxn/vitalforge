"""Pillar 3 — the theory hub.

The only pillar with no open dataset: the content is editorial, written and
curated here. Standalone first (a searchable library of principles); the `tags`
on each entry are what lets step 7 surface the right theory *in context* — next
to an exercise or a macro decision — instead of as a library you dig through.
"""

from .schema import TopicEntry
from .hub import TheoryHub

__all__ = ["TopicEntry", "TheoryHub"]
