"""The Runeshape Combinations panel (Expedition's remnants): turning the text read from one
picture of the game into rewards, finding the panel's rows, and how sure each price is
(docs/remnant-ocr.md, CLAUDE.md section 1 "Screen").

Pure Python: no Qt, no Windows calls, no network. The picture and the text recognition are
in windhover/screen/; the prices come from pricing/ through the app's own job.
"""
