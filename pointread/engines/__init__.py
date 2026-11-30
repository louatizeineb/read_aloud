"""Voice engines, each running in its own process (see issue #1).

The app never imports PyTorch: it talks to an engine host process
(`python -m pointread.engines.host <name>`) over the child's stdin/stdout with
the small framed protocol in `protocol.py`. Each engine can live in its own
Python environment, so engines with conflicting dependencies (Kokoro, Qwen3-TTS)
coexist, and stopping the process gives all of its RAM and GPU memory back.

Modules here must import nothing heavy at module level: the host imports only
the engine it runs.
"""
