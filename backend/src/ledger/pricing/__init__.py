"""Price-source adapters.

They live outside `domain/` because they perform I/O. Each is split into a
pure parser, text in and quotes out, and a thin HTTP shell around it.
"""
