"""The assistant: weighs a case's evidence, answers questions about it, drafts the report text.

It runs in its own worker and only writes suggestions. With it switched off, every case can still
be worked to the end. See docs/engineering/DESIGN_NOTES.md#assistant.
"""
