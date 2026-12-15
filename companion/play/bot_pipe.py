"""Length-prefixed protobufs over the private QueenBot child's standard pipes."""

MAX_BYTES = 32 * 1024 * 1024
READY = b"QueenBot/1"


def read(stream):
    header = stream.read(4)
    if not header:
        raise EOFError("QueenBot closed its connection.")
    size = int.from_bytes(header, "big")
    if len(header) != 4 or not 0 < size <= MAX_BYTES:
        raise ValueError("Invalid QueenBot message length.")
    data = stream.read(size)
    if len(data) != size:
        raise EOFError("Incomplete QueenBot message.")
    return data


def write(stream, data):
    if not 0 < len(data) <= MAX_BYTES:
        raise ValueError("Invalid QueenBot message length.")
    stream.write(len(data).to_bytes(4, "big"))
    stream.write(data)
    stream.flush()
